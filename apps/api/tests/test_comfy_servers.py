"""Remote ComfyUI servers and SSH keys; synthetic keys and a fake connector only."""

import os
import stat
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import asyncssh
import pytest
from fastapi.testclient import TestClient
from support.db import clone_migrated_db
from test_generations import login

from novelai_api import admin
from novelai_api.app import create_app
from novelai_api.comfy.keys import KeyImportError, KeyStore, key_root
from novelai_api.comfy.ssh import (
    CommandResult,
    HttpResult,
    RemoteError,
    ScannedHostKey,
    quote_command,
)
from novelai_api.config import Settings
from novelai_api.db import Database

ORIGIN = {"Origin": "https://testserver"}
PROBE_OUTPUT = "\n".join([
    "install_dir=/hy-tmp/comfyui-nai",
    "os=Linux 6.8.0 x86_64",
    "gpu=NVIDIA GeForce RTX 5090, 32607, 575.51",
    "cuda=12.9",
    "python=3.12.3",
    "git=git version 2.43.0",
    "disk_free_kib=104857600",
    "comfyui_installed=1",
    "comfyui_running=1",
    "unexpected line without equals",
])


def host_key() -> str:
    key = asyncssh.generate_private_key("ssh-ed25519")
    return key.export_public_key("openssh").decode().strip()


class FakeSession:
    def __init__(self, connector: "FakeConnector"):
        self.connector = connector

    async def run(self, argv, *, timeout, stdin=None):
        self.connector.commands.append((list(argv), stdin))
        return CommandResult(0, self.connector.probe_output, "")

    async def comfy_http(self, method, path, **_kwargs):
        self.connector.http.append((method, path))
        return HttpResult(200, "application/json", b"{}")


class FakeConnector:
    def __init__(self):
        self.host_keys = {}
        self.sessions = []
        self.commands = []
        self.http = []
        self.probe_output = PROBE_OUTPUT
        self.session_error: RemoteError | None = None

    async def scan_host_key(self, host, port):
        if (host, port) not in self.host_keys:
            raise RemoteError("ssh_unreachable", "SSH host is not reachable", retryable=True)
        public = self.host_keys[(host, port)]
        return ScannedHostKey(public, asyncssh.import_public_key(public).get_fingerprint())

    @asynccontextmanager
    async def session(self, target):
        self.sessions.append(target)
        if self.session_error is not None:
            raise self.session_error
        if self.host_keys.get((target.host, target.port)) != target.host_key:
            raise RemoteError("ssh_host_key_mismatch", "Server host key changed")
        yield FakeSession(self)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


@pytest.fixture
def private_key(tmp_path: Path) -> Path:
    path = tmp_path / "operator" / "id_ed25519"
    path.parent.mkdir()
    path.write_bytes(asyncssh.generate_private_key("ssh-ed25519").export_private_key())
    path.chmod(0o600)
    return path


def client_for(database: Database, connector: FakeConnector) -> TestClient:
    app = create_app(Settings(database.path, "https://testserver"), database,
                     comfy_connector=connector)
    return TestClient(app, base_url="https://testserver")


def test_key_import_is_private_idempotent_and_rejects_unsupported_files(
    database: Database, private_key: Path, tmp_path: Path,
) -> None:
    keys = KeyStore(key_root(database.path))
    assert keys.list() == []
    info = keys.import_key(private_key, "gpushare")
    assert keys.import_key(private_key, "again") == info
    assert [item.id for item in keys.list()] == [info.id]
    assert stat.S_IMODE(os.stat(keys.root).st_mode) == 0o700
    for entry in keys.root.iterdir():
        assert stat.S_IMODE(os.stat(entry).st_mode) == 0o600
    assert keys.load(info.id).get_fingerprint() == info.fingerprint

    encrypted = tmp_path / "encrypted"
    encrypted.write_bytes(asyncssh.generate_private_key("ssh-ed25519").export_private_key(
        "pkcs8-pem", passphrase="secret"))
    with pytest.raises(KeyImportError, match="Encrypted"):
        keys.import_key(encrypted)
    garbage = tmp_path / "garbage"
    garbage.write_text("not a key")
    with pytest.raises(KeyImportError):
        keys.import_key(garbage)
    link = tmp_path / "link"
    link.symlink_to(private_key)
    with pytest.raises(OSError):
        keys.import_key(link)
    assert keys.remove(info.id) and keys.list() == []


