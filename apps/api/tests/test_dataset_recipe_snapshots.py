"""Future recipe catalogs stay immutable and bounded; all records are invented."""

from copy import deepcopy
from uuid import uuid4

import pytest
from pydantic import ValidationError
from test_generations import INPUT, ORIGIN, client_for, login
from test_style_runs import database, owner  # noqa: F401

from novelai_api.dataset_plan import DatasetRunCreate
from novelai_api.dataset_recipe_snapshots import DatasetRecipeSnapshot
from novelai_api.dataset_recipes import RecipeSave, RecipeStore
from novelai_api.db import Database
from novelai_api.generations import DatasetItem, GenerationRequest, JobStore
from novelai_api.recipe_engine import DatasetRecipe, sample
from novelai_api.reruns import RerunEdits, rerun_parameters
from novelai_api.style_experiments import (
    RunConflict,
    RunStore,
    continuation_request,
    group_parameters,
)

RECIPE_ID = "00000000-0000-0000-0000-000000000001"


def recipe() -> dict:
    return {
        "version": 1, "draw_order": ["top"],
        "slots": [{"id": "color", "label": "颜色", "values": [
            {"id": "red", "tag": "red", "label": "红色"},
            {"id": "blue", "tag": "blue", "label": "蓝色"},
        ]}],
        "partitions": [{"id": "top", "label": "上衣", "options": [
            {"id": "shirt", "label": "衬衣", "tags": "shirt",
             "attributes": [{"slot": "color", "target": "shirt"}]},
            {"id": "jacket", "label": "外套", "tags": "jacket", "disabled": True},
        ]}],
    }


def snapshot(*, snapshot_id: str | None = None) -> dict:
    return {"id": snapshot_id or str(uuid4()), "recipe_id": RECIPE_ID,
            "name": "合成模板", "recipe": recipe()}


def item(catalog: dict, item_id: str = "item") -> dict:
    return {
        "id": item_id, "prompt": "red shirt",
        "recipe": {"id": catalog["recipe_id"], "name": catalog["name"],
                   "snapshot_id": catalog["id"]},
        "draws": [{"partition": "top", "option": "shirt", "label": "上衣：红色衬衣",
                   "values": {"color": "red"}}],
    }


def definition(catalogs: list[dict], items: list[dict] | None = None, **changes) -> dict:
    return {
        "id": str(uuid4()), "parameters": {**INPUT, "positive_prompt": "",
                                              "style_prompt": "synthetic style"},
        "items": items if items is not None else [item(catalogs[0])],
        "recipe_snapshots": catalogs, **changes,
    }


def add_job(db: Database, user: str, run, ordinal: str = "1") -> str:
    parameters = group_parameters(run.model_copy(update={"next_ordinal": ordinal}))
    with db.connect(write=True) as connection:
        job_id = JobStore.create_in_transaction(connection, user, parameters, run_claim=True)
    jobs = JobStore(db)
    assert jobs.mark_running(job_id)
    assert jobs.finish(job_id, error_code="synthetic-failure")
    return job_id


def test_frozen_catalog_survives_recipe_mutation_deletion_restart_and_rerun(
    database: Database,  # noqa: F811
) -> None:
    user = owner(database)
    catalog = snapshot()
    recipes = RecipeStore(database)
    recipes.save(user, RECIPE_ID, RecipeSave(name=catalog["name"], recipe=catalog["recipe"]))
    request = DatasetRunCreate.model_validate(definition([catalog]))
    run = RunStore(database).create(user, request)
    job_id = add_job(database, user, run)
    expected = request.recipe_snapshots[0].model_dump(mode="json")
    changed = recipe()
    changed["partitions"][0]["options"][0]["label"] = "新名称"
    recipes.save(user, RECIPE_ID, RecipeSave(name="新版", recipe=changed))
    assert recipes.delete(user, RECIPE_ID)
    # Admission captured JSON independently of the caller's live model objects.
    request.recipe_snapshots[0].recipe.partitions[0].label = "调用方后改"
    jobs = JobStore(Database(database.path))
    assert jobs.recipe_snapshots(user, run.id)[0].model_dump(mode="json") == expected
    assert jobs.recipe_snapshots(owner(database, "other"), run.id) == []
    restored = RunStore(Database(database.path)).get(user, run.id)
    assert restored is not None and "recipe_snapshots" not in restored.model_dump()
    assert "recipe_snapshots" not in restored.model_dump_json()
    job = jobs.get(user, job_id)
    assert job is not None
    assert job.parameters.experiment.item.recipe.snapshot_id == catalog["id"]
    assert "recipe_snapshots" not in job.parameters.model_dump_json()
    rerun = rerun_parameters(job, RerunEdits(prompt="blue shirt"))
    rerun_id = jobs.create_rerun(user, rerun.model_copy(update={"seed": 99}))
    assert jobs.get(user, rerun_id).parameters.experiment.item.recipe.snapshot_id == catalog["id"]
    assert rerun.experiment.id == job.parameters.experiment.id


