"""Full-auto NovelAI base scenes: NovelAI draws the base, each image becomes a scene run."""

import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support.db import clone_migrated_db
from test_comfy_runs import ORIGIN, png, wait_run
from test_comfy_scene_runs import IMPACT, SceneComfy, SceneConnector, duo_scene, ready_server
from test_comfy_servers import host_key, private_key  # noqa: F401
from test_generations import FakeProvider, login

from novelai_api.app import create_app
from novelai_api.comfy import auto_base
from novelai_api.comfy.auto_base import sd_to_novelai
from novelai_api.config import Settings
from novelai_api.db import Database
from novelai_api.generations import GeneratedImage


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


def client_with(database: Database, connector, provider) -> TestClient:
    app = create_app(Settings(database.path, "https://testserver"), database,
                     comfy_connector=connector, image_provider=provider)
    runs = app.state.comfy_runs
    runs._poll, runs._tick, runs._backoff = 0.005, 0.01, (0.01, 0.02)
    return TestClient(app, base_url="https://testserver")


def wait_auto(client, chain_id):
    deadline = time.monotonic() + 5
    while True:
        items = {item["id"]: item for item in client.get("/api/comfy/scene-autos").json()["items"]}
        chain = items[chain_id]
        if chain["status"] in ("completed", "failed"):
            return chain
        assert time.monotonic() < deadline, chain
        time.sleep(0.02)


def test_sd_to_novelai_converts_weights_and_drops_triggers() -> None:
    assert sd_to_novelai("aoqisiling, (parted bangs:1.4), white hair, (x:1.0), {positions}",
                         {"aoqisiling"}) == "1.4::parted bangs::, white hair, x"


