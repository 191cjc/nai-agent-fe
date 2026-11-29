"""Style presets: per (target, model) lists, settings validated per target."""

from pathlib import Path

import pytest
from test_comfy_provision import ProvisionConnector, client_for
from test_generations import ORIGIN, login

from novelai_api.db import Database


@pytest.fixture
def database(tmp_path: Path) -> Database:
    instance = Database(tmp_path / "state" / "novelai.sqlite3")
    instance.migrate()
    return instance


NAI = {"name": "厚涂", "target": "novelai", "model": "nai-diffusion-5-full",
       "settings": {"kind": "novelai", "style_prompt": "painterly, shiny skin",
                    "negative_prompt": "lowres", "steps": 28, "cfg_scale": 5.5,
                    "sampler": "k_euler_ancestral", "quality": True}}
COMFY = {"name": "aoqi", "target": "comfy", "model": "NoobAI-XL-v1.1.safetensors",
         "settings": {"kind": "comfy", "lora": "aoqistyle_v3b.safetensors", "strength": 0.9,
                      "trigger": "aoqistyle", "quality": "masterpiece", "negative": "worst",
                      "steps": 28, "cfg": 5, "sampler": "euler", "scheduler": "normal"}}


def test_style_presets_crud_scoping_and_validation(database: Database) -> None:
    with client_for(database, ProvisionConnector()) as client:
        login(client, database, "alice")
        created = client.post("/api/style-presets", json=NAI, headers=ORIGIN)
        assert created.status_code == 201, created.text
        nai = created.json()
        assert nai["settings"]["style_prompt"] == "painterly, shiny skin"
        # Same name on another model is fine; on the same model it is a conflict.
        v45 = client.post("/api/style-presets", json={**NAI, "model": "nai-diffusion-4-5-full"},
                          headers=ORIGIN)
        assert v45.status_code == 201
        again = client.post("/api/style-presets", json=NAI, headers=ORIGIN)
        assert again.status_code == 409 and again.json()["code"] == "style_preset_name_taken"
        comfy = client.post("/api/style-presets", json=COMFY, headers=ORIGIN)
        assert comfy.status_code == 201 and comfy.json()["settings"]["lora"] == \
            "aoqistyle_v3b.safetensors"
        assert len(client.get("/api/style-presets").json()["items"]) == 3
        only = client.get("/api/style-presets", params={"target": "comfy"}).json()["items"]
        assert [item["name"] for item in only] == ["aoqi"]

        updated = client.put(f"/api/style-presets/{nai['id']}",
                             json={**NAI, "settings": {**NAI["settings"], "steps": 23}},
                             headers=ORIGIN)
        assert updated.status_code == 200 and updated.json()["settings"]["steps"] == 23
        assert client.delete(f"/api/style-presets/{nai['id']}", headers=ORIGIN).status_code == 204
        missing = client.delete(f"/api/style-presets/{nai['id']}", headers=ORIGIN)
        assert missing.status_code == 404

        for bad in ({**NAI, "settings": COMFY["settings"]},  # kind must match target
                    {**NAI, "model": "../x"},
                    {**NAI, "name": " "},
                    {**COMFY, "settings": {**COMFY["settings"], "lora": "x.ckpt"}},
                    {**NAI, "settings": {**NAI["settings"], "steps": 99}}):
            assert client.post("/api/style-presets", json=bad, headers=ORIGIN).status_code == 422

        login(client, database, "bob")
        assert client.get("/api/style-presets").json()["items"] == []
        assert client.delete(f"/api/style-presets/{comfy.json()['id']}",
                             headers=ORIGIN).status_code == 404
