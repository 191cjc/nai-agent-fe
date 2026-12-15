"""All backend tests must stay offline, including tests added later."""

import asyncio
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import asyncssh
import httpx
import pytest

from novelai_api.db import Database

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from support.db import cleanup_db_template, clone_migrated_db  # noqa: E402

# Disk-store tests exercise the real 3 GiB free-space reserve, which a small /tmp tmpfs
# fails. Unless the caller chose TMPDIR, run every test in a private, disposable
# directory on the /var/tmp disk and remove it afterwards (operator rule).
DISK_TMP_ROOT = Path("/var/tmp")
_owned_tmp: str | None = None

# Production drawing bridge (2302) and non-production Colab test/training bridges (2400-2410).
RESERVED_BRIDGE_PORTS = frozenset({2302, *range(2400, 2411)})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1"})
LAYER_MARKERS = frozenset({"unit", "contract", "security", "migration", "integration"})
EXTRA_SENSITIVE_ENV = frozenset({"OPENAI_API_KEY", "CODEX_API_KEY"})


def pytest_configure(config: pytest.Config) -> None:
    global _owned_tmp
    if os.environ.get("TMPDIR") or not DISK_TMP_ROOT.is_dir():
        return
    _owned_tmp = tempfile.mkdtemp(prefix="novelai-api-tests-", dir=DISK_TMP_ROOT)
    os.environ["TMPDIR"] = _owned_tmp
    tempfile.tempdir = _owned_tmp


def pytest_unconfigure(config: pytest.Config) -> None:
    global _owned_tmp
    cleanup_db_template()
    if _owned_tmp is not None:
        shutil.rmtree(_owned_tmp, ignore_errors=True)
        os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None
        _owned_tmp = None


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if not any(item.get_closest_marker(marker) is not None for marker in LAYER_MARKERS):
            item.add_marker(pytest.mark.integration)


@pytest.fixture(autouse=True)
def scrub_ambient_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NAI_") or key in EXTRA_SENSITIVE_ENV:
            monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def no_live_http(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject(*_args, **_kwargs):
        raise AssertionError("Live HTTP requests are forbidden in automated tests")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", reject)


@pytest.fixture(autouse=True)
def no_live_network_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _guard(sock: socket.socket, address: object) -> None:
        if (
            sock.family in (socket.AF_INET, socket.AF_INET6)
            and isinstance(address, tuple)
            and len(address) >= 2
        ):
            host, port = address[0], address[1]
            if host not in LOOPBACK_HOSTS or port in RESERVED_BRIDGE_PORTS:
                raise AssertionError(
                    f"Live or reserved socket connection forbidden in tests: {host}:{port}"
                )

    def guarded_connect(self: socket.socket, address):
        _guard(self, address)
        return real_connect(self, address)

    def guarded_connect_ex(self: socket.socket, address):
        _guard(self, address)
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)


@pytest.fixture(autouse=True)
def no_live_ssh(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    allow_loopback = request.node.get_closest_marker("allow_loopback_ssh") is not None

    def wrap(original):
        def guarded(*args, **kwargs):
            if not allow_loopback:
                raise AssertionError("Outbound asyncssh connections are forbidden in tests")
            host = args[0] if args else kwargs.get("host")
            port = args[1] if len(args) > 1 else kwargs.get("port", 22)
            if host not in LOOPBACK_HOSTS or port in RESERVED_BRIDGE_PORTS:
                raise AssertionError(
                    f"SSH target forbidden in automated tests: {host}:{port}"
                )
            return original(*args, **kwargs)

        return guarded

    for attr in ("connect", "create_connection", "get_server_host_key"):
        if hasattr(asyncssh, attr):
            monkeypatch.setattr(asyncssh, attr, wrap(getattr(asyncssh, attr)))


@pytest.fixture(autouse=True)
def no_unexpected_subprocess(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    if request.node.get_closest_marker("allow_subprocess") is not None:
        return

    def reject(*_args, **_kwargs):
        raise AssertionError(
            "Unexpected subprocess execution in automated tests "
            "(mark synthetic local subprocess tests with @pytest.mark.allow_subprocess)"
        )

    monkeypatch.setattr(subprocess, "Popen", reject)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", reject)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", reject)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "workspace.sqlite3")


@pytest.fixture
def private_key(tmp_path: Path) -> Path:
    path = tmp_path / "operator" / "id_ed25519"
    path.parent.mkdir()
    path.write_bytes(asyncssh.generate_private_key("ssh-ed25519").export_private_key())
    path.chmod(0o600)
    return path
