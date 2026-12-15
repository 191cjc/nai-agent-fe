"""Character/pose presets and scene runs end to end against an in-memory fake ComfyUI."""

import hashlib
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support.db import clone_migrated_db
from test_comfy_runs import (
    ORIGIN,
    ComfyConnector,
    ComfySession,
    FakeComfy,
    _json,
    make_client,
    png,
    wait_run,
)
from test_comfy_servers import host_key, private_key  # noqa: F401
from test_generations import login

from novelai_api.comfy.keys import KeyStore, key_root
from novelai_api.comfy.presets import builtin_poses
from novelai_api.comfy.scene import ComfyScene, ComfySceneCanvas, render_pose
from novelai_api.comfy.ssh import CommandResult, HttpResult
from novelai_api.db import Database

SCENE_CLASSES = {
    "CheckpointLoaderSimple", "LoraLoader", "LoraLoaderModelOnly", "EmptyLatentImage",
    "CLIPTextEncode", "CLIPNegPip", "LatentToMaskBB", "AttentionCouplePPM", "ControlNetLoader",
    "LoadImage", "ControlNetApplyAdvanced", "KSampler", "VAEDecode", "VAEEncode",
    "ImageScaleBy", "SaveImage", "Canny", "UpscaleModelLoader", "ImageUpscaleWithModel",
}
DUO = next(pose for pose in builtin_poses() if pose.key == "close-duo-stand")


class SceneComfy(FakeComfy):
    def __init__(self):
        super().__init__()
        self.classes = set(SCENE_CLASSES)
        self.models["loras"] = ["aoqistyle.safetensors", "aoqiheilong_v2.safetensors",
                                "aoqibailong_v2.safetensors"]
        self.models["controlnet"] = ["noob_openpose_pre.safetensors",
                                     "noob_sdxl_controlnet_canny.fp16.safetensors"]
        self.models["upscale_models"] = ["4x-AnimeSharp.safetensors"]
        self.uploads = []
        self.events = []
        self.upload_status = 200

    def object_info(self, class_type):
        info = super().object_info(class_type)
        extra = {"LoraLoaderModelOnly": ("lora_name", "loras"),
                 "ControlNetLoader": ("control_net_name", "controlnet")}
        if class_type in extra and info:
            name, folder = extra[class_type]
            info[class_type]["input"]["required"][name] = [list(self.models[folder])]
        return info

    def _advance(self):
        super()._advance()
        for prompt_id, prompt in self.submitted:
            entry = self.history.get(prompt_id)
            if entry and "81" in prompt and "81" not in entry["outputs"]:
                name = f"first_{len(self.files):05}_.png"
                self.files[name] = png("white", (32, 48))
                entry["outputs"]["81"] = {"images": [{"filename": name, "subfolder": "",
                                                      "type": "output"}]}

    def request(self, method, path, json_body, params):
        if path == "/prompt":
            self.events.append("prompt")
        return super().request(method, path, json_body, params)


class SceneSession(ComfySession):
    async def comfy_http(self, method, path, *, json=None, params=None, files=None, data=None,
                         **kwargs):
        if path == "/upload/image":
            name, content, content_type = files["image"]
            self.comfy.uploads.append((name, content, content_type, dict(data)))
            self.comfy.events.append("upload")
            return HttpResult(self.comfy.upload_status, "application/json",
                              _json({"name": name, "subfolder": "", "type": "input"}))
        return await super().comfy_http(method, path, json=json, params=params, **kwargs)

    async def run(self, argv, *, timeout, stdin=None):
        """Records remote commands (scene runs should not start any)."""
        self.comfy.commands = [*getattr(self.comfy, "commands", []), list(argv)]
        return CommandResult(1, "", "unexpected command")


class SceneConnector(ComfyConnector):
    @asynccontextmanager
    async def session(self, target):
        self.sessions.append(target)
        yield SceneSession(self.comfy)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