def test_full_auto_scene_generates_novelai_base_then_repaints(
    database: Database, private_key: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    monkeypatch.setattr(auto_base, "POLL_SECONDS", 0.01)
    comfy = SceneComfy()
    comfy.classes |= IMPACT
    connector = SceneConnector(comfy)
    provider = FakeProvider([GeneratedImage(png("red", (512, 768)), "image/png")] * 2)
    with client_with(database, connector, provider) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        scene = duo_scene(presets, canvas={"w": 512, "h": 768}, base_prompt="2girls, (smile:1.2)",
                          novelai={"model": "nai-diffusion-5-full", "style_prompt": "painterly",
                                   "sample_count": 2, "denoise": 0.6},
                          structure={"strength": 0.3})
        scene["figures"][0]["prompt"] = f"{presets['Heilong']['trigger']}, black hair, standing"
        body = {"id": str(uuid.uuid4()), "server_id": server_id, "name": "auto", "scene": scene}

        direct = client.post("/api/comfy/scene-runs", headers=ORIGIN, json=body)
        assert direct.status_code == 422 and direct.json()["code"] == "comfy_scene_auto_required"
        bad = client.post("/api/comfy/scene-autos", headers=ORIGIN, json={
            **body, "scene": {**scene, "canvas": {"w": 520, "h": 768}}})
        assert bad.status_code == 422 and bad.json()["code"] == "comfy_scene_auto_size"

        created = client.post("/api/comfy/scene-autos", headers=ORIGIN, json=body)
        assert created.status_code == 202, created.text
        assert created.json()["status"] == "generating"
        again = client.post("/api/comfy/scene-autos", headers=ORIGIN, json=body)
        assert again.json()["generation_id"] == created.json()["generation_id"]
        chain = wait_auto(client, body["id"])
        assert chain["status"] == "completed", chain
        assert len(chain["run_ids"]) == 2

        request = provider.calls[0]
        assert request.model == "nai-diffusion-5-full" and request.sample_count == 2
        assert request.positive_prompt == "2girls, 1.2::smile::"
        assert request.style_prompt == "painterly"
        first, second = request.character_prompts
        assert first.prompt == "black hair, standing"  # LoRA trigger removed
        assert first.x < second.x
        assert presets["Bailong"]["trigger"] not in second.prompt

        runs = [wait_run(client, run_id) for run_id in chain["run_ids"]]
        assert [run["status"] for run in runs] == ["completed", "completed"]
        assert [run["scene"]["base"]["image_index"] for run in runs] == [0, 1]
        assert runs[0]["scene"]["base"]["generation_id"] == chain["generation_id"]
        assert runs[0]["scene"]["base"]["denoise"] == 0.6
        assert runs[0]["scene"]["base"]["upscale_model"] == "4x-AnimeSharp.safetensors"
        # The structure lock carries over from the chain's scene into every repaint run.
        assert runs[0]["scene"]["structure"]["strength"] == 0.3
        graph = comfy.submitted[-1][1]
        assert graph["151"]["class_type"] == "Canny" and graph["2002"]["inputs"]["strength"] == 0.3
        assert [run["template_name"] for run in runs] == ["auto #1", "auto #2"]


def test_full_auto_scene_reports_a_novelai_failure(
    database: Database, private_key: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    monkeypatch.setattr(auto_base, "POLL_SECONDS", 0.01)
    comfy = SceneComfy()
    connector = SceneConnector(comfy)
    with client_with(database, connector, FakeProvider(failure="boom")) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        scene = duo_scene(presets, canvas={"w": 512, "h": 768}, novelai={})
        body = {"id": str(uuid.uuid4()), "server_id": server_id, "scene": scene}
        assert client.post("/api/comfy/scene-autos", headers=ORIGIN, json=body).status_code == 202
        chain = wait_auto(client, body["id"])
        assert chain["status"] == "failed" and chain["run_ids"] == []
        assert chain["error_message"] == "NovelAI 生成底图失败"
        assert comfy.submitted == []
        login(client, database, "bob")
        assert client.get("/api/comfy/scene-autos").json()["items"] == []


def test_full_auto_scene_with_anima_regional_and_seq_inpaint(
    database: Database, private_key: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    monkeypatch.setattr(auto_base, "POLL_SECONDS", 0.01)
    anima_classes = IMPACT | {
        "UNETLoader", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly",
        "ModelPatchLoader", "AnimaLLLiteApply", "Canny", "ImageInvert",
        "UpscaleModelLoader", "ImageUpscaleWithModel", "ImageScaleBy",
        "SolidMask", "MaskComposite", "FeatherMask", "SetLatentNoiseMask",
        "ImageCompositeMasked", "GetImageSize", "MaskToImage", "ImageScale", "ImageToMask",
    }
    class AnimaSceneComfy(SceneComfy):
        def __init__(self):
            super().__init__()
            self.classes |= anima_classes
            self.models["loras"] += [
                "aoqistyle_anima_1208.safetensors",
                "hl_anima_combobody.safetensors",
                "bl_anima_combobody.safetensors",
            ]
            self.models["diffusion_models"] = ["anima-base-v1.0.safetensors"]
            self.models["text_encoders"] = ["qwen_3_06b_base.safetensors"]
            self.models["vae"] = ["qwen_image_vae.safetensors"]
            self.models["model_patches"] = [
                "anima-lllite-any-test-like-v2.safetensors",
                "anima-lllite-inpainting-v2.safetensors",
            ]

        def object_info(self, class_type):
            info = super().object_info(class_type)
            extra = {
                "UNETLoader": ("unet_name", "diffusion_models"),
                "CLIPLoader": ("clip_name", "text_encoders"),
                "VAELoader": ("vae_name", "vae"),
                "ModelPatchLoader": ("name", "model_patches"),
            }
            if class_type in extra and info:
                name, folder = extra[class_type]
                info[class_type]["input"]["required"][name] = [list(self.models[folder])]
            return info

    comfy = AnimaSceneComfy()
    connector = SceneConnector(comfy)
    provider = FakeProvider([GeneratedImage(png("blue", (1216, 832)), "image/png")])
    with client_with(database, connector, provider) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        # Bind Anima LoRAs to the two starter presets (same shared feature tags).
        for pname, anima_file in (("Heilong", "hl_anima_combobody.safetensors"),
                                  ("Bailong", "bl_anima_combobody.safetensors")):
            p = presets[pname]
            upd = client.put(f"/api/comfy/character-presets/{p['id']}", headers=ORIGIN, json={
                "name": p["name"], "lora_name": p["lora_name"], "strength": p["strength"],
                "anima_lora_name": anima_file, "anima_strength": 1.0,
                "trigger": p["trigger"], "positive": p["positive"], "negative": p["negative"],
            })
            assert upd.status_code == 200, upd.text

        for mode in ("regional", "seq_inpaint"):
            scene = duo_scene(
                presets,
                canvas={"w": 1216, "h": 832},
                sampler={"checkpoint": "anima-base-v1.0.safetensors", "steps": 32,
                         "cfg": 4.5, "name": "er_sde", "scheduler": "simple"},
                style={"lora": "aoqistyle_anima_1208.safetensors", "strength": 1.0,
                       "trigger": "aoqistyle"},
                structure={"enabled": True, "passes": "both",
                           "model": "anima-lllite-any-test-like-v2.safetensors",
                           "strength": 0.28, "end": 0.45,
                           "upscale_strength": 0.45, "upscale_end": 0.65,
                           "low": 0.17, "high": 0.45},
                novelai={"model": "nai-diffusion-5-full", "sample_count": 1,
                         "denoise": 0.50, "upscale": 1.5, "upscale_denoise": 0.35,
                         "repaint_mode": mode},
            )
            body = {"id": str(uuid.uuid4()), "server_id": server_id,
                    "name": f"anima-{mode}", "scene": scene}
            created = client.post("/api/comfy/scene-autos", headers=ORIGIN, json=body)
            assert created.status_code == 202, created.text
            chain = wait_auto(client, body["id"])
            assert chain["status"] == "completed", chain
            run = wait_run(client, chain["run_ids"][0])
            assert run["status"] == "completed", run
            assert run["scene"]["base"]["repaint_mode"] == mode
            graph = comfy.submitted[-1][1]
            classes = {node["class_type"] for node in graph.values()}
            assert {"UNETLoader", "CLIPLoader", "VAELoader", "AnimaLLLiteApply"} <= classes
            assert not (classes & {"LatentToMaskBB", "AttentionCouplePPM", "CLIPNegPip"})
            if mode == "seq_inpaint":
                assert {"SetLatentNoiseMask", "ImageCompositeMasked"} <= classes
            else:
                assert "RegionalSampler" in classes