def test_admin_import_list_and_remove(
    database: Database, private_key: Path, monkeypatch, capsys,
) -> None:
    state = str(database.path.parent)
    monkeypatch.setattr(sys, "argv", ["novelai-admin", "comfy-import-key", str(private_key),
                                      "--name", "gpushare", "--state-dir", state])
    admin.main()
    printed = capsys.readouterr().out
    assert "PRIVATE KEY" not in printed and "gpushare" in printed
    monkeypatch.setattr(sys, "argv", ["novelai-admin", "comfy-list-keys", "--state-dir", state])
    admin.main()
    listed = capsys.readouterr().out
    assert "SHA256:" in listed and "PRIVATE" not in listed
    key_id = KeyStore(key_root(database.path)).list()[0].id
    monkeypatch.setattr(sys, "argv", ["novelai-admin", "comfy-remove-key", key_id,
                                      "--state-dir", state])
    admin.main()
    assert KeyStore(key_root(database.path)).list() == []


def test_server_lifecycle_pins_host_key_probes_and_never_discloses_secrets(
    database: Database, private_key: Path,
) -> None:
    key = KeyStore(key_root(database.path)).import_key(private_key, "gpushare")
    connector = FakeConnector()
    first_host_key = host_key()
    connector.host_keys[("i-2.gpushare.com", 53223)] = first_host_key
    with client_for(database, connector) as client:
        login(client, database, "alice")
        keys = client.get("/api/comfy/keys").json()["items"]
        assert keys == [{"id": key.id, "name": "gpushare", "algorithm": "ssh-ed25519",
                         "fingerprint": key.fingerprint, "created_at": key.created_at}]

        created = client.post("/api/comfy/servers", headers=ORIGIN, json={
            "name": "5090", "host": "I-2.gpushare.com", "port": 53223, "key_id": key.id,
        })
        assert created.status_code == 201
        server = created.json()
        assert server["host"] == "i-2.gpushare.com" and server["username"] == "root"
        assert server["status"] == "host_key_pending" and server["probe"] is None
        fingerprint = server["pending_host_key_fingerprint"]
        assert fingerprint.startswith("SHA256:")
        url = f"/api/comfy/servers/{server['id']}"

        refused = client.post(f"{url}/probe", headers=ORIGIN)
        assert refused.status_code == 409 and refused.json()["code"] == "ssh_host_key_unpinned"
        wrong = client.post(f"{url}/host-key/trust", headers=ORIGIN,
                            json={"fingerprint": "SHA256:wrongwrongwrong"})
        assert wrong.status_code == 409 and wrong.json()["code"] == "ssh_host_key_mismatch"
        trusted = client.post(f"{url}/host-key/trust", headers=ORIGIN,
                              json={"fingerprint": fingerprint})
        assert trusted.json()["status"] == "ready"
        assert trusted.json()["host_key_fingerprint"] == fingerprint

        probed = client.post(f"{url}/probe", headers=ORIGIN)
        assert probed.status_code == 200
        probe = probed.json()["probe"]
        assert probe == {
            "install_dir": "/hy-tmp/comfyui-nai", "os": "Linux 6.8.0 x86_64",
            "gpu_name": "NVIDIA GeForce RTX 5090", "gpu_memory_mib": 32607,
            "driver_version": "575.51", "cuda_version": "12.9", "python_version": "3.12.3",
            "git_available": True, "disk_free_bytes": 104857600 * 1024,
            "comfyui_installed": True, "comfyui_running": True, "comfyui_ready": True,
        }
        assert connector.commands[-1][0] == ["bash", "-s", "--", ""]
        assert connector.http == [("GET", "/system_stats")]
        assert client.get("/api/comfy/servers").json()["items"] == [probed.json()]

        # Rental host was rebuilt: the old pin refuses until an explicit rescan + trust.
        connector.host_keys[("i-2.gpushare.com", 53223)] = host_key()
        changed = client.post(f"{url}/probe", headers=ORIGIN)
        assert changed.status_code == 409 and changed.json()["code"] == "ssh_host_key_mismatch"
        rescanned = client.post(f"{url}/host-key/scan", headers=ORIGIN).json()
        assert rescanned["status"] == "ready"
        assert rescanned["pending_host_key_fingerprint"] != fingerprint
        repinned = client.post(f"{url}/host-key/trust", headers=ORIGIN, json={
            "fingerprint": rescanned["pending_host_key_fingerprint"]}).json()
        assert repinned["probe"] is None and repinned["pending_host_key_fingerprint"] is None

        # Moving the server to a new address discards the pin and probe.
        moved = client.put(url, headers=ORIGIN, json={
            "name": "5090", "host": "10.0.0.8", "port": 22, "key_id": key.id,
            "install_dir": "/data/comfy",
        }).json()
        assert moved["status"] == "host_key_unknown" and moved["host_key_fingerprint"] is None
        assert client.delete(url, headers=ORIGIN).status_code == 204
        assert client.get(url).status_code == 404

    private_text = private_key.read_text()
    with database.connect() as connection:
        dump = "\n".join(connection.iterdump())
    assert private_text not in dump and "PRIVATE KEY" not in dump