def ready_server(client, database, connector, key_path) -> str:
    key = KeyStore(key_root(database.path)).import_key(key_path)
    connector.host_keys[("gpu.example.com", 22)] = host_key()
    server = client.post("/api/comfy/servers", headers=ORIGIN, json={
        "name": "gpu", "host": "gpu.example.com", "key_id": key.id}).json()
    client.post(f"/api/comfy/servers/{server['id']}/host-key/trust", headers=ORIGIN,
                json={"fingerprint": server["pending_host_key_fingerprint"]})
    return server["id"]


def duo_scene(presets: dict[str, dict], **overrides) -> dict:
    figures = []
    for figure, name in zip(DUO.figures, ("Heilong", "Bailong"), strict=True):
        figures.append({"joints": [list(j) if j else None for j in figure.joints],
                        "region": figure.region.model_dump(),
                        "character_preset": presets[name]["id"],
                        "prompt": f"1girl, {presets[name]['positive']}, {figure.action}"})
    return {"canvas": {"w": DUO.aspect_w, "h": DUO.aspect_h, "line_width": DUO.line_width},
            "base_prompt": DUO.base_prompt, "figures": figures, **overrides}


def test_character_presets_seed_once_crud_and_isolation(database: Database) -> None:
    with make_client(database, SceneConnector(SceneComfy())) as client:
        login(client, database, "alice")
        items = client.get("/api/comfy/character-presets").json()["items"]
        assert [(p["name"], p["trigger"], p["lora_name"], p["strength"]) for p in items] == [
            ("Heilong", "aoqiheilong", "aoqiheilong_v2.safetensors", 0.7),
            ("Bailong", "aoqibailong", "aoqibailong_v2.safetensors", 0.7),
            ("Miya", "aoqimiya", "aoqimiya_v2.safetensors", 0.7)]
        assert items[2]["positive"].startswith("mature female, blonde hair")
        assert client.get("/api/comfy/character-presets").json()["items"] == items
        assert client.delete(f"/api/comfy/character-presets/{items[2]['id']}",
                             headers=ORIGIN).status_code == 204
        assert len(client.get("/api/comfy/character-presets").json()["items"]) == 2

        body = {"name": "Nameless", "lora_name": None, "trigger": "", "positive": "red hair"}
        created = client.post("/api/comfy/character-presets", headers=ORIGIN, json=body)
        assert created.status_code == 201 and created.json()["strength"] == 0.7
        preset_id = created.json()["id"]
        assert client.post("/api/comfy/character-presets", headers=ORIGIN,
                           json=body).json()["code"] == "comfy_character_name_taken"
        for bad in ({**body, "lora_name": "../evil.safetensors"}, {**body, "name": ""},
                    {**body, "strength": 9}, {**body, "extra": 1}):
            assert client.post("/api/comfy/character-presets", headers=ORIGIN,
                               json={**bad, "name": bad["name"] or ""}).status_code == 422
        updated = client.put(f"/api/comfy/character-presets/{preset_id}", headers=ORIGIN,
                             json={**body, "name": "Renamed", "strength": 0.5})
        assert updated.json()["name"] == "Renamed" and updated.json()["strength"] == 0.5
        assert client.post("/api/comfy/character-presets", json=body).status_code == 403

        bob = TestClient(client.app, base_url="https://testserver")
        login(bob, database, "bob")
        assert len(bob.get("/api/comfy/character-presets").json()["items"]) == 3
        assert bob.get(f"/api/comfy/character-presets/{preset_id}").status_code == 404
        assert bob.delete(f"/api/comfy/character-presets/{preset_id}",
                          headers=ORIGIN).status_code == 404


