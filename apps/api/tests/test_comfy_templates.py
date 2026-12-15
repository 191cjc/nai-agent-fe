"""Workflow templates: API-format validation, binding detection, revisions, rendering."""

import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support.db import clone_migrated_db
from test_generations import login

from novelai_api.app import create_app
from novelai_api.comfy.servers import ComfyFailure
from novelai_api.comfy.templates import (
    ComfyBoundValue,
    coerce_value,
    detect_bindings,
    render,
    requirements,
)
from novelai_api.config import Settings
from novelai_api.db import Database

ORIGIN = {"Origin": "https://testserver"}

# Synthetic copy of ComfyUI's default text-to-image graph in API format.
TXT2IMG = {
    "3": {"class_type": "KSampler", "inputs": {
        "seed": 156680208700286, "steps": 28, "cfg": 5.5, "sampler_name": "euler_ancestral",
        "scheduler": "normal", "denoise": 1.0, "model": ["10", 0], "positive": ["6", 0],
        "negative": ["7", 0], "latent_image": ["5", 0]}},
    "4": {"class_type": "CheckpointLoaderSimple",
          "inputs": {"ckpt_name": "NoobAI-XL-v1.1.safetensors"}},
    "5": {"class_type": "EmptyLatentImage",
          "inputs": {"width": 832, "height": 1216, "batch_size": 1}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "1girl, solo", "clip": ["10", 1]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "worst quality", "clip": ["10", 1]}},
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
    "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "nai", "images": ["8", 0]}},
    "10": {"class_type": "LoraLoader", "inputs": {
        "lora_name": "style.safetensors", "strength_model": 0.8, "strength_clip": 1.0,
        "model": ["4", 0], "clip": ["4", 1]}},
    "11": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": "4x.pth"}},
}
UI_FORMAT = {"last_node_id": 9, "nodes": [{"id": 3, "type": "KSampler"}], "links": [],
             "version": 0.4}


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


def test_detects_editable_inputs_and_requirements() -> None:
    bindings = detect_bindings(TXT2IMG)
    assert [(b.key, b.node_id, b.input, b.kind, b.default) for b in bindings] == [
        ("positive", "6", "text", "text", "1girl, solo"),
        ("negative", "7", "text", "text", "worst quality"),
        ("seed", "3", "seed", "int", 156680208700286),
        ("steps", "3", "steps", "int", 28),
        ("cfg", "3", "cfg", "float", 5.5),
        ("sampler", "3", "sampler_name", "string", "euler_ancestral"),
        ("scheduler", "3", "scheduler", "string", "normal"),
        ("denoise", "3", "denoise", "float", 1.0),
        ("checkpoint", "4", "ckpt_name", "string", "NoobAI-XL-v1.1.safetensors"),
        ("width", "5", "width", "int", 832),
        ("height", "5", "height", "int", 1216),
        ("batch_size", "5", "batch_size", "int", 1),
        ("lora", "10", "lora_name", "string", "style.safetensors"),
        ("lora_strength", "10", "strength_model", "float", 0.8),
    ]
    assert bindings[0].label == "正向提示词"
    two = copy.deepcopy(TXT2IMG)
    two["12"] = copy.deepcopy(two["3"])
    two["13"] = {"class_type": "CLIPTextEncode", "inputs": {"text": "x", "clip": ["10", 1]}}
    two["12"]["inputs"]["positive"] = ["13", 0]
    keys = [binding.key for binding in detect_bindings(two)]
    assert "positive_2" in keys and "seed_2" in keys and keys.count("negative") == 1

    classes, models = requirements(TXT2IMG)
    assert "KSampler" in classes and "SaveImage" in classes
    assert models == [("checkpoints", "NoobAI-XL-v1.1.safetensors"),
                      ("loras", "style.safetensors"), ("upscale_models", "4x.pth")]


def test_value_coercion_and_render_do_not_mutate_template() -> None:
    by_key = {binding.key: binding for binding in detect_bindings(TXT2IMG)}
    assert coerce_value(by_key["seed"], 2**64 - 1) == 2**64 - 1
    assert coerce_value(by_key["steps"], 30.0) == 30
    assert coerce_value(by_key["cfg"], 7) == 7.0
    for key, value in (("seed", -1), ("seed", 2**64), ("steps", 0), ("steps", 1.5),
                       ("width", 99999), ("cfg", float("nan")), ("cfg", True),
                       ("positive", 3), ("positive", "x" * 20_001), ("positive", "a\x00")):
        with pytest.raises(ComfyFailure):
            coerce_value(by_key[key], value)
    original = copy.deepcopy(TXT2IMG)
    rendered = render(TXT2IMG, list(by_key.values()), {"positive": "new", "seed": 7})
    assert rendered["6"]["inputs"]["text"] == "new" and rendered["3"]["inputs"]["seed"] == 7
    assert TXT2IMG == original
    assert isinstance(by_key["positive"], ComfyBoundValue)


