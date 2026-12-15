"""LoRA training from saved sets: packing, remote stages, monitor, import and preset.

The connector is fake (no SSH); the status script is also run under local bash
against a synthetic work directory to pin its numbers-only output.
"""

import hashlib
import io
import subprocess
import tarfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from support.db import clone_migrated_db
from test_comfy_provision import ready_server
from test_comfy_retention import FakeDrive
from test_comfy_servers import FakeConnector, private_key  # noqa: F401
from test_generations import INPUT, FakeProvider, login

from novelai_api.app import create_app
from novelai_api.comfy import scripts
from novelai_api.comfy.loras import ComfyLoraLabels
from novelai_api.comfy.retention import LoraRetention
from novelai_api.comfy.retention_website import WEIGHT_PROOF
from novelai_api.comfy.servers import ComfyFailure
from novelai_api.comfy.ssh import CommandResult
from novelai_api.config import Settings
from novelai_api.db import Database
from novelai_api.generations import GeneratedImage, ResultCache
from novelai_api.security import SESSION_COOKIE

ORIGIN = {"Origin": "https://testserver"}
WORK = "/root/autodl-tmp/nai-train/job"


def two_pixel_png() -> bytes:
    image = Image.new("RGB", (2, 1))
    image.putpixel((0, 0), (255, 0, 0))
    image.putpixel((1, 0), (0, 0, 255))
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


PNG = two_pixel_png()


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


class TrainingSession:
    def __init__(self, remote: "TrainingConnector"):
        self.remote = remote

    async def run(self, argv, *, timeout, stdin=None):
        args = list(argv[3:])
        if stdin == WEIGHT_PROOF:
            name = args[1]
            if not name:
                return CommandResult(0, "fresh", "")
            return CommandResult(0, hashlib.sha256(self.remote.weights[name]).hexdigest(), "")
        if stdin == scripts.PROBE:
            self.remote.calls.append(("probe", args))
            return CommandResult(0, "install_dir=/root/comfyui-nai\ncomfyui_running=0\n", "")
        name = {scripts.STOP: "stop", scripts.TRAIN_PREPARE: "prepare",
                scripts.TRAIN_LAUNCH: "launch", scripts.TRAIN_STATUS: "status",
                scripts.TRAIN_STOP: "train_stop"}[stdin]
        self.remote.calls.append((name, args))
        if name == "prepare":
            status = self.remote.prepare_status
            work = WORK.replace("/job", f"/{args[1]}") if self.remote.managed else WORK
            return CommandResult(status, "\n".join([
                f"workdir={work}", "trainer=/root/sd-scripts", "python=/root/miniconda3/bin/python",
                "checkpoint=/root/comfyui-nai/ComfyUI/models/checkpoints/NoobAI-XL-v1.1.safetensors",
                "disk_free_kib=104857600"]) if status == 0 else "", "")
        if name == "status":
            output = self.remote.status.pop(0) if len(self.remote.status) > 1 \
                else self.remote.status[0]
            return CommandResult(0, output, "")
        return CommandResult(0, "", "")

    async def put_file(self, local, remote):
        self.remote.uploads[remote] = Path(local).read_bytes()

    async def get_file(self, remote, local):
        self.remote.downloads.append(remote)
        Path(local).write_bytes(self.remote.weights[remote.rsplit("/", 1)[1]])


class TrainingConnector(FakeConnector):
    def __init__(self, *, managed=False):
        super().__init__()
        self.managed = managed
        self.calls = []
        self.uploads = {}
        self.downloads = []
        self.prepare_status = 0
        self.status = ["state=running\nsteps=10/40\nepoch=1\nloss=0.12\n"]
        self.weights = {}

    @asynccontextmanager
    async def session(self, target):
        self.sessions.append(target)
        yield TrainingSession(self)


def client_for(database: Database, connector, provider) -> TestClient:
    app = create_app(Settings(database.path, "https://testserver"), database,
                     image_provider=provider, result_cache=ResultCache(),
                     comfy_connector=connector)
    app.state.comfy_training._poll_interval = 0.01
    app.state.comfy_provisioning._verify_interval = 0.01
    return TestClient(app, base_url="https://testserver")