def test_pose_presets_round_trip_exactly_and_builtins_are_read_only(database: Database) -> None:
    with make_client(database, SceneConnector(SceneComfy())) as client:
        login(client, database, "alice")
        listed = client.get("/api/comfy/pose-presets").json()["items"]
        assert len(listed) == 16 and all(item["builtin"] for item in listed)
        assert listed[0]["key"] == "single-stand" and listed[1]["key"] == "close-duo-stand"
        builtin = listed[1]
        assert client.put(f"/api/comfy/pose-presets/{builtin['id']}", headers=ORIGIN, json={
            "name": "x", "aspect_w": 1, "aspect_h": 1, "figures": builtin["figures"]}
        ).json()["code"] == "comfy_pose_builtin"
        assert client.delete(f"/api/comfy/pose-presets/{builtin['id']}",
                             headers=ORIGIN).json()["code"] == "comfy_pose_builtin"

        joints = [[0.123456789012345, 0.987654321098765]] * 17 + [None]
        body = {"name": "my pose", "aspect_w": 1216, "aspect_h": 832, "line_width": 0.0125,
                "base_prompt": "2girls", "figures": [
                    {"joints": joints, "region": None, "action": "waving"},
                    {"joints": builtin["figures"][1]["joints"],
                     "region": {"x": 0.5, "y": 0.0, "w": 0.5, "h": 1.0}, "action": ""}]}
        created = client.post("/api/comfy/pose-presets", headers=ORIGIN, json=body)
        assert created.status_code == 201
        pose = created.json()
        fetched = client.get(f"/api/comfy/pose-presets/{pose['id']}").json()
        assert fetched == pose and not pose["builtin"] and pose["key"] is None
        for field in ("aspect_w", "aspect_h", "line_width", "base_prompt", "figures"):
            assert fetched[field] == body[field]
        assert client.post("/api/comfy/pose-presets", headers=ORIGIN,
                           json=body).json()["code"] == "comfy_pose_name_taken"
        assert client.post("/api/comfy/pose-presets", headers=ORIGIN, json={
            **body, "name": "bad", "figures": [{"joints": joints[:5]}]}).status_code == 422
        renamed = client.put(f"/api/comfy/pose-presets/{pose['id']}", headers=ORIGIN,
                             json={**body, "name": "renamed"}).json()
        assert renamed["name"] == "renamed" and renamed["figures"] == body["figures"]
        bob = TestClient(client.app, base_url="https://testserver")
        login(bob, database, "bob")
        assert bob.get(f"/api/comfy/pose-presets/{pose['id']}").status_code == 404
        assert len(bob.get("/api/comfy/pose-presets").json()["items"]) == 16
        assert client.delete(f"/api/comfy/pose-presets/{pose['id']}",
                             headers=ORIGIN).status_code == 204
        assert client.get(f"/api/comfy/pose-presets/{pose['id']}").status_code == 404


def test_compile_preview_and_pose_image_endpoints(database: Database) -> None:
    with make_client(database, SceneConnector(SceneComfy())) as client:
        login(client, database, "alice")
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        scene = duo_scene(presets)
        compiled = client.post("/api/comfy/scenes/compile", headers=ORIGIN,
                               json={"scene": scene})
        assert compiled.status_code == 200, compiled.text
        body = compiled.json()
        assert body["graph"]["50"]["class_type"] == "AttentionCouplePPM"
        assert body["outputs"] == {"9": "final"} and body["warnings"] == []
        image = client.post("/api/comfy/scenes/pose-image", headers=ORIGIN,
                            json={"scene": scene})
        assert image.status_code == 200 and image.headers["content-type"] == "image/png"
        expected = render_pose(ComfySceneCanvas(**scene["canvas"]),
                               [f.joints for f in ComfyScene.model_validate(scene).figures])
        assert image.content == expected
        assert hashlib.sha256(image.content).hexdigest() == body["pose_png_sha256"]
        assert client.post("/api/comfy/scenes/compile", json={"scene": scene}).status_code == 403
        bob = TestClient(client.app, base_url="https://testserver")
        login(bob, database, "bob")
        foreign = bob.post("/api/comfy/scenes/compile", headers=ORIGIN, json={"scene": scene})
        assert foreign.status_code == 422 and foreign.json()["code"] == \
            "comfy_scene_preset_missing"


