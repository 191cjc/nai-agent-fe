"""Durable ComfyUI runs against an in-memory fake ComfyUI; synthetic images only."""

import asyncio
import copy
import io
import json
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from support.db import clone_migrated_db
from test_comfy_provision import ProvisionConnector
from test_comfy_servers import host_key, private_key  # noqa: F401
from test_comfy_templates import TXT2IMG
from test_generations import login

from novelai_api.app import create_app
from novelai_api.comfy import scripts
from novelai_api.comfy.keys import KeyStore, key_root
from novelai_api.comfy.ssh import CommandResult, HttpResult, RemoteError
from novelai_api.config import Settings
from novelai_api.db import Database

ORIGIN = {"Origin": "https://testserver"}


def png(color: str, size=(64, 96)) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, color).save(output, format="PNG")
    return output.getvalue()


class FakeComfy:
    """Minimal ComfyUI HTTP behaviour: queue, history, outputs and object_info."""

    def __init__(self):
        self.models = {"checkpoints": ["NoobAI-XL-v1.1.safetensors"],
                       "loras": ["style.safetensors"], "upscale_models": ["4x.pth"]}
        self.classes = {node["class_type"] for node in TXT2IMG.values()}
        self.submitted = []  # (prompt_id, prompt)
        self.pending: list[str] = []
        self.running: str | None = None
        self.history: dict[str, dict] = {}
        self.files: dict[str, bytes] = {}
        self.polls_to_finish = 1
        self.polls = 0
        self.reject_next = None
        self.error_next = False
        self.drop = 0  # number of upcoming requests that fail at the transport level
        self.hold = False  # keep the current prompt executing
        self.interrupts = []
        self.deleted = []
        self.ignore_prompt_id = False

    def object_info(self, class_type):
        if class_type not in self.classes:
            return {}
        names = {"CheckpointLoaderSimple": ("ckpt_name", "checkpoints"),
                 "LoraLoader": ("lora_name", "loras"),
                 "UpscaleModelLoader": ("model_name", "upscale_models")}
        required = {}
        if class_type in names:
            name, folder = names[class_type]
            required[name] = [list(self.models[folder])]
        return {class_type: {"input": {"required": required}}}

    def _advance(self):
        if self.running is None and self.pending:
            self.running = self.pending.pop(0)
            self.polls = 0
        if self.running is not None and not self.hold:
            self.polls += 1
            if self.polls >= self.polls_to_finish:
                prompt_id, self.running = self.running, None
                prompt = dict(self.submitted)[prompt_id]
                if self.error_next:
                    self.error_next = False
                    self.history[prompt_id] = {"status": {"status_str": "error", "messages": [
                        ["execution_error", {"node_type": "KSampler",
                                             "exception_message": "CUDA out of memory"}]]},
                        "outputs": {}}
                    return
                batch = prompt.get("5", {}).get("inputs", {}).get("batch_size", 1)
                images = []
                for index in range(batch):
                    name = f"nai_{len(self.files):05}_.png"
                    self.files[name] = png(("red", "green", "blue")[index % 3])
                    images.append({"filename": name, "subfolder": "", "type": "output"})
                self.history[prompt_id] = {"status": {"status_str": "success"},
                                           "outputs": {"9": {"images": images}}}

    def request(self, method, path, json_body, params):
        if self.drop:
            self.drop -= 1
            raise RemoteError("comfy_unreachable", "ComfyUI is not reachable", retryable=True)
        if path.startswith("/object_info/"):
            return 200, self.object_info(path.removeprefix("/object_info/"))
        if path == "/prompt" and method == "POST":
            if self.reject_next:
                body, self.reject_next = self.reject_next, None
                return 400, body
            prompt_id = str(uuid.uuid4()) if self.ignore_prompt_id else json_body["prompt_id"]
            self.submitted.append((prompt_id, copy.deepcopy(json_body["prompt"])))
            self.pending.append(prompt_id)
            return 200, {"prompt_id": prompt_id, "number": len(self.submitted),
                         "node_errors": {}}
        if path.startswith("/history/"):
            self._advance()
            prompt_id = path.removeprefix("/history/")
            return 200, {prompt_id: self.history[prompt_id]} if prompt_id in self.history else {}
        if path == "/queue" and method == "GET":
            running = [[0, self.running, {}, {}, []]] if self.running else []
            pending = [[index + 1, prompt_id, {}, {}, []]
                       for index, prompt_id in enumerate(self.pending)]
            return 200, {"queue_running": running, "queue_pending": pending}
        if path == "/queue" and method == "POST":
            for prompt_id in json_body.get("delete", []):
                self.deleted.append(prompt_id)
                if prompt_id in self.pending:
                    self.pending.remove(prompt_id)
            return 200, {}
        if path == "/interrupt":
            self.interrupts.append(json_body.get("prompt_id"))
            self.running = None
            return 200, {}
        if path == "/view":
            data = self.files.get(params["filename"])
            return (200, data) if data is not None else (404, {})
        if path == "/system_stats":
            return 200, {}
        return 404, {}