def generation(client: TestClient) -> str:
    job_id = client.post("/api/generations", json=INPUT, headers=ORIGIN).json()["id"]
    deadline = time.monotonic() + 3
    while client.get(f"/api/generations/{job_id}").json()["status"] != "succeeded":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return job_id


def wait(client: TestClient, training_id: str, done) -> dict:
    deadline = time.monotonic() + 5
    while not done(view := client.get(f"/api/comfy/trainings/{training_id}").json()):
        assert time.monotonic() < deadline, view
        time.sleep(0.01)
    return view


def mark(database: Database, table: str, job_id: str, index: int) -> None:
    # Review marks are only settable on training-set images through the API.
    with database.connect(write=True) as connection:
        user_id = connection.execute("SELECT user_id FROM generation_jobs WHERE id = ?",
                                     (job_id,)).fetchone()[0]
        connection.execute(f"INSERT INTO {table} (user_id, job_id, image_index, created_at) "
                           "VALUES (?, ?, ?, 0)", (user_id, job_id, index))


def body(server_id: str, job_id: str, **extra) -> dict:
    return {"server_id": server_id, "kind": "character", "trigger": "aoqisynth",
            "output_name": "aoqisynth_v1", "display_name": "合成角色",
            "params": {"epochs": 4, "save_every": 2},
            "items": [{"generation_id": job_id, "image_index": 0,
                       "caption": "aoqisynth, 1girl,  smile"},
                      {"generation_id": job_id, "image_index": 1,
                       "caption": "1girl, standing"}], **extra}


def provider() -> FakeProvider:
    return FakeProvider([GeneratedImage(PNG, "image/png"), GeneratedImage(PNG, "image/png")])


def test_training_packs_uploads_monitors_and_imports(database: Database,
                                                     private_key) -> None:  # noqa: F811
    connector = TrainingConnector()
    with client_for(database, connector, provider()) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        job_id = generation(client)
        mark(database, "mirrored_images", job_id, 0)
        created = client.post("/api/comfy/trainings", headers=ORIGIN,
                              json=body(server_id, job_id, stop_comfyui=False))
        assert created.status_code == 202, created.text
        training = wait(client, created.json()["id"], lambda view: view["status"] == "training"
                        and view["step"] == 10)
        assert training["total_steps"] == 40 and training["loss"] == 0.12
        assert training["image_count"] == 2
        # Packed tar: numbered pairs, metadata-free PNG, mirror applied, trigger first.
        with tarfile.open(fileobj=io.BytesIO(connector.uploads[f"{WORK}/dataset.tar"])) as tar:
            names = tar.getnames()
            assert names == ["00001.png", "00001.txt", "00002.png", "00002.txt"]
            first = Image.open(io.BytesIO(tar.extractfile("00001.png").read()))
            assert first.getpixel((0, 0)) == (0, 0, 255)  # mirrored
            second = Image.open(io.BytesIO(tar.extractfile("00002.png").read()))
            assert second.getpixel((0, 0)) == (255, 0, 0)
            assert tar.extractfile("00001.txt").read() == b"aoqisynth, 1girl, smile\n"
            assert tar.extractfile("00002.txt").read() == b"aoqisynth, 1girl, standing\n"
        launch = next(args for name, args in connector.calls if name == "launch")
        assert launch[0] == WORK and launch[4] == "aoqisynth_v1" and launch[5] == "4"
        assert ("stop", ["/root/comfyui-nai"]) not in connector.calls  # stop_comfyui=False
        assert not list((database.path.parent / "training-staging").glob("*"))

        connector.weights = {"aoqisynth_v1.safetensors": b"final" * 10,
                             "aoqisynth_v1-000002.safetensors": b"epoch2" * 10}
        connector.status = ["state=exited\nexit_code=0\nsteps=40/40\nepoch=4\nloss=0.08\n"
                            "file=60 aoqisynth_v1-000002.safetensors\n"
                            "file=50 aoqisynth_v1.safetensors\nfile=9 other.safetensors\n"]
        done = wait(client, training["id"], lambda view: view["status"] == "succeeded")
        assert [a["file_name"] for a in done["artifacts"]] == [
            "aoqisynth_v1-000002.safetensors", "aoqisynth_v1.safetensors"]
        assert done["artifacts"][0]["epoch"] == 2 and done["artifacts"][1]["final"]
        library = client.get("/api/comfy/loras").json()["items"]
        assert [(i["file_name"], i["display_name"], i["kind"]) for i in library] == [
            ("aoqisynth_v1.safetensors", "合成角色", "character")]
        assert done["lora_sha256"] == library[0]["sha256"]
        preset = client.get(f"/api/comfy/character-presets/{done['preset_id']}").json()
        assert (preset["name"], preset["lora_name"], preset["trigger"], preset["strength"]) == (
            "合成角色", "aoqisynth_v1.safetensors", "aoqisynth", 1.0)

        imported = client.post(f"/api/comfy/trainings/{training['id']}/import", headers=ORIGIN,
                               json={"file_name": "aoqisynth_v1-000002.safetensors"})
        assert imported.status_code == 200, imported.text
        assert imported.json()["artifacts"][0]["lora_sha256"]
        names = {i["file_name"]: i["display_name"]
                 for i in client.get("/api/comfy/loras").json()["items"]}
        assert names["aoqisynth_v1-000002.safetensors"] == "合成角色 第2轮"
        assert client.post(f"/api/comfy/trainings/{training['id']}/import", headers=ORIGIN,
                           json={"file_name": "other.safetensors"}).status_code == 404
        # The output name is now taken by the library.
        again = client.post("/api/comfy/trainings", headers=ORIGIN,
                            json=body(server_id, job_id))
        assert again.status_code == 409