def test_scene_run_uploads_pose_seeds_first_pass_and_freezes_scene(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = SceneComfy()
    connector = SceneConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        scene = duo_scene(presets, keep_first_pass=True, count=2,
                          seeds={"mode": "increment", "value": 41})
        payload = {"id": str(uuid.uuid4()), "server_id": server_id, "name": "duo",
                   "scene": scene}
        created = client.post("/api/comfy/scene-runs", headers=ORIGIN, json=payload)
        assert created.status_code == 202, created.text
        run = created.json()
        assert run["source_kind"] == "scene" and run["template_id"] is None
        assert run["revision"] is None and run["template_name"] == "duo"
        assert client.post("/api/comfy/scene-runs", headers=ORIGIN,
                           json=payload).json()["id"] == run["id"]
        conflict = client.post("/api/comfy/scene-runs", headers=ORIGIN,
                               json={**payload, "name": "other"})
        assert conflict.status_code == 409 and conflict.json()["code"] == "comfy_run_conflict"

        # Later preset edits do not change the frozen run.
        heilong = presets["Heilong"]
        client.put(f"/api/comfy/character-presets/{heilong['id']}", headers=ORIGIN,
                   json={**{k: heilong[k] for k in ("name", "lora_name", "trigger", "strength",
                                                    "positive", "negative")},
                         "trigger": "changed"})

        run = wait_run(client, run["id"])
        assert run["status"] == "completed", run
        assert (run["succeeded_count"], run["image_count"]) == (2, 4)
        assert comfy.events[:2] == ["upload", "prompt"] and comfy.events.count("upload") == 1
        name, content, content_type, form = comfy.uploads[0]
        digest = hashlib.sha256(content).hexdigest()
        assert name == f"{digest}.png" and content_type == "image/png"
        assert form == {"overwrite": "true", "type": "input"}
        prompts = [prompt for _id, prompt in comfy.submitted]
        assert [p["3"]["inputs"]["seed"] for p in prompts] == [41, 42]
        assert [[p[k]["inputs"]["seed"] for k in ("88", "89", "90")] for p in prompts] == \
            [[42, 43, 44], [43, 44, 45]]
        assert all(p["141"]["inputs"]["image"] == name for p in prompts)
        assert prompts[0]["1101"]["inputs"]["text"].startswith("aoqiheilong, ")
        for item in run["items"]:
            assert [image["role"] for image in item["images"]] == ["final", "first_pass"]
        assert run["cover_image_id"] == run["items"][0]["images"][0]["id"]
        assert run["scene"] == ComfyScene.model_validate(scene).model_dump(mode="json")
        listed = client.get("/api/comfy/runs").json()["items"][0]
        assert listed["source_kind"] == "scene" and "scene" not in listed

        run_dir = database.path.parent / "comfy-images" / run["id"]
        assert (run_dir / ".pose.png").read_bytes() == content
        assert client.delete(f"/api/comfy/runs/{run['id']}", headers=ORIGIN).status_code == 204
        assert not run_dir.exists()

        bob = TestClient(client.app, base_url="https://testserver")
        login(bob, database, "bob")
        assert bob.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            **payload, "id": str(uuid.uuid4())}).status_code == 404


def test_scene_run_upload_failure_and_requirements_never_submit(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = SceneComfy()
    comfy.upload_status = 500
    connector = SceneConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}

        def submit(**overrides):
            response = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
                "id": str(uuid.uuid4()), "server_id": server_id,
                "scene": duo_scene(presets, **overrides)})
            assert response.status_code == 202, response.text
            return wait_run(client, response.json()["id"])

        failed = submit()
        assert failed["status"] == "failed" and failed["error_code"] == "comfy_pose_upload_failed"
        assert comfy.submitted == [] and failed["items"] == []

        comfy.upload_status = 200
        comfy.models["loras"].remove("aoqibailong_v2.safetensors")
        missing = submit()
        assert missing["error_code"] == "comfy_requirements_missing"
        assert "aoqibailong_v2.safetensors" in missing["error_message"]
        assert comfy.submitted == []

        comfy.models["loras"].append("aoqibailong_v2.safetensors")
        plain = submit(repaint={"mode": "off"}, seeds={"mode": "fixed", "value": 7})
        assert plain["status"] == "completed"
        assert [image["role"] for image in plain["items"][0]["images"]] == ["final"]
        assert comfy.submitted[-1][1]["3"]["inputs"]["seed"] == 7

        storage = client.app.state.comfy_runs.images
        storage._disk_free = lambda _path: 0
        refused_id = str(uuid.uuid4())
        refused = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            "id": refused_id, "server_id": server_id, "scene": duo_scene(presets)})
        assert refused.status_code == 503
        assert refused.json()["code"] == "result_storage_unavailable"
        assert client.get(f"/api/comfy/runs/{refused_id}").status_code == 404