def test_server_validation_owner_isolation_origin_and_remote_errors(
    database: Database, private_key: Path,
) -> None:
    key = KeyStore(key_root(database.path)).import_key(private_key)
    connector = FakeConnector()
    with client_for(database, connector) as client:
        assert client.get("/api/comfy/servers").status_code == 401
        login(client, database, "alice")
        base = {"name": "a", "host": "gpu.example.com", "key_id": key.id}
        for bad in ({"host": "gpu.example.com;rm -rf /"}, {"host": "-oProxyCommand=x"},
                    {"install_dir": "/data/$(id)"}, {"install_dir": "/data/../etc"},
                    {"install_dir": "relative"}, {"username": "root; id"},
                    {"key_id": "00000000-0000-0000-0000-000000000000"}, {"port": 0},
                    {"extra": True}):
            response = client.post("/api/comfy/servers", headers=ORIGIN, json={**base, **bad})
            assert response.status_code == 422, bad
        assert client.post("/api/comfy/servers", json=base).status_code == 403

        created = client.post("/api/comfy/servers", headers=ORIGIN,
                              json={**base, "install_dir": "/data/comfy/"})
        assert created.status_code == 201
        server = created.json()
        assert server["status"] == "host_key_unknown" and server["install_dir"] == "/data/comfy"
        duplicate = client.post("/api/comfy/servers", headers=ORIGIN, json=base)
        assert duplicate.status_code == 409
        url = f"/api/comfy/servers/{server['id']}"
        unreachable = client.post(f"{url}/host-key/scan", headers=ORIGIN)
        assert unreachable.status_code == 502 and unreachable.json()["retryable"] is True

        connector.host_keys[("gpu.example.com", 22)] = host_key()
        pending = client.post(f"{url}/host-key/scan", headers=ORIGIN).json()
        client.post(f"{url}/host-key/trust", headers=ORIGIN,
                    json={"fingerprint": pending["pending_host_key_fingerprint"]})
        client.post(f"{url}/probe", headers=ORIGIN)
        assert connector.commands[-1][0] == ["bash", "-s", "--", "/data/comfy"]
        connector.session_error = RemoteError("ssh_auth_failed", "SSH key was not accepted")
        denied = client.post(f"{url}/probe", headers=ORIGIN)
        assert denied.status_code == 502 and denied.json()["code"] == "ssh_auth_failed"

        client.cookies.clear()
        login(client, database, "bob")
        assert client.get("/api/comfy/servers").json() == {"items": []}
        assert client.get(url).status_code == 404
        assert client.post(f"{url}/probe", headers=ORIGIN).status_code == 404
        assert client.delete(url, headers=ORIGIN).status_code == 404