def test_snapshot_order_is_retry_neutral_but_changed_contents_conflict(
    database: Database,  # noqa: F811
) -> None:
    user = owner(database)
    catalogs = [snapshot(), snapshot()]
    catalogs[1]["recipe"]["partitions"][0]["options"][0]["label"] = "另一个版本"
    body = definition(catalogs, [item(catalogs[0], "a"), item(catalogs[1], "b")])
    store = RunStore(database)
    first = store.create(user, DatasetRunCreate.model_validate(body))
    reordered = {**body, "recipe_snapshots": list(reversed(catalogs))}
    assert store.create(user, DatasetRunCreate.model_validate(reordered)).id == first.id
    assert len(store.get(user, first.id)._recipe_snapshots) == 2
    changed = deepcopy(body)
    changed["recipe_snapshots"][0]["recipe"]["partitions"][0]["label"] = "changed"
    with pytest.raises(RunConflict, match="experiment_run_conflict"):
        store.create(user, DatasetRunCreate.model_validate(changed))


@pytest.mark.parametrize("invalid", [
    "duplicate", "unresolved", "wrong-recipe", "unused", "unknown-option",
    "unknown-partition", "unknown-slot", "unknown-value", "blank-name", "too-many",
])
def test_invalid_snapshot_links_refused_before_state(invalid: str) -> None:
    catalog = snapshot()
    body = definition([catalog])
    draw = body["items"][0]["draws"][0]
    match invalid:
        case "duplicate":
            body["recipe_snapshots"].append(deepcopy(catalog))
        case "unresolved":
            body["items"][0]["recipe"]["snapshot_id"] = str(uuid4())
        case "wrong-recipe":
            body["items"][0]["recipe"]["id"] = str(uuid4())
        case "unused":
            body["recipe_snapshots"].append(snapshot())
        case "unknown-option":
            draw["option"] = "unknown"
        case "unknown-partition":
            draw["partition"] = "unknown"
        case "unknown-slot":
            draw["values"] = {"missing": "red"}
        case "unknown-value":
            draw["values"] = {"color": "missing"}
        case "blank-name":
            catalog["name"] = " "
        case "too-many":
            body["recipe_snapshots"] = [snapshot() for _ in range(17)]
    with pytest.raises(ValidationError):
        DatasetRunCreate.model_validate(body)


def test_recipe_character_and_combined_utf8_byte_budgets() -> None:
    catalog = snapshot()
    catalog["recipe"]["glossary"] = {
        str(index) + "a" * 295: "b" * 100 for index in range(3000)
    }
    with pytest.raises(ValidationError, match="recipe size limit"):
        DatasetRecipeSnapshot.model_validate(catalog)
    catalogs = [snapshot() for _ in range(3)]
    for catalog in catalogs:
        catalog["recipe"]["glossary"] = {
            str(index) + "词" * 200: "释" * 100 for index in range(2000)
        }
        # Each recipe fits the character limit, but their UTF-8 total does not.
        DatasetRecipeSnapshot.model_validate(catalog)
    with pytest.raises(ValidationError, match="combined size limit"):
        DatasetRunCreate.model_validate(definition(
            catalogs, [item(catalog, f"i{index}") for index, catalog in enumerate(catalogs)],
        ))


def test_continuation_retains_only_remaining_template_versions(
    database: Database,  # noqa: F811
) -> None:
    user = owner(database)
    catalogs = [snapshot(), snapshot()]
    body = definition(catalogs, [item(catalogs[0], "a"), item(catalogs[1], "b")])
    store = RunStore(database)
    run = store.create(user, DatasetRunCreate.model_validate(body))
    with database.connect(write=True) as connection:
        connection.execute(
            "UPDATE style_experiment_runs SET next_ordinal='2', status='stopped' WHERE id=?",
            (run.id,),
        )
    stopped = RunStore(Database(database.path)).get(user, run.id)
    continuation, pinned = continuation_request(stopped, uuid4(), name="synthetic")
    assert pinned is None
    assert [entry.id for entry in continuation.recipe_snapshots] == [catalogs[1]["id"]]
    assert continuation.items[0].recipe.snapshot_id == catalogs[1]["id"]
    continued = store.create(user, continuation)
    # A continuation owns a self-contained copy even after deleting its source set.
    assert JobStore(database).delete_experiment(user, run.id)[0] == "deleted"
    assert JobStore(database).recipe_snapshots(user, continued.id)[0].id == catalogs[1]["id"]


