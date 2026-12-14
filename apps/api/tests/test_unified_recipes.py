"""End-to-end tests for unified prompt recipes across dataset, NovelAI Studio and ComfyUI."""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from test_comfy_runs import make_client, wait_run
from test_comfy_scene_runs import SceneComfy, SceneConnector, ready_server
from test_comfy_servers import private_key  # noqa: F401
from test_generations import NATIVE_INPUT, ORIGIN, PNG, login

from novelai_api.app import create_app
from novelai_api.comfy.scene import (
    ANIMA_CHECKPOINT,
    ANIMA_CLIP,
    ANIMA_STYLE_LORA,
    ANIMA_VAE,
    ComfyScene,
    ComfySceneRepaint,
    ComfySceneSampler,
    ComfySceneStyle,
)
from novelai_api.config import Settings
from novelai_api.db import Database
from novelai_api.generations import GeneratedImage, GenerationRequest
from novelai_api.recipe_adapter import (
    convert_edits_for_comfy,
    convert_prompt_for_comfy,
    convert_tag_for_comfy,
    default_comfy_weight_policy,
    shape_canvas_for_tier,
)
from novelai_api.recipe_engine import DatasetRecipe, partition_group, sample
from novelai_api.recipe_templates import basic_template, character_drawing_template


def _synthetic_recipe() -> DatasetRecipe:
    return DatasetRecipe.model_validate({
        "version": 1,
        "regions": [
            {"id": "person", "label": "人物"},
            {"id": "upper", "label": "上身", "parent": "person"},
            {"id": "lower", "label": "下身", "parent": "person"},
        ],
        "states": {"age": "年龄", "fantasy": "异形"},
        "draw_order": ["subject", "fantasy", "hair-color", "framing", "outfit", "scene"],
        "prompt_order": ["subject", "fantasy", "hair-color", "framing", "outfit", "scene"],
        "partitions": [
            {
                "id": "subject", "label": "主体", "group": "identity",
                "options": [
                    {"id": "adult", "label": "成人", "tags": "1girl, solo", "weight": 1,
                     "effects": {"set": {"age": "adult"}}},
                ],
            },
            {
                "id": "fantasy", "label": "异形", "group": "identity",
                "options": [
                    {"id": "none", "label": "普通", "tags": "", "weight": 1000, "none": True,
                     "effects": {"set": {"fantasy": "ordinary"}}},
                    {"id": "elf", "label": "长耳", "tags": "pointed ears", "weight": 0.0001,
                     "effects": {"set": {"fantasy": "elf"}}},
                ],
            },
            {
                "id": "hair-color", "label": "发色", "group": "identity",
                "options": [
                    {"id": "black", "label": "黑发", "tags": "3::black hair::", "weight": 1,
                     "effects": {"style_remove": ["blonde hair"]}},
                ],
            },
            {
                "id": "framing", "label": "景别", "group": "pose",
                "options": [
                    {"id": "full", "label": "全身", "tags": "full body", "weight": 1,
                     "size": "portrait"},
                ],
            },
            {
                "id": "outfit", "label": "服装", "group": "outfit",
                "when": {"state": "age", "in": ["adult"]},
                "options": [
                    {"id": "dress", "label": "连衣裙", "tags": "white dress", "weight": 1,
                     "effects": {"style_add": ["gentle smile"], "negative_add": ["blurry"]}},
                ],
            },
            {
                "id": "scene", "label": "背景", "group": "scene",
                "options": [
                    {"id": "park", "label": "公园", "tags": "park, outdoors", "weight": 1},
                ],
            },
        ],
        "rules": [
            {
                "id": "ordinary-features", "label": "普通外貌去掉尖耳",
                "when": {"state": "fantasy", "in": ["ordinary"]},
                "effects": {"remove_tags": ["pointed ears"], "style_remove": ["pointed ears"]},
            },
        ],
    })


def test_segments_and_omit_groups_preserve_state_and_strip_identity() -> None:
    recipe = _synthetic_recipe()
    # Default call remains byte-identical without segments field.
    plain = sample(recipe, 1, 7)
    assert "segments" not in plain.items[0].model_dump()
    assert "black hair" in plain.items[0].prompt
    assert "pointed ears" in plain.items[0].style_edits["remove"]
    assert "blonde hair" in plain.items[0].style_edits["remove"]

    # With omit_groups={"identity"}, age=adult state still unlocks outfit,
    # while identity tags, hair-color style_remove and fantasy-only cleanup rule are omitted.
    kept = sample(recipe, 1, 7, include_segments=True, omit_groups={"identity"})
    item = kept.items[0]
    assert item.prompt == "full body, white dress, park, outdoors"
    assert item.shape == "portrait"
    assert item.segments == {
        "framing": ["full body"],
        "outfit": ["white dress"],
        "scene": ["park", "outdoors"],
    }
    assert item.style_edits == {"add": ["gentle smile"], "remove": []}
    assert item.negative_edits is not None and item.negative_edits.add == ["blurry"]
    assert all(d["partition"] not in {"subject", "fantasy", "hair-color"} for d in item.draws)


