"""Fixed Linux host operations for the website's nai2 Colab bridge."""

import asyncio
import hashlib
import hmac
import os
import re
import secrets
import shlex
import stat
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Literal

import asyncssh

from .colab_mount import optional_consent_policy, run_mount
from .colab_mount import valid_consent_url as valid_consent_url
from .servers import validate_install_dir

Gpu = Literal["L4", "A100", "H100"]
_GPU_BYTES: dict[bytes, Gpu] = {b"L4": "L4", b"A100": "A100", b"H100": "H100"}

_HOME = Path("/var/lib/novelai")
_CLI = _HOME / "colab-cli/colab.sh"
_BRIDGE = _HOME / "colab-bridge"
_IDENTITY = _HOME / ".ssh/colab_ed25519"
_PORT = 2302
_SYSTEMCTL = "/usr/bin/systemctl"
_BRIDGE_UNIT = "novelai-colab-bridge@nai2.service"
_EXTERNAL_UNIT = "novelai-grab-nai2.service"
_ASSIGNMENT_KEY = secrets.token_bytes(32)
_STAGED = {
    "bridge.sh": "46772b79237607d1c93750e678aab0ec794f88c503090f299d5bf884e679d8a0",
    "remote-setup.sh": "5a8e87f6fcbda5070aa756d196e28eb35b93864f22a539be2dd17310a7f6bd2a",
    "mount-drive.py": "ebfae985983562b27f27b10222e9e398ffed1141b2b1047f300a61999cb6f08e",
}
_SSH = (
    "/usr/bin/ssh", "-F", "/dev/null", "-p", str(_PORT), "-i", str(_IDENTITY),
    "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=5",
    "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=/dev/null",
    "-o", "GlobalKnownHostsFile=/dev/null", "-o", "UpdateHostKeys=no", "-o", "LogLevel=ERROR",
    "-o", r"KnownHostsCommand=/usr/bin/awk -v host=%H {print\ host,$1,$2} "
          "/var/lib/novelai/colab-bridge/host_ed25519.pub",
    "root@127.0.0.1",
)
_DRIVE_CHECK = shlex.join(("/usr/bin/python3", "-IB", "-c", """
import os, stat, subprocess
try:
    drive = os.lstat('/content/drive')
except FileNotFoundError:
    raise SystemExit(10)
if not stat.S_ISDIR(drive.st_mode):
    raise SystemExit(1)
check = subprocess.run('/usr/bin/mountpoint -q /content/drive'.split(), timeout=4)
if check.returncode == 32:
    raise SystemExit(10)
if check.returncode:
    raise SystemExit(1)
library = '/content/drive/MyDrive/nai-colab/loras'
if not stat.S_ISDIR(os.lstat(library).st_mode) or not os.access(library, os.R_OK | os.X_OK):
    raise SystemExit(1)
"""))
_HEALTH_CHECK = (
    "/usr/bin/curl -q --noproxy '*' --silent --connect-timeout 2 --max-time 5 "
    "--output /dev/null --write-out '%{http_code}' http://127.0.0.1:8188/system_stats"
)
_IDLE_COMFY_CHECK = r"""
import json, os, re, stat, subprocess, sys
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

def require(condition):
    if not condition:
        raise SystemExit(1)

def install_dir(saved):
    if saved:
        return Path(saved)
    base = Path('/hy-tmp')
    if not (base.is_dir() and os.access(base, os.W_OK)):
        base = Path(os.environ['HOME'])
    return base / 'comfyui-nai'

def listener(proc, process):
    with (proc / 'net/tcp').open('rb') as table:
        data = table.read(1048576)
    require(len(data) < 1048576 and data.endswith(b'\n'))
    header, *rows = data.splitlines()
    require(header.split()[:4] == [b'sl', b'local_address', b'rem_address', b'st'])
    listeners = []
    for row in rows:
        fields = row.split()
        require(len(fields) >= 10)
        require(re.fullmatch(rb'[0-9A-F]{8}:[0-9A-F]{4}', fields[1]))
        require(re.fullmatch(rb'[0-9A-F]{2}', fields[3]))
        if fields[3] == b'0A' and fields[1].endswith(b':1FFC'):
            require(fields[1] == b'0100007F:1FFC' and re.fullmatch(rb'[1-9][0-9]*', fields[9]))
            listeners.append(fields[9].decode('ascii'))
    inode, = listeners
    require(any(os.readlink(fd) == f'socket:[{inode}]' for fd in (process / 'fd').iterdir()))
    return inode

def identity(directory):
    require(directory.is_absolute() and directory.resolve(strict=True) == directory)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(directory / 'comfyui.pid', flags), 'rb') as marker:
        info = os.fstat(marker.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        pid = marker.read(16)
    require(re.fullmatch(rb'[1-9][0-9]{0,6}\n', pid))
    compute = subprocess.run(
        ['nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader,nounits'],
        capture_output=True, timeout=3, check=True,
    )
    require(not compute.stderr and compute.stdout in (pid, pid[:-1]))
    proc = Path('/proc')
    process = proc / pid[:-1].decode('ascii')
    python = directory / 'venv/bin/python'
    require((process / 'cwd').readlink() == directory / 'ComfyUI')
    require((process / 'exe').samefile(python))
    expected = [os.fsencode(python), b'main.py', b'--listen', b'127.0.0.1', b'--port',
                b'8188', b'--disable-auto-launch']
    with (process / 'cmdline').open('rb') as command:
        args = command.read(512).split(b'\0')
    require(args in (expected + [b''], expected + [b'--disable-dynamic-vram', b'']))
    return pid, listener(proc, process)

def single_field(pairs):
    require(len(pairs) == 1)
    return dict(pairs)

try:
    directory = install_dir(sys.argv[1])
    before = identity(directory)
    with closing(HTTPConnection('127.0.0.1', 8188, timeout=2)) as connection:
        connection.request('GET', '/prompt')
        with connection.getresponse() as response:
            require(response.status == 200)
            length = response.length
            body = response.read(1025)
            require(len(body) <= 1024 and length in (None, len(body)))
    remaining = json.loads(body.decode('utf-8'), object_pairs_hook=single_field)
    count = remaining['exec_info']['queue_remaining']
    require(type(count) is int and count == 0)
    require(identity(directory) == before)
except Exception:
    raise SystemExit(1)
"""
_ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "HOME": str(_HOME),
    "SHELL": "/bin/sh",
    "LC_ALL": "C.UTF-8",
    "NO_PROXY": ".colab.dev",
    "no_proxy": ".colab.dev",
    "COLAB_CLI_ASSIGN_RETRIES": "0",
}
_SESSION = re.compile(
    rb"\[([^\[\]]+)\] ([A-Za-z0-9][A-Za-z0-9._-]{0,511}) \| Hardware: ([^\s|]+) "
    rb"\| Shape: (?:Standard|High-RAM) "
    rb"\| Variant: (GPU|TPU|DEFAULT)"
)


