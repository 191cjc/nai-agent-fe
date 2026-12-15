"""Profiles, provisioning service and the real remote scripts run against local shims.

No SSH, HTTP or package download happens: the service uses a fake connector, and the
shell scripts run under local bash with fake git/curl/python commands on PATH.
"""

import asyncio
import hashlib
import os
import shutil
import subprocess
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support.db import clone_migrated_db
from test_comfy_servers import FakeConnector, host_key, private_key  # noqa: F401
from test_generations import login

from novelai_api.app import create_app
from novelai_api.comfy import scripts
from novelai_api.comfy.keys import KeyStore, key_root
from novelai_api.comfy.profiles import PRESETS, ComfyProfileDefinition
from novelai_api.comfy.ssh import CommandResult, HttpResult, RemoteError
from novelai_api.config import Settings
from novelai_api.db import Database

ORIGIN = {"Origin": "https://testserver"}
SCRIPT_NAMES = {scripts.BASE: "base", scripts.NODE: "node", scripts.MODEL: "model",
                scripts.START: "start", scripts.STOP: "stop", scripts.PROBE: "probe",
                scripts.LOG_TAIL: "log_tail"}


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


class ProvisionSession:
    def __init__(self, remote: "ProvisionConnector"):
        self.remote = remote

    async def run(self, argv, *, timeout, stdin=None):
        name = SCRIPT_NAMES[stdin]
        self.remote.calls.append((name, list(argv[3:])))
        if name == "probe":
            return CommandResult(0, "\n".join([
                f"install_dir={argv[3] or '/hy-tmp/comfyui-nai'}",
                "gpu=NVIDIA GeForce RTX 5090, 32607, 575.51", "cuda=12.9", "python=3.12.3",
                "disk_free_kib=104857600",
                f"comfyui_installed={int(self.remote.installed)}",
                f"comfyui_running={int(self.remote.running)}",
            ]), "")
        if name == "stop":
            self.remote.running = False
        return CommandResult(0, "fake log tail line", "")

    async def stream(self, argv, *, timeout, on_line, stdin=None):
        name = SCRIPT_NAMES[stdin]
        self.remote.calls.append((name, list(argv[3:])))
        on_line(f"[{name}] working")
        if name in self.remote.block:
            await self.remote.block[name].wait()
        status = self.remote.exit_status.get(name, 0)
        if status == 0 and name == "base":
            self.remote.installed = True
        if status == 0 and name == "start":
            self.remote.running = True
        return status

    async def comfy_http(self, method, path, **_kwargs):
        self.remote.calls.append(("http", [method, path]))
        return HttpResult(200 if self.remote.running and self.remote.ready else 502, "", b"{}")


class ProvisionConnector(FakeConnector):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.installed = False
        self.running = False
        self.ready = True
        self.exit_status = {}
        self.block = {}

    @asynccontextmanager
    async def session(self, target):
        self.sessions.append(target)
        yield ProvisionSession(self)


def ready_server(client: TestClient, database: Database, connector, private_key) -> str:  # noqa: F811
    key = KeyStore(key_root(database.path)).import_key(private_key)
    connector.host_keys[("gpu.example.com", 22)] = host_key()
    server = client.post("/api/comfy/servers", headers=ORIGIN, json={
        "name": "gpu", "host": "gpu.example.com", "key_id": key.id}).json()
    client.post(f"/api/comfy/servers/{server['id']}/host-key/trust", headers=ORIGIN,
                json={"fingerprint": server["pending_host_key_fingerprint"]})
    return server["id"]


def client_for(database: Database, connector) -> TestClient:
    app = create_app(Settings(database.path, "https://testserver"), database,
                     comfy_connector=connector)
    app.state.comfy_provisioning._verify_interval = 0.01
    app.state.comfy_provisioning._verify_timeout = 0.2
    app.state.comfy_provisioning._flush_interval = 0.01
    return TestClient(app, base_url="https://testserver")


def wait_job(client: TestClient, job_id: str, done=lambda job: job["status"] != "running"):
    deadline = time.monotonic() + 5
    while not done(job := client.get(f"/api/comfy/provision-jobs/{job_id}").json()):
        assert time.monotonic() < deadline, job
        time.sleep(0.01)
    return job


