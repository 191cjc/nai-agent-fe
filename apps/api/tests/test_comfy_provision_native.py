"""Managed drawing tests: fake SSH and local scripts with a disposable mount shim."""

import asyncio
import uuid

import pytest
import test_comfy_provision as provisioning
from test_comfy_runs import ORIGIN, ComfyConnector, FakeComfy, make_client, submit, wait_run
from test_comfy_scene_runs import SceneComfy, SceneConnector, SceneSession, duo_scene
from test_comfy_templates import TXT2IMG
from test_generations import login

from novelai_api.comfy import scripts
from novelai_api.comfy.colab import is_colab_target
from novelai_api.comfy.loras import LoraLibrary, lora_root
from novelai_api.comfy.servers import ComfyFailure
from novelai_api.comfy.ssh import RemoteError

database = provisioning.database
private_key = provisioning.private_key
shell = provisioning.shell


class Guard:
    def __init__(self):
        self.block = None
        self.started = []
        self.finished = []
        self.checked = []

    def check(self, stage):
        if self.block == stage:
            raise ComfyFailure(409, "colab_not_ready", "Unavailable")

    async def guard(self, user_id, target, *, drawing):
        assert is_colab_target(target)
        self.check("draw" if drawing else "provision")

    def provision_started(self, user_id, server_id, job_id):
        self.check("register")
        self.started.append(job_id)

    async def guard_job(self, job_id, *, check_idle=True):
        assert job_id == self.started[-1]
        self.checked.append(job_id)
        self.check("job")

    def provision_finished(self, job_id, success):
        self.finished.append((job_id, success))


def managed_server(client, database, connector, key, guard, directory):
    _, owner, _ = login(client, database, "owner")
    server_id = provisioning.ready_server(client, database, connector, key)
    with database.connect(write=True) as connection:
        connection.execute("UPDATE comfy_servers SET host = '127.0.0.1', port = 2302, "
                           "install_dir = ? WHERE id = ?", (str(directory), server_id))
    service = client.app.state.comfy_provisioning
    service._colab = client.app.state.comfy_runs._colab = guard
    service._lora_drive = "gdrive:nai-colab/loras"
    return owner, server_id


def test_managed_full_provision_guards_defers_and_verifies(database, private_key, tmp_path):
    guard = Guard()
    connector = provisioning.ProvisionConnector()
    with provisioning.client_for(database, connector) as client:
        owner, server_id = managed_server(client, database, connector, private_key, guard, tmp_path)
        service = client.app.state.comfy_provisioning
        url = f"/api/comfy/servers/{server_id}"
        guard.block = "provision"
        for path in ("provision", "comfyui/stop"):
            response = client.post(f"{url}/{path}", headers=ORIGIN, json={"mode": "start"})
            assert response.json()["code"] == "colab_not_ready"
        assert service.latest(owner, server_id).job is None
        guard.block = "register"
        response = client.post(f"{url}/provision", headers=ORIGIN, json={"mode": "start"})
        assert response.json()["code"] == "colab_not_ready"
        assert service.latest(owner, server_id).job.status == "failed"
        guard.block = "job"
        job = client.post(f"{url}/provision", headers=ORIGIN, json={"mode": "start"}).json()
        assert provisioning.wait_job(client, job["id"])["error_code"] == "colab_not_ready"
        assert not connector.sessions and guard.finished == [(job["id"], False)]

        guard.block = None
        profile = client.post("/api/comfy/profiles", headers=ORIGIN, json={
            "name": "full", "definition": {"library_loras": ["a" * 64], "models": [
                {"folder": "loras", "file_name": "extra.safetensors", "source": "hf:a/b/c"},
                {"folder": "unet", "file_name": "base.safetensors", "source": "hf:a/b/d"},
            ]}}).json()
        for ready in (True, True, False):
            connector.ready = ready
            connector.calls.clear()
            job = client.post(f"{url}/provision", headers=ORIGIN,
                              json={"mode": "full", "profile_id": profile["id"]}).json()
            result = provisioning.wait_job(client, job["id"])
            assert result["status"] == ("succeeded" if ready else "failed")
            assert job["id"] in guard.checked and guard.finished[-1] == (job["id"], ready)
            assert ("http", ["GET", "/system_stats"]) in connector.calls
            assert [args[1] for name, args in connector.calls if name == "model"] == ["unet"]
            assert "[lora" not in result["log"]


