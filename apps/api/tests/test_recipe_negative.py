"""Per-item negative edits use synthetic recipes, disposable databases and fakes."""

import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_character_runs import character_run
from test_dataset_recipes import client_for
from test_dataset_runs import dataset
from test_generations import ORIGIN, login
from test_style_runs import ScriptedProvider, database, owner, pump  # noqa: F401

from novelai_api.app import create_app
from novelai_api.character_workflows import WorkflowEditorEntry
from novelai_api.config import Settings
from novelai_api.dataset_plan import dataset_parameters
from novelai_api.db import Database
from novelai_api.generations import DatasetItem, GenerationManager, ResultCache
from novelai_api.recipe_engine import DatasetRecipe, Effects, sample
from novelai_api.style_experiments import StyleExperimentService


def recipe_for(**effects):
    return {
        "draw_order": ["outfit"], "partitions": [{"id": "outfit", "options": [{
            "id": "kimono", "tags": "adult woman, kimono", "effects": effects,
        }]}],
    }


def test_option_and_rule_negative_edits_use_canonical_last_effect_precedence():
    recipe = recipe_for(
        negative_add=["3::blurry, low quality::", "extra_fingers"],
        negative_remove=["3::watermark::"],
    )
    recipe["draw_order"].append("scene")
    recipe["partitions"].append({"id": "scene", "options": [{
        "id": "room", "tags": "indoors", "effects": {
            "negative_add": ["watermark"], "negative_remove": ["low_quality"],
        },
    }]})
    recipe["rules"] = [{"id": "cleanup", "when": {"chosen": "outfit.kimono"}, "effects": {
        "negative_add": ["low_quality"], "negative_remove": ["EXTRA FINGERS"],
        "style_add": ["watercolor"],
    }}]
    validated = DatasetRecipe.model_validate(recipe)
    result = sample(validated, 2, 8)
    assert result == sample(validated, 2, 8)
    for item in result.items:
        assert item.negative_edits.model_dump() == {
            "add": ["3::blurry::", "low_quality", "watermark"], "remove": ["EXTRA FINGERS"],
        }
        assert item.prompt == "adult woman, kimono, indoors"
        assert item.style_edits == {"add": ["watercolor"], "remove": []}
    assert result.stats.negative_added == {"3::blurry::": 2, "low_quality": 2, "watermark": 2}
    assert result.stats.negative_removed == {"EXTRA FINGERS": 2}


def test_withdrawal_keeps_existing_literal_effect_semantics():
    recipe = recipe_for(negative_add=["blurry"], style_add=["watercolor"])
    recipe["draw_order"].append("scene")
    recipe["partitions"].append({"id": "scene", "options": [{
        "id": "room", "tags": "indoors", "effects": {"remove_partitions": ["outfit"]},
    }]})
    item = sample(DatasetRecipe.model_validate(recipe), 1, 3).items[0]
    assert item.prompt == "indoors"
    assert item.negative_edits.add == ["blurry"]
    assert item.style_edits["add"] == ["watercolor"]


def test_skipped_and_disabled_sources_cannot_apply_negative_effects():
    recipe = {"draw_order": ["subject", "outfit"], "partitions": [
        {"id": "subject", "options": [{"id": "adult", "tags": "adult woman"}]},
        {"id": "outfit", "options": [
            {"id": "kimono", "tags": "kimono", "disabled": True,
             "effects": {"negative_add": ["blurry"]}},
            {"id": "none", "none": True, "effects": {"negative_remove": ["watermark"]}},
        ]},
    ], "rules": [{"id": "disabled", "disabled": True, "when": {"tag": "adult woman"},
                   "effects": {"negative_add": ["signature"]}}]}
    result = sample(DatasetRecipe.model_validate(recipe), 1, 3)
    assert "negative_edits" not in result.items[0].model_dump()
    assert result.stats.negative_added == {} and result.stats.negative_removed == {}


def test_negative_words_do_not_become_positive_child_content():
    recipe = recipe_for(negative_add=["bikini"])
    option = recipe["partitions"][0]["options"][0]
    option.update(tags="child, fully clothed", child=True)
    option["effects"]["set"] = {"age": "child"}
    item = sample(DatasetRecipe.model_validate(recipe), 1, 3).items[0]
    assert item.prompt == "child, fully clothed" and item.negative_edits.add == ["bikini"]