def test_character_drawing_template_valid_and_free_of_identity() -> None:
    recipe = character_drawing_template()
    assert all(partition_group(part) != "identity" for part in recipe.partitions)
    res = sample(recipe, 25, 123, include_segments=True)
    assert res.stats.produced == 25
    assert res.stats.warnings == []
    assert all(item.segments for item in res.items)
    # Basic template keeps default group classification via fallback.
    basic = basic_template()
    assert partition_group(next(p for p in basic.partitions if p.id == "hair-color")) == "identity"
    assert partition_group(next(p for p in basic.partitions if p.id == "scene")) == "scene"


def test_recipe_adapter_weight_conversion_and_shapes() -> None:
    assert default_comfy_weight_policy(ANIMA_CHECKPOINT) == "strip"
    assert default_comfy_weight_policy("noobai_vpred.safetensors") == "soft_sd"

    assert convert_tag_for_comfy("6::blunt bangs::", "strip") == "blunt bangs"
    assert convert_tag_for_comfy("-2::bad hands::", "strip") == ""
    assert convert_tag_for_comfy("6::blunt bangs::", "soft_sd") == "(blunt bangs:1.3)"
    assert convert_tag_for_comfy("2::watercolor (medium)::", "soft_sd") == (
        r"(watercolor \(medium\):1.2)"
    )
    assert convert_tag_for_comfy("0.5::soft shadow::", "soft_sd") == "(soft shadow:0.88)"
    assert convert_tag_for_comfy("watercolor (medium)", "soft_sd") == "watercolor (medium)"
    assert convert_tag_for_comfy("3::face focus::", "preserve") == "3::face focus::"

    prompt = convert_prompt_for_comfy("1girl, 3::face focus::, -1::hat::, smile", "soft_sd")
    assert prompt == "1girl, (face focus:1.28), smile"
    edits = convert_edits_for_comfy(
        {"add": ["3::gentle smile::"], "remove": ["blurry"]}, "strip",
    )
    assert edits is not None and edits.add == ["gentle smile"] and edits.remove == ["blurry"]

    assert shape_canvas_for_tier(1024, 1024, "portrait") == (832, 1216)
    assert shape_canvas_for_tier(1024, 1024, "landscape") == (1216, 832)
    assert shape_canvas_for_tier(512, 768, "square") == (640, 640)
    assert shape_canvas_for_tier(1536, 1024, "portrait") == (1024, 1536)