class NativeSession:
    def __init__(self, shell, tmp_path, guard):
        self.run, _, self.drive, self.directory = shell
        self.cache = self.directory / "ComfyUI/models/loras"
        self.cache.mkdir(parents=True)
        self.mirror = self.drive / "MyDrive/nai-colab/loras"
        self.mirror.mkdir(parents=True)
        self.mounted = self.drive / "mounted"
        self.mounted.touch()
        shim = tmp_path / "shims/mountpoint"
        shim.write_text('#!/bin/bash\n[[ $2 == "$FAKE_REMOTE" && -f $2/mounted ]]\n')
        shim.chmod(0o700)
        self.guard = guard
        self.copies = []
        self.published = []
        self.failure = None

    async def stream(self, argv, *, stdin, timeout, on_line):
        assert stdin in (scripts.LORA_CHECK, scripts.LORA_FETCH_NATIVE, scripts.LORA_FINALIZE,
                         scripts.LORA_CLEANUP_NATIVE)
        assert argv[3] == str(self.directory) and argv[7] == "native"
        on_line("private diagnostic")
        if stdin == scripts.LORA_FETCH_NATIVE:
            self.copies.append(argv[5])
        script = stdin.replace("/content/drive", str(self.drive))
        result = await asyncio.to_thread(self.run, script, *argv[3:])
        if stdin == scripts.LORA_CHECK and self.failure == "cancel_check":
            raise asyncio.CancelledError
        if result.returncode:
            return result.returncode
        if stdin == scripts.LORA_FETCH_NATIVE:
            if self.failure == "loss":
                self.mounted.unlink()
            if self.failure == "replacement":
                self.guard.block = "draw"
            if self.failure == "cancel":
                raise asyncio.CancelledError
            if self.failure in ("remote_timeout", "ssh_unreachable"):
                raise RemoteError(self.failure, "private diagnostic")
        if stdin == scripts.LORA_FINALIZE:
            self.published.append(argv[5])
        return 0


def weights(database, name):
    source = database.path.parent / name
    source.write_bytes(name.encode())
    return LoraLibrary(lora_root(database.path)).import_file(source)


@pytest.mark.allow_subprocess
def test_native_serializes_cache_recheck_and_only_fetches_selected(
    database, private_key, shell, tmp_path,
):
    guard = Guard()
    session = NativeSession(shell, tmp_path, guard)
    cached = weights(database, "cached.safetensors")
    item = weights(database, "selected.safetensors")
    weights(database, "selected_combobody.safetensors")
    (session.cache / cached.file_name).write_bytes(cached.file_name.encode())
    (session.mirror / f"{item.sha256}.safetensors").write_bytes(item.file_name.encode())
    connector = provisioning.ProvisionConnector()
    with provisioning.client_for(database, connector) as client:
        owner, server = managed_server(client, database, connector, private_key, guard,
                                       session.directory)
        service = client.app.state.comfy_provisioning
        target = service._servers.target(owner, server)

        async def sync():
            return await service.sync_missing_loras(
                session, owner, server, {cached.file_name, item.file_name}, target=target)

        async def concurrent():
            assert all(await asyncio.gather(sync(), sync()))
            assert await sync()

        guard.block = "draw"
        with pytest.raises(ComfyFailure):
            asyncio.run(sync())
        assert not session.copies and not (session.cache / f".{cached.file_name}.sha256").exists()
        guard.block = None
        marker = session.cache / f".{cached.file_name}.sha256"
        marker.hardlink_to(session.cache / cached.file_name)
        asyncio.run(concurrent())
        assert (session.cache / cached.file_name).read_bytes() == cached.file_name.encode()
        assert marker.read_text().strip() == cached.sha256
        assert session.copies == session.published == [item.sha256]
        assert (session.cache / item.file_name).read_bytes() == item.file_name.encode()
        assert (session.cache / f".{item.file_name}.sha256").read_text().strip() == item.sha256

        (session.cache / item.file_name).unlink()
        for failure in ("cancel", "cancel_check"):
            session.failure = failure
            with pytest.raises(asyncio.CancelledError):
                asyncio.run(sync())
            assert not (session.cache / item.file_name).exists()
            assert not list(session.cache.glob(".nai-lora-*"))


@pytest.mark.allow_subprocess
def test_native_rejects_unsafe_paths_and_fences_stale_publication(database, shell, tmp_path):
    session = NativeSession(shell, tmp_path, Guard())
    item = weights(database, "verified.safetensors")
    (session.mirror / f"{item.sha256}.safetensors").write_bytes(item.file_name.encode())
    args = [str(session.directory), item.file_name, item.sha256, str(item.bytes), "native"]

    def run(script, args, attempt):
        local = script.replace("/content/drive", str(session.drive))
        return session.run(local, *args, attempt, "5").returncode

    first, second = uuid.uuid4().hex, uuid.uuid4().hex
    for index, value in [(0, str(session.drive)), (1, "../x.safetensors"),
                         (2, "A" * 64), (2, "../x"), (3, str(2**33))]:
        bad = args.copy()
        bad[index] = value
        assert run(scripts.LORA_CHECK, bad, first) == 33
    for attempt in (first, second):
        assert run(scripts.LORA_CHECK, args, attempt) == 10
        assert run(scripts.LORA_FETCH_NATIVE, args, attempt) == 0
    assert run(scripts.LORA_FINALIZE, args, first) != 0
    assert run(scripts.LORA_CLEANUP_NATIVE, args, first) == 0
    assert not (session.cache / item.file_name).exists()
    assert run(scripts.LORA_FINALIZE, args, second) == 0
    assert not list(session.cache.glob(".nai-lora-*"))