def test_quote_command_and_construction_has_no_side_effects(tmp_path: Path) -> None:
    assert quote_command(["bash", "-s", "--", "/a b;c"]) == "bash -s -- '/a b;c'"
    with pytest.raises(ValueError):
        quote_command([])
    with pytest.raises(ValueError):
        quote_command(["a\x00b"])
    database = Database(tmp_path / "state" / "novelai.sqlite3")
    create_app(Settings(database.path, "https://testserver"), database).openapi()
    assert not (tmp_path / "state").exists()


@pytest.mark.allow_loopback_ssh
def test_asyncssh_connector_pins_host_key_and_authenticates_with_imported_key(
    database: Database, private_key: Path,
) -> None:
    """Loopback-only asyncssh server: no external network, no shell is executed."""
    import asyncio

    from novelai_api.comfy.ssh import AsyncsshConnector, SshTarget

    keys = KeyStore(key_root(database.path))
    info = keys.import_key(private_key)
    client_public = asyncssh.import_private_key(private_key.read_bytes()).export_public_key()
    server_key = asyncssh.generate_private_key("ssh-ed25519")
    other_key = asyncssh.generate_private_key("ssh-ed25519")
    rsa_key = asyncssh.generate_private_key("ssh-rsa", key_size=2048)
    received = []

    async def handle(process):
        received.append((process.command, process.get_extra_info("username")))
        process.stdout.write(f"stdin:{await process.stdin.read()}")
        process.exit(3)

    async def scenario():
        server = await asyncssh.create_server(
            asyncssh.SSHServer, "127.0.0.1", 0, server_host_keys=[rsa_key, server_key],
            authorized_client_keys=asyncssh.import_authorized_keys(client_public.decode()),
            process_factory=handle,
        )
        port = server.sockets[0].getsockname()[1]
        connector = AsyncsshConnector(keys, connect_timeout=5)
        try:
            scanned = await connector.scan_host_key("127.0.0.1", port)
            assert scanned.fingerprint == server_key.get_fingerprint()
            target = SshTarget("127.0.0.1", port, "root", info.id, scanned.public_key)
            async with connector.session(target) as session:
                result = await session.run(["bash", "-s", "--", "/a b;c"], stdin="x",
                                           timeout=5)
            assert result.exit_status == 3 and result.stdout == "stdin:x"
            assert received == [("bash -s -- '/a b;c'", "root")]
            # A host that also offers RSA is still pinned and reachable via either key.
            rsa_target = SshTarget("127.0.0.1", port, "root", info.id,
                                   rsa_key.export_public_key().decode())
            async with connector.session(rsa_target) as session:
                assert (await session.run(["true"], stdin="x", timeout=5)).exit_status == 3
            wrong = SshTarget("127.0.0.1", port, "root", info.id,
                              other_key.export_public_key().decode())
            with pytest.raises(RemoteError) as mismatch:
                async with connector.session(wrong):
                    pass
            assert mismatch.value.code == "ssh_host_key_mismatch"
            stranger = KeyStore(database.path.parent / "other-keys")
            stranger_path = private_key.parent / "stranger"
            stranger_path.write_bytes(
                asyncssh.generate_private_key("ssh-ed25519").export_private_key())
            denied = SshTarget("127.0.0.1", port, "root",
                               stranger.import_key(stranger_path).id, scanned.public_key)
            with pytest.raises(RemoteError) as refused:
                async with AsyncsshConnector(stranger, connect_timeout=5).session(denied):
                    pass
            assert refused.value.code == "ssh_auth_failed"
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(scenario())