def test_studio_random_run_lifecycle_isolation_and_continuation(tmp_path: Path) -> None:
    database = Database(tmp_path / "studio.sqlite3")
    database.migrate()
    seen: list[GenerationRequest] = []

    class FakeProvider:
        def generate(self, request: GenerationRequest) -> list[GeneratedImage]:
            seen.append(request)
            return [
                GeneratedImage(data=PNG, mime_type="image/png")
                for _ in range(request.sample_count)
            ]

    settings = Settings(database.path, ORIGIN["Origin"])
    app = create_app(settings, database, image_provider=FakeProvider())
    with TestClient(app, base_url=settings.public_origin) as client:
        login(client, database, "studio-owner")

        # Built-in character-drawing template endpoint works.
        tpl = client.get("/api/dataset-recipes/templates/character-drawing")
        assert tpl.status_code == 200
        assert all(p["id"] != "hair-color" for p in tpl.json()["partitions"])

        # Sample endpoint honors include_segments and omit_groups.
        recipe_json = _synthetic_recipe().model_dump(mode="json")
        sampled = client.post(
            "/api/dataset-recipes/sample",
            headers=ORIGIN,
            json={"recipe": recipe_json, "n": 2, "seed": 9,
                  "include_segments": True, "omit_groups": ["identity"]},
        )
        assert sampled.status_code == 200
        assert sampled.json()["items"][0]["segments"]["scene"] == ["park", "outdoors"]

        run_id = str(uuid.uuid4())
        snapshot_id = str(uuid.uuid4())
        recipe_id = str(uuid.uuid4())
        payload = {
            "id": run_id,
            "name": "午后随机抽卡",
            "parameters": {
                **NATIVE_INPUT,
                "style_prompt": "watercolor, blurry_tag",
                "negative_prompt": "lowres",
                "seed": None,
            },
            "recipe_snapshots": [{
                "id": snapshot_id,
                "recipe_id": recipe_id,
                "name": "测试配方",
                "recipe": recipe_json,
            }],
            "items": [
                {
                    "id": "s-1",
                    "prompt": "park, outdoors",
                    "characters": [{"prompt": "silver hair, white dress", "x": 0.5, "y": 0.5}],
                    "width": 832,
                    "height": 1216,
                    "draws": [{"partition": "outfit", "option": "dress", "label": "连衣裙"}],
                    "style_edits": {"add": ["gentle smile"], "remove": ["blurry_tag"]},
                    "negative_edits": {"add": ["bad hands"], "remove": []},
                    "recipe": {"id": recipe_id, "name": "测试配方", "snapshot_id": snapshot_id},
                },
                {
                    "id": "s-2",
                    "prompt": "cafe, indoors",
                    "characters": [{"prompt": "silver hair, casual jacket", "x": 0.5, "y": 0.5}],
                    "width": 1216,
                    "height": 832,
                    "draws": [{"partition": "scene", "option": "park", "label": "公园"}],
                    "recipe": {"id": recipe_id, "name": "测试配方", "snapshot_id": snapshot_id},
                },
            ],
        }
        created = client.post("/api/studio-random-runs", headers=ORIGIN, json=payload)
        assert created.status_code == 202, created.text
        assert created.json()["kind"] == "studio_random"
        # Idempotent retry succeeds; conflicting body returns 409.
        retry = client.post("/api/studio-random-runs", headers=ORIGIN, json=payload)
        assert retry.status_code == 202 and retry.json()["id"] == run_id
        conflict = client.post(
            "/api/studio-random-runs", headers=ORIGIN,
            json={**payload, "items": payload["items"][:1]},
        )
        assert conflict.status_code == 409

        deadline = time.time() + 10
        while time.time() < deadline:
            state = client.get(f"/api/style-experiment-runs/{run_id}").json()
            if state["status"] == "completed":
                break
            time.sleep(0.05)
        assert state["status"] == "completed"
        assert len(seen) == 2
        assert seen[0].positive_prompt == "park, outdoors"
        assert seen[0].character_prompts[0].prompt == "silver hair, white dress"
        assert seen[0].style_prompt == "watercolor, gentle smile"
        assert seen[0].negative_prompt == "lowres, bad hands"
        assert (seen[0].width, seen[0].height) == (832, 1216)
        assert (seen[1].width, seen[1].height) == (1216, 832)

        # Default /api/style-experiments hides studio_random so training sets stay clean.
        default_exps = client.get("/api/style-experiments").json()
        assert default_exps["items"] == []
        # Explicit ?kind=studio_random lists it, and detail returns snapshots & draws.
        studio_exps = client.get("/api/style-experiments?kind=studio_random").json()
        assert len(studio_exps["items"]) == 1
        assert studio_exps["items"][0]["kind"] == "studio_random"
        assert studio_exps["items"][0]["name"] == "午后随机抽卡"
        detail = client.get(f"/api/style-experiments/{run_id}?limit=20").json()
        assert len(detail["recipe_snapshots"]) == 1
        assert len(detail["items"]) == 2
        assert detail["items"][0]["parameters"]["experiment"]["studio_item"]["id"] == "s-1"


class AnimaSceneComfy(SceneComfy):
    def __init__(self):
        super().__init__()
        self.classes |= {"UNETLoader", "CLIPLoader", "VAELoader"}
        self.models["diffusion_models"] = [ANIMA_CHECKPOINT]
        self.models["text_encoders"] = [ANIMA_CLIP]
        self.models["vae"] = [ANIMA_VAE]
        self.models["loras"].append(ANIMA_STYLE_LORA)

    def object_info(self, class_type):
        info = super().object_info(class_type)
        extra = {
            "UNETLoader": ("unet_name", "diffusion_models"),
            "CLIPLoader": ("clip_name", "text_encoders"),
            "VAELoader": ("vae_name", "vae"),
        }
        if class_type in extra and info:
            name, folder = extra[class_type]
            info[class_type]["input"]["required"][name] = [list(self.models[folder])]
        return info