class ComfySession:
    def __init__(self, comfy: FakeComfy):
        self.comfy = comfy

    async def run(self, argv, *, timeout, stdin=None):
        """Only the automatic ComfyUI start uses commands in run tests."""
        self.comfy.commands = [*getattr(self.comfy, "commands", []), (list(argv), stdin)]
        return CommandResult(0, "[start] ComfyUI started", "")

    async def comfy_http(self, method, path, *, json=None, params=None, **_kwargs):
        status, body = self.comfy.request(method, path, json, params or {})
        if isinstance(body, bytes):
            return HttpResult(status, "image/png", body)
        return HttpResult(status, "application/json", _json(body))


def _json(body) -> bytes:
    return json.dumps(body).encode()


class ComfyConnector(ProvisionConnector):
    def __init__(self, comfy: FakeComfy):
        super().__init__()
        self.comfy = comfy
        self.refuse = 0

    @asynccontextmanager
    async def session(self, target):
        self.sessions.append(target)
        if self.refuse:
            self.refuse -= 1
            raise RemoteError("ssh_unreachable", "SSH connection failed", retryable=True)
        yield ComfySession(self.comfy)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


def make_client(database: Database, connector) -> TestClient:
    app = create_app(Settings(database.path, "https://testserver"), database,
                     comfy_connector=connector)
    runs = app.state.comfy_runs
    runs._poll = 0.005
    runs._tick = 0.01
    runs._backoff = (0.01, 0.02)
    return TestClient(app, base_url="https://testserver")


def setup(client, database, connector, private_key, *, name="gpu"):  # noqa: F811
    key = KeyStore(key_root(database.path)).import_key(private_key)
    connector.host_keys[(f"{name}.example.com", 22)] = host_key()
    server = client.post("/api/comfy/servers", headers=ORIGIN, json={
        "name": name, "host": f"{name}.example.com", "key_id": key.id}).json()
    client.post(f"/api/comfy/servers/{server['id']}/host-key/trust", headers=ORIGIN,
                json={"fingerprint": server["pending_host_key_fingerprint"]})
    template = client.post("/api/comfy/templates", headers=ORIGIN,
                           json={"name": f"t-{name}", "workflow": TXT2IMG}).json()
    return server["id"], template["id"]


def wait_run(client, run_id, done=lambda run: run["status"] not in ("running", "stopping")):
    deadline = time.monotonic() + 5
    while not done(run := client.get(f"/api/comfy/runs/{run_id}").json()):
        assert time.monotonic() < deadline, run
        time.sleep(0.01)
    return run


def submit(client, server_id, template_id, **body):
    payload = {"id": str(uuid.uuid4()), "server_id": server_id, "template_id": template_id,
               **body}
    response = client.post("/api/comfy/runs", headers=ORIGIN, json=payload)
    assert response.status_code == 202, response.text
    return response.json()