def test_scene_draft_is_owner_scoped_with_optimistic_revisions(
    database: Database, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from novelai_api.comfy import drafts

    with make_client(database, SceneConnector(SceneComfy())) as client:
        assert client.get("/api/comfy/scene-draft").status_code == 401
        login(client, database, "alice")
        assert client.get("/api/comfy/scene-draft").json() == {
            "scene": None, "actions": [], "revision": 0, "updated_at": None}
        presets = {p["name"]: p for p in
                   client.get("/api/comfy/character-presets").json()["items"]}
        scene = duo_scene(presets, count=3)
        assert client.put("/api/comfy/scene-draft",
                          json={"scene": scene, "base_revision": 0}).status_code == 403
        first = client.put("/api/comfy/scene-draft", headers=ORIGIN,
                           json={"scene": scene, "actions": [" waving ", ""], "base_revision": 0})
        assert first.status_code == 200
        body = first.json()
        assert body["revision"] == 1 and body["updated_at"] > 0
        assert body["actions"] == [" waving ", ""]
        assert body["scene"] == ComfyScene.model_validate(scene).model_dump(mode="json")
        assert client.get("/api/comfy/scene-draft").json() == body

        # Another device saved meanwhile: a stale base revision gets the server draft back.
        second = client.put("/api/comfy/scene-draft", headers=ORIGIN,
                            json={"scene": {**scene, "count": 4}, "base_revision": 1})
        assert second.json()["revision"] == 2
        stale = client.put("/api/comfy/scene-draft", headers=ORIGIN,
                           json={"scene": {**scene, "count": 9}, "base_revision": 1})
        assert stale.status_code == 409
        assert stale.json()["code"] == "comfy_scene_draft_conflict"
        assert stale.json()["current"] == second.json()
        assert client.get("/api/comfy/scene-draft").json()["scene"]["count"] == 4
        overwrite = client.put("/api/comfy/scene-draft", headers=ORIGIN,
                               json={"scene": {**scene, "count": 9}, "base_revision": 2})
        assert overwrite.json()["revision"] == 3 and overwrite.json()["scene"]["count"] == 9

        # Same validation as runs; size bounded.
        for bad in ({"scene": {**scene, "count": 0}, "base_revision": 3},
                    {"scene": {**scene, "figures": [{"id": "x"}]}, "base_revision": 3},
                    {"scene": scene, "base_revision": -1},
                    {"scene": scene, "actions": ["a", "b", "c"], "base_revision": 3},
                    {"scene": scene, "actions": ["a\x00"], "base_revision": 3},
                    {"scene": scene, "base_revision": 3, "extra": 1}):
            assert client.put("/api/comfy/scene-draft", headers=ORIGIN,
                              json=bad).status_code == 422
        monkeypatch.setattr(drafts, "MAX_DRAFT_BYTES", 200)
        too_large = client.put("/api/comfy/scene-draft", headers=ORIGIN,
                               json={"scene": scene, "base_revision": 3})
        assert too_large.status_code == 413
        assert too_large.json()["code"] == "comfy_scene_draft_too_large"
        assert client.get("/api/comfy/scene-draft").json()["revision"] == 3
        monkeypatch.undo()

        bob = TestClient(client.app, base_url="https://testserver")
        login(bob, database, "bob")
        assert bob.get("/api/comfy/scene-draft").json()["revision"] == 0
        assert bob.put("/api/comfy/scene-draft", headers=ORIGIN,
                       json={"scene": {}, "base_revision": 0}).json()["revision"] == 1
        assert client.get("/api/comfy/scene-draft").json()["scene"]["count"] == 9


def test_schema23_migration_keeps_template_runs_and_backs_up(
    database: Database, tmp_path: Path,
) -> None:
    import sqlite3

    with sqlite3.connect(database.path) as connection:
        for table in ("comfy_run_item_plans", "review_tag_filters", "image_caption_tags",
                      "dataset_review_items", "dataset_review_requests",
                      "comfy_training_sets", "comfy_base_uploads",
                      "style_presets", "comfy_trainings", "comfy_character_presets",
                      "comfy_character_seeds", "comfy_pose_presets", "comfy_scene_drafts"):
            connection.execute(f"DROP TABLE {table}")
        for column in ("recipe_snapshots_json", "source_kind", "scene_json",
                       "compiled_json", "pose_png_sha256"):
            connection.execute(f"ALTER TABLE comfy_runs DROP COLUMN {column}")
        connection.execute("ALTER TABLE comfy_images DROP COLUMN role")
        connection.execute("ALTER TABLE character_workflow_launches DROP COLUMN gemini_run_id")
        connection.execute("PRAGMA user_version = 22")
        connection.execute("INSERT INTO users (id, label, created_at) VALUES ('u', 'u', 1)")
        connection.execute(
            "INSERT INTO comfy_runs (id, user_id, server_name, template_id, template_name, "
            "revision, workflow_json, bindings_json, values_json, definition_json, count, "
            "seed_mode, status, created_at, updated_at) VALUES ('r', 'u', 's', 't', 'tn', 2, "
            "'{}', '[]', '{}', '{}', 1, 'fixed', 'completed', 1, 1)")
        connection.execute(
            "INSERT INTO comfy_images (id, user_id, run_id, ordinal, image_index, file_name, "
            "content_type, width, height, bytes, created_at) "
            "VALUES ('i', 'u', 'r', 1, 0, '1-0.png', 'image/png', 1, 1, 1, 1)")
    assert not database.check_ready()
    database.migrate()
    database.migrate()
    assert database.check_ready()
    with sqlite3.connect(database.path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 33
        assert connection.execute(
            "SELECT source_kind, scene_json, compiled_json, pose_png_sha256, template_id, "
            "revision FROM comfy_runs").fetchall() == [("template", None, None, None, "t", 2)]
        assert connection.execute("SELECT role FROM comfy_images").fetchall() == [("final",)]
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE comfy_runs SET source_kind = 'other'")
    snapshot = tmp_path / "backup.sqlite3"
    database.backup(snapshot)
    with sqlite3.connect(snapshot) as connection:
        assert connection.execute("SELECT COUNT(*) FROM comfy_pose_presets").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM comfy_scene_drafts").fetchone()[0] == 0


IMPACT = {"ToBasicPipe", "KSamplerAdvancedProvider", "RegionalPrompt", "CombineRegionalPrompts",
          "RegionalSampler"}


def test_novelai_base_scene_uploads_base_and_repaints_regionally(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = SceneComfy()
    comfy.classes |= IMPACT
    connector = SceneConnector(comfy)
    generation_id = str(uuid.uuid4())
    base_png = png("red", (512, 768))
    calls = []

    def reader(user_id, job_id, index):
        calls.append((job_id, index))
        return base_png if (job_id, index) == (generation_id, 1) else None

    with make_client(database, connector) as client:
        client.app.state.comfy_runs._base_reader = reader
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        scene = duo_scene(presets, canvas={"w": 512, "h": 768}, cross_negatives=True,
                          sampler={"name": "euler_ancestral"},
                          base={"generation_id": generation_id, "image_index": 1,
                                "denoise": 0.6, "upscale": 1.5, "upscale_denoise": 0.4},
                          seeds={"mode": "fixed", "value": 7})
        for figure in scene["figures"]:
            figure["region"] = None  # equal strips
        payload = {"id": str(uuid.uuid4()), "server_id": server_id, "name": "nai",
                   "scene": scene}
        bad_size = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            **payload, "scene": {**scene, "canvas": {"w": 512, "h": 512}}})
        assert bad_size.status_code == 422 and bad_size.json()["code"] == "comfy_scene_base_size"
        missing = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            **payload, "scene": {**scene, "base": {**scene["base"], "image_index": 0}}})
        assert missing.status_code == 404
        assert missing.json()["code"] == "comfy_scene_base_unavailable"
        preview = client.post("/api/comfy/scenes/compile", headers=ORIGIN, json={"scene": scene})
        assert preview.status_code == 200, preview.text
        assert any("euler" in text for text in preview.json()["warnings"])

        created = client.post("/api/comfy/scene-runs", headers=ORIGIN, json=payload)
        assert created.status_code == 202, created.text
        run = wait_run(client, created.json()["id"])
        assert run["status"] == "completed", run
        names = [name for name, *_rest in comfy.uploads]
        assert len(names) == 1 and names[0].startswith("base-")
        content = comfy.uploads[0][1]
        assert names[0] == f"base-{hashlib.sha256(content).hexdigest()}.png"
        prompt = comfy.submitted[0][1]
        assert prompt["20"] == {"class_type": "LoadImage", "_meta": {"title": "NovelAI 底图"},
                                "inputs": {"image": names[0]}}
        assert "5" not in prompt and "141" not in prompt  # no empty latent, no pose
        assert prompt["3"]["class_type"] == "RegionalSampler"
        assert prompt["3"]["inputs"]["denoise"] == 0.6 and prompt["3"]["inputs"]["seed"] == 7
        assert prompt["88"]["class_type"] == "RegionalSampler"
        assert prompt["88"]["inputs"]["denoise"] == 0.4 and prompt["88"]["inputs"]["seed"] == 8
        assert prompt["82"]["inputs"]["scale_by"] == 0.375  # after the 4x upscale model
        assert prompt["85"]["class_type"] == "ImageUpscaleWithModel"
        assert prompt["151"]["inputs"]["image"] == ["20", 0]  # structure lock on by default
        assert prompt["2000"]["inputs"]["positive"] == ["2002", 0]
        assert prompt["2103u"]["inputs"]["positive"] == ["2107u", 0]
        assert prompt["2001"]["inputs"]["sampler_name"] == "euler"
        masks = [(prompt[k]["inputs"]["x"], prompt[k]["inputs"]["w"]) for k in ("2105", "2115")]
        assert masks == [(0.0, 0.5), (0.5, 0.5)]
        assert prompt["2101"]["inputs"]["text"].startswith("aoqiheilong, ")
        assert prompt["1001"]["inputs"]["lora_name"] == "aoqiheilong_v2.safetensors"
        assert prompt["2103"]["inputs"]["model"] == ["1001", 0]
        # Conflict negatives go to the region's negative text (no NegPiP weights).
        assert ":-" not in prompt["2102"]["inputs"]["text"]
        assert "(white high heels:0.8)" in prompt["2102"]["inputs"]["text"]
        run_dir = database.path.parent / "comfy-images" / run["id"]
        assert (run_dir / ".base.png").read_bytes() == content
        assert not any("脸" in note for note in run["notes"])
        assert getattr(comfy, "commands", []) == []  # no face detection before the run


