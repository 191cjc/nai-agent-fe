"""One-line ssh connect: strict parser and orchestration against a fake SSH host."""

import time
from contextlib import asynccontextmanager
from pathlib import Path

import asyncssh
import pytest
from fastapi.testclient import TestClient
from support.db import clone_migrated_db
from test_comfy_colab import Host, wait_status
from test_comfy_provision import shell  # noqa: F401
from test_comfy_servers import host_key, private_key  # noqa: F401
from test_generations import login

from novelai_api.app import create_app
from novelai_api.auth import create_token, issue_session
from novelai_api.comfy import scripts
from novelai_api.comfy.connect import parse_ssh_command
from novelai_api.comfy.keys import KeyStore, key_root
from novelai_api.comfy.loras import LoraLibrary, lora_root
from novelai_api.comfy.servers import ComfyFailure
from novelai_api.comfy.ssh import CommandResult, HttpResult, RemoteError, ScannedHostKey
from novelai_api.config import Settings
from novelai_api.db import Database

ORIGIN = {"Origin": "https://testserver"}
NAMES = {scripts.PROBE: "probe", scripts.BASE: "base", scripts.NODE: "node",
         scripts.MODEL: "model", scripts.START: "start", scripts.STOP: "stop",
         scripts.LOG_TAIL: "log_tail", scripts.LORA_CHECK: "lora_check",
         scripts.LORA_FINALIZE: "lora_finalize"}


@pytest.mark.parametrize(("command", "expected"), [
    ("ssh -p 26130 root@i-2.gpushare.com", ("i-2.gpushare.com", 26130, "root")),
    ("  ssh root@I-2.GPUSHARE.com -p26130  ", ("i-2.gpushare.com", 26130, "root")),
    ("ssh -i ~/.ssh/key -o StrictHostKeyChecking=no -p 22 ubuntu@10.0.0.5",
     ("10.0.0.5", 22, "ubuntu")),
    ("ssh -oServerAliveInterval=30 -i'/tmp/my key' root@gpu.example.com",
     ("gpu.example.com", 22, "root")),
    ("ssh 'root@gpu.example.com'", ("gpu.example.com", 22, "root")),
])
def test_parser_accepts_common_rental_commands(command, expected) -> None:
    parsed = parse_ssh_command(command)
    assert (parsed.host, parsed.port, parsed.username) == expected


@pytest.mark.parametrize("command", [
    "", "ssh", "scp -P 22 root@host", "ssh root@host ls", "ssh root@host; rm -rf /",
    "ssh root@host && curl evil", "ssh -p 0 root@host", "ssh -p 70000 root@host",
    "ssh -p abc root@host", "ssh -p", "ssh -p 22 -p 23 root@host", "ssh -J jump root@host",
    "ssh -L 8188:127.0.0.1:8188 root@host", "ssh -l root host", "ssh host",
    "ssh @host", "ssh root@", "ssh 'root@host", "ssh root@host\nrm -rf /",
    "ssh -o ProxyCommand=evil", "ssh root@-oProxyCommand=x", "ssh ro;ot@host",
    "ssh root@ho$st", "ssh root@host.example.com:22", "ssh $(id)@host", "ssh `id`@host",
    "ssh root@[::1]", "ssh -p ２２ root@host", "ssh root@" + "a" * 300 + ".com",
    "ssh " + "x" * 1001,
])
def test_parser_rejects_everything_else(command) -> None:
    with pytest.raises(ComfyFailure) as error:
        parse_ssh_command(command)
    assert error.value.status == 422 and error.value.code == "comfy_ssh_command_invalid"
    assert "ssh -p 26130 root@i-2.gpushare.com" in error.value.message


class FakeHost:
    """A rented host: custom image under /root/comfyui-nai, ComfyUI not yet started."""

    def __init__(self):
        self.host_keys: dict[tuple[str, int], str] = {}
        self.custom_image = True
        self.running = False
        self.calls: list[tuple[str, list[str]]] = []
        self.uploads: list[str] = []
        self.present_loras: set[str] = set()