def test_negative_edits_reuse_shared_normalization_and_effect_vs_item_bounds():
    effect = Effects(negative_add=["3::blurry, bad hands::"], negative_remove=["[WATERMARK]"])
    item = DatasetItem(id="synthetic", prompt="adult woman", negative_edits={
        "add": effect.negative_add, "remove": effect.negative_remove,
    })
    assert item.negative_edits.model_dump() == {
        "add": ["3::blurry::", "3::bad hands::"], "remove": ["WATERMARK"],
    }
    assert DatasetItem.model_validate(item.model_dump()).negative_edits == item.negative_edits
    assert len(Effects(negative_remove=[f"tag-{i}" for i in range(128)]).negative_remove) == 128
    with pytest.raises(ValidationError):
        Effects(negative_remove=[f"tag-{i}" for i in range(129)])
    assert len(DatasetItem(id="synthetic", prompt="adult woman", negative_edits={
        "remove": [f"tag-{i}" for i in range(1000)],
    }).negative_edits.remove) == 1000
    with pytest.raises(ValidationError):
        DatasetItem(id="synthetic", prompt="adult woman", negative_edits={
            "remove": [f"tag-{i}" for i in range(1001)],
        })


@pytest.mark.parametrize("field", ["negative_add", "negative_remove"])
def test_negative_effects_reject_comments_and_overlong_normalized_tags(field):
    with pytest.raises(ValidationError):
        DatasetRecipe.model_validate(recipe_for(**{field: ["blurry // hidden"]}))
    assert getattr(Effects(**{field: ["x" * 300]}), field) == ["x" * 300]
    with pytest.raises(ValidationError):
        Effects(**{field: ["x" * 301]})


@pytest.mark.parametrize(("field", "parts", "count", "path"), [
    # Each effect allows 128 tags; 2 x 17 > 32 additions, 8 x 126 > 1000 removals.
    ("negative_add", 2, 17, "add"), ("negative_remove", 8, 126, "remove"),
])
def test_aggregate_negative_overflow_returns_recipe_invalid(
    database: Database, field, parts, count, path,  # noqa: F811
):
    ids = [f"p{index}" for index in range(parts)]
    recipe = {"draw_order": ids, "partitions": [{
        "id": part, "options": [{"id": "synthetic", "tags": "adult woman", "effects": {
            field: [f"negative-{part}-{index}" for index in range(count)],
        }}],
    } for part in ids]}
    with client_for(database) as client:
        login(client, database, "synthetic")
        response = client.post("/api/dataset-recipes/sample", headers=ORIGIN,
                               json={"recipe": recipe, "n": 1, "seed": 3})
        assert response.status_code == 422 and response.json()["code"] == "recipe_invalid"
        assert f"items.0.negative_edits.{path}" in response.json()["message"]


def test_absent_and_empty_negative_edits_preserve_legacy_item_and_definition_bytes():
    legacy = {"id": "synthetic", "prompt": "adult woman"}
    run_id = uuid4()
    expected = dataset(run_id=run_id, items=[legacy]).definition()
    for edits in (None, {}, {"add": [], "remove": []}):
        item = DatasetItem.model_validate({**legacy, "negative_edits": edits})
        assert item.model_dump_json() == '{"id":"synthetic","prompt":"adult woman"}'
        assert dataset(run_id=run_id, items=[item]).definition() == expected
    sampled = sample(DatasetRecipe.model_validate(recipe_for()), 1, 3)
    assert "negative_edits" not in sampled.model_dump()["items"][0]


def test_negative_edits_are_single_person_and_style_dataset_only():
    item = {"id": "synthetic", "prompt": "adult woman", "negative_edits": {"add": ["blurry"]}}
    with pytest.raises(ValidationError, match="single-person"):
        DatasetItem.model_validate({**item, "characters": [{"prompt": "adult woman"}]})
    with pytest.raises(ValidationError, match="style dataset"):
        character_run([uuid4()], items=[item])


def test_saved_editor_negative_metadata_omits_unset_and_empty_values():
    entry = {"id": "synthetic", "category": "recipe", "prompt": "adult woman", "selected": True}
    for edits in (None, {}, {"add": [], "remove": []}):
        saved = WorkflowEditorEntry.model_validate({**entry, "negativeEdits": edits})
        assert "negativeEdits" not in saved.model_dump()
    saved = WorkflowEditorEntry.model_validate({
        **entry, "negativeEdits": {"remove": ["watermark"]},
    })
    assert saved.model_dump()["negativeEdits"] == {"add": [], "remove": ["watermark"]}
    with pytest.raises(ValidationError):
        WorkflowEditorEntry.model_validate({**entry, "negativeEdits": {"unknown": ["watermark"]}})