def test_comfy_scene_multi_variant_random_run(tmp_path: Path, private_key: Path) -> None:  # noqa: F811
    database = Database(tmp_path / "state" / "novelai.sqlite3")
    database.migrate()
    comfy = AnimaSceneComfy()
    connector = SceneConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "comfy-owner")
        server_id = ready_server(client, database, connector, private_key)

        base_scene = ComfyScene(
            sampler=ComfySceneSampler(
                checkpoint=ANIMA_CHECKPOINT, steps=20, cfg=4.5, name="er_sde", scheduler="simple",
            ),
            style=ComfySceneStyle(lora=ANIMA_STYLE_LORA, strength=1.0, trigger="aoqistyle"),
            base_prompt="default scene",
            negative="worst quality",
            repaint=ComfySceneRepaint(mode="off"),
            figures=[],
            count=1,
        ).model_dump(mode="json")

        # Validation: canvas mismatch on figure_prompts count fails 422.
        bad = client.post("/api/comfy/scene-runs", headers=ORIGIN, json={
            "id": str(uuid.uuid4()),
            "server_id": server_id,
            "name": "非法变体",
            "scene": base_scene,
            "variants": [{"figure_prompts": ["extra figure prompt"]}],
        })
        assert bad.status_code == 422

        run_id = str(uuid.uuid4())
        recipe_id = str(uuid.uuid4())
        snapshot_id = str(uuid.uuid4())
        payload = {
            "id": run_id,
            "server_id": server_id,
            "name": "Anima 随机场景批跑",
            "scene": base_scene,
            "recipe_snapshots": [{
                "id": snapshot_id,
                "recipe_id": recipe_id,
                "name": "场景配方",
                "recipe": _synthetic_recipe().model_dump(mode="json"),
            }],
            "variants": [
                {
                    "base_prompt": "sunset beach, waves",
                    "negative": "worst quality, snow",
                    "canvas": {"w": 832, "h": 1216},
                    "draws": [{"partition": "scene", "option": "park", "label": "海滩"}],
                    "recipe": {"id": recipe_id, "name": "场景配方", "snapshot_id": snapshot_id},
                },
                {
                    "base_prompt": "night forest, fireflies",
                    "negative": "worst quality, sunlight",
                    "canvas": {"w": 1216, "h": 832},
                    "draws": [{"partition": "scene", "option": "park", "label": "夜林"}],
                    "recipe": {"id": recipe_id, "name": "场景配方", "snapshot_id": snapshot_id},
                },
            ],
        }
        created = client.post("/api/comfy/scene-runs", headers=ORIGIN, json=payload)
        assert created.status_code == 202, created.text
        assert created.json()["count"] == 2
        assert created.json()["has_variants"] is True

        # Idempotent retry returns the same run; modified variants return 409.
        retry = client.post("/api/comfy/scene-runs", headers=ORIGIN, json=payload)
        assert retry.status_code == 202 and retry.json()["id"] == run_id
        conflict = client.post(
            "/api/comfy/scene-runs", headers=ORIGIN,
            json={**payload, "variants": payload["variants"][:1]},
        )
        assert conflict.status_code == 409

        done = wait_run(client, run_id)
        assert done["status"] == "completed"
        assert done["succeeded_count"] == 2
        assert len(comfy.submitted) == 2

        # Verify each ordinal compiled with its own distinct prompt, negative and canvas size!
        g1 = comfy.submitted[0][1]
        g2 = comfy.submitted[1][1]
        assert "sunset beach, waves" in g1["6"]["inputs"]["text"]
        assert "snow" in g1["7"]["inputs"]["text"]
        assert (g1["5"]["inputs"]["width"], g1["5"]["inputs"]["height"]) == (832, 1216)

        assert "night forest, fireflies" in g2["6"]["inputs"]["text"]
        assert "sunlight" in g2["7"]["inputs"]["text"]
        assert (g2["5"]["inputs"]["width"], g2["5"]["inputs"]["height"]) == (1216, 832)

        # Detail returns per-item override, draws, recipe and run-level recipe_snapshots.
        detail = client.get(f"/api/comfy/runs/{run_id}").json()
        assert detail["has_variants"] is True
        assert len(detail["recipe_snapshots"]) == 1
        assert detail["items"][0]["override"]["base_prompt"] == "sunset beach, waves"
        assert detail["items"][0]["draws"][0]["label"] == "海滩"
        assert detail["items"][1]["override"]["canvas"] == {"h": 832, "line_width": None, "w": 1216}


def test_fine_grained_camera_and_expression_group_omission() -> None:
    recipe = basic_template()
    # Omitting camera drops framing/direction/elevation/roll AND clears item.shape.
    no_camera = sample(
        recipe, 12, 99,
        include_segments=True,
        omit_groups={"identity", "camera"},
    )
    assert len(no_camera.items) > 0
    for item in no_camera.items:
        assert item.shape is None
        assert item.segments is not None
        for part_id in ("subject", "hairstyle", "framing", "direction", "elevation", "roll"):
            assert part_id not in item.segments

    # Outfit + expression only: skips identity, camera, pose, scene cleanly.
    outfit_expr = sample(
        recipe, 12, 99,
        include_segments=True,
        omit_groups={"identity", "camera", "pose", "scene", "other"},
    )
    assert len(outfit_expr.items) > 0
    allowed = {
        part.id for part in recipe.partitions
        if partition_group(part)
        in {"outfit", "expression"}
    }
    for item in outfit_expr.items:
        assert item.segments is not None
        for part_id in item.segments:
            if part_id != "-rule":
                assert part_id in allowed