def test_training_skips_discarded_and_rejects_foreign_or_invalid(
    database: Database, private_key,  # noqa: F811
) -> None:
    connector = TrainingConnector()
    with client_for(database, connector, provider()) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        job_id = generation(client)
        mark(database, "discarded_images", job_id, 1)
        for bad in ({"trigger": "a b"}, {"output_name": "../x"}, {"kind": "lycoris"},
                    {"items": []}):
            assert client.post("/api/comfy/trainings", headers=ORIGIN,
                               json=body(server_id, job_id, **bad)).status_code == 422
        assert client.post("/api/comfy/trainings", json=body(server_id, job_id)).status_code \
            == 403
        created = client.post("/api/comfy/trainings", headers=ORIGIN,
                              json=body(server_id, job_id)).json()
        view = wait(client, created["id"], lambda view: view["status"] == "training")
        assert view["image_count"] == 1  # the discarded image never left the server
        assert ("stop", ["/root/comfyui-nai"]) in connector.calls  # stop_comfyui default
        busy = client.post("/api/comfy/trainings", headers=ORIGIN,
                           json=body(server_id, job_id, output_name="other"))
        assert busy.status_code == 409 and busy.json()["code"] == "comfy_training_active"
        stopped = client.post(f"/api/comfy/trainings/{created['id']}/stop", headers=ORIGIN)
        assert stopped.json()["status"] == "stopped"
        assert any(name == "train_stop" for name, _ in connector.calls)

        login(client, database, "bob")
        assert client.get(f"/api/comfy/trainings/{created['id']}").status_code == 404
        assert client.get("/api/comfy/trainings").json()["items"] == []
        bob_server = ready_server(client, database, connector, private_key)
        foreign = client.post("/api/comfy/trainings", headers=ORIGIN,
                              json=body(bob_server, job_id, output_name="bob")).json()
        failed = wait(client, foreign["id"], lambda view: view["status"] == "failed")
        assert failed["error_code"] == "comfy_training_source_not_found"


