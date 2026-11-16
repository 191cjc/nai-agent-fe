"""Profiles, provisioning service and the real remote scripts run against local shims.

No SSH, HTTP or package download happens: the service uses a fake connector, and the
shell scripts run under local bash with fake git/curl/python commands on PATH.
"""

import asyncio
import hashlib
import os
import subprocess
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_comfy_servers import FakeConnector, host_key, private_key  # noqa: F401
from test_generations import login

from novelai_api.app import create_app
from novelai_api.comfy import scripts
from novelai_api.comfy.keys import KeyStore, key_root
from novelai_api.comfy.profiles import PRESETS, ComfyProfileDefinition
from novelai_api.comfy.ssh import CommandResult, HttpResult
from novelai_api.config import Settings
from novelai_api.db import Database

ORIGIN = {"Origin": "https://testserver"}
SCRIPT_NAMES = {scripts.BASE: "base", scripts.NODE: "node", scripts.MODEL: "model",
                scripts.START: "start", scripts.STOP: "stop", scripts.PROBE: "probe",
                scripts.LOG_TAIL: "log_tail"}


@pytest.fixture
def database(tmp_path: Path) -> Database:
    instance = Database(tmp_path / "state" / "novelai.sqlite3")
    instance.migrate()
    return instance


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
        assert [preset["key"] for preset in presets] == ["noobai-eps-1.1", "noobai-eps-vpred"]
        eps = presets[0]["definition"]["models"][0]
        assert eps["file_name"] == "NoobAI-XL-v1.1.safetensors" and eps["size"] == 7105349958

        created = client.post("/api/comfy/profiles", headers=ORIGIN, json={
            "name": "NoobAI", "definition": presets[0]["definition"]})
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

    definition = ComfyProfileDefinition(github_proxy="https://ghproxy.example/",
                                   models=PRESETS[0].definition.models)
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
        definition = {**PRESETS[0].definition.model_dump(), "custom_nodes": [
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
                      ""]),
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
        profile = client.post("/api/comfy/profiles", headers=ORIGIN, json={
            "name": "p", "definition": PRESETS[1].definition.model_dump()}).json()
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


def test_base_script_falls_back_to_system_pip_without_ensurepip(shell) -> None:
    run, calls, _remote, directory = shell
    result = run(scripts.BASE, str(directory), "https://github.com/Comfy-Org/ComfyUI.git", "",
                 "", "https://torch.example", NO_ENSUREPIP="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "using system pip inside the virtual environment" in result.stdout
    made = calls()
    assert "python3 -m venv --system-site-packages --without-pip venv" in made
    assert any(line.startswith("venv-python -m pip install") for line in made)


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
