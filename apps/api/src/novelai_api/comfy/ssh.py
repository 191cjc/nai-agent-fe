"""SSH transport to rented hosts: pinned host keys, quoted commands and a ComfyUI tunnel.

Everything that touches the network goes through the ``RemoteConnector`` /
``RemoteSession`` protocols so tests can substitute fakes; automated tests
never open real SSH or HTTP connections.
"""

from __future__ import annotations

import asyncio
import json as jsonlib
import shlex
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import asyncssh
import httpx

from .keys import KeyStore

MAX_COMMAND_OUTPUT = 1024 * 1024
DEFAULT_COMFY_PORT = 8188


class RemoteError(Exception):
    """A safe, code-only failure. Messages never contain remote output or secrets."""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass(frozen=True)
class SshTarget:
    host: str
    port: int
    username: str
    key_id: str
    host_key: str  # pinned OpenSSH public host key line ("<algorithm> <base64>")
    comfy_port: int = DEFAULT_COMFY_PORT


@dataclass(frozen=True)
class CommandResult:
    exit_status: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class HttpResult:
    status: int
    content_type: str
    body: bytes

    def json(self) -> Any:
        return jsonlib.loads(self.body)


@dataclass(frozen=True)
class ScannedHostKey:
    public_key: str
    fingerprint: str


class RemoteSession(Protocol):
    async def run(
        self, argv: Sequence[str], *, timeout: float, stdin: str | None = None,
    ) -> CommandResult: ...

    async def stream(
        self, argv: Sequence[str], *, timeout: float, on_line: Callable[[str], None],
        stdin: str | None = None,
    ) -> int: ...

    async def put_file(self, local: Path, remote: str) -> None: ...

    async def get_file(self, remote: str, local: Path) -> None: ...

    async def comfy_http(
        self, method: str, path: str, *, json: Any = None,
        params: Mapping[str, str] | None = None, timeout: float = 30,
        max_bytes: int = 4 * 1024 * 1024, files: Mapping[str, Any] | None = None,
        data: Mapping[str, str] | None = None,
    ) -> HttpResult: ...


class RemoteConnector(Protocol):
    async def scan_host_key(self, host: str, port: int) -> ScannedHostKey: ...

    def session(self, target: SshTarget) -> Any:  # async context manager -> RemoteSession
        ...


# Prefer the key type OpenSSH clients show by default, so fingerprints the operator
# sees in `ssh`/`ssh-keyscan` output match the one offered for trust.
PREFERRED_HOST_KEY_ALGS = (
    "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
    "rsa-sha2-512", "rsa-sha2-256",
)


def host_key_algs(public_key: asyncssh.SSHKey) -> list[str]:
    """Negotiate only signature algorithms that can be verified by the pinned key."""
    algorithm = public_key.get_algorithm()
    if algorithm == "ssh-rsa":
        return ["rsa-sha2-512", "rsa-sha2-256"]
    return [algorithm]


def fingerprint_of(public_key: str) -> str:
    return asyncssh.import_public_key(public_key).get_fingerprint("sha256")


def quote_command(argv: Sequence[str]) -> str:
    if not argv or any(not isinstance(part, str) or "\x00" in part for part in argv):
        raise ValueError("Invalid remote command")
    return shlex.join(argv)