def test_trainer_missing_and_restart_resumes_monitoring(database: Database,
                                                        private_key) -> None:  # noqa: F811
    connector = TrainingConnector()
    connector.prepare_status = 20
    with client_for(database, connector, provider()) as client:
        _token, _user, session = login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        job_id = generation(client)
        created = client.post("/api/comfy/trainings", headers=ORIGIN,
                              json=body(server_id, job_id, stop_comfyui=False)).json()
        failed = wait(client, created["id"], lambda view: view["status"] == "failed")
        assert failed["error_code"] == "comfy_trainer_missing"
        connector.prepare_status = 0
        created = client.post("/api/comfy/trainings", headers=ORIGIN,
                              json=body(server_id, job_id, stop_comfyui=False)).json()
        wait(client, created["id"], lambda view: view["status"] == "training")
    # A new process re-attaches to the still-running remote trainer.
    connector.weights = {"aoqisynth_v1.safetensors": b"final"}
    connector.status = ["state=exited\nexit_code=0\nfile=5 aoqisynth_v1.safetensors\n"]
    with client_for(database, connector, provider()) as client:
        client.cookies.set(SESSION_COOKIE, session)
        done = wait(client, created["id"], lambda view: view["status"] == "succeeded")
        assert done["lora_sha256"]


def test_failed_trainer_exit_marks_failure(database: Database, private_key) -> None:  # noqa: F811
    connector = TrainingConnector()
    connector.status = ["state=exited\nexit_code=1\nsteps=3/40\n"]
    with client_for(database, connector, provider()) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        job_id = generation(client)
        created = client.post("/api/comfy/trainings", headers=ORIGIN,
                              json=body(server_id, job_id, stop_comfyui=False)).json()
        failed = wait(client, created["id"], lambda view: view["status"] == "failed")
        assert failed["error_code"] == "comfy_training_failed" and failed["step"] == 3
        assert client.get("/api/comfy/loras").json()["items"] == []


@pytest.mark.parametrize("stop_comfyui", [False, True])
def test_new_training_cannot_take_over_drawing_bridge(database, request, stop_comfyui):
    connector = TrainingConnector()
    with client_for(database, connector, provider()) as client:
        login(client, database, "alice")
        server = ready_server(client, database, connector, request.getfixturevalue("private_key"))
        with database.connect(write=True) as connection:
            connection.execute("UPDATE comfy_servers SET host = '127.0.0.1', port = 2302 "
                               "WHERE id = ?", (server,))
        sessions = len(connector.sessions)
        payload = body(server, generation(client), stop_comfyui=stop_comfyui)
        response = client.post("/api/comfy/trainings", headers=ORIGIN, json=payload)
        assert response.status_code == 409
        assert response.json()["code"] == "colab_training_unavailable"
        assert len(connector.sessions) == sessions and not connector.uploads
        assert client.get("/api/comfy/trainings").json()["items"] == []


def test_live_retention_failure_keeps_server_busy_and_rejects_moved_target(
    database: Database, request,
) -> None:
    connector = TrainingConnector(managed=True)
    with client_for(database, connector, provider()) as client:
        service = client.app.state.comfy_training
        service._retention = LoraRetention(service._loras, drive=FakeDrive())
        login(client, database, "alice")
        server = ready_server(client, database, connector, request.getfixturevalue("private_key"))
        payload = body(server, generation(client))
        created = client.post("/api/comfy/trainings", headers=ORIGIN, json=payload).json()
        training_id = created["id"]
        wait(client, training_id, lambda view: view["epoch"] == 1)
        directory = service._retention.root / f"website-{training_id}"
        hidden = directory.with_suffix(".unavailable")
        directory.rename(hidden)
        pending = wait(client, training_id, lambda view: bool(view["error_code"]))
        assert pending["status"] == "training"
        assert pending["error_code"] == "comfy_training_retention_pending"
        busy = client.post("/api/comfy/trainings", headers=ORIGIN, json=payload)
        assert busy.json()["code"] == "comfy_training_active"
        sessions = len(connector.sessions)
        with database.connect(write=True) as connection:
            connection.execute("UPDATE comfy_servers SET username = 'changed' WHERE id = ?",
                               (server,))
        hidden.rename(directory)
        stop = client.post(f"/api/comfy/trainings/{training_id}/stop", headers=ORIGIN)
        assert stop.status_code == 409 and len(connector.sessions) == sessions
        with database.connect(write=True) as connection:
            connection.execute("UPDATE comfy_servers SET username = 'root' WHERE id = ?", (server,))
        connector.status = ["state=running\nepoch=2\n"]
        resumed = wait(client, training_id, lambda view: view["epoch"] == 2)
        assert resumed["status"] == "training" and resumed["error_code"] is None
        assert sum(name == "launch" for name, _ in connector.calls) == 1
        assert not any(name == "train_stop" for name, _ in connector.calls)