class FakeHostSession:
    def __init__(self, host: FakeHost):
        self.host = host

    async def run(self, argv, *, timeout, stdin=None):
        name = NAMES[stdin]
        self.host.calls.append((name, list(argv[3:])))
        if name == "probe":
            directory = argv[3] or "/root/comfyui-nai-default"
            installed = self.host.custom_image and directory == "/root/comfyui-nai"
            return CommandResult(0, "\n".join([
                f"install_dir={directory}", "gpu=NVIDIA GeForce RTX 4090, 49140, 575.51",
                "cuda=12.9", "python=3.12.3", "disk_free_kib=104857600",
                f"comfyui_installed={int(installed)}",
                f"comfyui_running={int(self.host.running and installed)}"]), "")
        return CommandResult(0, "", "")

    async def stream(self, argv, *, timeout, on_line, stdin=None):
        name = NAMES[stdin]
        args = list(argv[3:])
        self.host.calls.append((name, args))
        on_line(f"[{name}] ok")
        if name == "lora_check":
            return 0 if args[1] in self.host.present_loras else 10
        if name == "lora_finalize":
            self.host.present_loras.add(args[1])
        if name == "start":
            self.host.running = True
        return 0

    async def put_file(self, local, remote):
        self.host.uploads.append(remote)

    async def comfy_http(self, method, path, **_kwargs):
        self.host.calls.append(("http", [method, path]))
        return HttpResult(200 if self.host.running else 502, "application/json", b"{}")


class FakeHostConnector:
    def __init__(self, host: FakeHost):
        self.host = host
        self.unreachable = False

    async def scan_host_key(self, host, port):
        if self.unreachable or (host, port) not in self.host.host_keys:
            raise RemoteError("ssh_unreachable", "SSH host is not reachable", retryable=True)
        public = self.host.host_keys[(host, port)]
        return ScannedHostKey(public, asyncssh.import_public_key(public).get_fingerprint())

    @asynccontextmanager
    async def session(self, target):
        if self.host.host_keys.get((target.host, target.port)) != target.host_key:
            raise RemoteError("ssh_host_key_mismatch", "Server host key changed")
        yield FakeHostSession(self.host)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


def client_for(database: Database, connector) -> TestClient:
    app = create_app(Settings(database.path, "https://testserver"), database,
                     comfy_connector=connector)
    app.state.comfy_provisioning._verify_interval = 0.01
    app.state.comfy_provisioning._verify_timeout = 0.5
    app.state.comfy_provisioning._flush_interval = 0.01
    return TestClient(app, base_url="https://testserver")


def wait_job(client: TestClient, job_id: str) -> dict:
    deadline = time.monotonic() + 5
    while (job := client.get(f"/api/comfy/provision-jobs/{job_id}").json())["status"] == \
            "running":
        assert time.monotonic() < deadline, job
        time.sleep(0.01)
    return job


