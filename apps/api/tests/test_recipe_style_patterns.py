"""Materialized batch additions share sampled colors using synthetic recipes only."""

import copy

import pytest
from test_recipe_attributes import first, recipe_for

from novelai_api.recipe_engine import DatasetRecipe, SampleStyleError, sample

pytestmark = pytest.mark.unit


def test_materialized_additions_share_the_content_color_without_an_extra_draw():
    recipe = recipe_for(attributes=[{"slot": "color", "target": "kimono"}])
    baseline = sample(DatasetRecipe.model_validate(recipe), 12, 9)
    recipe["partitions"][0]["options"][0]["effects"] = {
        "style_add": ["costumetype {color} kimono", "obi"],
    }
    result = sample(DatasetRecipe.model_validate(recipe), 12, 9)
    assert [item.prompt for item in result.items] == [item.prompt for item in baseline.items]
    assert [item.draws for item in result.items] == [item.draws for item in baseline.items]
    for item in result.items:
        color = item.draws[0]["values"]["color"]
        assert item.style_edits == {"add": [f"costumetype {color} kimono", "obi"], "remove": []}
        assert "costumetype" not in item.prompt


def test_static_normalization_retains_markers_inside_nested_weighted_groups():
    recipe = DatasetRecipe.model_validate(recipe_for(
        attributes=[{"slot": "color", "target": "kimono"}],
        slots={"color": {"only": ["red"]}},
        effects={"style_add": ["3::{[costumetype {color} kimono, {soft} obi]}::"]},
    ))
    assert recipe.partitions[0].options[0].effects.style_add == [
        "3::{[costumetype {color} kimono]}::", "3::{[{soft} obi]}::",
    ]
    item = sample(recipe, 1, 3).items[0]
    assert item.style_edits["add"] == [
        "3::{[costumetype red kimono]}::", "3::{[{soft} obi]}::",
    ]


def test_unknown_brace_emphasis_and_rule_literals_remain_unchanged():
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        slots={"color": {"only": ["red"]}},
        effects={"style_add": ["{soft lighting}", "{soft}", "costumetype {color} kimono"]},
    )
    recipe["slots"].append({"id": "soft", "values": [{"id": "pastel", "tag": "pastel"}]})
    recipe["rules"] = [{"id": "literal", "when": {"tag": "red kimono"},
                        "effects": {"style_add": ["ruletype {color} kimono"]}}]
    assert first(recipe).style_edits["add"] == [
        "{soft lighting}", "{soft}", "costumetype red kimono", "ruletype {color} kimono",
    ]


def test_legacy_templates_remain_readable_and_empty_fields_are_omitted():
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        slots={"color": {"only": ["red"]}},
        effects={"style_add": ["costumetype {color} kimono"]},
    )
    validated = DatasetRecipe.model_validate(recipe)
    assert "style_add_templates" not in validated.model_dump()["partitions"][0]["options"][0]
    recipe["partitions"][0]["options"][0]["style_add_templates"] = ["legacytype {原提示词}"]
    stored = DatasetRecipe.model_validate(recipe).model_dump()
    assert stored["partitions"][0]["options"][0]["style_add_templates"] == ["legacytype {原提示词}"]
    assert first(stored).style_edits["add"] == ["costumetype red kimono", "legacytype red kimono"]


def test_materialized_additions_keep_removal_order_and_literal_withdrawal_semantics():
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        slots={"color": {"only": ["red"]}},
        effects={"style_add": ["costumetype {color} kimono"]},
    )
    removed = copy.deepcopy(recipe)
    removed["rules"] = [{"id": "cleanup", "when": {"tag": "red kimono"},
                         "effects": {"style_remove": ["costumetype red kimono"]}}]
    assert first(removed).style_edits == {"add": [], "remove": ["costumetype red kimono"]}
    recipe["draw_order"].append("scene")
    recipe["partitions"].append({"id": "scene", "options": [{
        "id": "room", "tags": "indoors", "effects": {"remove_partitions": ["outfit"]},
    }]})
    item = first(recipe)
    assert item.prompt == "indoors"
    assert item.style_edits["add"] == ["costumetype red kimono"]


@pytest.mark.parametrize("color", ["x" * 290, "red]"])
def test_invalid_resolved_additions_use_the_normal_sampling_error_path(color):
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        effects={"style_add": ["costumetype {color} kimono"]},
    )
    recipe["slots"][0]["values"] = [{"id": "synthetic", "tag": color}]
    with pytest.raises(SampleStyleError, match="items.0.style_edits.add"):
        first(recipe)


def test_resolved_additions_still_enforce_the_aggregate_normalized_limit():
    recipe = recipe_for(
        "kimono", attributes=[{"slot": "color", "target": "kimono"}],
        effects={"style_add": [f"type-{index} {{color}} kimono" for index in range(32)]},
    )
    recipe["slots"][0]["values"] = [{"id": "synthetic", "tag": "red, green"}]
    with pytest.raises(SampleStyleError, match="items.0.style_edits.add"):
        first(recipe)