def test_website_retention_retry_after_interrupted_publication(
    database: Database, request,
) -> None:
    connector = TrainingConnector(managed=True)
    drive = FakeDrive()
    drive.fail = "moveto"
    epoch = "aoqisynth_v1-000002.safetensors"
    final = "aoqisynth_v1.safetensors"
    connector.weights = {epoch: b"epoch", final: b"final"}
    connector.status = [f"state=running\nepoch=2\nfile=5 {epoch}\n"]
    with client_for(database, connector, provider()) as client:
        service = client.app.state.comfy_training
        service._retention = LoraRetention(service._loras, drive=drive)
        _, owner, session = login(client, database, "alice")
        key = request.getfixturevalue("private_key")
        server_id = ready_server(client, database, connector, key)
        source = database.path.parent / "canonical.safetensors"
        source.write_bytes(b"final")
        original = service._loras.import_file(source, labels=ComfyLoraLabels(display_name="Keep"))
        created = client.post("/api/comfy/trainings", headers=ORIGIN,
                              json=body(server_id, generation(client))).json()
        training_id = created["id"]
        wait(client, training_id, lambda view: view["epoch"] == 2)
        assert not connector.downloads
        connector.status = [f"state=running\nepoch=3\nfile=5 {epoch}\n"]
        wait(client, training_id, lambda view: view["epoch"] == 3)
        directory = service._retention.root / f"website-{training_id}"
        recovery, = directory.glob("recovery-*.part")
        assert recovery.read_bytes() == b"epoch" and service._loras.list() == [original]
        connector.status = [f"state=exited\nexit_code=0\nfile=5 {epoch}\nfile=5 {final}\n"]
        failed = wait(client, training_id, lambda view: view["status"] == "failed")
        assert failed["error_code"] == "comfy_training_retention_pending" and recovery.exists()
        preset_id = failed["preset_id"]
        assert service._characters.get(owner, preset_id).lora_name == original.file_name
        assert service._loras.list() == [original]
        assert not any(path.endswith(final) for path in connector.downloads)
        retry = f"/api/comfy/trainings/{training_id}/retention/retry"
        assert client.post(retry).status_code == 403
        pending = client.post(retry, headers=ORIGIN)
        assert pending.status_code == 200 and pending.json()["status"] == "failed"
        assert pending.json()["error_code"] == "comfy_training_retention_pending"
        assert recovery.read_bytes() == b"epoch"
        service._update(training_id, status="importing")
    drive.fail = None
    sessions = len(connector.sessions)
    with client_for(database, connector, provider()) as client:
        service = client.app.state.comfy_training
        client.cookies.set(SESSION_COOKIE, session)
        assert service.get(owner, training_id).error_code == "interrupted"
        with pytest.raises(ComfyFailure):
            client.portal.call(service.retry_retention, owner, training_id)
        service._retention = LoraRetention(service._loras, drive=drive)
        restored = client.get(f"/api/comfy/trainings/{training_id}").json()
        assert restored["error_code"] == "comfy_training_retention_pending"
        with pytest.raises(ComfyFailure) as foreign:
            client.portal.call(service.retry_retention, "not-owner", training_id)
        assert foreign.value.code == "comfy_training_not_found"
        for _ in range(2):
            result = client.post(retry, headers=ORIGIN)
            assert result.status_code == 200 and result.json()["status"] == "succeeded"
            assert result.json()["preset_id"] == preset_id and not result.json()["error_code"]
        assert len(connector.sessions) == sessions and not recovery.exists()
        assert sum(name == "launch" for name, _ in connector.calls) == 1
        assert service._loras.list() == [original]
        assert drive.files == {f"gdrive:nai-colab/loras/{original.sha256}.safetensors": b"final"}


