"""Color attributes and style templates use invented recipes and disposable stores."""

import copy
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_dataset_recipes import client_for
from test_dataset_runs import dataset
from test_generations import ORIGIN, login
from test_style_runs import ScriptedProvider, database  # noqa: F401

from novelai_api.app import create_app
from novelai_api.config import Settings
from novelai_api.db import Database
from novelai_api.generations import ResultCache
from novelai_api.recipe_engine import DatasetRecipe, SampleStyleError, sample


def recipe_for(tags="kimono, obi", **changes):
    option = {"id": "outfit", "tags": tags, **changes}
    return {
        "slots": [{"id": "color", "values": [
            {"id": "red", "tag": "red", "label": "红"},
            {"id": "blue", "tag": "blue", "label": "蓝"},
        ]}],
        "draw_order": ["outfit"],
        "partitions": [{"id": "outfit", "options": [option]}],
    }


def first(recipe):
    return sample(DatasetRecipe.model_validate(recipe), 1, 3).items[0]


def test_legacy_placeholders_and_attribute_bindings_share_one_slot_draw():
    recipe = recipe_for(
        "{color} ribbon, kimono, obi", label="{color}衣服",
        attributes=[{"slot": "color", "target": "kimono"},
                    {"slot": "color", "target": "obi"}],
    )
    result = sample(DatasetRecipe.model_validate(recipe), 12, 9)
    assert result == sample(DatasetRecipe.model_validate(recipe), 12, 9)
    assert result.stats.partitions[0].values == {"color": {"red": 6, "blue": 6}}
    for item in result.items:
        color = item.draws[0]["values"]["color"]
        assert item.prompt == f"{color} ribbon, {color} kimono, {color} obi"
        assert item.draws[0]["label"] == f"outfit：{'红' if color == 'red' else '蓝'}衣服"


@pytest.mark.parametrize(("tags", "target", "expected"), [
    ("3::kimono::, obi", "KIMONO", "3::red kimono::, obi"),
    ("[kimono], obi", "kimono", "[red kimono], obi"),
    ("{[kimono]}, obi", "kimono", "{[red kimono]}, obi"),
    ("3::kimono, obi::", "kimono", "3::red kimono::, 3::obi::"),
    ("track_pants", "track pants", "red track_pants"),
])
def test_attributes_preserve_target_emphasis(tags, target, expected):
    item = first(recipe_for(
        tags, attributes=[{"slot": "color", "target": target}],
        slots={"color": {"only": ["red"]}},
    ))
    assert item.prompt == expected


def test_attribute_slots_obey_whitelists_weights_and_state_exclusions():
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        slots={"color": {"set_state": "top-color", "weight_mods": {"blue": 0}}},
    )
    recipe["draw_order"] = ["guard", "outfit", "bottom"]
    recipe["partitions"].insert(0, {"id": "guard", "options": [{
        "id": "guard", "tags": "adult woman", "effects": {
            "allow_values": {"outfit.outfit.color": ["red"]},
        },
    }]})
    recipe["partitions"].append({"id": "bottom", "options": [{
        "id": "skirt", "tags": "skirt", "attributes": [{"slot": "color", "target": "skirt"}],
        "slots": {"color": {"exclude_state": "top-color"}},
    }]})
    assert first(recipe).prompt == "adult woman, red kimono, blue skirt"
    recipe["partitions"][1]["options"][0]["slots"]["color"]["exclude"] = ["red"]
    item = first(recipe)
    assert "kimono" not in item.prompt
    assert any(draw.get("reason") == "conflict" for draw in item.draws)


@pytest.mark.parametrize(("tags", "bindings", "message"), [
    ("kimono", [{"slot": "unknown", "target": "kimono"}], "unknown slot"),
    ("kimono", [{"slot": "color", "target": "obi"}], "exactly one"),
    ("kimono, KIMONO", [{"slot": "color", "target": "kimono"}], "exactly one"),
    ("kimono", [{"slot": "color", "target": "kimono, obi"}], "one prompt tag"),
    ("kimono", [{"slot": "color", "target": "kimono"},
                {"slot": "color", "target": "KIMONO"}], "only one attribute"),
    ("{color} kimono", [{"slot": "color", "target": "color kimono"}], "already uses"),
])
def test_invalid_attribute_targets_are_rejected(tags, bindings, message):
    with pytest.raises(ValidationError, match=message):
        DatasetRecipe.model_validate(recipe_for(tags, attributes=bindings))


def test_conflicting_slots_cannot_bind_to_the_same_target():
    recipe = recipe_for(attributes=[{"slot": "color", "target": "kimono"},
                                    {"slot": "accent", "target": "kimono"}])
    recipe["slots"].append({"id": "accent", "values": [{"id": "black", "tag": "black"}]})
    with pytest.raises(ValidationError, match="only one attribute"):
        DatasetRecipe.model_validate(recipe)


@pytest.mark.parametrize("extra", [
    {"attributes": [{"slot": "color", "target": "kimono"}]},
    {"style_add_templates": ["3::{原提示词}::"]},
])
def test_none_options_cannot_have_attributes_or_templates(extra):
    recipe = recipe_for()
    recipe["partitions"][0]["options"].append({"id": "none", "none": True, **extra})
    with pytest.raises(ValidationError, match="none option has no"):
        DatasetRecipe.model_validate(recipe)