class HostError(Exception):
    def __init__(self) -> None:
        super().__init__("Colab host operation failed")


class HostUnavailable(HostError):
    """The SSH transport did not return a remote check result."""


async def _run(*args: str, timeout: float) -> tuple[int | None, bytes]:
    try:
        async with asyncio.timeout(timeout):
            process = await asyncio.create_subprocess_exec(
                *args, env=_ENV, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            try:
                output = bytearray()
                while chunk := await process.stdout.read(8192):
                    output.extend(chunk)
                    if len(output) > 65536:
                        raise HostError()
                return await process.wait(), bytes(output)
            finally:
                if process.returncode is None:
                    with suppress(ProcessLookupError):
                        process.kill()
                    await process.communicate()
    except TimeoutError:
        return None, b""
    except OSError:
        raise HostError() from None


async def _active(unit: str, *, stable: bool = False) -> bool:
    code, output = await _run(
        _SYSTEMCTL, "show", unit, "--property=ActiveState", "--value", timeout=5,
    )
    state = output.strip()
    if code == 0:
        if state == b"active":
            return True
        if state in (b"activating", b"deactivating", b"reloading", b"refreshing", b"maintenance"):
            return not stable
        if state in (b"inactive", b"failed"):
            return False
    if code == 4 and state in (b"", b"inactive"):
        return False
    if code in (1, 4) and state in (
        f"Unit {unit} could not be found.".encode(),
        f"Unit {unit} not found.".encode(),
        f"Failed to get properties: Unit {unit} not found.".encode(),
    ):
        return False
    raise HostError()


async def _bridge_invocation(*, external: bool) -> str:
    unit = _EXTERNAL_UNIT if external else _BRIDGE_UNIT
    fields = ["--property=ActiveState", "--property=InvocationID"]
    if external:
        fields.append("--property=SubState")
    code, output = await _run(_SYSTEMCTL, "show", unit, *fields, timeout=5)
    properties = sorted(output.removesuffix(b"\n").split(b"\n"))
    if code != 0 or len(properties) != len(fields) or properties[0] != b"ActiveState=active":
        raise HostError()
    if external and properties[2] != b"SubState=running":
        raise HostError()
    identity = re.fullmatch(rb"InvocationID=([0-9a-f]{32})", properties[1])
    if not identity or identity[1] == b"0" * 32:
        raise HostError()
    return identity[1].decode("ascii")


@contextmanager
def _bridge_file(name: str, flags: int) -> Iterator[int]:
    directory = os.open(_BRIDGE, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        descriptor = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise HostError()
            yield descriptor
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


def _mount_command() -> tuple[str, ...]:
    ok, _ = optional_consent_policy()
    if not ok:
        raise HostError()
    for name, digest in _STAGED.items():
        with _bridge_file(name, os.O_RDONLY) as descriptor:
            if hashlib.sha256(os.read(descriptor, 65537)).hexdigest() != digest:
                raise HostError()
    return str(_CLI.parent / "bin/python"), "-IBu", str(_BRIDGE / "mount-drive.py")


class ColabHost:
    async def external_grab(self) -> bool:
        return await _active(_EXTERNAL_UNIT)

    async def external_bridge_id(self) -> str:
        return await _bridge_invocation(external=True)

    async def bridge_active(self, *, stable: bool = False) -> bool:
        return await _active(_BRIDGE_UNIT, stable=stable)

    async def bridge_id(self) -> str:
        return await _bridge_invocation(external=False)

    async def bridge_host_key(self) -> str:
        try:
            with _bridge_file("host_ed25519.pub", os.O_RDONLY) as descriptor:
                data = os.read(descriptor, 4097)
                if len(data) > 4096 or len(data) != os.fstat(descriptor).st_size:
                    raise HostError()
            match = re.fullmatch(rb"ssh-ed25519[ \t]+([A-Za-z0-9+/]+)(?:[ \t][^\r\n\0]*)?\n?", data)
            if not match:
                raise HostError()
            pin = b"ssh-ed25519 " + match[1]
            key = asyncssh.import_public_key(pin)
            if key.export_public_key("openssh").removesuffix(b"\n") != pin:
                raise HostError()
            return pin.decode("ascii")
        except (OSError, ValueError):
            raise HostError() from None

    async def port_open(self) -> bool:
        try:
            async with asyncio.timeout(2):
                _, writer = await asyncio.open_connection("127.0.0.1", _PORT)
                writer.close()
                await writer.wait_closed()
                return True
        except ConnectionRefusedError:
            return False
        except OSError:
            raise HostError() from None

    async def controller_ready(self) -> bool:
        code, output = await _run(_SYSTEMCTL, "is-active", "novelai-colab-nai2.path", timeout=5)
        if code != 0 or output.strip() != b"active":
            return False
        try:
            with _bridge_file("nai2.port", os.O_RDONLY) as descriptor:
                if os.read(descriptor, 32).removesuffix(b"\n") != str(_PORT).encode():
                    return False
            if not all(
                stat.S_ISREG(path.lstat().st_mode) and os.access(path, mode)
                for path, mode in (
                    (_CLI, os.X_OK), (_BRIDGE / "bridge.sh", os.X_OK), (_IDENTITY, os.R_OK),
                    (_BRIDGE / "host_ed25519.pub", os.R_OK),
                )
            ):
                return False
            code, output = await _run(*_mount_command(), "--check", timeout=5)
            return code == 0 and output == b"compatible\n"
        except (HostError, OSError):
            return False

    async def session(self) -> Literal["L4", "A100", "H100", "empty", "conflict"]:
        assignment = await self.assignment()
        return assignment[0] if isinstance(assignment, tuple) else assignment

    async def assignment(self) -> tuple[Gpu, str] | Literal["empty", "conflict"]:
        code, output = await _run(str(_CLI), "sessions", timeout=30)
        if code != 0:
            raise HostError()
        lines = output.splitlines()
        pruned = rb"\[colab\] Pruned [1-9]\d* stale local session\(s\)\."
        if lines and re.fullmatch(pruned, lines[0]):
            lines.pop(0)
        if lines == [b"[colab] No active sessions found on server."]:
            return "empty"
        sessions = [_SESSION.fullmatch(line) for line in lines]
        if not sessions or not all(sessions):
            raise HostError()
        if len(sessions) != 1:
            return "conflict"
        name, endpoint, hardware, variant = sessions[0].groups()
        if name != b"nai2" or hardware not in _GPU_BYTES:
            return "conflict"
        if variant != b"GPU":
            raise HostError()
        identity = hmac.digest(_ASSIGNMENT_KEY, endpoint, "sha256").hex()
        return _GPU_BYTES[hardware], identity

    async def allocate(
        self, gpu: Gpu,
    ) -> Literal["accepted", "capacity", "timeout", "allocation_failed"]:
        if gpu not in ("L4", "A100", "H100"):
            raise HostError()
        code, output = await _run(str(_CLI), "new", "-s", "nai2", "--gpu", gpu, timeout=120)
        if code == 0:
            return "accepted"
        if re.search(rb"\bHTTP 50[234]\b", output):
            return "capacity"
        if code is None or re.search(rb"timed out|timeout", output, re.IGNORECASE):
            return "timeout"
        return "allocation_failed"

    async def request_bridge(self) -> None:
        try:
            with _bridge_file("nai2.request", os.O_WRONLY | os.O_CREAT) as descriptor:
                if os.write(descriptor, b"1\n") != 2:
                    raise HostError()
        except OSError:
            raise HostError() from None

    async def probe(self) -> Literal["L4", "A100", "H100", "mismatch"] | None:
        try:
            code, output = await _run(
                *_SSH, "nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader",
                timeout=12,
            )
        except HostError:
            return None
        if code in (None, 255):
            return None
        gpu = re.fullmatch(rb"NVIDIA (L4|A100|H100)(?:[ -][^,\r\n]+)?, \d+ MiB\n?", output)
        if code != 0 or not gpu:
            return "mismatch"
        return _GPU_BYTES[gpu[1]]

    async def gpu_idle(self) -> bool:
        code, output = await _run(
            *_SSH, "nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits",
            timeout=12,
        )
        if code != 0:
            raise HostError()
        if not output:
            return True
        for pid in output.removesuffix(b"\n").split(b"\n"):
            if not re.fullmatch(rb"[1-9][0-9]*", pid):
                raise HostError()
        return False

    async def only_idle_comfy(self, directory: str | None) -> bool:
        try:
            if directory is not None and (
                not isinstance(directory, str) or len(directory) > 200
                or validate_install_dir(directory) != directory
                or (directory + "/").startswith(("/content/drive/", "/proc/", "/dev/", "/sys/"))
            ):
                return False
            command = shlex.join((
                "/usr/bin/python3", "-IBS", "-c", _IDLE_COMFY_CHECK, directory or "",
            ))
            code, output = await _run(*_SSH, command, timeout=12)
        except (ValueError, HostError):
            return False
        return code == 0 and output == b""

    async def drive_mounted(self) -> bool:
        code, output = await _run(*_SSH, _DRIVE_CHECK, timeout=12)
        if code in (None, 255):
            raise HostUnavailable()
        if output or code not in (0, 10):
            raise HostError()
        return code == 0

    async def mount_drive(self, on_consent: Callable[[str], Awaitable[None]]) -> bool:
        try:
            return await run_mount(_mount_command(), _ENV, on_consent)
        except TimeoutError:
            raise
        except (OSError, ValueError):
            raise HostError() from None

    async def comfy_ready(self) -> bool:
        code, output = await _run(*_SSH, _HEALTH_CHECK, timeout=12)
        return code == 0 and output == b"200"