@pytest.mark.parametrize("exit_code", [0, 1])
def test_website_retention_pins_explicit_epoch_and_requires_success(
    database: Database, request, exit_code,
) -> None:
    connector = TrainingConnector(managed=True)
    drive = FakeDrive()
    epoch = "aoqisynth_v1-000002.safetensors"
    final = "aoqisynth_v1.safetensors"
    connector.weights = {epoch: b"epoch", final: b"final"}
    connector.status = [f"state=running\nepoch=3\nfile=5 {epoch}\n"]
    with client_for(database, connector, provider()) as client:
        service = client.app.state.comfy_training
        service._retention = LoraRetention(service._loras, drive=drive)
        _, owner, _ = login(client, database, "alice")
        key = request.getfixturevalue("private_key")
        server_id = ready_server(client, database, connector, key)
        created = client.post("/api/comfy/trainings", headers=ORIGIN,
                              json=body(server_id, generation(client), kind="style")).json()
        training_id = created["id"]
        wait(client, training_id, lambda view: view["epoch"] == 3)
        imported = client.post(f"/api/comfy/trainings/{training_id}/import", headers=ORIGIN,
                               json={"file_name": epoch})
        assert imported.status_code == 200
        connector.status = [f"state=exited\nexit_code={exit_code}\n"
                            f"file=5 {epoch}\nfile=5 {final}\n"]
        done = wait(client, training_id, lambda view: view["status"] in ("failed", "succeeded"))
        assert done["artifacts"][0]["lora_sha256"] and not done["preset_id"]
        directory = service._retention.root / f"website-{training_id}"
        recovery, = directory.glob("recovery-*.part")
        assert recovery.read_bytes() == b"epoch"
        if exit_code:
            with pytest.raises(ComfyFailure):
                client.portal.call(service.retry_retention, owner, training_id)
            assert not drive.files and not done["lora_sha256"]
        else:
            assert done["status"] == "succeeded" and len(drive.files) == 1
            local = service._loras.path(done["lora_sha256"])
            assert any(cmd[0] == "copyto" and cmd[1] == str(local) for cmd in drive.commands)


@pytest.mark.allow_subprocess
def test_status_script_emits_numbers_and_names_only(tmp_path: Path) -> None:
    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    (work / "out" / "x-000002.safetensors").write_bytes(b"12345")
    (work / "train.log").write_text(
        "caption: secret private caption text\nepoch 1/4\n"
        "steps:  10%|#   | 4/40 [00:10<01:30, avr_loss=0.153]\r"
        "steps:  12%|#   | 5/40 [00:11<01:29, avr_loss=0.149]\nepoch 2/4\n")
    (work / "exit_code").write_text("0\n")
    result = subprocess.run(["bash", "-s", "--", str(work)], input=scripts.TRAIN_STATUS,
                            capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == [
        "state=exited", "exit_code=0", "steps=5/40", "loss=0.149", "epoch=2",
        "file=5 x-000002.safetensors"]
    assert "secret" not in result.stdout
    missing = subprocess.run(["bash", "-s", "--", str(tmp_path / "none")],
                             input=scripts.TRAIN_STATUS, capture_output=True, text=True)
    assert missing.stdout == "state=missing\n"


def test_clean_png_strips_metadata() -> None:
    from PIL.PngImagePlugin import PngInfo

    from novelai_api.comfy.training import clean_png

    info = PngInfo()
    info.add_text("parameters", "private prompt")
    output = io.BytesIO()
    Image.new("RGBA", (3, 2), (1, 2, 3, 4)).save(output, "PNG", pnginfo=info)
    cleaned = clean_png(output.getvalue(), False)
    assert b"private prompt" not in cleaned
    with Image.open(io.BytesIO(cleaned)) as image:
        assert image.mode == "RGB" and image.size == (3, 2) and not image.text
