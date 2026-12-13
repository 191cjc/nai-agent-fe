"""Owner-scoped remote server records, host-key pinning and environment probes."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import time
import uuid
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..db import Database
from . import scripts
from .keys import KeyStore
from .ssh import (
    DEFAULT_COMFY_PORT,
    RemoteConnector,
    RemoteError,
    SshTarget,
    fingerprint_of,
)

if TYPE_CHECKING:
    from .colab import ColabService

_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)
_USERNAME = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
_INSTALL_DIR = re.compile(r"^/[A-Za-z0-9._/-]{1,200}$")
_NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")
PROBE_TIMEOUT = 30


class ComfyFailure(Exception):
    def __init__(self, status: int, code: str, message: str, *, retryable: bool = False,
                 extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable
        self.extra = extra  # additional JSON fields beside the ApiError shape


def remote_failure(exception: RemoteError) -> ComfyFailure:
    status = 409 if exception.code in ("ssh_host_key_mismatch", "ssh_key_missing") else 502
    if exception.code.endswith("timeout"):
        status = 504
    return ComfyFailure(status, exception.code, exception.message,
                        retryable=exception.retryable)


def validate_host(value: str) -> str:
    value = value.strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    if not _HOSTNAME.match(value) or value.replace(".", "").isdigit():
        raise ValueError("Invalid host name")
    return value.lower()


def validate_install_dir(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip().rstrip("/")
    parts = value.split("/")
    if not _INSTALL_DIR.match(value) or any(part in ("", ".", "..") for part in parts[1:]):
        raise ValueError("Install directory must be a plain absolute path")
    return value


class _ServerFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("name", check_fields=False)
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not _NAME.match(value):
            raise ValueError("Name must be 1-80 printable characters")
        return value

    @field_validator("host", check_fields=False)
    @classmethod
    def _host(cls, value: str) -> str:
        return validate_host(value)

    @field_validator("username", check_fields=False)
    @classmethod
    def _username(cls, value: str) -> str:
        if not _USERNAME.match(value):
            raise ValueError("Invalid user name")
        return value

    @field_validator("install_dir", check_fields=False)
    @classmethod
    def _install_dir(cls, value: str | None) -> str | None:
        return validate_install_dir(value)

    @field_validator("key_id", check_fields=False)
    @classmethod
    def _key_id(cls, value: str) -> str:
        return str(uuid.UUID(value))


class ComfyServerCreate(_ServerFields):
    name: str = Field(max_length=200)
    host: str = Field(max_length=253)
    port: int = Field(22, ge=1, le=65535)
    username: str = Field("root", max_length=32)
    key_id: str = Field(max_length=36)
    install_dir: str | None = Field(None, max_length=200)
    comfy_port: int = Field(DEFAULT_COMFY_PORT, ge=1, le=65535)


class ComfyServerUpdate(ComfyServerCreate):
    pass


class ComfyHostKeyTrust(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: str = Field(min_length=8, max_length=100)


class ComfyServerProbe(BaseModel):
    install_dir: str
    os: str | None = None
    gpu_name: str | None = None
    gpu_memory_mib: int | None = None
    driver_version: str | None = None
    cuda_version: str | None = None
    python_version: str | None = None
    git_available: bool = False
    disk_free_bytes: int | None = None
    comfyui_installed: bool = False
    comfyui_running: bool = False
    comfyui_ready: bool = False


class ComfyServerView(BaseModel):
    id: str
    name: str
    host: str
    port: int
    username: str
    key_id: str
    key_name: str | None
    install_dir: str | None
    comfy_port: int
    status: Literal["host_key_pending", "host_key_unknown", "ready"]
    host_key_fingerprint: str | None
    pending_host_key_fingerprint: str | None
    probe: ComfyServerProbe | None
    probed_at: int | None
    created_at: int
    updated_at: int


class ComfyServerList(BaseModel):
    items: list[ComfyServerView]


class ComfyKeyView(BaseModel):
    id: str
    name: str
    algorithm: str
    fingerprint: str
    created_at: int


class ComfyKeyList(BaseModel):
    items: list[ComfyKeyView]


def parse_probe(output: str) -> ComfyServerProbe:
    values: dict[str, str] = {}
    for line in output.splitlines()[:64]:
        key, separator, value = line.partition("=")
        if separator and re.fullmatch(r"[a-z_]{1,32}", key):
            values[key] = value.strip()[:200]
    probe = ComfyServerProbe(install_dir=values.get("install_dir") or "")
    probe.os = values.get("os") or None
    gpu = [part.strip() for part in values.get("gpu", "").split(",")]
    if len(gpu) == 3 and gpu[0]:
        probe.gpu_name = gpu[0]
        probe.gpu_memory_mib = int(gpu[1]) if gpu[1].isdigit() else None
        probe.driver_version = gpu[2] or None
    if re.fullmatch(r"\d{1,3}(\.\d{1,3}){0,2}", values.get("cuda", "")):
        probe.cuda_version = values["cuda"]
    if re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", values.get("python", "")):
        probe.python_version = values["python"]
    probe.git_available = values.get("git", "").startswith("git version")
    if values.get("disk_free_kib", "").isdigit():
        probe.disk_free_bytes = int(values["disk_free_kib"]) * 1024
    probe.comfyui_installed = values.get("comfyui_installed") == "1"
    probe.comfyui_running = values.get("comfyui_running") == "1"
    return probe


class ServerStore:
    def __init__(self, database: Database, keys: KeyStore):
        self._database = database
        self._keys = keys

    def _view(self, row) -> ComfyServerView:
        key = self._keys.get(row["key_id"])
        status = "ready" if row["host_key"] else (
            "host_key_pending" if row["pending_host_key"] else "host_key_unknown"
        )
        probe = (ComfyServerProbe.model_validate_json(row["probe_json"])
                 if row["probe_json"] else None)
        return ComfyServerView(
            id=row["id"], name=row["name"], host=row["host"], port=row["port"],
            username=row["username"], key_id=row["key_id"],
            key_name=key.name if key else None, install_dir=row["install_dir"],
            comfy_port=row["comfy_port"], status=status,
            host_key_fingerprint=fingerprint_of(row["host_key"]) if row["host_key"] else None,
            pending_host_key_fingerprint=(
                fingerprint_of(row["pending_host_key"]) if row["pending_host_key"] else None
            ),
            probe=probe, probed_at=row["probed_at"],
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def _row(self, connection, user_id: str, server_id: str):
        row = connection.execute(
            "SELECT * FROM comfy_servers WHERE id = ? AND user_id = ?", (server_id, user_id),
        ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_server_not_found", "Server not found")
        return row

    def _require_key(self, key_id: str) -> None:
        if self._keys.get(key_id) is None:
            raise ComfyFailure(422, "ssh_key_missing", "Selected SSH key is unavailable")

    def list(self, user_id: str) -> list[ComfyServerView]:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM comfy_servers WHERE user_id = ? ORDER BY created_at, id",
                (user_id,),
            ).fetchall()
        return [self._view(row) for row in rows]

    def get(self, user_id: str, server_id: str) -> ComfyServerView:
        with self._database.connect() as connection:
            return self._view(self._row(connection, user_id, server_id))

    @staticmethod
    def _target(row) -> SshTarget:
        return SshTarget(row["host"], row["port"], row["username"], row["key_id"],
                         row["host_key"], row["comfy_port"])

    def target(self, user_id: str, server_id: str) -> SshTarget:
        with self._database.connect() as connection:
            row = self._row(connection, user_id, server_id)
        if not row["host_key"]:
            raise ComfyFailure(409, "ssh_host_key_unpinned",
                               "Confirm the server host key first")
        return self._target(row)

    def create(self, user_id: str, payload: ComfyServerCreate) -> ComfyServerView:
        self._require_key(payload.key_id)
        now = int(time.time())
        server_id = str(uuid.uuid4())
        with self._database.connect(write=True) as connection:
            if connection.execute(
                "SELECT 1 FROM comfy_servers WHERE user_id = ? AND name = ?",
                (user_id, payload.name),
            ).fetchone():
                raise ComfyFailure(409, "comfy_server_name_taken", "Server name already used")
            connection.execute(
                "INSERT INTO comfy_servers (id, user_id, name, host, port, username, key_id, "
                "install_dir, comfy_port, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (server_id, user_id, payload.name, payload.host, payload.port,
                 payload.username, payload.key_id, payload.install_dir, payload.comfy_port,
                 now, now),
            )
            return self._view(self._row(connection, user_id, server_id))

    def update(self, user_id: str, server_id: str, payload: ComfyServerUpdate) -> ComfyServerView:
        self._require_key(payload.key_id)
        with self._database.connect(write=True) as connection:
            row = self._row(connection, user_id, server_id)
            if connection.execute(
                "SELECT 1 FROM comfy_servers WHERE user_id = ? AND name = ? AND id != ?",
                (user_id, payload.name, server_id),
            ).fetchone():
                raise ComfyFailure(409, "comfy_server_name_taken", "Server name already used")
            moved = (row["host"], row["port"]) != (payload.host, payload.port)
            environment_changed = (moved or row["install_dir"] != payload.install_dir
                                   or row["username"] != payload.username
                                   or row["key_id"] != payload.key_id
                                   or row["comfy_port"] != payload.comfy_port)
            connection.execute(
                "UPDATE comfy_servers SET name = ?, host = ?, port = ?, username = ?, key_id = ?, "
                "install_dir = ?, comfy_port = ?, updated_at = ?, "
                "host_key = CASE WHEN ? THEN NULL ELSE host_key END, "
                "pending_host_key = CASE WHEN ? THEN NULL ELSE pending_host_key END, "
                "probe_json = CASE WHEN ? THEN NULL ELSE probe_json END, "
                "probed_at = CASE WHEN ? THEN NULL ELSE probed_at END "
                "WHERE id = ? AND user_id = ?",
                (payload.name, payload.host, payload.port, payload.username, payload.key_id,
                 payload.install_dir, payload.comfy_port, int(time.time()),
                 moved, moved, environment_changed, environment_changed, server_id, user_id),
            )
            return self._view(self._row(connection, user_id, server_id))

    def delete(self, user_id: str, server_id: str) -> None:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, server_id)
            if connection.execute(
                "SELECT 1 FROM comfy_provision_jobs WHERE server_id = ? AND status = 'running'",
                (server_id,),
            ).fetchone():
                raise ComfyFailure(409, "comfy_server_busy", "Server is being provisioned")
            if connection.execute(
                "SELECT 1 FROM comfy_runs WHERE server_id = ? "
                "AND status IN ('running', 'stopping')",
                (server_id,),
            ).fetchone():
                raise ComfyFailure(409, "comfy_server_busy", "Server has unfinished runs")
            connection.execute(
                "DELETE FROM comfy_servers WHERE id = ? AND user_id = ?", (server_id, user_id),
            )

    def find_by_address(self, user_id: str, host: str, port: int,
                        username: str) -> ComfyServerView | None:
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM comfy_servers WHERE user_id = ? AND host = ? AND port = ? "
                "AND username = ? ORDER BY created_at, id LIMIT 1",
                (user_id, host, port, username),
            ).fetchone()
        return self._view(row) if row else None

    def unique_name(self, user_id: str, base: str) -> str:
        with self._database.connect() as connection:
            taken = {row[0] for row in connection.execute(
                "SELECT name FROM comfy_servers WHERE user_id = ?", (user_id,))}
        name, number = base[:80], 2
        while name in taken:
            suffix = f" ({number})"
            name, number = base[:80 - len(suffix)] + suffix, number + 1
        return name

    def trusted_elsewhere(self, user_id: str, server_id: str, public_key: str) -> bool:
        """True when the owner already trusts this exact host key for another server."""
        with self._database.connect() as connection:
            return connection.execute(
                "SELECT 1 FROM comfy_servers WHERE user_id = ? AND id != ? AND host_key = ?",
                (user_id, server_id, public_key),
            ).fetchone() is not None

    def pending_host_key(self, user_id: str, server_id: str) -> str | None:
        with self._database.connect() as connection:
            return self._row(connection, user_id, server_id)["pending_host_key"]

    def set_install_dir(self, user_id: str, server_id: str, install_dir: str) -> None:
        install_dir = validate_install_dir(install_dir) or ""
        with self._database.connect(write=True) as connection:
            row = self._row(connection, user_id, server_id)
            if row["install_dir"] == install_dir:
                return
            connection.execute(
                "UPDATE comfy_servers SET install_dir = ?, probe_json = NULL, probed_at = NULL, "
                "updated_at = ? WHERE id = ? AND user_id = ?",
                (install_dir, int(time.time()), server_id, user_id),
            )

    def host_address(self, user_id: str, server_id: str) -> tuple[str, int]:
        with self._database.connect() as connection:
            row = self._row(connection, user_id, server_id)
        return row["host"], row["port"]

    def set_pending_host_key(self, user_id: str, server_id: str, host: tuple[str, int],
                             public_key: str) -> ComfyServerView:
        with self._database.connect(write=True) as connection:
            row = self._row(connection, user_id, server_id)
            if (row["host"], row["port"]) != host:
                raise ComfyFailure(409, "comfy_server_changed", "Server address changed")
            connection.execute(
                "UPDATE comfy_servers SET pending_host_key = ?, updated_at = ? "
                "WHERE id = ? AND user_id = ?",
                (public_key, int(time.time()), server_id, user_id),
            )
            return self._view(self._row(connection, user_id, server_id))

    def trust_pending(self, user_id: str, server_id: str, fingerprint: str) -> ComfyServerView:
        with self._database.connect(write=True) as connection:
            row = self._row(connection, user_id, server_id)
            pending = row["pending_host_key"]
            if not pending or fingerprint_of(pending) != fingerprint.strip():
                raise ComfyFailure(409, "ssh_host_key_mismatch",
                                   "Fingerprint does not match the scanned host key")
            changed = row["host_key"] is not None and row["host_key"] != pending
            connection.execute(
                "UPDATE comfy_servers SET host_key = ?, pending_host_key = NULL, updated_at = ?, "
                "probe_json = CASE WHEN ? THEN NULL ELSE probe_json END, "
                "probed_at = CASE WHEN ? THEN NULL ELSE probed_at END "
                "WHERE id = ? AND user_id = ?",
                (pending, int(time.time()), changed, changed, server_id, user_id),
            )
            return self._view(self._row(connection, user_id, server_id))

    def save_probe(self, user_id: str, server_id: str, target: SshTarget,
                   probe: ComfyServerProbe) -> ComfyServerView:
        with self._database.connect(write=True) as connection:
            row = self._row(connection, user_id, server_id)
            if self._target(row) != target:
                raise ComfyFailure(409, "comfy_server_changed", "Server changed during probe")
            now = int(time.time())
            connection.execute(
                "UPDATE comfy_servers SET probe_json = ?, probed_at = ?, updated_at = ? "
                "WHERE id = ? AND user_id = ?",
                (probe.model_dump_json(), now, now, server_id, user_id),
            )
            return self._view(self._row(connection, user_id, server_id))


class ServerService:
    def __init__(self, store: ServerStore, connector: RemoteConnector, *,
                 colab: ColabService | None = None):
        self.store = store
        self.connector = connector
        self._colab = colab

    async def scan_host_key(self, user_id: str, server_id: str) -> ComfyServerView:
        if self._colab:
            server = await asyncio.to_thread(self.store.get, user_id, server_id)
            await self._colab.guard(user_id, server)
            address = (server.host, server.port)
        else:
            address = await asyncio.to_thread(self.store.host_address, user_id, server_id)
        try:
            scanned = await self.connector.scan_host_key(*address)
        except RemoteError as exception:
            raise remote_failure(exception) from None
        return await asyncio.to_thread(
            self.store.set_pending_host_key, user_id, server_id, address, scanned.public_key,
        )

    async def probe(self, user_id: str, server_id: str) -> ComfyServerView:
        server = await asyncio.to_thread(self.store.get, user_id, server_id)
        target = await asyncio.to_thread(self.store.target, user_id, server_id)
        if self._colab:
            await self._colab.guard(user_id, target)
        try:
            async with self.connector.session(target) as session:
                probe = await run_probe(session, server.install_dir)
        except RemoteError as exception:
            raise remote_failure(exception) from None
        return await asyncio.to_thread(self.store.save_probe, user_id, server_id, target, probe)


async def run_probe(session, install_dir: str | None) -> ComfyServerProbe:
    result = await session.run(
        ["bash", "-s", "--", install_dir or ""], stdin=scripts.PROBE, timeout=PROBE_TIMEOUT,
    )
    if result.exit_status != 0:
        raise ComfyFailure(502, "comfy_probe_failed", "Server probe failed")
    probe = parse_probe(result.stdout)
    if not probe.install_dir.startswith("/"):
        raise ComfyFailure(502, "comfy_probe_failed", "Server probe failed")
    if probe.comfyui_running:
        try:
            response = await session.comfy_http("GET", "/system_stats", timeout=10,
                                                max_bytes=256 * 1024)
            probe.comfyui_ready = response.status == 200
        except RemoteError:
            probe.comfyui_ready = False
    return probe


def key_views(keys: KeyStore) -> ComfyKeyList:
    return ComfyKeyList(items=[ComfyKeyView(**vars(item)) for item in keys.list()])