def test_connect_confirms_unknown_key_detects_custom_image_and_provisions(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    host = FakeHost()
    connector = FakeHostConnector(host)
    library = LoraLibrary(lora_root(database.path), free_reserve_bytes=0)
    for name in ("aoqiheilong_v2.safetensors", "aoqistyle.safetensors"):
        source = database.path.parent / name
        source.write_bytes(f"synthetic {name}".encode())
        library.import_file(source)
    with client_for(database, connector) as client:
        login(client, database, "alice")
        command = {"command": "ssh -p 26130 root@i-2.gpushare.com"}
        missing = client.post("/api/comfy/connect", headers=ORIGIN, json=command)
        assert missing.status_code == 422 and missing.json()["code"] == "ssh_key_missing"
        key = KeyStore(key_root(database.path)).import_key(private_key)
        image_key = host_key()
        host.host_keys[("i-2.gpushare.com", 26130)] = image_key
        fingerprint = asyncssh.import_public_key(image_key).get_fingerprint()

        assert client.post("/api/comfy/connect", json=command).status_code == 403
        bad = client.post("/api/comfy/connect", headers=ORIGIN,
                          json={"command": "ssh root@host; reboot"})
        assert bad.status_code == 422 and bad.json()["code"] == "comfy_ssh_command_invalid"

        first = client.post("/api/comfy/connect", headers=ORIGIN, json=command).json()
        assert first["status"] == "needs_confirmation" and first["fingerprint"] == fingerprint
        assert first["job"] is None and first["server"]["status"] == "host_key_pending"
        server = first["server"]
        assert (server["name"], server["host"], server["port"], server["username"],
                server["key_id"]) == ("i-2.gpushare.com:26130", "i-2.gpushare.com", 26130,
                                      "root", key.id)
        wrong = client.post("/api/comfy/connect", headers=ORIGIN,
                            json={**command, "confirm_fingerprint": "SHA256:wrongwrong"}).json()
        assert wrong["status"] == "needs_confirmation"

        accepted = client.post("/api/comfy/connect", headers=ORIGIN,
                               json={**command, "confirm_fingerprint": fingerprint})
        assert accepted.status_code == 200, accepted.text
        result = accepted.json()
        assert result["status"] == "provisioning" and not result["auto_trusted"]
        assert result["server"]["id"] == server["id"] and result["server"]["status"] == "ready"
        assert result["server"]["install_dir"] == "/root/comfyui-nai"
        assert result["server"]["probe"]["comfyui_installed"] is True
        job = wait_job(client, result["job"]["id"])
        assert job["status"] == "succeeded", job["log"]
        assert job["profile_name"] == "自定义镜像（一键连接）"
        assert "aoqibailong_v2.safetensors 不在本机 LoRA 库中" in job["log"]
        steps = [(name, args[1] if len(args) > 1 else args[0]) for name, args in host.calls
                 if name not in ("http", "probe")]
        assert steps == [
            ("base", "https://github.com/Comfy-Org/ComfyUI.git"),
            ("node", "ComfyUI-ppm"), ("node", "ComfyUI-Impact-Pack"),
            ("node", "ComfyUI-Impact-Subpack"),
            ("model", "checkpoints"), ("model", "controlnet"), ("model", "controlnet"),
            ("model", "ultralytics/bbox"), ("model", "ultralytics/bbox"),
            ("model", "upscale_models"),
            ("lora_check", "aoqiheilong_v2.safetensors"),
            ("lora_finalize", "aoqiheilong_v2.safetensors"),
            ("lora_check", "aoqistyle.safetensors"), ("lora_finalize", "aoqistyle.safetensors"),
            ("start", "8188")]
        assert all(args[0] == "/root/comfyui-nai" for name, args in host.calls
                   if name not in ("http", "probe"))
        assert host.uploads == [
            "/root/comfyui-nai/ComfyUI/models/loras/aoqiheilong_v2.safetensors.part",
            "/root/comfyui-nai/ComfyUI/models/loras/aoqistyle.safetensors.part"]
        assert host.running

        # Same command again: the existing server is reused and re-verified, nothing uploaded.
        again = client.post("/api/comfy/connect", headers=ORIGIN, json=command).json()
        assert again["status"] == "provisioning" and again["server"]["id"] == server["id"]
        assert wait_job(client, again["job"]["id"])["status"] == "succeeded"
        assert len(host.uploads) == 2
        assert len(client.get("/api/comfy/servers").json()["items"]) == 1

        # A new rental of the same image (new port, same host key) is trusted automatically.
        host.host_keys[("i-2.gpushare.com", 31000)] = image_key
        rental = client.post("/api/comfy/connect", headers=ORIGIN,
                             json={"command": "ssh root@i-2.gpushare.com -p 31000"}).json()
        assert rental["status"] == "provisioning" and rental["auto_trusted"] is True
        assert rental["server"]["name"] == "i-2.gpushare.com:31000"
        assert wait_job(client, rental["job"]["id"])["status"] == "succeeded"

        # Another owner trusting nothing yet must confirm, even for the same key.
        bob = TestClient(client.app, base_url="https://testserver")
        login(bob, database, "bob")
        foreign = bob.post("/api/comfy/connect", headers=ORIGIN, json=command).json()
        assert foreign["status"] == "needs_confirmation"
        assert foreign["server"]["id"] != server["id"]


ANIMA_PRESET_FILES = {
    "hero_anima.safetensors", "hero_anima_combobody.safetensors",
    "hero_anima_nostyleleak.safetensors", "strip_anima.safetensors",
}
LORA_SELECTION = {
    "style_lora": "style.safetensors", "negative_lora": "negative.safetensors",
    "extra_loras": ["extra.safetensors"],
}


@pytest.fixture
def lora_client(database: Database, private_key: Path):  # noqa: F811
    host = FakeHost()
    KeyStore(key_root(database.path)).import_key(private_key)
    library = LoraLibrary(lora_root(database.path))
    for name in (*ANIMA_PRESET_FILES, "style.safetensors", "negative.safetensors",
                 "extra.safetensors", "unused.safetensors"):
        source = database.path.parent / name
        source.write_bytes(f"synthetic {name}".encode())
        library.import_file(source)
    _, token = create_token(database, "alice")
    _, owner = issue_session(database, token)
    drawing = Host()
    drawing.active = drawing.port = drawing.mounted = drawing.healthy = True
    drawing.session_gpu = "A100"
    settings = Settings(database.path, "https://testserver", comfy_colab_owner_id=owner["id"])
    app = create_app(settings, database, comfy_connector=FakeHostConnector(host),
                     colab_host=drawing)
    with TestClient(app, base_url=settings.public_origin) as client:
        client.post("/api/auth/session", headers=ORIGIN, json={"token": token}).raise_for_status()
        preset = client.post("/api/comfy/character-presets", headers=ORIGIN, json={
            "name": "Hero", "anima_lora_name": "hero_anima.safetensors",
            "anima_negative_lora": "strip_anima.safetensors",
        })
        assert preset.status_code == 201
        yield client, host


@pytest.mark.parametrize("profile", ["anima", "anima-mirror", "sdxl"])
def test_disabled_owner_cannot_fall_back_to_manual_bridge(database, profile):
    host = FakeHost()
    with client_for(database, FakeHostConnector(host)) as client:
        login(client, database, "alice")
        for address in ("127.0.0.1", "localhost"):
            command = {"command": f"ssh -p 2302 root@{address}", "profile": profile}
            response = client.post("/api/comfy/connect", headers=ORIGIN, json=command)
            assert response.status_code == 403 and response.json()["code"] == "colab_forbidden"
        assert not host.calls and not host.uploads


def test_colab_anima_connect_defers_all_loras_on_cold_and_warm_start(lora_client) -> None:
    client, host = lora_client
    host.host_keys[("127.0.0.1", 2302)] = host_key()
    command = {"command": "ssh -p 2302 root@127.0.0.1", "profile": "anima", **LORA_SELECTION}
    first = client.post("/api/comfy/connect", headers=ORIGIN, json=command).json()
    assert first["status"] == "needs_confirmation" and first["job"] is None
    assert not host.calls

    confirmed = {**command, "confirm_fingerprint": first["fingerprint"]}
    for ready, payload in ((False, confirmed), (True, command)):
        host.calls.clear()
        result = client.post("/api/comfy/connect", headers=ORIGIN, json=payload).json()
        assert result["status"] == "provisioning" and not result["auto_trusted"]
        assert result["server"]["id"] == first["server"]["id"]
        assert result["server"]["probe"]["comfyui_ready"] is ready
        assert wait_job(client, result["job"]["id"])["status"] == "succeeded"
        assert [name for name, _ in host.calls if name not in ("probe", "http")] == [
            "base", *["node"] * 3, *["model"] * 8, "start",
        ]
        models = {args[2]: args[3] for name, args in host.calls if name == "model"}
        assert models["anima-base-v1.0.safetensors"].startswith("https://huggingface.co/")
        start = host.calls.index(("start", ["/root/comfyui-nai", "8188"]))
        assert host.calls[start + 1] == ("http", ["GET", "/system_stats"])
        assert not host.uploads

    host.host_keys[("127.0.0.1", 2302)] = host_key()
    changed = client.post("/api/comfy/connect", headers=ORIGIN, json=command)
    assert changed.status_code == 409 and changed.json()["code"] == "ssh_host_key_mismatch"


def test_managed_bridge_requires_owner_mount_and_current_health(database, request):
    _, token = create_token(database, "owner")
    _, owner = issue_session(database, token)
    settings = Settings(database.path, "https://testserver", comfy_colab_owner_id=owner["id"])
    drawing = Host()
    drawing.active = drawing.port = True
    drawing.session_gpu = "A100"
    drawing.external = True
    remote = FakeHost()
    remote.host_keys[("127.0.0.1", 2302)] = host_key()
    KeyStore(key_root(database.path)).import_key(request.getfixturevalue("private_key"))
    app = create_app(settings, database, comfy_connector=FakeHostConnector(remote),
                     colab_host=drawing)
    with TestClient(app, base_url=settings.public_origin) as client:
        url = "/api/comfy/connect"
        command = {"command": "ssh -p 2302 root@127.0.0.1", "profile": "anima"}
        login(client, database, "other")
        assert client.post(url, headers=ORIGIN, json=command).status_code == 403
        client.post("/api/auth/session", headers=ORIGIN, json={"token": token}).raise_for_status()
        assert client.post(url, headers=ORIGIN, json=command).status_code == 409
        assert not drawing.lookups and not remote.calls
        drawing.external = False
        assert client.post(url, headers=ORIGIN, json=command).json()["code"] == \
            "colab_drive_unmounted"
        assert not remote.calls
        drawing.mounted = True
        first = client.post(url, headers=ORIGIN, json=command).json()
        assert first["status"] == "needs_confirmation"
        drawing.healthy = True
        result = client.post(url, headers=ORIGIN, json={
            **command, "confirm_fingerprint": first["fingerprint"],
        }).json()
        assert wait_job(client, result["job"]["id"])["status"] == "succeeded"
        wait_status(client, "ready")
        assert not remote.uploads and not drawing.requests
        drawing.identity = "replaced"
        direct = f"/api/comfy/servers/{first['server']['id']}/provision"
        assert client.post(direct, headers=ORIGIN, json={"mode": "start"}).status_code == 409
        assert client.get("/api/comfy/colab").json()["reason"] == "runtime_changed"


@pytest.mark.parametrize(("hostname", "port", "username", "profile"), [
    ("gpu.example.com", 2302, "root", "anima"),
    ("127.0.0.1", 2301, "root", "anima"),
    ("gpu.example.com", 2302, "ubuntu", "anima"),
    ("gpu.example.com", 2302, "root", "anima-mirror"),
    ("gpu.example.com", 2302, "root", "sdxl"),
])
def test_other_connections_still_prepare_selected_loras(
    lora_client, hostname, port, username, profile,
) -> None:
    client, host = lora_client
    public = host_key()
    host.host_keys[(hostname, port)] = public
    result = client.post("/api/comfy/connect", headers=ORIGIN, json={
        "command": f"ssh -p {port} {username}@{hostname}", "profile": profile,
        "confirm_fingerprint": asyncssh.import_public_key(public).get_fingerprint(),
        **LORA_SELECTION,
    }).json()
    assert wait_job(client, result["job"]["id"])["status"] == "succeeded"
    expected = {"style.safetensors", "negative.safetensors", "extra.safetensors"}
    if profile != "sdxl":
        expected.update(ANIMA_PRESET_FILES)
    assert host.present_loras == expected
    assert len(host.uploads) == len(expected)


def test_connect_without_custom_image_uses_default_dir_and_reports_failures(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    host = FakeHost()
    host.custom_image = False
    connector = FakeHostConnector(host)
    with client_for(database, connector) as client:
        login(client, database, "alice")
        KeyStore(key_root(database.path)).import_key(private_key)
        command = {"command": "ssh -p 2222 ubuntu@gpu.example.com", "name": "rental",
                   "style_lora": None}
        connector.unreachable = True
        down = client.post("/api/comfy/connect", headers=ORIGIN, json=command)
        assert down.status_code == 502 and down.json()["code"] == "ssh_unreachable"
        connector.unreachable = False
        public = host_key()
        host.host_keys[("gpu.example.com", 2222)] = public
        fingerprint = asyncssh.import_public_key(public).get_fingerprint()
        result = client.post("/api/comfy/connect", headers=ORIGIN,
                             json={**command, "confirm_fingerprint": fingerprint}).json()
        assert result["status"] == "provisioning" and result["server"]["name"] == "rental"
        assert result["server"]["install_dir"] is None
        job = wait_job(client, result["job"]["id"])
        assert job["status"] == "succeeded", job["log"]
        assert ("base", ["/root/comfyui-nai-default"]) not in host.calls
        base = next(args for name, args in host.calls if name == "base")
        assert base[0] == "/root/comfyui-nai-default"
        assert not [c for c in host.calls if c[0].startswith("lora")]
        bad = client.post("/api/comfy/connect", headers=ORIGIN,
                          json={**command, "style_lora": "../x.safetensors"})
        assert bad.status_code == 422

        # Changed host key on a pinned server is surfaced, not silently re-trusted.
        host.host_keys[("gpu.example.com", 2222)] = host_key()
        changed = client.post("/api/comfy/connect", headers=ORIGIN, json=command)
        assert changed.status_code == 409 and changed.json()["code"] == "ssh_host_key_mismatch"


@pytest.mark.allow_subprocess
def test_node_script_treats_existing_custom_image_node_as_installed(shell) -> None:  # noqa: F811
    run, calls, _remote, directory = shell
    assert run(scripts.BASE, str(directory), "https://github.com/Comfy-Org/ComfyUI.git", "",
               "", "https://torch.example").returncode == 0
    calls()
    node = directory / "ComfyUI" / "custom_nodes" / "ComfyUI-Impact-Pack"
    node.mkdir(parents=True)
    (node / "__init__.py").write_text("NODE_CLASS_MAPPINGS = {}\n")
    result = run(scripts.NODE, str(directory), "ComfyUI-Impact-Pack",
                 "https://github.com/ltdrdata/ComfyUI-Impact-Pack", "", "",
                 "https://codeload.github.com/ltdrdata/ComfyUI-Impact-Pack/tar.gz/HEAD")
    assert result.returncode == 0 and "already installed" in result.stdout
    assert calls() == [] and sorted(p.name for p in node.iterdir()) == ["__init__.py"]