def test_template_api_formats_revisions_and_isolation(database: Database) -> None:
    app = create_app(Settings(database.path, "https://testserver"), database)
    with TestClient(app, base_url="https://testserver") as client:
        login(client, database, "alice")
        analyzed = client.post("/api/comfy/templates/analyze", headers=ORIGIN,
                               json={"workflow": TXT2IMG}).json()
        assert analyzed["node_count"] == 9 and analyzed["output_nodes"] == ["9"]
        assert analyzed["warnings"] == []

        ui = client.post("/api/comfy/templates/analyze", headers=ORIGIN,
                         json={"workflow": UI_FORMAT})
        assert ui.status_code == 422 and ui.json()["code"] == "comfy_workflow_ui_format"
        assert "Export (API)" in ui.json()["message"]
        for bad in ({}, {"1": {"inputs": {}}}, {"1": {"class_type": "X", "inputs": []}},
                    {"1": {"class_type": "X", "inputs": {"a": ["missing", 0]}}}):
            response = client.post("/api/comfy/templates", headers=ORIGIN,
                                   json={"name": "bad", "workflow": bad})
            assert response.status_code == 422, bad
            assert response.json()["code"] in ("comfy_workflow_invalid", "validation_error")
        no_output = {"1": {"class_type": "CLIPTextEncode", "inputs": {"text": "x"}}}
        assert client.post("/api/comfy/templates/analyze", headers=ORIGIN, json={
            "workflow": no_output}).json()["warnings"][0].startswith("No SaveImage")

        created = client.post("/api/comfy/templates", headers=ORIGIN,
                              json={"name": "NoobAI 文生图", "workflow": TXT2IMG})
        assert created.status_code == 201
        template = created.json()
        assert template["revision"] == 1 and len(template["bindings"]) == 14
        assert client.post("/api/comfy/templates", headers=ORIGIN, json={
            "name": "NoobAI 文生图", "workflow": TXT2IMG}).status_code == 409
        url = f"/api/comfy/templates/{template['id']}"

        renamed = client.put(url, headers=ORIGIN, json={"name": "renamed"}).json()
        assert renamed["revision"] == 1 and renamed["name"] == "renamed"
        custom = [{"key": "prompt", "label": "提示词", "role": "positive", "kind": "text",
                   "node_id": "6", "input": "text"},
                  {"key": "prefix", "label": "文件名", "kind": "string", "node_id": "9",
                   "input": "filename_prefix"}]
        revised = client.put(url, headers=ORIGIN,
                             json={"name": "renamed", "bindings": custom}).json()
        assert revised["revision"] == 2 and [b["key"] for b in revised["bindings"]] == [
            "prompt", "prefix"]
        assert revised["bindings"][1]["default"] == "nai"
        for bad in (
            [{**custom[0], "node_id": "99"}],
            [{**custom[0], "input": "clip"}],  # link, not a literal
            [{**custom[0], "kind": "int"}],
            [custom[0], {**custom[1], "key": "prompt"}],
            [custom[0], {**custom[0], "key": "other"}],
            [{**custom[0], "key": "Bad-Key"}],
        ):
            response = client.put(url, headers=ORIGIN, json={"name": "renamed", "bindings": bad})
            assert response.status_code == 422, bad
        changed = copy.deepcopy(TXT2IMG)
        changed["5"]["inputs"]["width"] = 1024
        third = client.put(url, headers=ORIGIN, json={"name": "renamed", "workflow": changed})
        assert third.json()["revision"] == 3 and len(third.json()["bindings"]) == 14
        old = client.get(f"{url}?revision=2").json()
        assert old["revision"] == 2 and old["current_revision"] == 3
        assert old["workflow"]["5"]["inputs"]["width"] == 832
        assert [r["revision"] for r in client.get(f"{url}/revisions").json()["items"]] == [3, 2, 1]
        assert client.get(f"{url}?revision=9").status_code == 404
        listed = client.get("/api/comfy/templates").json()["items"]
        assert [(t["name"], t["current_revision"], t["binding_count"]) for t in listed] == [
            ("renamed", 3, 14)]

        bob = TestClient(app, base_url="https://testserver")
        login(bob, database, "bob")
        assert bob.get(url).status_code == 404
        assert bob.get("/api/comfy/templates").json() == {"items": []}
        assert bob.delete(url, headers=ORIGIN).status_code == 404
        assert client.delete(url, headers=ORIGIN).status_code == 204
        with database.connect() as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM comfy_template_revisions").fetchone()[0] == 0


def test_regional_prompts_are_bound_with_titles_and_polarity() -> None:
    wf = copy.deepcopy(TXT2IMG)
    wf["30"] = {"class_type": "CLIPTextEncode", "_meta": {"title": "左侧角色"},
                "inputs": {"text": "aoqiheilong", "clip": ["10", 1]}}
    wf["31"] = {"class_type": "CLIPTextEncode",
                "inputs": {"text": "aoqibailong", "clip": ["10", 1]}}
    wf["32"] = {"class_type": "ConditioningCombine",
                "inputs": {"conditioning_1": ["30", 0], "conditioning_2": ["31", 0]}}
    wf["33"] = {"class_type": "CLIPTextEncode", "_meta": {"title": "额外负向"},
                "inputs": {"text": "bad", "clip": ["10", 1]}}
    wf["34"] = {"class_type": "ConditioningCombine",
                "inputs": {"conditioning_1": ["7", 0], "conditioning_2": ["33", 0]}}
    wf["3"]["inputs"]["positive"] = ["32", 0]
    wf["3"]["inputs"]["negative"] = ["34", 0]
    text = [(b.key, b.label, b.node_id) for b in detect_bindings(wf) if b.kind == "text"]
    assert text == [
        ("positive", "正向提示词", "6"), ("negative", "负向提示词", "7"),
        ("positive_2", "左侧角色", "30"), ("positive_3", "正向提示词 3", "31"),
        ("negative_2", "额外负向", "33"),
    ]


def test_custom_titles_name_sampler_and_lora_fields() -> None:
    wf = copy.deepcopy(TXT2IMG)
    wf["3"]["_meta"] = {"title": "第一遍"}
    wf["10"]["_meta"] = {"title": "角色 LoRA"}
    wf["4"]["_meta"] = {"title": "Load Checkpoint"}
    labels = {b.key: b.label for b in detect_bindings(wf)}
    assert labels["denoise"] == "第一遍 · 降噪强度" and labels["seed"] == "第一遍 · 种子"
    assert labels["lora"] == "角色 LoRA · LoRA" and labels["checkpoint"] == "模型"