def test_negative_comments_are_preserved_and_removing_every_visible_tag_is_legal():
    request = dataset(items=[{
        "id": "synthetic", "prompt": "adult woman", "negative_edits": {
            "add": ["2::bad hands::"], "remove": ["blurry"],
        },
    }], negative_prompt="blurry, watermark\n// synthetic hidden", prompt_comments=True)
    call = dataset_parameters(request.parameters, request.items[0], seed=3)
    assert call.negative_prompt == " watermark\n// synthetic hidden\n2::bad hands::"
    assert call.effective_negative_prompt == " watermark\n2::bad hands::"
    cleared = dataset(items=[{
        "id": "synthetic", "prompt": "adult woman", "negative_edits": {"remove": ["blurry"]},
    }], negative_prompt="blurry")
    assert dataset_parameters(cleared.parameters, cleared.items[0], seed=3).negative_prompt == ""


def test_final_negative_prompt_has_a_3000_character_boundary():
    item = {"id": "synthetic", "prompt": "adult woman", "negative_edits": {"add": ["abc"]}}
    request = dataset(items=[item], negative_prompt="x" * 2995)
    call = dataset_parameters(request.parameters, request.items[0], seed=3)
    assert len(call.negative_prompt) == 3000
    with pytest.raises(ValidationError, match="3000"):
        dataset(items=[{**item, "negative_edits": {"add": ["abcd"]}}],
                negative_prompt="x" * 2995)


def test_saved_recipe_negative_edits_sample_and_reach_only_the_fake_provider_negative(
    database: Database,  # noqa: F811
):
    provider = ScriptedProvider()
    app = create_app(Settings(database.path, "https://testserver"), database,
                     image_provider=provider, result_cache=ResultCache())
    app.state.experiments._interval = 0.01
    recipe = recipe_for(negative_add=["2::bad hands, signature::"],
                        negative_remove=["WATERMARK"])
    with TestClient(app, base_url="https://testserver") as client:
        _, user, _ = login(client, database, "synthetic")
        url = f"/api/dataset-recipes/{uuid4()}"
        saved = client.put(url, headers=ORIGIN, json={"name": "Synthetic", "recipe": recipe})
        assert saved.status_code == 200
        frozen = client.get(url).json()["recipe"]
        assert frozen["partitions"][0]["options"][0]["effects"]["negative_add"] == [
            "2::bad hands::", "2::signature::",
        ]
        sampled = client.post("/api/dataset-recipes/sample", headers=ORIGIN,
                              json={"recipe": frozen, "n": 1, "seed": 3})
        assert sampled.status_code == 200
        item = sampled.json()["items"][0]
        assert item["negative_edits"] == {"add": ["2::bad hands::", "2::signature::"],
                                          "remove": ["WATERMARK"]}
        payload = dataset(items=[item], negative_prompt="blurry, 3::watermark::").model_dump(
            mode="json",
        )
        created = client.post("/api/dataset-runs", headers=ORIGIN, json=payload)
        assert created.status_code == 202
        deadline = time.monotonic() + 3
        while app.state.experiments.store.get(user, created.json()["id"]).status != "completed":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        call = provider.calls[0]
        assert "watermark" not in call.negative_prompt
        assert "2::bad hands::, 2::signature::" in call.negative_prompt
        assert call.style_prompt == "artist:fixture, watercolor"
        assert call.positive_prompt == call.experiment.item.prompt == "adult woman, kimono"
        assert call.experiment.item.negative_edits.model_dump() == item["negative_edits"]


def test_negative_edits_and_legacy_items_survive_a_scheduler_restart(
    database: Database,  # noqa: F811
):
    user = owner(database)
    provider = ScriptedProvider()
    initial = GenerationManager(database, provider, cache=ResultCache())
    service = StyleExperimentService(database, initial)
    edited = {"id": "edited", "prompt": "adult woman", "negative_edits": {
        "add": ["2::bad hands::"], "remove": ["watermark"],
    }}
    legacy = {"id": "legacy", "prompt": "indoors"}
    request = dataset(items=[edited, legacy], negative_prompt="blurry, watermark")
    run = service.store.create(user, request)
    request.parameters.negative_prompt = "changed after save"
    request.items[0].negative_edits.add[:] = ["changed after save"]
    service.stop()
    initial.stop()

    restarted = GenerationManager(database, provider, cache=ResultCache())
    again = StyleExperimentService(database, restarted)
    restarted.start()
    try:
        restored = again.store.get(user, run.id)
        assert restored.items[0].model_dump() == edited
        assert restored.items[1].model_dump() == legacy
        assert pump(again, user, run.id).status == "completed"
        assert [call.negative_prompt for call in provider.calls] == [
            "blurry, 2::bad hands::", "blurry, watermark",
        ]
        _, rows, _ = restarted.store.experiment(user, run.id, limit=10, offset=0)
        stored = [row.parameters.experiment.item.model_dump() for row in rows]
        assert sorted(stored, key=lambda item: item["id"]) == [edited, legacy]
    finally:
        again.stop()
        restarted.stop()