def test_detail_reads_only_page_models_and_first_page_catalog_for_4000_items(
    database: Database, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    client = client_for(database)
    _token, user, _session = login(client, database, "alice")
    catalog = snapshot()
    body = definition([catalog], [item(catalog, f"i{index}") for index in range(4000)])
    run = RunStore(database).create(user, DatasetRunCreate.model_validate(body))
    add_job(database, user, run)
    add_job(database, user, run, "2")
    with database.connect(write=True) as connection:
        connection.execute(
            "UPDATE style_experiment_runs SET status='completed' WHERE id=?", (run.id,),
        )
    parsed = 0
    catalog_reads = 0
    original_validate = GenerationRequest.model_validate
    original_catalog = JobStore.recipe_snapshots

    def page_validate(*args, **kwargs):
        nonlocal parsed
        parsed += 1
        return original_validate(*args, **kwargs)

    def read_catalog(*args, **kwargs):
        nonlocal catalog_reads
        catalog_reads += 1
        return original_catalog(*args, **kwargs)

    def no_full_run(*args, **kwargs):
        pytest.fail("Review must not hydrate the whole durable run")

    monkeypatch.setattr(GenerationRequest, "model_validate", page_validate)
    monkeypatch.setattr(JobStore, "recipe_snapshots", read_catalog)
    monkeypatch.setattr(RunStore, "get", no_full_run)
    first = client.get(f"/api/style-experiments/{run.id}?limit=1")
    assert first.status_code == 200
    assert parsed == 1 and catalog_reads == 1
    assert first.json()["recipe_snapshots"][0]["recipe"]["partitions"][0]["label"] == "上衣"
    assert first.json()["recipe_snapshots"][0]["recipe"]["partitions"][0]["options"][1]["disabled"]
    second = client.get(f"/api/style-experiments/{run.id}?offset=1&limit=1")
    assert second.status_code == 200 and "recipe_snapshots" not in second.json()
    assert parsed == 2 and catalog_reads == 1
    client.cookies.clear()
    login(client, database, "bob")
    foreign = client.get(f"/api/style-experiments/{run.id}?limit=1")
    assert foreign.status_code == 404 and catalog_reads == 1
    client.close()


def test_create_route_exposes_compact_reference_but_not_queue_templates(
    database: Database,  # noqa: F811
) -> None:
    client = client_for(database)
    login(client, database, "alice")
    catalog = snapshot()
    body = definition([catalog])
    assert client.post("/api/dataset-runs", json=body).status_code == 403
    response = client.post("/api/dataset-runs", json=body, headers=ORIGIN)
    assert response.status_code == 202
    assert "recipe_snapshots" not in response.json()
    assert response.json()["items"][0]["recipe"]["snapshot_id"] == catalog["id"]
    queue = client.get("/api/style-experiment-runs/queue")
    assert queue.status_code == 200
    assert "recipe_snapshots" not in queue.text
    client.close()


def test_complete_draw_trace_above_128_roundtrips_with_snapshot() -> None:
    source = {
        "version": 1, "draw_order": [f"p{index}" for index in range(40)],
        "partitions": [{"id": f"p{index}", "options": [{"id": "one", "tags": "x"}]}
                       for index in range(40)],
        "rules": [{"id": f"r{index}", "when": {"partition_drawn": "p0"}, "effects": {}}
                  for index in range(100)],
    }
    sampled = sample(DatasetRecipe.model_validate(source), 1, 7).items[0]
    assert len(sampled.draws) == 140
    catalog = {**snapshot(), "recipe": source}
    entry = {**item(catalog), "prompt": sampled.prompt, "draws": sampled.draws}
    request = DatasetRunCreate.model_validate(definition([catalog], [entry]))
    assert len(request.items[0].draws) == 140
    assert request.items[0].draws[-1].option == "r99"
    # Old item/reference serialization remains unchanged when no snapshot exists.
    assert DatasetItem(id="old", prompt="synthetic").model_dump() == {
        "id": "old", "prompt": "synthetic",
    }