@pytest.mark.parametrize("template", [
    "artist:synthetic", "", "3::{原提示词}]", "{原提示词} // hidden",
])
def test_malformed_templates_fail_recipe_validation(template):
    with pytest.raises(ValidationError):
        DatasetRecipe.model_validate(recipe_for(style_add_templates=[template]))


def test_style_templates_use_resolved_color_and_keep_literal_additions():
    item = first(recipe_for(
        "kimono, obi", attributes=[{"slot": "color", "target": "kimono"}],
        slots={"color": {"only": ["red"]}},
        effects={"style_add": ["artist:synthetic"]},
        style_add_templates=["3::{原提示词}::", "costumetype {原提示词}"],
    ))
    assert item.prompt == "red kimono, obi"
    assert item.style_edits == {"add": [
        "artist:synthetic", "3::red kimono::", "obi", "costumetype red kimono",
    ], "remove": []}
    assert "costumetype" not in item.prompt and "artist:" not in item.prompt


def test_later_rules_can_remove_template_additions_and_withdraw_their_source():
    recipe = recipe_for("kimono", style_add_templates=["costumetype {原提示词}"])
    recipe["rules"] = [{"id": "cleanup", "when": {"tag": "kimono"},
                        "effects": {"style_remove": ["costumetype kimono"]}}]
    assert first(recipe).style_edits == {"add": [], "remove": ["costumetype kimono"]}
    recipe["draw_order"].append("scene")
    recipe["partitions"].append({"id": "scene", "options": [{
        "id": "room", "tags": "indoors", "effects": {"remove_partitions": ["outfit"]},
    }]})
    recipe["rules"] = []
    item = first(recipe)
    assert item.prompt == "indoors" and item.style_edits == {"add": [], "remove": []}


def test_later_slot_whitelist_withdraws_colored_content_and_its_template():
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        slots={"color": {"only": ["red"]}},
        style_add_templates=["costumetype {原提示词}"],
    )
    recipe["draw_order"].append("scene")
    recipe["partitions"].append({"id": "scene", "options": [{
        "id": "room", "tags": "indoors", "effects": {
            "allow_values": {"outfit.outfit.color": ["blue"]},
        },
    }]})
    item = first(recipe)
    assert item.prompt == "indoors" and item.style_edits == {"add": [], "remove": []}
    assert any(draw["option"] == "-removed" for draw in item.draws)


def test_expanded_template_length_is_checked_after_color_resolution():
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        style_add_templates=["costumetype {原提示词}"],
    )
    recipe["slots"][0]["values"] = [{"id": "long", "tag": "x" * 290}]
    with pytest.raises(SampleStyleError, match="items.0.style_edits.add"):
        first(recipe)


def test_aggregate_template_additions_fail_the_sample_api_before_queue(
    database: Database,  # noqa: F811
):
    recipe = {"draw_order": ["a", "b"], "partitions": [{
        "id": part, "options": [{"id": "synthetic", "tags": ", ".join(
            f"{part}-{index}" for index in range(17)), "style_add_templates": ["{原提示词}"]}],
    } for part in ("a", "b")]}
    with client_for(database) as client:
        login(client, database, "synthetic")
        response = client.post("/api/dataset-recipes/sample", headers=ORIGIN,
                               json={"recipe": recipe, "n": 1, "seed": 3})
        assert response.status_code == 422
        assert response.json()["code"] == "recipe_invalid"
        assert "items.0.style_edits.add" in response.json()["message"]


def test_colored_style_template_survives_save_sample_and_queue(
    database: Database,  # noqa: F811
):
    from uuid import uuid4

    provider = ScriptedProvider()
    app = create_app(Settings(database.path, "https://testserver"), database,
                     image_provider=provider, result_cache=ResultCache())
    app.state.experiments._interval = 0.01
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        slots={"color": {"only": ["red"]}},
        style_add_templates=["3::costumetype {原提示词}::"],
    )
    with TestClient(app, base_url="https://testserver") as client:
        _, user, _ = login(client, database, "synthetic")
        url = f"/api/dataset-recipes/{uuid4()}"
        assert client.put(url, headers=ORIGIN, json={"name": "Synthetic", "recipe": recipe}
                          ).status_code == 200
        saved = client.get(url).json()["recipe"]
        assert saved["partitions"][0]["options"][0]["attributes"] == [
            {"slot": "color", "target": "kimono"},
        ]
        response = client.post("/api/dataset-recipes/sample", headers=ORIGIN,
                               json={"recipe": saved, "n": 1, "seed": 3})
        assert response.status_code == 200
        item = response.json()["items"][0]
        payload = dataset(items=[item]).model_dump(mode="json")
        created = client.post("/api/dataset-runs", headers=ORIGIN, json=payload)
        assert created.status_code == 202
        deadline = time.monotonic() + 3
        while app.state.experiments.store.get(user, created.json()["id"]).status != "completed":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        call = provider.calls[0]
        assert "3::costumetype red kimono::" in call.style_prompt
        assert call.positive_prompt == "red kimono"
        assert call.experiment.item.prompt == "red kimono"
        changed = copy.deepcopy(saved)
        changed["partitions"][0]["options"][0]["attributes"][0]["target"] = "missing"
        rejected = client.post("/api/dataset-recipes/sample", headers=ORIGIN,
                               json={"recipe": changed, "n": 1, "seed": 3})
        assert rejected.status_code == 422 and rejected.json()["code"] == "recipe_invalid"