def test_profile_validation_presets_and_url_resolution(database: Database) -> None:
    connector = ProvisionConnector()
    with client_for(database, connector) as client:
        login(client, database, "alice")
        presets = client.get("/api/comfy/profile-presets").json()["items"]
        assert [preset["key"] for preset in presets] == [
            "anima-colab", "anima-mirror",
            "noobai-eps-1.1", "noobai-eps-vpred", "noobai-multi", "custom-image"]
        by_key = {preset["key"]: preset["definition"] for preset in presets}
        anima = by_key["anima-colab"]
        assert [n["name"] for n in anima["custom_nodes"]] == [
            "ComfyUI-Impact-Pack", "ComfyUI-Impact-Subpack", "ComfyUI-Anima-LLLite"]
        assert {"diffusion_models", "text_encoders", "vae", "model_patches",
                "ultralytics/bbox", "upscale_models"}.issubset(
                    {m["folder"] for m in anima["models"]})
        custom = by_key["custom-image"]
        assert [n["name"] for n in custom["custom_nodes"]] == [
            "ComfyUI-ppm", "ComfyUI-Impact-Pack", "ComfyUI-Impact-Subpack"]
        assert [(m["folder"], m["file_name"]) for m in custom["models"][-4:]] == [
            ("controlnet", "noob_sdxl_controlnet_canny.fp16.safetensors"),
            ("ultralytics/bbox", "face_yolov8m.pt"), ("ultralytics/bbox", "hand_yolov8s.pt"),
            ("upscale_models", "4x-AnimeSharp.safetensors")]
        multi = by_key["noobai-multi"]
        assert [n["name"] for n in multi["custom_nodes"]] == ["ComfyUI-ppm"]
        assert {m["folder"] for m in multi["models"]} == {"checkpoints", "controlnet"}
        eps = by_key["noobai-eps-1.1"]["models"][0]
        assert eps["file_name"] == "NoobAI-XL-v1.1.safetensors" and eps["size"] == 7105349958

        created = client.post("/api/comfy/profiles", headers=ORIGIN, json={
            "name": "NoobAI", "definition": by_key["noobai-eps-1.1"]})
        assert created.status_code == 201
        profile = created.json()
        assert client.get("/api/comfy/profiles").json()["items"] == [profile]
        bad_definitions = [
            {"models": [{**eps, "file_name": "../x"}]},
            {"models": [{**eps, "file_name": "a.part"}]},
            {"models": [{**eps, "folder": "../../etc"}]},
            {"models": [{**eps, "source": "http://insecure/x"}]},
            {"models": [{**eps, "source": "hf:owner/repo/../../x"}]},
            {"models": [{**eps, "sha256": "zz"}]},
            {"models": [eps, eps]},
            {"custom_nodes": [{"name": "x;y", "git_url": "https://github.com/a/b"}]},
            {"custom_nodes": [{"name": "n", "git_url": "https://user:pw@github.com/a/b"}]},
            {"custom_nodes": [{"name": "n", "git_url": "https://github.com/a/b",
                               "ref": "--upload-pack=x"}]},
            {"github_proxy": "https://proxy.example"},
            {"pip_index_url": "file:///etc"},
        ]
        for definition in bad_definitions:
            response = client.post("/api/comfy/profiles", headers=ORIGIN,
                                   json={"name": "bad", "definition": definition})
            assert response.status_code == 422, definition
        updated = client.put(f"/api/comfy/profiles/{profile['id']}", headers=ORIGIN, json={
            "name": "NoobAI 2", "definition": {"github_proxy": "https://ghproxy.example/"}})
        assert updated.json()["definition"]["models"] == []
        assert client.post("/api/comfy/profiles", json={"name": "x", "definition": {}}
                           ).status_code == 403
        client.cookies.clear()
        login(client, database, "bob")
        assert client.get(f"/api/comfy/profiles/{profile['id']}").status_code == 404

    noob_eps = next(p for p in PRESETS if p.key == "noobai-eps-1.1")
    definition = ComfyProfileDefinition(github_proxy="https://ghproxy.example/",
                                        models=noob_eps.definition.models)
    assert definition.model_url(definition.models[0]) == (
        "https://hf-mirror.com/Laxhar/noobai-XL-1.1/resolve/main/NoobAI-XL-v1.1.safetensors")
    assert definition.github("https://github.com/a/b") == "https://ghproxy.example/https://github.com/a/b"
    assert definition.github("https://gitee.com/a/b") == "https://gitee.com/a/b"