def test_scene_base_ignores_the_removed_face_split_setting() -> None:
    # Scenes saved before 2026-12-02 still carry regions = "faces" | "position".
    scene = ComfyScene.model_validate({"base": {"generation_id": str(uuid.uuid4()),
                                                "regions": "faces"}})
    assert "regions" not in scene.base.model_dump()


def test_brush_masks_are_stored_and_uploaded_with_the_base(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = SceneComfy()
    comfy.classes |= IMPACT | {"LoadImageMask"}
    connector = SceneConnector(comfy)
    generation_id = str(uuid.uuid4())
    with make_client(database, connector) as client:
        service = client.app.state.comfy_runs
        service._base_reader = lambda *_args: png("red", (512, 768))
        # Slow file writes: the supervisor (10 ms tick) sees the inserted run before its
        # base and masks exist; the worker must wait for them instead of failing the run.
        put = service.images.put

        def slow_put(*args):
            time.sleep(0.1)
            return put(*args)

        service.images.put = slow_put
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        scene = duo_scene(presets, canvas={"w": 512, "h": 768},
                          base={"generation_id": generation_id, "upscale": 1})
        cols, rows = 64, 96
        scene["figures"][0]["mask"] = f"0,{cols * rows // 3},{cols * rows - cols * rows // 3}"
        created = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            "id": str(uuid.uuid4()), "server_id": server_id, "scene": scene})
        assert created.status_code == 202, created.text
        run = wait_run(client, created.json()["id"])
        assert run["status"] == "completed", (run.get("error_code"), run.get("error_message"))
        names = [name for name, *_rest in comfy.uploads]
        assert names[0].startswith("base-") and len(names) == 3
        assert all(name.startswith("mask-") for name in names[1:])
        for name, content, *_rest in comfy.uploads[1:]:
            assert name == f"mask-{hashlib.sha256(content).hexdigest()}.png"
        prompt = comfy.submitted[0][1]
        assert {prompt["2300"]["inputs"]["image"], prompt["2301"]["inputs"]["image"]} == \
            set(names[1:])
        assert run["scene"]["figures"][0]["mask"] == scene["figures"][0]["mask"]