def test_run_renders_edited_prompts_downloads_images_and_serves_them(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = FakeComfy()
    connector = ComfyConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        server_id, template_id = setup(client, database, connector, private_key)
        run = submit(client, server_id, template_id, count=3, seed_mode="increment",
                     values={"positive": "1girl, black hair", "seed": 2**64 - 2,
                             "batch_size": 2})
        assert run["status"] == "running" and run["base_seed"] == str(2**64 - 2)
        run = wait_run(client, run["id"])
        assert run["status"] == "completed", run
        assert (run["succeeded_count"], run["failed_count"], run["image_count"]) == (3, 0, 6)
        prompts = [prompt for _id, prompt in comfy.submitted]
        assert [p["6"]["inputs"]["text"] for p in prompts] == ["1girl, black hair"] * 3
        assert [p["3"]["inputs"]["seed"] for p in prompts] == [2**64 - 2, 2**64 - 1, 0]
        assert [item["seed"] for item in run["items"]] == [str(2**64 - 2), str(2**64 - 1), "0"]
        assert TXT2IMG["6"]["inputs"]["text"] == "1girl, solo"
        images = [image for item in run["items"] for image in item["images"]]
        assert len(images) == 6 and run["cover_image_id"] == images[0]["id"]
        first = client.get(images[0]["url"])
        assert first.status_code == 200 and first.headers["content-type"] == "image/png"
        assert first.content == comfy.files["nai_00000_.png"]
        assert first.headers["cache-control"] == "no-store"
        thumb = client.get(images[0]["thumbnail_url"])
        assert thumb.status_code == 200 and thumb.content[8:12] == b"WEBP"
        page = client.get("/api/comfy/runs").json()
        assert [item["id"] for item in page["items"]] == [run["id"]]
        assert page["items"][0]["template_name"] == "t-gpu" and page["next_offset"] is None

        assert client.delete(images[0]["url"], headers=ORIGIN).status_code == 204
        assert client.get(images[0]["url"]).status_code == 404
        assert client.get(f"/api/comfy/runs/{run['id']}").json()["image_count"] == 5
        run_dir = database.path.parent / "comfy-images" / run["id"]
        assert run_dir.is_dir() and (run_dir.stat().st_mode & 0o777) == 0o700
        assert client.delete(f"/api/comfy/runs/{run['id']}", headers=ORIGIN).status_code == 204
        assert not run_dir.exists()
        assert client.get(images[1]["url"]).status_code == 404


def test_missing_library_lora_synced_before_submission(database, private_key, monkeypatch):  # noqa: F811
    from novelai_api.comfy.loras import LoraLibrary, lora_root

    comfy = FakeComfy()
    comfy.models["loras"].clear()
    connector = ComfyConnector(comfy)
    weights = database.path.parent / "style.safetensors"
    weights.write_bytes(b"synthetic weights")
    item = LoraLibrary(lora_root(database.path)).import_file(weights)
    uploads = []

    async def put_file(self, local, remote):
        assert Path(local).read_bytes() == weights.read_bytes()
        uploads.append(remote)

    async def stream(self, argv, *, timeout, on_line, stdin):
        if stdin == scripts.LORA_CHECK:
            return 10
        assert stdin == scripts.LORA_FINALIZE and argv[-2] == item.sha256
        comfy.models["loras"].append(item.file_name)
        return 0

    monkeypatch.setattr(ComfySession, "put_file", put_file, raising=False)
    monkeypatch.setattr(ComfySession, "stream", stream, raising=False)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        server_id, template_id = setup(client, database, connector, private_key)
        with database.connect() as connection:
            connection.execute("UPDATE comfy_servers SET install_dir = ? WHERE id = ?",
                               ("/gpu", server_id))
        for _ in range(2):
            run = wait_run(client, submit(client, server_id, template_id)["id"])
            assert run["status"] == "completed"
        assert uploads == ["/gpu/ComfyUI/models/loras/style.safetensors.part"]


def test_missing_models_rejections_errors_and_failure_continuation(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = FakeComfy()
    connector = ComfyConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        server_id, template_id = setup(client, database, connector, private_key)
        check = client.post(f"/api/comfy/servers/{server_id}/check", headers=ORIGIN, json={
            "template_id": template_id, "values": {"checkpoint": "missing.safetensors"}})
        assert check.json() == {"ready": False, "missing_nodes": [],
                                "missing_models": ["模型 missing.safetensors"]}
        assert client.post(f"/api/comfy/servers/{server_id}/check", headers=ORIGIN, json={
            "template_id": template_id}).json()["ready"] is True

        missing = wait_run(client, submit(client, server_id, template_id, count=2, values={
            "checkpoint": "missing.safetensors"})["id"])
        assert missing["status"] == "failed"
        assert missing["error_code"] == "comfy_requirements_missing"
        assert "missing.safetensors" in missing["error_message"] and comfy.submitted == []

        comfy.reject_next = {"error": {"message": "Prompt outputs failed validation"},
                             "node_errors": {"4": {"errors": [{"message": "Value not in list",
                                                               "details": "ckpt_name"}]}}}
        comfy.error_next = False
        run = submit(client, server_id, template_id, count=3)
        comfy.error_next = True  # the first accepted prompt fails while executing
        run = wait_run(client, run["id"])
        assert run["status"] == "completed"
        statuses = [(item["status"], item["error_code"]) for item in run["items"]]
        assert statuses == [("failed", "comfy_prompt_rejected"),
                            ("failed", "comfy_execution_failed"), ("succeeded", None)]
        assert "Value not in list" in run["items"][0]["error_message"]
        assert "CUDA out of memory" in run["items"][1]["error_message"]
        assert (run["succeeded_count"], run["failed_count"]) == (1, 2)

        bad = client.post("/api/comfy/runs", headers=ORIGIN, json={
            "id": str(uuid.uuid4()), "server_id": server_id, "template_id": template_id,
            "values": {"unknown": 1}})
        assert bad.status_code == 422 and bad.json()["code"] == "comfy_value_invalid"
        assert client.post("/api/comfy/runs", headers=ORIGIN, json={
            "id": str(uuid.uuid4()), "server_id": server_id, "template_id": template_id,
            "values": {"steps": 0}}).status_code == 422


def test_stop_interrupts_queue_order_idempotency_and_isolation(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = FakeComfy()
    comfy.hold = True
    connector = ComfyConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        server_id, template_id = setup(client, database, connector, private_key)
        payload = {"id": str(uuid.uuid4()), "server_id": server_id,
                   "template_id": template_id, "count": 5}
        first = client.post("/api/comfy/runs", headers=ORIGIN, json=payload).json()
        assert client.post("/api/comfy/runs", headers=ORIGIN, json=payload).json()["id"] == \
            first["id"]
        conflict = client.post("/api/comfy/runs", headers=ORIGIN, json={**payload, "count": 4})
        assert conflict.status_code == 409 and conflict.json()["code"] == "comfy_run_conflict"
        second = submit(client, server_id, template_id, count=1)
        executing = wait_run(client, first["id"], lambda run: run["phase"] == "executing")
        assert executing["remote_queue_position"] == 0
        assert client.get(f"/api/comfy/runs/{second['id']}").json()["queue_position"] == 1
        assert client.delete(f"/api/comfy/servers/{server_id}", headers=ORIGIN).json()[
            "code"] == "comfy_server_busy"
        assert client.delete(f"/api/comfy/runs/{first['id']}", headers=ORIGIN).status_code == 409

        bob = TestClient(client.app, base_url="https://testserver")
        login(bob, database, "bob")
        assert bob.get(f"/api/comfy/runs/{first['id']}").status_code == 404
        assert bob.post(f"/api/comfy/runs/{first['id']}/stop", headers=ORIGIN).status_code == 404
        assert bob.get("/api/comfy/runs").json()["items"] == []
        foreign = bob.post("/api/comfy/runs", headers=ORIGIN, json={
            **payload, "id": str(uuid.uuid4())})
        assert foreign.status_code == 404
        assert client.post(f"/api/comfy/runs/{first['id']}/stop").status_code == 403

        stopped = client.post(f"/api/comfy/runs/{first['id']}/stop", headers=ORIGIN)
        assert stopped.status_code == 200
        stopped = wait_run(client, first["id"])
        assert stopped["status"] == "stopped" and comfy.interrupts == [comfy.submitted[0][0]]
        assert [item["status"] for item in stopped["items"]] == ["stopped"]
        comfy.hold = False
        finished = wait_run(client, second["id"])
        assert finished["status"] == "completed" and len(comfy.submitted) == 2
        # A waiting run stops immediately without remote work.
        comfy.hold = True
        blocker = submit(client, server_id, template_id, count=1)
        waiting = submit(client, server_id, template_id, count=2)
        wait_run(client, blocker["id"], lambda run: run["phase"] == "executing")
        assert client.post(f"/api/comfy/runs/{waiting['id']}/stop", headers=ORIGIN).json()[
            "status"] == "stopped"
        client.post(f"/api/comfy/runs/{blocker['id']}/stop", headers=ORIGIN)
        wait_run(client, blocker["id"])
        assert len(comfy.submitted) == 3


def test_restart_recovery_and_lost_connection_never_resubmit(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = FakeComfy()
    comfy.hold = True
    connector = ComfyConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        cookies = dict(client.cookies)
        server_id, template_id = setup(client, database, connector, private_key)
        run = submit(client, server_id, template_id, count=3)
        wait_run(client, run["id"], lambda run: run["phase"] == "executing")
    # API stopped mid-item; the remote finishes the prompt while we are down.
    assert len(comfy.submitted) == 1
    comfy.hold = False
    comfy._advance()
    with database.connect(write=True) as connection:
        # Simulate a crash between claim and submit for an item the host never saw.
        connection.execute("UPDATE comfy_runs SET next_ordinal = 3 WHERE id = ?", (run["id"],))
        connection.execute(
            "INSERT INTO comfy_run_items (run_id, ordinal, status, seed, prompt_id, client_id, "
            "started_at) VALUES (?, 2, 'submitting', '1', ?, ?, ?)",
            (run["id"], str(uuid.uuid4()), str(uuid.uuid4()), int(time.time())),
        )
    connector.refuse = 2  # host briefly unreachable after restart
    with make_client(database, connector) as client:
        client.cookies.update(cookies)
        paused = wait_run(client, run["id"], lambda run: run["server_error"] is not None)
        assert paused["server_error"] == "ssh_unreachable" and paused["status"] == "running"
        done = wait_run(client, run["id"])
        assert done["status"] == "completed", done
        assert [item["status"] for item in done["items"]] == [
            "succeeded", "outcome_unknown", "succeeded"]
        assert done["server_error"] is None
        assert len(comfy.submitted) == 2  # item 1 collected, item 2 never resubmitted
        assert done["image_count"] == 2

        # Transport loss while polling: reconnect, keep the same prompt, collect once.
        comfy.hold = True
        again = submit(client, server_id, template_id, count=1)
        wait_run(client, again["id"], lambda run: run["phase"] == "executing")
        comfy.drop = 2
        comfy.hold = False
        again = wait_run(client, again["id"])
        assert again["status"] == "completed" and again["image_count"] == 1
        assert len(comfy.submitted) == 3
        # SSH worked but ComfyUI did not answer: the lane started it once (START script).
        starts = [argv for argv, stdin in comfy.commands if stdin == scripts.START]
        assert starts and starts[0][:3] == ["bash", "-s", "--"] and starts[0][4] == "8188"


def test_engine_ignoring_client_prompt_id_is_adopted(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = FakeComfy()
    comfy.ignore_prompt_id = True
    connector = ComfyConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        server_id, template_id = setup(client, database, connector, private_key)
        run = wait_run(client, submit(client, server_id, template_id, count=2)["id"])
        assert run["status"] == "completed" and run["image_count"] == 2


def test_storage_refusal_fails_item_without_retry(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = FakeComfy()
    connector = ComfyConnector(comfy)
    with make_client(database, connector) as client:
        client.app.state.comfy_runs.images._disk_free = lambda _path: 0
        login(client, database, "alice")
        server_id, template_id = setup(client, database, connector, private_key)
        run = wait_run(client, submit(client, server_id, template_id, count=2)["id"])
        assert [item["error_code"] for item in run["items"]] == [
            "result_storage_unavailable"] * 2
        assert len(comfy.submitted) == 2 and run["image_count"] == 0


def test_shutdown_cancels_workers(database: Database) -> None:
    async def scenario():
        app = create_app(Settings(database.path, "https://testserver"), database,
                         comfy_connector=ComfyConnector(FakeComfy()))
        runs = app.state.comfy_runs
        runs.start()
        await asyncio.sleep(0)
        await runs.stop()
        assert runs._supervisor.cancelled() or runs._supervisor.done()

    asyncio.run(scenario())


def test_backup_includes_comfy_metadata_but_no_image_bytes(
    database: Database, private_key: Path, tmp_path: Path,  # noqa: F811
) -> None:
    import sqlite3

    comfy = FakeComfy()
    connector = ComfyConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        server_id, template_id = setup(client, database, connector, private_key)
        wait_run(client, submit(client, server_id, template_id, count=1)["id"])
    snapshot = tmp_path / "backup.sqlite3"
    database.backup(snapshot)
    with sqlite3.connect(snapshot) as connection:
        counts = {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                  for table in ("comfy_servers", "comfy_templates", "comfy_template_revisions",
                                "comfy_runs", "comfy_run_items", "comfy_images")}
        blobs = connection.execute(
            "SELECT COUNT(*) FROM comfy_images WHERE typeof(file_name) != 'text'").fetchone()[0]
    assert counts == {"comfy_servers": 1, "comfy_templates": 1, "comfy_template_revisions": 1,
                      "comfy_runs": 1, "comfy_run_items": 1, "comfy_images": 1}
    assert blobs == 0
    assert b"\x89PNG" not in snapshot.read_bytes()


def test_check_requirements_reports_a_missing_face_detector_model() -> None:
    from novelai_api.comfy.runs import check_requirements

    class Session:
        async def comfy_http(self, method, path, **_kwargs):
            class_type = path.rsplit("/", 1)[1]
            choices = {"UltralyticsDetectorProvider": ["bbox/hand_yolov8s.pt"]}
            body = {class_type: {"input": {"required": {
                "model_name": [choices[class_type]]}}}} if class_type in choices else {}
            return HttpResult(200, "application/json", json.dumps(body).encode())

    graph = {"300": {"class_type": "UltralyticsDetectorProvider",
                     "inputs": {"model_name": "bbox/face_yolov8m.pt"}},
             "301": {"class_type": "BboxDetectorSEGS", "inputs": {"bbox_detector": ["300", 0]}}}
    result = asyncio.run(check_requirements(Session(), graph))
    assert result.missing_models == ["模型 bbox/face_yolov8m.pt"]
    assert result.missing_nodes == ["节点 BboxDetectorSEGS"]


def test_check_requirements_reports_a_missing_canny_controlnet() -> None:
    from novelai_api.comfy.runs import check_requirements
    from novelai_api.comfy.scene import DEFAULT_CANNY_CONTROLNET

    class Session:
        async def comfy_http(self, method, path, **_kwargs):
            class_type = path.rsplit("/", 1)[1]
            body = {class_type: {"input": {"required": {
                "control_net_name": [["noob_openpose_pre.safetensors"]]}}}} \
                if class_type == "ControlNetLoader" else {}
            return HttpResult(200, "application/json", json.dumps(body).encode())

    graph = {"150": {"class_type": "ControlNetLoader",
                     "inputs": {"control_net_name": DEFAULT_CANNY_CONTROLNET}}}
    result = asyncio.run(check_requirements(Session(), graph))
    assert result.missing_models == [f"模型 {DEFAULT_CANNY_CONTROLNET}"]


def test_check_requirements_reports_a_missing_hand_detector_model() -> None:
    from novelai_api.comfy.runs import check_requirements

    class Session:
        async def comfy_http(self, method, path, **_kwargs):
            class_type = path.rsplit("/", 1)[1]
            body = {class_type: {"input": {"required": {
                "model_name": [["bbox/face_yolov8m.pt"]]}}}} \
                if class_type == "UltralyticsDetectorProvider" else {}
            return HttpResult(200, "application/json", json.dumps(body).encode())

    graph = {"302": {"class_type": "UltralyticsDetectorProvider",
                     "inputs": {"model_name": "bbox/hand_yolov8s.pt"}}}
    result = asyncio.run(check_requirements(Session(), graph))
    assert result.missing_models == ["模型 bbox/hand_yolov8s.pt"]