def test_full_provision_runs_steps_in_order_and_records_probe(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    connector = ProvisionConnector()
    with client_for(database, connector) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        noob_eps = next(p for p in PRESETS if p.key == "noobai-eps-1.1")
        definition = {**noob_eps.definition.model_dump(), "custom_nodes": [
            {"name": "ComfyUI-Impact-Pack", "git_url": "https://github.com/ltdrdata/x",
             "ref": "main"}], "github_proxy": "https://ghproxy.example/"}
        profile = client.post("/api/comfy/profiles", headers=ORIGIN,
                              json={"name": "p", "definition": definition}).json()
        assert client.post(f"/api/comfy/servers/{server_id}/provision", headers=ORIGIN,
                           json={"mode": "full"}).json()["code"] == "comfy_profile_required"
        accepted = client.post(f"/api/comfy/servers/{server_id}/provision", headers=ORIGIN,
                               json={"mode": "full", "profile_id": profile["id"]})
        assert accepted.status_code == 202
        job = wait_job(client, accepted.json()["id"])
        assert job["status"] == "succeeded" and job["error_code"] is None, job["log"]
        assert job["profile_name"] == "p" and "[verify] ComfyUI is ready" in job["log"]
        directory = "/hy-tmp/comfyui-nai"
        assert [call for call in connector.calls if call[0] != "http"] == [
            ("probe", [""]),
            ("base", [directory, "https://ghproxy.example/https://github.com/Comfy-Org/ComfyUI.git",
                      "", "",
                      "https://download.pytorch.org/whl/cu128"]),
            ("node", [directory, "ComfyUI-Impact-Pack",
                      "https://ghproxy.example/https://github.com/ltdrdata/x", "main",
                      "", "https://ghproxy.example/https://codeload.github.com/ltdrdata/x/tar.gz/main"]),
            ("model", [directory, "checkpoints", "NoobAI-XL-v1.1.safetensors",
                       "https://hf-mirror.com/Laxhar/noobai-XL-1.1/resolve/main/"
                       "NoobAI-XL-v1.1.safetensors",
                       "6681e8e4b134c81f16533acedb0d406d7e5e366e1624b4105178c64d00b05d51",
                       "7105349958"]),
            ("start", [directory, "8188"]),
            ("probe", [""]),
        ]
        server = client.get(f"/api/comfy/servers/{server_id}").json()
        assert server["probe"]["comfyui_ready"] is True
        latest = client.get(f"/api/comfy/servers/{server_id}/provision-jobs/latest").json()
        assert latest["job"]["id"] == job["id"]

        # Start-only on an installed host skips installation.
        connector.calls.clear()
        connector.running = False
        started = client.post(f"/api/comfy/servers/{server_id}/provision", headers=ORIGIN,
                              json={"mode": "start"}).json()
        assert wait_job(client, started["id"])["status"] == "succeeded"
        assert [call[0] for call in connector.calls if call[0] != "http"] == [
            "probe", "start", "probe"]
        assert client.post(f"/api/comfy/servers/{server_id}/comfyui/stop",
                           headers=ORIGIN).status_code == 204
        assert client.get(f"/api/comfy/servers/{server_id}").json()["probe"][
            "comfyui_running"] is False


def test_failures_stop_concurrency_restart_and_isolation(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    connector = ProvisionConnector()
    with client_for(database, connector) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        noob_both = next(p for p in PRESETS if p.key == "noobai-eps-vpred")
        profile = client.post("/api/comfy/profiles", headers=ORIGIN, json={
            "name": "p", "definition": noob_both.definition.model_dump()}).json()
        url = f"/api/comfy/servers/{server_id}/provision"
        body = {"mode": "full", "profile_id": profile["id"]}

        connector.exit_status["model"] = 32
        job = wait_job(client, client.post(url, headers=ORIGIN, json=body).json()["id"])
        assert job["status"] == "failed" and job["error_code"] == "provision_model_failed"
        assert job["step"] == "model:NoobAI-XL-v1.1.safetensors"
        assert "exit status 32" in job["log"]
        assert [c[0] for c in connector.calls].count("model") == 1  # later model not started

        connector.exit_status.clear()
        connector.ready = False
        job = wait_job(client, client.post(url, headers=ORIGIN, json=body).json()["id"])
        assert job["error_code"] == "comfy_start_timeout"
        assert "[comfyui] fake log tail line" in job["log"]

        connector.ready = True
        gate = connector.block["base"] = asyncio.Event()
        running = client.post(url, headers=ORIGIN, json=body).json()
        wait_job(client, running["id"], lambda job: job["step"] == "base")
        busy = client.post(url, headers=ORIGIN, json={"mode": "start"})
        assert busy.status_code == 409 and busy.json()["code"] == "comfy_provision_active"
        assert client.delete(f"/api/comfy/servers/{server_id}", headers=ORIGIN).json()[
            "code"] == "comfy_server_busy"
        assert client.post(f"/api/comfy/servers/{server_id}/comfyui/stop",
                           headers=ORIGIN).status_code == 409
        bob = TestClient(client.app, base_url="https://testserver")
        login(bob, database, "bob")
        assert bob.get(f"/api/comfy/provision-jobs/{running['id']}").status_code == 404
        assert bob.post(f"/api/comfy/provision-jobs/{running['id']}/stop",
                        headers=ORIGIN).status_code == 404
        assert bob.get(f"/api/comfy/servers/{server_id}/provision-jobs/latest").status_code == 404
        stopped = client.post(f"/api/comfy/provision-jobs/{running['id']}/stop",
                              headers=ORIGIN)
        assert stopped.status_code == 200, stopped.text
        stopped = stopped.json()
        assert stopped["status"] == "stopped" and "[provision] stopped" in stopped["log"]
        assert not gate.is_set()

        # A job left "running" by a crashed process is marked interrupted on startup.
        gate2 = connector.block["base"] = asyncio.Event()
        orphan = client.post(url, headers=ORIGIN, json=body).json()
        wait_job(client, orphan["id"], lambda job: job["step"] == "base")
    # Shutdown cancels the live task: interrupted, not stopped.
    cookies = dict(client.cookies)
    with client_for(database, connector) as client:
        client.cookies.update(cookies)
        job = client.get(f"/api/comfy/provision-jobs/{orphan['id']}").json()
        assert job["status"] == "failed" and job["error_code"] == "interrupted"
        assert not gate2.is_set()
    with database.connect(write=True) as connection:
        connection.execute("UPDATE comfy_provision_jobs SET status = 'running', "
                           "error_code = NULL WHERE id = ?", (orphan["id"],))
    with client_for(database, connector) as client:
        client.cookies.update(cookies)
        job = client.get(f"/api/comfy/provision-jobs/{orphan['id']}").json()
        assert job["status"] == "failed" and job["error_code"] == "interrupted"


# Real scripts against local shims ------------------------------------------------

SHIM_GIT = r"""#!/bin/bash
echo "git $*" >> "$SHIM_LOG"
if [ "$1" = "--version" ]; then echo "git version 2.43.0"; exit 0; fi
dest="${@: -1}"
mkdir -p "$dest"
printf 'print("main")\n' > "$dest/main.py"
printf 'aiohttp\n' > "$dest/requirements.txt"
mkdir -p "$dest/custom_nodes"
"""
SHIM_CURL = r"""#!/bin/bash
out=""; url=""
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift 2;; -C|--retry|--retry-delay|--connect-timeout) shift 2;;
  -*) shift;; *) url="$1"; shift;; esac
done
echo "curl $url" >> "$SHIM_LOG"
src="$FAKE_REMOTE/$(basename "$url")"
offset=$(stat -c %s "$out" 2>/dev/null || echo 0)
if [ -n "${CURL_FAIL_AT:-}" ]; then
  tail -c +$((offset + 1)) "$src" | head -c $((CURL_FAIL_AT - offset)) >> "$out"; exit 18
fi
tail -c +$((offset + 1)) "$src" >> "$out"
"""
SHIM_PYTHON3 = r"""#!/bin/bash
echo "python3 $*" >> "$SHIM_LOG"
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
  # NO_ENSUREPIP mimics rental images whose python3 lacks ensurepip.
  if [ -n "${NO_ENSUREPIP:-}" ] && [[ " $* " != *" --without-pip "* ]]; then exit 1; fi
  dir="${@: -1}"; mkdir -p "$dir/bin"; cp "$SHIM_DIR/venv-python" "$dir/bin/python"; exit 0
fi
exec /usr/bin/python3 "$@"
"""
SHIM_VENV_PYTHON = r"""#!/bin/bash
echo "venv-python $*" >> "$SHIM_LOG"
case "$*" in
  *main.py*) exec sleep 300;;
  *"print("*) echo "[base] torch fake cuda True";;
esac
exit 0
"""


@pytest.fixture
def shell(tmp_path: Path):
    shims = tmp_path / "shims"
    shims.mkdir()
    for name, body in (("git", SHIM_GIT), ("curl", SHIM_CURL), ("python3", SHIM_PYTHON3),
                       ("venv-python", SHIM_VENV_PYTHON)):
        (shims / name).write_text(body)
        (shims / name).chmod(0o755)
    remote = tmp_path / "remote"
    remote.mkdir()
    log = tmp_path / "shim.log"
    log.touch()

    def run(script: str, *args: str, **env: str) -> subprocess.CompletedProcess:
        environment = {"PATH": f"{shims}:/usr/bin:/bin", "HOME": str(tmp_path / "home"),
                       "SHIM_LOG": str(log), "SHIM_DIR": str(shims),
                       "FAKE_REMOTE": str(remote), "NAI_PROGRESS_INTERVAL": "0.05", **env}
        return subprocess.run(["bash", "-s", "--", *args], input=script, env=environment,
                              capture_output=True, text=True, timeout=60)

    def calls() -> list[str]:
        lines = log.read_text().splitlines()
        log.write_text("")
        return lines

    return run, calls, remote, tmp_path / "install"


@pytest.mark.allow_subprocess
def test_base_and_node_scripts_install_once(shell) -> None:
    run, calls, _remote, directory = shell
    args = (str(directory), "https://github.com/Comfy-Org/ComfyUI.git", "",
            "https://pypi.example/simple", "https://torch.example/cu128")
    first = run(scripts.BASE, *args)
    assert first.returncode == 0, first.stdout + first.stderr
    assert "[base] cloning ComfyUI" in first.stdout and "[base] done" in first.stdout
    made = calls()
    assert any(line.startswith("git clone --quiet --depth 1 https://github.com/Comfy-Org")
               for line in made)
    assert "venv-python -m pip install --quiet --index-url https://pypi.example/simple " \
           "-r ComfyUI/requirements.txt" in made
    assert (directory / "ComfyUI" / "main.py").is_file()

    second = run(scripts.BASE, *args)
    assert second.returncode == 0
    assert "ComfyUI already installed" in second.stdout
    assert "requirements already installed" in second.stdout
    assert not [line for line in calls()
                if line.startswith(("git clone", "venv-python -m pip install"))]

    node_args = (str(directory), "my-node", "https://github.com/a/my-node", "v1", "")
    assert run(scripts.NODE, *node_args).returncode == 0
    assert any("--branch v1 https://github.com/a/my-node my-node.partial" in line
               for line in calls())
    assert (directory / "ComfyUI" / "custom_nodes" / "my-node" / "main.py").is_file()
    (directory / "ComfyUI" / "custom_nodes" / "my-node" / ".git").mkdir()
    assert "installing requirements" not in run(scripts.NODE, *node_args).stdout
    assert not [line for line in calls() if line.startswith("git clone")]


@pytest.mark.allow_subprocess
def test_base_script_falls_back_to_system_pip_without_ensurepip(shell) -> None:
    run, calls, _remote, directory = shell
    result = run(scripts.BASE, str(directory), "https://github.com/Comfy-Org/ComfyUI.git", "",
                 "", "https://torch.example", NO_ENSUREPIP="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "using system pip inside the virtual environment" in result.stdout
    made = calls()
    assert "python3 -m venv --system-site-packages --without-pip venv" in made
    assert any(line.startswith("venv-python -m pip install") for line in made)


@pytest.mark.allow_subprocess
def test_model_script_resumes_verifies_and_skips(shell) -> None:
    run, calls, remote, directory = shell
    data = os.urandom(300_000)
    (remote / "model.safetensors").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    url = "https://hf.example/o/r/resolve/main/model.safetensors"
    args = (str(directory), "checkpoints", "model.safetensors", url, sha, str(len(data)))
    target = directory / "ComfyUI" / "models" / "checkpoints" / "model.safetensors"

    interrupted = run(scripts.MODEL, *args, CURL_FAIL_AT="100000")
    assert interrupted.returncode == 32 and not target.exists()
    assert (target.parent / "model.safetensors.part").stat().st_size == 100_000
    resumed = run(scripts.MODEL, *args)
    assert resumed.returncode == 0, resumed.stdout
    assert "resuming at 100000 bytes" in resumed.stdout
    assert target.read_bytes() == data and not (target.parent / "model.safetensors.part").exists()

    calls()
    again = run(scripts.MODEL, *args)
    assert "already present" in again.stdout and "verifying" not in again.stdout
    assert calls() == []

    # Corrupted content on the host is detected and replaced.
    (target.parent / ".model.safetensors.sha256").unlink()
    target.write_bytes(b"x" * len(data))
    fixed = run(scripts.MODEL, *args)
    assert fixed.returncode == 0 and target.read_bytes() == data
    # A wrong upstream file is rejected and discarded, never published.
    bad = run(str(scripts.MODEL), str(directory), "loras", "model.safetensors", url, "0" * 64,
              str(len(data)))
    assert bad.returncode == 33
    assert not (directory / "ComfyUI" / "models" / "loras" / "model.safetensors").exists()
    assert not (directory / "ComfyUI" / "models" / "loras" / "model.safetensors.part").exists()


@pytest.mark.allow_subprocess
def test_start_and_stop_scripts_manage_one_background_process(shell) -> None:
    run, _calls, _remote, directory = shell
    assert run(scripts.START, str(directory), "8188").returncode == 41
    assert run(scripts.BASE, str(directory), "https://github.com/Comfy-Org/ComfyUI.git", "",
               "", "https://torch.example").returncode == 0
    started = run(scripts.START, str(directory), "8188")
    assert started.returncode == 0 and "ComfyUI started" in started.stdout
    pid = int((directory / "comfyui.pid").read_text())
    try:
        assert "already running" in run(scripts.START, str(directory), "8188").stdout
        probe = run(scripts.PROBE, str(directory)).stdout
        assert "comfyui_installed=1" in probe and "comfyui_running=1" in probe
        stopped = run(scripts.STOP, str(directory))
        assert "ComfyUI stopped" in stopped.stdout
        deadline = time.monotonic() + 5
        while Path(f"/proc/{pid}").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not Path(f"/proc/{pid}").exists() or "Z" in Path(f"/proc/{pid}/stat").read_text()
        assert "comfyui_running=0" in run(scripts.PROBE, str(directory)).stdout
    finally:
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass


# Project LoRA library ----------------------------------------------------------

def test_lora_library_import_dedupe_and_admin_cli(tmp_path: Path, monkeypatch, capsys) -> None:
    import sys

    from novelai_api import admin
    from novelai_api.comfy.loras import LoraImportError, LoraLibrary

    state = tmp_path / "state"
    state.mkdir()
    library = LoraLibrary(state / "comfy-loras", free_reserve_bytes=0)
    source = tmp_path / "aoqisynthetic.safetensors"
    source.write_bytes(b"synthetic weights" * 100)
    item = library.import_file(source)
    assert item.file_name == "aoqisynthetic.safetensors" and item.bytes == 1700
    assert item.sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    assert library.import_file(source, "other.safetensors") == item  # same bytes: dedupe
    assert (library.root / f"{item.sha256}.safetensors").stat().st_mode & 0o777 == 0o600
    other = tmp_path / "x.safetensors"
    other.write_bytes(b"different")
    with pytest.raises(LoraImportError, match="already uses"):
        library.import_file(other, "aoqisynthetic.safetensors")
    for bad in ("../x.safetensors", "x.ckpt", ".hidden.safetensors"):
        with pytest.raises(LoraImportError):
            library.import_file(other, bad)
    assert not list(library.root.glob(".tmp-*"))
    monkeypatch.setattr(sys, "argv", ["novelai-admin", "comfy-list-loras", "--state-dir",
                                      str(state)])
    admin.main()
    assert item.sha256 in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["novelai-admin", "comfy-remove-lora", item.sha256,
                                      "--state-dir", str(state)])
    admin.main()
    assert library.list() == []


def test_lora_labels_patch_and_legacy_sidecar(
    database: Database,
) -> None:
    import json

    from novelai_api.comfy.loras import LoraLibrary, lora_root

    library = LoraLibrary(lora_root(database.path), free_reserve_bytes=0)
    weights = database.path.parent / "aoqisynthetic.safetensors"
    weights.write_bytes(b"synthetic weights" * 10)
    item = library.import_file(weights)
    sidecar = library.root / f"{item.sha256}.json"
    # Sidecars written before labels existed still load with defaults.
    assert set(json.loads(sidecar.read_text())) >= {"sha256", "file_name", "bytes", "created_at"}
    legacy = {k: v for k, v in json.loads(sidecar.read_text()).items()
              if k in ("sha256", "file_name", "bytes", "created_at")}
    sidecar.write_text(json.dumps(legacy))
    with client_for(database, ProvisionConnector()) as client:
        login(client, database, "alice")
        url = f"/api/comfy/loras/{item.sha256}"
        assert client.get("/api/comfy/loras").json()["items"][0]["kind"] == "other"
        assert client.patch(url, json={"display_name": "x"}).status_code == 403  # Origin
        response = client.patch(url, headers=ORIGIN, json={
            "display_name": "  合成角色 ", "kind": "character", "note": "第 12 轮"})
        assert response.status_code == 200, response.text
        assert response.json() == {
            "sha256": item.sha256, "file_name": item.file_name, "bytes": item.bytes,
            "created_at": item.created_at, "display_name": "合成角色", "kind": "character",
            "arch": "sdxl", "note": "第 12 轮"}
        assert client.get("/api/comfy/loras").json()["items"][0]["display_name"] == "合成角色"
        assert sidecar.stat().st_mode & 0o777 == 0o600
        assert not list(library.root.glob(".*.tmp"))
        for bad in ({"kind": "lycoris"}, {"display_name": "x" * 81}, {"note": "x" * 501}):
            assert client.patch(url, headers=ORIGIN, json=bad).status_code == 422
        assert client.patch("/api/comfy/loras/" + "0" * 64, headers=ORIGIN,
                            json={}).status_code == 404
    # Re-importing identical bytes keeps the labels.
    assert library.import_file(weights).display_name == "合成角色"
    library.remove(item.sha256)
    assert not sidecar.exists()


def test_provisioning_uploads_missing_library_loras_once(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    from novelai_api.comfy.loras import LoraLibrary, lora_root

    library = LoraLibrary(lora_root(database.path), free_reserve_bytes=0)
    weights = database.path.parent / "aoqisynthetic.safetensors"
    weights.write_bytes(b"synthetic weights" * 10)
    item = library.import_file(weights)
    connector = ProvisionConnector()
    uploads = []

    async def put_file(_self, local, remote):
        uploads.append((Path(local).read_bytes(), remote))

    ProvisionSession.put_file = put_file
    present = {"value": False}
    original_stream = ProvisionSession.stream

    async def stream(self, argv, *, timeout, on_line, stdin=None):
        if stdin == scripts.LORA_CHECK:
            self.remote.calls.append(("lora_check", list(argv[3:])))
            return 0 if present["value"] else 10
        if stdin == scripts.LORA_FINALIZE:
            self.remote.calls.append(("lora_finalize", list(argv[3:])))
            present["value"] = True
            return 0
        return await original_stream(self, argv, timeout=timeout, on_line=on_line, stdin=stdin)

    ProvisionSession.stream = stream
    try:
        with client_for(database, connector) as client:
            login(client, database, "alice")
            server_id = ready_server(client, database, connector, private_key)
            assert client.get("/api/comfy/loras").json()["items"] == [{
                "sha256": item.sha256, "file_name": item.file_name, "bytes": item.bytes,
                "created_at": item.created_at, "display_name": "", "kind": "other",
                "arch": "sdxl", "note": ""}]
            profile = client.post("/api/comfy/profiles", headers=ORIGIN, json={
                "name": "p", "definition": {"library_loras": [item.sha256]}}).json()
            assert client.post("/api/comfy/profiles", headers=ORIGIN, json={
                "name": "bad", "definition": {"library_loras": ["nothex"]}}).status_code == 422
            url = f"/api/comfy/servers/{server_id}/provision"
            body = {"mode": "full", "profile_id": profile["id"]}
            first = wait_job(client, client.post(url, headers=ORIGIN, json=body).json()["id"])
            assert first["status"] == "succeeded", first["log"]
            args = ["/hy-tmp/comfyui-nai", item.file_name, item.sha256, str(item.bytes)]
            assert ("lora_check", args) in connector.calls
            assert ("lora_finalize", args) in connector.calls
            assert uploads == [(weights.read_bytes(),
                                "/hy-tmp/comfyui-nai/ComfyUI/models/loras/"
                                "aoqisynthetic.safetensors.part")]
            second = wait_job(client, client.post(url, headers=ORIGIN, json=body).json()["id"])
            assert second["status"] == "succeeded" and len(uploads) == 1
            library.remove(item.sha256)
            missing = wait_job(client, client.post(url, headers=ORIGIN, json=body).json()["id"])
            assert missing["error_code"] == "provision_lora_missing"
            assert client.delete(f"/api/comfy/loras/{item.sha256}",
                                 headers=ORIGIN).status_code == 404
    finally:
        ProvisionSession.stream = original_stream
        del ProvisionSession.put_file


@pytest.mark.allow_subprocess
def test_lora_scripts_detect_present_and_verify_uploads(shell) -> None:
    run, _calls, _remote, directory = shell
    data = b"synthetic lora bytes"
    sha = hashlib.sha256(data).hexdigest()
    args = (str(directory), "a.safetensors", sha, str(len(data)))
    assert run(scripts.LORA_CHECK, *args).returncode == 10
    folder = directory / "ComfyUI" / "models" / "loras"
    (folder / "a.safetensors.part").write_bytes(b"corrupt bytes!!!!!!!")
    assert run(scripts.LORA_FINALIZE, *args).returncode == 33
    assert not (folder / "a.safetensors").exists()
    (folder / "a.safetensors.part").write_bytes(data)
    assert run(scripts.LORA_FINALIZE, *args).returncode == 0
    assert (folder / "a.safetensors").read_bytes() == data
    assert "already present" in run(scripts.LORA_CHECK, *args).stdout


SHIM_RCLONE = r"""#!/bin/bash
echo "rclone $*" >> "$SHIM_LOG"
case "$1" in
  listremotes) printf '%s\n' "${SHIM_RCLONE_REMOTES:-gdrive:}" ;;
  copyto) cp "$FAKE_REMOTE/${2##*/}" "$3" 2>/dev/null \
      || { echo "ERROR : object not found" >&2; exit 3; } ;;
  *) exit 1 ;;
esac
"""


@pytest.mark.allow_subprocess
def test_lora_fetch_drive_script_copies_from_the_mirror(shell, tmp_path: Path) -> None:
    run, calls, remote, directory = shell
    data = b"synthetic mirrored lora"
    sha = hashlib.sha256(data).hexdigest()
    args = (str(directory), "a.safetensors", sha, str(len(data)), "gdrive:nai-colab/loras")
    folder = directory / "ComfyUI" / "models" / "loras"
    assert run(scripts.LORA_CHECK, *args[:4]).returncode == 10
    calls()
    # No rclone binary at all (PATH holds only the basic tools the script needs).
    bare = tmp_path / "bare"
    bare.mkdir()
    for tool in ("bash", "grep", "rm", "mktemp", "timeout", "tail", "cut", "stat", "cat"):
        (bare / tool).symlink_to(shutil.which(tool))
    result = run(scripts.LORA_FETCH_DRIVE, *args, PATH=str(bare))
    assert result.returncode == 11 and "rclone not installed" in result.stdout
    shim = tmp_path / "shims" / "rclone"
    shim.write_text(SHIM_RCLONE)
    shim.chmod(0o755)
    # rclone present but the remote is not configured on this host.
    result = run(scripts.LORA_FETCH_DRIVE, *args, SHIM_RCLONE_REMOTES="other:")
    assert result.returncode == 11 and "not configured" in result.stdout
    # Not on the mirror: no partial file is left behind.
    result = run(scripts.LORA_FETCH_DRIVE, *args)
    assert result.returncode == 12 and not (folder / "a.safetensors.drive.part").exists()
    assert "object not found" not in result.stdout + result.stderr
    assert f"rclone copyto gdrive:nai-colab/loras/{sha}.safetensors a.safetensors.drive.part" in \
        " ".join(calls())
    # Wrong size on the mirror is rejected as well.
    (remote / f"{sha}.safetensors").write_bytes(data + b"!")
    assert run(scripts.LORA_FETCH_DRIVE, *args).returncode == 12
    assert not (folder / "a.safetensors.drive.part").exists()
    upload = folder / "a.safetensors.part"
    upload.write_bytes(b"independent upload")
    (remote / f"{sha}.safetensors").write_bytes(b"x" * len(data))
    assert run(scripts.LORA_FETCH_DRIVE, *args).returncode == 0
    assert run(scripts.LORA_FINALIZE, *args[:4], "drive").returncode == 33
    assert upload.read_bytes() == b"independent upload"
    (remote / f"{sha}.safetensors").write_bytes(data)
    result = run(scripts.LORA_FETCH_DRIVE, *args)
    assert result.returncode == 0 and "fetched" in result.stdout
    assert run(scripts.LORA_FINALIZE, *args[:4], "drive").returncode == 0
    assert (folder / "a.safetensors").read_bytes() == data
    assert "already present" in run(scripts.LORA_CHECK, *args[:4]).stdout


@pytest.mark.parametrize("fetch", ["ok", "unavailable", "timeout", "corrupt"])
def test_provisioning_fetches_loras_from_the_drive_mirror_first(
    database: Database, private_key: Path, fetch: str,  # noqa: F811
) -> None:
    from novelai_api.comfy.loras import LoraLibrary, lora_root

    library = LoraLibrary(lora_root(database.path), free_reserve_bytes=0)
    weights = database.path.parent / "aoqimirror.safetensors"
    weights.write_bytes(b"synthetic mirrored weights" * 10)
    item = library.import_file(weights)
    connector = ProvisionConnector()
    uploads = []

    async def put_file(_self, local, remote):
        uploads.append(remote)

    ProvisionSession.put_file = put_file
    original_stream = ProvisionSession.stream

    async def stream(self, argv, *, timeout, on_line, stdin=None):
        if stdin == scripts.LORA_CHECK:
            return 10
        if stdin == scripts.LORA_FETCH_DRIVE:
            self.remote.calls.append(("lora_fetch", list(argv[3:])))
            if fetch == "timeout":
                raise RemoteError("remote_timeout", "Remote command timed out", retryable=True)
            return 0 if fetch in ("ok", "corrupt") else 11
        if stdin == scripts.LORA_FINALIZE:
            self.remote.calls.append(("lora_finalize", list(argv[3:])))
            if fetch == "corrupt" and argv[-1] == "drive":
                return 33
            return 0
        return await original_stream(self, argv, timeout=timeout, on_line=on_line, stdin=stdin)

    ProvisionSession.stream = stream
    try:
        with client_for(database, connector) as client:
            client.app.state.comfy_provisioning._lora_drive = "gdrive:nai-colab/loras"
            login(client, database, "alice")
            server_id = ready_server(client, database, connector, private_key)
            profile = client.post("/api/comfy/profiles", headers=ORIGIN, json={
                "name": "p", "definition": {"library_loras": [item.sha256]}}).json()
            job = wait_job(client, client.post(
                f"/api/comfy/servers/{server_id}/provision", headers=ORIGIN,
                json={"mode": "full", "profile_id": profile["id"]}).json()["id"])
            assert job["status"] == "succeeded", job["log"]
            args = ["/hy-tmp/comfyui-nai", item.file_name, item.sha256, str(item.bytes)]
            assert ("lora_fetch", [*args, "gdrive:nai-colab/loras"]) in connector.calls
            if fetch in ("ok", "corrupt"):
                assert ("lora_finalize", [*args, "drive"]) in connector.calls
            if fetch == "ok":
                assert uploads == []
                assert "uploading from this server" not in job["log"]
            else:
                assert ("lora_finalize", args) in connector.calls
                assert uploads == ["/hy-tmp/comfyui-nai/ComfyUI/models/loras/"
                                   "aoqimirror.safetensors.part"]
                assert "uploading from this server" in job["log"]
    finally:
        ProvisionSession.stream = original_stream
        del ProvisionSession.put_file


def test_lora_drive_env_reaches_provisioning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NAI_SQLITE_PATH", str(tmp_path / "novelai.sqlite3"))
    monkeypatch.setenv("NAI_COMFY_LORA_DRIVE", "mirror:test/loras/")
    settings = Settings.from_env()
    monkeypatch.delenv("NAI_COMFY_LORA_DRIVE")

    configured = create_app(settings, comfy_connector=ProvisionConnector())
    assert configured.state.comfy_provisioning._lora_drive == "mirror:test/loras"
    unconfigured = create_app(Settings.from_env(), comfy_connector=ProvisionConnector())
    assert unconfigured.state.comfy_provisioning._lora_drive is None

    monkeypatch.setenv("NAI_COMFY_LORA_DRIVE", "mirror:test/../loras")
    with pytest.raises(ValueError, match="NAI_COMFY_LORA_DRIVE"):
        Settings.from_env()


def test_lora_drive_setting_is_validated() -> None:
    from novelai_api.comfy.provision import validate_lora_drive

    assert validate_lora_drive("gdrive:nai-colab/loras/") == "gdrive:nai-colab/loras"
    assert validate_lora_drive(None) is None
    for bad in ("gdrive:", "gdrive:../x", "-o:x", "gdrive:a b", "gdrive:a;b", "nocolon"):
        with pytest.raises(ValueError):
            validate_lora_drive(bad)


@pytest.mark.allow_subprocess
def test_node_script_installs_github_archive_once(shell, tmp_path: Path) -> None:
    import tarfile

    run, calls, remote, directory = shell
    assert run(scripts.BASE, str(directory), "https://github.com/Comfy-Org/ComfyUI.git", "",
               "", "https://torch.example").returncode == 0
    calls()
    source = tmp_path / "pkg"
    (source / "repo-abc").mkdir(parents=True)
    (source / "repo-abc" / "__init__.py").write_text("NODE_CLASS_MAPPINGS = {}\n")
    with tarfile.open(remote / "abc123", "w:gz") as archive:
        archive.add(source / "repo-abc", arcname="repo-abc")
    args = (str(directory), "my-node", "https://github.com/a/my-node", "abc123", "",
            "https://codeload.github.com/a/my-node/tar.gz/abc123")
    first = run(scripts.NODE, *args)
    assert first.returncode == 0, first.stdout + first.stderr
    node = directory / "ComfyUI" / "custom_nodes" / "my-node"
    assert (node / "__init__.py").is_file() and (node / ".nai-installed").read_text() == "abc123\n"
    assert not [line for line in calls() if line.startswith("git clone")]
    assert "already installed" in run(scripts.NODE, *args).stdout
    assert calls() == []