@pytest.mark.parametrize(("fault", "code"), [
    ("unmounted", "colab_drive_unmounted"), ("loss", "colab_drive_unmounted"),
    ("missing", "colab_lora_missing"), ("replacement", "colab_not_ready"),
    ("remote_timeout", "colab_lora_timeout"), ("ssh_unreachable", "colab_lora_failed"),
    ("size", "colab_lora_invalid"), ("digest", "colab_lora_invalid"),
    ("symlink", "colab_lora_invalid"), ("ok", None),
])
@pytest.mark.allow_subprocess
def test_native_scene_and_queue(database, private_key, shell, tmp_path, monkeypatch, fault, code):
    guard = Guard()
    session = NativeSession(shell, tmp_path, guard)
    session.failure = fault
    comfy = SceneComfy()
    connector = SceneConnector(comfy)
    item = weights(database, comfy.models["loras"].pop())
    mirror = session.mirror / f"{item.sha256}.safetensors"
    destination = session.cache / item.file_name
    destination.write_bytes(b"x" * item.bytes)
    marker = session.cache / f".{item.file_name}.sha256"
    marker.write_text(item.sha256)
    partial = session.cache / f"{item.file_name}.part"
    partial.write_bytes(b"unrelated")
    if fault == "symlink":
        mirror.symlink_to(database.path.parent / item.file_name)
    elif fault == "size":
        mirror.write_bytes(b"short")
    elif fault == "digest":
        mirror.write_bytes(b"y" * item.bytes)
    elif fault != "missing":
        mirror.write_bytes(item.file_name.encode())

    async def stream(self, argv, **kwargs):
        result = await session.stream(argv, **kwargs)
        if session.published:
            comfy.models["loras"].append(item.file_name)
        return result

    monkeypatch.setattr(SceneSession, "stream", stream, raising=False)
    with make_client(database, connector) as client:
        _, server = managed_server(client, database, connector, private_key, guard,
                                   session.directory)
        presets = client.get("/api/comfy/character-presets").json()["items"]
        scene = duo_scene({preset["name"]: preset for preset in presets})
        if fault == "unmounted":
            session.mounted.unlink()
        check = client.post(f"/api/comfy/servers/{server}/check-scene", headers=ORIGIN,
                            json={"scene": scene})
        assert "private diagnostic" not in check.text
        if code:
            assert check.json()["code"] == code
        else:
            assert check.json()["ready"]

        if fault == "loss":
            session.mounted.touch()
        guard.block = None
        response = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            "id": str(uuid.uuid4()), "server_id": server, "scene": scene})
        run = wait_run(client, response.json()["id"])
        assert run["error_code"] == code and "private diagnostic" not in str(run)
        if code:
            assert run["status"] == "failed" and run["items"] == []
            assert not comfy.submitted and not comfy.uploads and not session.published
            assert destination.read_bytes() == b"x" * item.bytes
        else:
            assert run["status"] == "completed" and len(comfy.submitted) == 1
            assert session.copies == session.published == [item.sha256]
        assert partial.read_bytes() == b"unrelated"
        assert not list(session.cache.glob(".nai-lora-*"))


def test_guarded_restart_pauses_claimed_items_and_allows_stop(database, private_key, tmp_path):
    guard = Guard()
    comfy = FakeComfy()
    comfy.hold = True
    connector = ComfyConnector(comfy)
    with make_client(database, connector) as client:
        owner, server = managed_server(client, database, connector, private_key, guard, tmp_path)
        cookies = dict(client.cookies)
        template = client.post("/api/comfy/templates", headers=ORIGIN,
                               json={"name": "synthetic", "workflow": TXT2IMG}).json()["id"]
        guard.block = "draw"
        check = client.post(f"/api/comfy/servers/{server}/check", headers=ORIGIN,
                            json={"template_id": template})
        assert check.json()["code"] == "colab_not_ready"
        client.portal.call(client.app.state.comfy_runs._auto_start, owner, server)
        failed = wait_run(client, submit(client, server, template)["id"])
        assert failed["error_code"] == "colab_not_ready" and not connector.sessions
        guard.block = None
        active = submit(client, server, template, count=2)["id"]
        wait_run(client, active, lambda run: run["phase"] == "executing")

    guard.block = "draw"
    connector.sessions.clear()
    client = make_client(database, connector)
    client.app.state.comfy_runs._colab = guard
    with client:
        client.cookies.update(cookies)
        paused = wait_run(client, active, lambda run: run["server_error"] == "colab_not_ready")
        assert paused["status"] == "running" and paused["items"][0]["status"] == "running"
        client.post(f"/api/comfy/runs/{active}/stop", headers=ORIGIN)
        assert wait_run(client, active)["status"] == "stopped"
        assert not connector.sessions and len(comfy.submitted) == 1
