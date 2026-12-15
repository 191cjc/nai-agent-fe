"""Matching garment attributes use invented recipes and never load operator data."""

import copy

import pytest
from pydantic import ValidationError

from novelai_api.recipe_engine import DatasetRecipe, sample

pytestmark = pytest.mark.unit


def linked_recipe(**bottom_settings):
    return {
        "slots": [{"id": "color", "values": [
            {"id": "red", "tag": "crimson", "label": "Synthetic red"},
            {"id": "blue", "tag": "sky blue", "label": "Synthetic blue"},
        ]}],
        "draw_order": ["top", "bottom"],
        "partitions": [
            {"id": "top", "options": [{
                "id": "jacket", "tags": "jacket",
                "attributes": [{"slot": "color", "target": "jacket"}],
                "slots": {"color": {"set_state": "top-color"}},
            }]},
            {"id": "bottom", "options": [{
                "id": "trousers", "tags": "trousers",
                "attributes": [{"slot": "color", "target": "trousers"}],
                "slots": {"color": {"match_state": "top-color", **bottom_settings}},
            }]},
        ],
    }


def test_matching_slots_reuse_value_ids_and_survive_serialization_deterministically():
    recipe = DatasetRecipe.model_validate(linked_recipe())
    result = sample(recipe, 16, 79)
    restored = DatasetRecipe.model_validate(recipe.model_dump())
    assert result == sample(restored, 16, 79)
    assert restored.partition("bottom").options[0].slots["color"].match_state == "top-color"
    colors = {"red": "crimson", "blue": "sky blue"}
    assert result.stats.partitions[0].values == {"color": {"red": 8, "blue": 8}}
    for item in result.items:
        assert item.draws[0]["values"] == item.draws[1]["values"]
        color = colors[item.draws[0]["values"]["color"]]
        assert item.prompt == f"{color} jacket, {color} trousers"


@pytest.mark.parametrize("restriction", [
    {"only": ["blue"]},
    {"exclude": ["red"]},
    {"weight_mods": {"red": 0}},
    {"exclude_state": "top-color"},
])
def test_matching_slots_intersect_local_restrictions_without_falling_back(restriction):
    recipe = linked_recipe(**restriction)
    recipe["partitions"][0]["options"][0]["slots"]["color"]["only"] = ["red"]
    result = sample(DatasetRecipe.model_validate(recipe), 4, 12)
    for item in result.items:
        assert item.prompt == "crimson jacket"
        assert item.draws[1]["partition"] == "bottom"
        assert item.draws[1]["reason"] == "conflict"


@pytest.mark.parametrize("allowed", [["red"], ["blue"]])
def test_matching_slots_obey_upstream_value_whitelists(allowed):
    recipe = linked_recipe(only=["red", "blue"], weight_mods={"red": 2})
    top = recipe["partitions"][0]["options"][0]
    top["slots"]["color"]["only"] = ["red"]
    top["effects"] = {"allow_values": {"bottom.trousers.color": allowed}}
    item = sample(DatasetRecipe.model_validate(recipe), 1, 17).items[0]
    if "red" in allowed:
        assert item.prompt == "crimson jacket, crimson trousers"
        assert item.draws[0]["values"] == item.draws[1]["values"]
    else:
        assert item.prompt == "crimson jacket"
        assert item.draws[1]["reason"] == "conflict"


@pytest.mark.parametrize("source", ["skipped", "unknown-value"])
def test_missing_or_unavailable_matching_source_never_draws_an_unrelated_value(source):
    recipe = linked_recipe()
    if source == "skipped":
        recipe["partitions"][0]["when"] = {"tag": "unavailable synthetic source"}
    else:
        top = recipe["partitions"][0]["options"][0]
        top["slots"]["color"].pop("set_state")
        top["effects"] = {"set": {"top-color": "violet"}}
    result = sample(DatasetRecipe.model_validate(recipe), 3, 73)
    for item in result.items:
        assert "trousers" not in item.prompt
        assert any(draw["partition"] == "bottom" and draw.get("reason") == "conflict"
                   for draw in item.draws)


@pytest.mark.parametrize("source", ["unknown", "later"])
def test_matching_source_must_be_a_known_state_in_scope(source):
    recipe = linked_recipe()
    if source == "unknown":
        recipe["partitions"][1]["options"][0]["slots"]["color"]["match_state"] = "unknown"
    else:
        recipe["draw_order"].reverse()
    with pytest.raises(ValidationError, match="match_state.*not set by an earlier partition"):
        DatasetRecipe.model_validate(recipe)


def test_existing_distinct_color_behavior_still_excludes_the_source_color():
    recipe = linked_recipe(exclude_state="top-color")
    recipe["partitions"][1]["options"][0]["slots"]["color"].pop("match_state")
    original = copy.deepcopy(recipe)
    for item in sample(DatasetRecipe.model_validate(recipe), 12, 69).items:
        assert item.draws[0]["values"]["color"] != item.draws[1]["values"]["color"]
    assert recipe == original