def test_refine_a_gallery_image_repaints_only_ticked_figures(
    database: Database, private_key: Path, monkeypatch,  # noqa: F811
) -> None:
    import test_comfy_runs

    original_png = test_comfy_runs.png
    # Gallery outputs at the canvas size so they can be refined.
    monkeypatch.setattr(test_comfy_runs, "png", lambda color, size=(512, 768):
                        original_png(color, (512, 768)))
    comfy = SceneComfy()
    comfy.classes |= IMPACT | {"SolidMask", "FeatherMask", "MaskComposite",
                               "ImageCompositeMasked"}
    connector = SceneConnector(comfy)
    generation_id = str(uuid.uuid4())

    with make_client(database, connector) as client:
        client.app.state.comfy_runs._base_reader = lambda *_: original_png("red", (512, 768))
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        scene = duo_scene(presets, canvas={"w": 512, "h": 768},
                          base={"generation_id": generation_id, "upscale": 1})
        first = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            "id": str(uuid.uuid4()), "server_id": server_id, "name": "v1", "scene": scene})
        assert first.status_code == 202, first.text
        source = wait_run(client, first.json()["id"])
        image = source["items"][0]["images"][0]
        stored = client.get(f"/api/comfy/images/{image['id']}").content

        refine = {**scene, "base": {"comfy_image_id": image["id"], "source_run_id": source["id"],
                                    "upscale": 1, "denoise": 0.45, "inpaint": True}}
        refine["figures"] = [{**scene["figures"][0], "repaint": False},
                             {**scene["figures"][1], "region": {"x": 0.5, "y": 0.25,
                                                                "w": 0.5, "h": 0.5}}]
        comfy.uploads.clear()
        created = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            "id": str(uuid.uuid4()), "server_id": server_id, "name": "v2", "scene": refine})
        assert created.status_code == 202, created.text
        run = wait_run(client, created.json()["id"])
        assert run["status"] == "completed", run
        assert run["scene"]["base"]["source_run_id"] == source["id"]
        assert comfy.uploads[0][1] == stored  # the gallery PNG is the new base
        prompt = comfy.submitted[-1][1]
        assert prompt["20"]["_meta"]["title"] == "精修底图"
        assert "1001" not in prompt and "1001c" not in prompt
        assert prompt["1002"]["class_type"] == "LoraLoaderModelOnly"
        assert prompt["1002c"]["class_type"] == "LoraLoader"
        assert prompt["3"]["class_type"] == "KSampler"  # one ticked figure: plain img2img
        assert prompt["3"]["inputs"]["denoise"] == 0.45
        placed = prompt["4012"]["inputs"]
        assert (placed["x"], placed["y"], placed["operation"]) == (256, 192, "add")
        assert prompt["4013"]["inputs"]["destination"] == ["20", 0]
        assert prompt["9"]["inputs"]["images"] == ["4013", 0]
        assert not any("脸" in note for note in run["notes"])

    # Another owner cannot refine alice's image.
    with make_client(database, connector) as client:
        login(client, database, "bob")
        other = ready_server(client, database, connector, private_key)
        stolen = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            "id": str(uuid.uuid4()), "server_id": other, "name": "x",
            "scene": {**refine, "figures": [{**refine["figures"][1], "character_preset": None}]}})
        assert stolen.status_code == 404
        assert stolen.json()["code"] == "comfy_scene_base_unavailable"