def _decode(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return value[-MAX_COMMAND_OUTPUT:]


class _AsyncsshSession:
    def __init__(self, connection: asyncssh.SSHClientConnection, comfy_port: int):
        self._connection = connection
        self._comfy_port = comfy_port
        self._listener: asyncssh.SSHListener | None = None
        self._client: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()

    async def run(self, argv, *, timeout, stdin=None) -> CommandResult:
        try:
            result = await asyncio.wait_for(
                self._connection.run(quote_command(argv), input=stdin, check=False),
                timeout,
            )
        except TimeoutError:
            raise RemoteError("remote_timeout", "Remote command timed out",
                              retryable=True) from None
        except (asyncssh.Error, OSError):
            raise RemoteError("ssh_unreachable", "SSH connection failed",
                              retryable=True) from None
        status = result.exit_status if result.exit_status is not None else 255
        return CommandResult(status, _decode(result.stdout), _decode(result.stderr))

    async def stream(self, argv, *, timeout, on_line, stdin=None) -> int:
        async def consume() -> int:
            async with self._connection.create_process(
                quote_command(argv), stderr=asyncssh.STDOUT,
            ) as process:
                if stdin is not None:
                    process.stdin.write(stdin)
                process.stdin.write_eof()
                async for line in process.stdout:
                    on_line(line.rstrip("\n")[:2000])
                await process.wait(check=False)
                return process.exit_status if process.exit_status is not None else 255

        try:
            return await asyncio.wait_for(consume(), timeout)
        except TimeoutError:
            raise RemoteError("remote_timeout", "Remote command timed out",
                              retryable=True) from None
        except (asyncssh.Error, OSError):
            raise RemoteError("ssh_unreachable", "SSH connection failed",
                              retryable=True) from None

    async def put_file(self, local: Path, remote: str) -> None:
        try:
            async with self._connection.start_sftp_client() as sftp:
                await sftp.put(str(local), remote)
        except (asyncssh.Error, OSError):
            raise RemoteError("ssh_upload_failed", "File upload failed",
                              retryable=True) from None

    async def get_file(self, remote: str, local: Path) -> None:
        try:
            async with self._connection.start_sftp_client() as sftp:
                await sftp.get(remote, str(local))
        except (asyncssh.Error, OSError):
            raise RemoteError("ssh_download_failed", "File download failed",
                              retryable=True) from None

    async def _http_client(self) -> httpx.AsyncClient:
        async with self._lock:
            if self._client is None:
                # Loopback-only listener; ComfyUI itself stays bound to remote loopback.
                self._listener = await self._connection.forward_local_port(
                    "127.0.0.1", 0, "127.0.0.1", self._comfy_port,
                )
                port = self._listener.get_port()
                self._client = httpx.AsyncClient(
                    base_url=f"http://127.0.0.1:{port}", trust_env=False,
                    follow_redirects=False,
                )
            return self._client

    async def comfy_http(self, method, path, *, json=None, params=None, timeout=30,
                         max_bytes=4 * 1024 * 1024, files=None, data=None) -> HttpResult:
        if not path.startswith("/") or "://" in path:
            raise ValueError("ComfyUI path must be absolute")
        try:
            client = await self._http_client()
            async with asyncio.timeout(timeout):
                async with client.stream(method, path, json=json, params=params,
                                         files=files, data=data,
                                         timeout=timeout) as response:
                    body = bytearray()
                    async for chunk in response.aiter_raw():
                        body.extend(chunk)
                        if len(body) > max_bytes:
                            raise RemoteError("comfy_bad_response",
                                              "ComfyUI response too large")
                    return HttpResult(response.status_code,
                                      response.headers.get("content-type", ""), bytes(body))
        except RemoteError:
            raise
        except TimeoutError:
            raise RemoteError("comfy_timeout", "ComfyUI request timed out",
                              retryable=True) from None
        except (httpx.HTTPError, asyncssh.Error, OSError):
            raise RemoteError("comfy_unreachable", "ComfyUI is not reachable",
                              retryable=True) from None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
        if self._listener is not None:
            self._listener.close()
        self._connection.close()
        try:
            await asyncio.wait_for(self._connection.wait_closed(), 5)
        except (TimeoutError, asyncssh.Error, OSError):
            pass


class AsyncsshConnector:
    def __init__(self, keys: KeyStore, *, connect_timeout: float = 15):
        self._keys = keys
        self._connect_timeout = connect_timeout

    async def scan_host_key(self, host: str, port: int) -> ScannedHostKey:
        try:
            key = await asyncio.wait_for(
                asyncssh.get_server_host_key(
                    host, port, server_host_key_algs=list(PREFERRED_HOST_KEY_ALGS)),
                self._connect_timeout,
            )
        except (TimeoutError, asyncssh.Error, OSError):
            raise RemoteError("ssh_unreachable", "SSH host is not reachable",
                              retryable=True) from None
        if key is None:
            raise RemoteError("ssh_unreachable", "SSH host offered no host key")
        public = key.export_public_key("openssh").decode().strip()
        return ScannedHostKey(public, key.get_fingerprint("sha256"))

    @asynccontextmanager
    async def session(self, target: SshTarget) -> AsyncIterator[_AsyncsshSession]:
        try:
            client_key = self._keys.load(target.key_id)
        except (KeyError, OSError, asyncssh.KeyImportError):
            raise RemoteError("ssh_key_missing", "Selected SSH key is unavailable") from None
        try:
            trusted = asyncssh.import_public_key(target.host_key)
            connection = await asyncio.wait_for(
                asyncssh.connect(
                    target.host, target.port, username=target.username,
                    client_keys=[client_key], known_hosts=([trusted], [], []),
                    server_host_key_algs=host_key_algs(trusted),
                    agent_path=None, config=None, password=None,
                    keepalive_interval=30, preferred_auth=["publickey"],
                ),
                self._connect_timeout,
            )
        except asyncssh.HostKeyNotVerifiable:
            raise RemoteError("ssh_host_key_mismatch",
                              "Server host key changed; reset it after verifying") from None
        except asyncssh.PermissionDenied:
            raise RemoteError("ssh_auth_failed",
                              "SSH key was not accepted by the server") from None
        except (TimeoutError, asyncssh.Error, OSError, ValueError):
            raise RemoteError("ssh_unreachable", "SSH connection failed",
                              retryable=True) from None
        session = _AsyncsshSession(connection, target.comfy_port)
        try:
            yield session
        finally:
            await session.close()
