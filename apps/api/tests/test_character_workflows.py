"""Saved workflow boundaries, using synthetic sources and fake paid providers only."""

import asyncio
import hashlib
import json
import sqlite3
import time
from importlib.resources import files
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from support.core import INPUT, ORIGIN, login, owner, png
from support.runs import ReferenceProvider

from novelai_api import db as db_module
from novelai_api.advice import AdviceService
from novelai_api.app import create_app
from novelai_api.character_workflows import (
    WorkflowCreate,
    WorkflowDraft,
    WorkflowFailure,
    WorkflowOperation,
    WorkflowPreparation,
    WorkflowSave,
    WorkflowService,
    WorkflowStore,
)
from novelai_api.config import Settings
from novelai_api.dataset_plan import DatasetRunCreate
from novelai_api.db import Database
from novelai_api.generations import (
    GenerationManager,
    GenerationRequest,
    ReferenceImageUse,
    ResultCache,
)
from novelai_api.gpt_images import preparation_prompt
from novelai_api.reference_images import ReferenceFailure, ReferenceImageStore
from novelai_api.style_experiments import (
    MAX_ACTIVE_RUNS,
    RunCreate,
    RunStore,
    StyleExperimentService,
)


@pytest.fixture
def state(tmp_path):
    database = Database(tmp_path / "synthetic.sqlite3")
    database.migrate()
    user = owner(database)
    fake = ReferenceProvider()
    cache = ResultCache()
    manager = GenerationManager(database, fake, gpt_provider=fake, cache=cache, gpt_parallelism=3)
    manager.start()
    store = WorkflowStore(database, manager, RunStore(database))
    service = WorkflowService(store, AdviceService(None), interval=0.01)
    reference = ReferenceImageStore(database).add(user, png(), source="upload")
    draft = WorkflowDraft(source_reference_ids=[reference.id])
    detail = store.create(user, WorkflowCreate(id=uuid4(), name="Synthetic character", draft=draft))
    yield database, user, manager, store, service, detail, fake
    manager.stop()


def prepare_all(state):
    _db, user, _manager, store, service, detail, _fake = state
    operation = WorkflowPreparation(
        operation_id=uuid4(), expected_version=detail.version, views=["front", "side", "back"]
    )
    accepted = store.prepare(user, detail.id, operation, model="synthetic-gpt")
    for _ in range(100):
        service.tick()
        revisions = store.revisions(user, detail.id, limit=100, offset=0).items
        if len(revisions) == 3 and all(r.status == "succeeded" for r in revisions):
            return accepted, revisions
        time.sleep(0.01)
    raise AssertionError("Synthetic preparation did not finish")


def selected(state, *, review=False, configs=False):
    _db, user, _manager, store, _service, detail, _fake = state
    _accepted, revisions = prepare_all(state)
    draft = detail.draft.model_dump(mode="json")
    draft["selected_views"] = {r.view: r.id for r in revisions}
    draft["traits"] = "blue hair, amber eyes"
    if configs:
        for mode, field in (("gpt", "gpt"), ("precise", "novelai")):
            parameters = {**INPUT, "positive_prompt": "", "style_prompt": "synthetic style"}
            if mode == "gpt":
                parameters.update(
                    model="synthetic-gpt",
                    width=1024,
                    height=1536,
                    sampler="gpt-image",
                    steps=1,
                    cfg_scale=0,
                    quality=False,
                    negative_prompt="",
                    sample_count=1,
                )
            else:
                parameters.update(model="nai-diffusion-4-5-full")
            draft[field] = {
                "parameters": parameters,
                "styles": ["synthetic style"],
                "items": [{"id": "synthetic-item", "prompt": "standing"}],
                "editor_entries": [
                    {
                        "id": "synthetic-item",
                        "category": "pose",
                        "prompt": "standing",
                        "selected": True,
                    }
                ],
            }
    return store.save(
        user,
        detail.id,
        WorkflowSave(
            expected_version=detail.version,
            name=detail.name,
            draft=draft,
            acknowledge_traits=review,
        ),
    )


def test_persist_restore_sources_selections_and_optimistic_review(state):
    database, user, manager, store, _service, detail, _fake = state
    complete = selected(state, review=True, configs=True)
    restored = WorkflowStore(database, manager, RunStore(database)).get(user, detail.id)
    assert restored == complete
    assert restored.draft.traits_reviewed_fingerprint == restored.selection_fingerprint
    assert restored.draft.gpt.editor_entries[0].selected
    with pytest.raises(WorkflowFailure, match="workflow_version_conflict"):
        store.save(
            user,
            detail.id,
            WorkflowSave(expected_version=1, name=detail.name, draft=restored.draft),
        )
    foreign = owner(database, "foreign")
    with pytest.raises(WorkflowFailure) as error:
        store.get(foreign, detail.id)
    assert error.value.status == 404
    assert store.list(foreign, limit=20, offset=0).items == []
    with pytest.raises(ReferenceFailure, match="used"):
        ReferenceImageStore(database).delete(user, str(restored.draft.source_reference_ids[0]))
    changed = restored.draft.model_copy(deep=True)
    changed.selected_views.front = None
    changed = store.save(
        user,
        detail.id,
        WorkflowSave(expected_version=restored.version, name=detail.name, draft=changed),
    )
    assert changed.draft.traits == restored.draft.traits
    assert changed.draft.traits_reviewed_fingerprint is None


def test_saved_editor_preserves_nested_draws_and_unselected_edits(state):
    database, user, manager, store, _service, detail, _fake = state
    entries = [
        {
            "id": "selected-entry",
            "category": "recipe",
            "prompt": "standing",
            "selected": True,
            "draws": [
                {
                    "partition": "pose",
                    "option": "standing",
                    "label": "Synthetic standing pose",
                    "values": {"sleeves": "long", "background": "plain"},
                    "reason": "synthetic selection",
                }
            ],
            "styleEdits": {"add": ["soft shading"], "remove": ["hard shading"]},
            "negativeEdits": {"remove": ["watermark"]},
            "recipe": {"id": str(uuid4()), "name": "Synthetic recipe"},
            "shape": "portrait",
        },
        {
            "id": "unselected-entry",
            "category": "custom",
            "prompt": "unfinished synthetic edit",
            "selected": False,
            "characters": ["synthetic character"],
            "draws": [
                {
                    "partition": "-meta",
                    "option": "edited",
                    "label": "Synthetic edited marker",
                }
            ],
        },
    ]
    draft = detail.draft.model_dump(mode="json")
    for field in ("gpt", "novelai"):
        draft[field] = {
            "parameters": {**INPUT, "style_prompt": "synthetic style"},
            "styles": ["synthetic style", ""],
            "items": [{"id": "selected-entry", "prompt": "standing"}],
            "editor_entries": entries,
        }
    saved = store.save(
        user,
        detail.id,
        WorkflowSave(expected_version=detail.version, name=detail.name, draft=draft),
    )
    restored = WorkflowStore(database, manager, RunStore(database)).get(user, detail.id)
    assert restored == saved
    for config in (restored.draft.gpt, restored.draft.novelai):
        assert config.styles == ["synthetic style", ""]
        actual = [
            entry.model_dump(mode="json", exclude_none=True) for entry in config.editor_entries
        ]
        assert actual == [
            {**entries[0], "negativeEdits": {"add": [], "remove": ["watermark"]}},
            entries[1],
        ]
        assert [item.id for item in config.items] == ["selected-entry"]


def test_three_independent_views_retry_correction_and_old_selection(state):
    database, user, manager, store, service, detail, fake = state
    accepted, revisions = prepare_all(state)
    assert len(fake.calls) == 3
    assert {p.preparation.view for p, _ in fake.calls} == {"front", "side", "back"}
    for parameters, images in fake.calls:
        prompt = preparation_prompt(parameters)
        assert "flat-color anime character design sheet" in prompt and "full-body" in prompt
        assert "original art style" not in prompt
        assert f"{parameters.preparation.view} view" in prompt
        if parameters.preparation.view == "side":
            assert "arms hanging straight down" in prompt
            assert "Never use a T-pose or A-pose in side view" in prompt
            assert "floating, detached or extra hands" in prompt
        else:
            assert "standing A-pose" in prompt and "30 to 45 degrees" in prompt
            assert "standing T-pose" not in prompt
        assert "do not copy their pose" in prompt and "orthographic" in prompt
        assert "head, hands and feet inside the frame" in prompt
        assert "zero shading, zero shadows" in prompt
        assert "Do not draw cast shadows" in prompt
        assert {
            "front": "face directly toward the camera",
            "side": "Strict 90-degree side profile facing image-left",
            "back": "Strict 180-degree back view",
        }[parameters.preparation.view] in prompt
        if parameters.preparation.view == "side":
            assert "naturally occluded behind the body" in prompt
        assert parameters.preparation.quality == "high"
        assert "No turnaround sheet" in prompt and parameters.sample_count == 1
        assert len(images) == 1
    operation = WorkflowPreparation(
        operation_id=UUID(accepted.operation_id),
        expected_version=1,
        views=["front", "side", "back"],
    )
    retry = store.prepare(user, detail.id, operation, model="new-model")
    assert [r.id for r in retry.revisions] == [r.id for r in accepted.revisions]
    with pytest.raises(WorkflowFailure, match="workflow_operation_conflict"):
        store.prepare(
            user, detail.id, operation.model_copy(update={"views": ["front"]}), model="synthetic"
        )
    front = next(r for r in revisions if r.view == "front")
    correction = WorkflowPreparation(
        operation_id=uuid4(),
        expected_version=1,
        views=["front"],
        base_revision_id=front.id,
        instruction="Adjust the sleeves",
    )
    revised = store.prepare(user, detail.id, correction, model="synthetic")
    for _ in range(100):
        service.tick()
        newest = store.revisions(user, detail.id, limit=100, offset=0, view="front").items
        if all(r.status == "succeeded" for r in newest):
            break
        time.sleep(0.01)
    assert len(newest) == 2 and revised.revisions[0].id != front.id
    assert len(fake.calls[-1][1]) == 2
    corrected_prompt = preparation_prompt(fake.calls[-1][0])
    assert "Adjust the sleeves" in corrected_prompt
    assert "Correct any pose or view errors in the base" in corrected_prompt
    assert "standing A-pose, exact view and full-body framing" in corrected_prompt
    assert "face directly toward the camera" in corrected_prompt
    draft = detail.draft.model_copy(deep=True)
    draft.selected_views.front = UUID(front.id)
    saved = store.save(
        user, detail.id, WorkflowSave(expected_version=1, name=detail.name, draft=draft)
    )
    assert saved.draft.selected_views.front == UUID(front.id)
    assert len(store.revisions(user, detail.id, limit=100, offset=0).items) == 4
    assert manager.store.list(user, limit=100, offset=0, manual_only=True).items == []
    assert manager.store.delete(user, front.job_id) == "workflow_in_use"
    pinned = ReferenceImageUse(id=front.id, sha256=front.sha256, origin="workflow")
    assert store.resolver.read(user, pinned) == png()
    assert store.resolver.read(owner(database, "foreign"), pinned) is None
    assert store.resolver.read(user, pinned.model_copy(update={"sha256": "0" * 64})) is None
    assert "origin" not in ReferenceImageUse(id=str(uuid4()), sha256="0" * 64).model_dump()


@pytest.mark.parametrize("quality", ["low", "medium"])
def test_preparation_preserves_explicit_saved_quality(state, quality):
    database, user, manager, store, service, detail, fake = state
    draft = detail.draft.model_copy(deep=True)
    draft.preparation.quality = quality
    saved = store.save(
        user, detail.id,
        WorkflowSave(expected_version=detail.version, name=detail.name, draft=draft),
    )
    restored = WorkflowStore(database, manager, RunStore(database)).get(user, detail.id)
    assert restored.draft.preparation.quality == quality
    store.prepare(
        user, detail.id,
        WorkflowPreparation(operation_id=uuid4(), expected_version=saved.version, views=["front"]),
        model="synthetic-gpt",
    )
    for _ in range(100):
        service.tick()
        revisions = store.revisions(user, detail.id, limit=100, offset=0).items
        if all(revision.status == "succeeded" for revision in revisions):
            break
        time.sleep(0.01)
    assert len(fake.calls) == 1
    assert fake.calls[0][0].preparation.quality == quality


def test_interrupted_claim_never_replays_and_unclaimed_queue_resumes(state):
    database, user, manager, store, service, detail, fake = state
    operation = WorkflowPreparation(
        operation_id=uuid4(), expected_version=1, views=["front", "side"]
    )
    accepted = store.prepare(user, detail.id, operation, model="synthetic")
    first = accepted.revisions[0]
    with database.connect(write=True) as connection:
        frozen = json.loads(
            connection.execute(
                "SELECT input_json FROM character_workflow_revisions WHERE id = ?",
                (first.id,),
            ).fetchone()[0]
        )
        job_id = manager.store.create_in_transaction(
            connection, user, GenerationRequest.model_validate({**frozen["parameters"], "seed": 44})
        )
        connection.execute(
            "UPDATE character_workflow_revisions SET status='claimed',job_id=? "
            "WHERE user_id=? AND id=?",
            (job_id, user, first.id),
        )
    manager.store.mark_interrupted()
    for _ in range(100):
        service.tick()
        history = store.revisions(user, detail.id, limit=100, offset=0).items
        if all(r.status in ("succeeded", "failed") for r in history):
            break
        time.sleep(0.01)
    assert next(r for r in history if r.id == first.id).error_code == "outcome_unknown"
    assert len(fake.calls) == 1 and fake.calls[0][0].preparation.view == "side"


@pytest.mark.parametrize("mode", ["both", "gpt", "novelai"])
def test_pair_atomic_queue_bound_retry_after_edit_and_deleted_branch(state, mode):
    database, user, manager, store, _service, detail, _fake = state
    ready = selected(state, review=True, configs=True)
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name,
        draft=ready.draft.model_copy(update={"dataset_mode": mode}),
    ))
    operation = WorkflowOperation(operation_id=uuid4(), expected_version=ready.version)
    # MAX_ACTIVE_RUNS - 1 unfinished runs leave one slot; the second insert must roll back.
    fill = MAX_ACTIVE_RUNS - 1
    for _ in range(fill):
        RunStore(database).create(
            user,
            RunCreate(
                id=uuid4(),
                parameters={**INPUT, "seed": 7, "style_prompt": "artist:fixture"},
                ranges=[{"tag_index": 0, "min": "1", "max": "1", "step": "1"}],
            ),
        )
    with pytest.raises(WorkflowFailure, match="experiment_run_queue_full"):
        store.launch(user, detail.id, operation, gpt_model="synthetic-gpt")
    with database.connect() as connection:
        assert (
            connection.execute("SELECT COUNT(*) FROM style_experiment_runs").fetchone()[0] == fill
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM character_workflow_launches").fetchone()[0]
            == 0
        )
    with database.connect(write=True) as connection:
        connection.execute(
            "UPDATE style_experiment_runs SET status='completed' WHERE user_id=?", (user,)
        )
    pair = store.launch(user, detail.id, operation, gpt_model="synthetic-gpt")
    assert pair.gpt_run.lane == ("gpt" if mode == "both" else mode)
    assert pair.novelai_run.lane == ("novelai" if mode == "both" else mode)
    assert len(pair.gpt_run.character.references) == 3
    assert pair.novelai_run.character.mode == ("gpt" if mode == "gpt" else "precise")
    assert all(r.origin == "workflow" for r in pair.gpt_run.character.references)
    assert "editor_entries" not in pair.gpt_run.model_dump()
    updated = ready.draft.model_copy(deep=True)
    updated.traits = "silver hair"
    store.save(
        user,
        detail.id,
        WorkflowSave(expected_version=ready.version, name=detail.name, draft=updated),
    )
    manager.gpt_provider = manager.provider = None
    retry = store.launch(user, detail.id, operation, gpt_model="changed-model")
    assert retry.gpt_run_id == pair.gpt_run_id and retry.novelai_run_id == pair.novelai_run_id
    assert retry.gpt_run.character.traits == "blue hair, amber eyes"
    with pytest.raises(WorkflowFailure, match="workflow_operation_conflict"):
        store.launch(
            user,
            detail.id,
            operation.model_copy(update={"expected_version": 99}),
            gpt_model="synthetic",
        )
    with database.connect(write=True) as connection:
        connection.execute(
            "DELETE FROM style_experiment_runs WHERE user_id=? AND id=?", (user, pair.gpt_run_id)
        )
    assert store.launch(user, detail.id, operation, gpt_model="synthetic").gpt_run is None


def test_dataset_mode_defaults_preserve_legacy_identity_and_review(state):
    _database, user, _manager, store, _service, detail, _fake = state
    legacy = WorkflowDraft()
    explicit = WorkflowDraft(dataset_mode="both")
    assert legacy.model_dump(mode="json") == explicit.model_dump(mode="json")
    assert "dataset_mode" not in legacy.model_dump(mode="json")
    with pytest.raises(ValidationError):
        WorkflowDraft(dataset_mode="unsupported")
    ready = selected(state, review=True, configs=True)
    original = ready.draft.model_dump(mode="json")
    for mode in ("gpt", "novelai", "both"):
        draft = ready.draft.model_copy(update={"dataset_mode": mode})
        ready = store.save(
            user, detail.id,
            WorkflowSave(expected_version=ready.version, name=ready.name, draft=draft),
        )
        assert store.get(user, detail.id).draft.dataset_mode == mode
        assert ready.draft.traits_reviewed_fingerprint == ready.selection_fingerprint
        assert ready.draft.gpt.model_dump(mode="json") == original["gpt"]
        assert ready.draft.novelai.model_dump(mode="json") == original["novelai"]
    assert "dataset_mode" not in ready.draft.model_dump(mode="json")


@pytest.mark.parametrize("mode", ["both", "gpt", "novelai"])
def test_provider_choice_retains_both_distinct_content_pools_and_frozen_settings(state, mode):
    database, user, manager, store, _service, detail, _fake = state
    ready = selected(state, review=True, configs=True)
    draft = ready.draft.model_dump(mode="json")
    draft["dataset_mode"] = mode
    sizes = {
        "gpt": [(1024, 1536), (1024, 1024), (1536, 1024), None],
        "novelai": [(768, 1152), (768, 768), (1152, 768), None],
    }
    for branch in ("gpt", "novelai"):
        config = draft[branch]
        config["styles"] = [f"{branch} source style", f"{branch} alternate style"]
        config["parameters"].update(style_prompt=config["styles"][0],
                                    seed=41 if branch == "gpt" else 91,
                                    sample_count=2 if branch == "gpt" else 3)
        config["items"] = [{
            "id": f"{branch}-content-{index}", "prompt": f"{branch} synthetic pose {index}",
            "draws": [{"partition": "pose", "option": f"choice-{index}",
                       "label": f"{branch} choice", "values": {"sleeves": "long"}}],
            "recipe": {"id": str(uuid4()), "name": f"{branch} recipe"},
            **({"width": size[0], "height": size[1]} if size else {}),
        } for index, size in enumerate(sizes[branch])]
    draft["gpt"].update(gpt_quality="high", gpt_concurrency=2)
    draft["novelai"].update(precise_type="character&style", precise_strength=.4,
                            precise_fidelity=.7)
    draft["novelai"]["parameters"]["negative_prompt"] = "synthetic unwanted artifacts"
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=draft,
    ))
    before = ready.draft.model_dump(mode="json")
    if mode == "gpt":
        manager.provider = None
    elif mode == "novelai":
        manager.gpt_provider = None
    launch = store.launch(user, detail.id, WorkflowOperation(
        operation_id=uuid4(), expected_version=ready.version,
    ), gpt_model="server-selected-gpt")
    assert launch.gpt_run_id and launch.novelai_run_id
    for branch, run in (("gpt", launch.gpt_run), ("novelai", launch.novelai_run)):
        target = branch if mode == "both" else mode
        execution = getattr(ready.draft, target)
        assert run.lane == target
        assert run.character.mode == ("gpt" if target == "gpt" else "precise")
        assert run.character.traits == ready.draft.traits
        assert len(run.character.references) == 3
        assert run.sample_count == execution.parameters.sample_count
        assert run.parameters.seed == execution.parameters.seed
        assert run.parameters.style_prompt == before[branch]["styles"][0]
        assert run.styles == before[branch]["styles"]
        for original, actual in zip(before[branch]["items"], run.items, strict=True):
            expected = dict(original)
            if branch != target and "width" in original:
                index = 0 if original["width"] < original["height"] else (
                    1 if original["width"] == original["height"] else 2
                )
                target_sizes = ([(1024, 1536), (1024, 1024), (1536, 1024)]
                                if target == "gpt" else
                                [(832, 1216), (1024, 1024), (1216, 832)])
                expected.update(width=target_sizes[index][0], height=target_sizes[index][1])
            assert actual.model_dump(mode="json") == expected
        if target == "gpt":
            assert run.parameters.model == "server-selected-gpt"
            assert run.parameters.negative_prompt == "" and not run.parameters.quality
            assert run.character.gpt_quality == "high" and run.parallelism == 2
        else:
            assert run.parameters.model == execution.parameters.model
            assert run.parameters.negative_prompt == "synthetic unwanted artifacts"
            assert run.character.precise_type == "character&style"
            assert run.character.precise_strength == .4 and run.character.precise_fidelity == .7
            assert run.parallelism is None
        expected_name = ("GPT" if branch == "gpt" else "NovelAI") if mode == "both" else (
            f"内容库{'一' if branch == 'gpt' else '二'} · {'GPT' if target == 'gpt' else 'NovelAI'}"
        )
        assert store.runs.name(user, run.id) == f"{detail.name} · {expected_name}"
    assert store.get(user, detail.id).draft.model_dump(mode="json") == before
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM style_experiment_runs").fetchone()[0] == 2
        assert connection.execute(
            "SELECT count(*) FROM character_workflow_launches",
        ).fetchone()[0] == 1


@pytest.mark.parametrize("mode", ["gpt", "novelai"])
def test_provider_choice_ignores_inactive_execution_fields_but_keeps_its_content(state, mode):
    _database, user, manager, store, _service, detail, _fake = state
    ready = selected(state, review=True, configs=True)
    draft = ready.draft.model_copy(deep=True)
    draft.dataset_mode = mode
    if mode == "gpt":
        draft.novelai.parameters.model = "unsupported-precise-model"
        manager.provider = None
    else:
        draft.gpt.gpt_concurrency = 16
        draft.gpt.parameters.width = 512
        manager.gpt_provider = None
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=draft,
    ))
    launch = store.launch(user, detail.id, WorkflowOperation(
        operation_id=uuid4(), expected_version=ready.version,
    ), gpt_model="synthetic-gpt")
    assert launch.gpt_run.lane == launch.novelai_run.lane == mode
    assert launch.gpt_run.items == ready.draft.gpt.items
    assert launch.novelai_run.items == ready.draft.novelai.items


@pytest.mark.parametrize("mode", ["both", "gpt", "novelai"])
def test_every_provider_mode_requires_two_slots_and_rolls_back_first_insert(state, mode):
    database, user, _manager, store, _service, detail, _fake = state
    ready = selected(state, review=True, configs=True)
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name,
        draft=ready.draft.model_copy(update={"dataset_mode": mode}),
    ))
    fill = MAX_ACTIVE_RUNS - 1
    for _ in range(fill):
        RunStore(database).create(user, RunCreate(
            id=uuid4(), parameters={**INPUT, "seed": 7, "style_prompt": "artist:fixture"},
            ranges=[{"tag_index": 0, "min": "1", "max": "1", "step": "1"}],
        ))
    operation = WorkflowOperation(operation_id=uuid4(), expected_version=ready.version)
    with pytest.raises(WorkflowFailure, match="experiment_run_queue_full"):
        store.launch(user, detail.id, operation, gpt_model="synthetic-gpt")
    with database.connect() as connection:
        assert (
            connection.execute("SELECT count(*) FROM style_experiment_runs").fetchone()[0] == fill
        )
        assert connection.execute(
            "SELECT count(*) FROM character_workflow_launches",
        ).fetchone()[0] == 0
    with database.connect(write=True) as connection:
        connection.execute("UPDATE style_experiment_runs SET status='completed' WHERE rowid="
                           "(SELECT min(rowid) FROM style_experiment_runs)")
    launch = store.launch(user, detail.id, operation, gpt_model="synthetic-gpt")
    assert launch.gpt_run_id and launch.novelai_run_id
    assert store.launch(user, detail.id, operation, gpt_model="changed") == launch
    with database.connect() as connection:
        assert (
            connection.execute("SELECT count(*) FROM style_experiment_runs").fetchone()[0]
            == MAX_ACTIVE_RUNS + 1
        )


@pytest.mark.parametrize("mode", ["gpt", "novelai"])
def test_legacy_single_replay_after_mode_edit_restart_and_delete_never_adds_other_pool(state, mode):
    database, user, manager, store, _service, detail, _fake = state
    ready = selected(state, review=True, configs=True)
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name,
        draft=ready.draft.model_copy(update={"dataset_mode": mode}),
    ))
    operation = WorkflowOperation(operation_id=uuid4(), expected_version=ready.version)
    original = store.launch(user, detail.id, operation, gpt_model="synthetic-gpt")
    other = "novelai" if mode == "gpt" else "gpt"
    run_id = getattr(original, f"{mode}_run_id")
    # Synthetic pre-correction accepted row: one branch was never requested.
    with database.connect(write=True) as connection:
        connection.execute("DELETE FROM style_experiment_runs WHERE id=?",
                           (getattr(original, f"{other}_run_id"),))
        connection.execute(f"UPDATE character_workflow_launches SET {other}_run_id=NULL WHERE id=?",
                           (original.id,))
    accepted = store.launch_get(user, detail.id, original.id)
    assert getattr(accepted, f"{other}_run_id") is None
    changed = ready.draft.model_copy(update={"dataset_mode": "both", "gpt": None, "novelai": None})
    store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=changed,
    ))
    manager.provider = manager.gpt_provider = None
    restarted = WorkflowStore(Database(database.path), manager, RunStore(Database(database.path)))
    assert restarted.launch(user, detail.id, operation, gpt_model="changed") == accepted
    with pytest.raises(WorkflowFailure, match="workflow_operation_conflict"):
        restarted.launch(user, detail.id, operation.model_copy(update={"expected_version": 999}),
                         gpt_model="changed")
    with database.connect(write=True) as connection:
        connection.execute("DELETE FROM style_experiment_runs WHERE user_id=? AND id=?",
                           (user, run_id))
    deleted = restarted.launch(user, detail.id, operation, gpt_model="changed")
    assert getattr(deleted, f"{mode}_run_id") == run_id
    assert deleted.gpt_run is None and deleted.novelai_run is None
    assert restarted.launch_list(user, detail.id, limit=20, offset=0).items == [deleted]
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM style_experiment_runs").fetchone()[0] == 0
        assert connection.execute(
            "SELECT count(*) FROM character_workflow_launches",
        ).fetchone()[0] == 1


@pytest.mark.parametrize("mode", ["gpt", "novelai"])
@pytest.mark.parametrize("failure", ["provider", "config", "items", "styles", "version", "settings",
                                      "other_config", "other_items", "other_styles"])
def test_provider_choice_rejects_invalid_content_or_selected_execution_atomically(
    state, mode, failure,
):
    database, user, manager, store, _service, detail, _fake = state
    ready = selected(state, review=True, configs=True)
    draft = ready.draft.model_copy(deep=True)
    draft.dataset_mode = mode
    branch = ("novelai" if mode == "gpt" else "gpt") if failure.startswith("other_") else mode
    condition = failure.removeprefix("other_")
    if condition == "config":
        setattr(draft, branch, None)
    elif condition == "items":
        getattr(draft, branch).items = []
    elif condition == "styles":
        getattr(draft, branch).styles = [""]
    elif condition == "settings":
        if mode == "gpt":
            draft.gpt.gpt_concurrency = 16
        else:
            draft.novelai.parameters.model = "unsupported-precise-model"
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=draft,
    ))
    if failure == "provider":
        if mode == "gpt":
            manager.gpt_provider = None
        else:
            manager.provider = None
    code = {"provider": "provider_unavailable", "version": "workflow_version_conflict"}.get(
        failure, "workflow_configuration_invalid",
    )
    if failure == "settings" and mode == "gpt":
        code = "gpt_concurrency_too_high"
    with pytest.raises(WorkflowFailure, match=code):
        store.launch(user, detail.id, WorkflowOperation(
            operation_id=uuid4(), expected_version=ready.version - (failure == "version"),
        ), gpt_model="synthetic-gpt")
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM style_experiment_runs").fetchone()[0] == 0
        assert connection.execute(
            "SELECT count(*) FROM character_workflow_launches",
        ).fetchone()[0] == 0


@pytest.mark.parametrize("execution", ["both", "gpt", "novelai"])
def test_pair_executes_both_content_pools_with_frozen_refs_in_selected_lanes(state, execution):
    database, user, manager, store, _service, detail, fake = state
    ready = selected(state, review=True, configs=True)
    draft = ready.draft.model_dump(mode="json")
    draft["dataset_mode"] = execution
    for field in ("gpt", "novelai"):
        draft[field]["items"] = [
            {"id": f"synthetic-{index}", "prompt": f"{field} synthetic pose {index}"}
            for index in range(3)
        ]
        draft[field]["styles"] = [f"{field} synthetic style", f"{field} alternate synthetic style"]
        draft[field]["parameters"]["style_prompt"] = draft[field]["styles"][0]
    ready = store.save(
        user,
        detail.id,
        WorkflowSave(expected_version=ready.version, name=ready.name, draft=draft),
    )
    pair = store.launch(
        user,
        detail.id,
        WorkflowOperation(operation_id=uuid4(), expected_version=ready.version),
        gpt_model="synthetic-gpt",
    )
    refs = [str(getattr(ready.draft.selected_views, view)) for view in ("front", "side", "back")]
    changed = ready.draft.model_copy(deep=True)
    changed.selected_views.front = None
    changed.traits = "changed synthetic traits"
    changed.gpt.styles = ["changed synthetic style"]
    store.save(
        user,
        detail.id,
        WorkflowSave(expected_version=ready.version, name=ready.name, draft=changed),
    )
    fake.calls.clear()
    service = StyleExperimentService(database, manager)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        service.tick()
        observed = store.launch_get(user, detail.id, pair.id)
        if all(run.status == "completed" for run in (observed.gpt_run, observed.novelai_run)):
            break
        time.sleep(0.005)
    for run in (observed.gpt_run, observed.novelai_run):
        assert run.status == "completed" and run.succeeded_count == "3" and run.failed_count == "0"
    assert len(fake.calls) == 6
    for branch, run in (("gpt", observed.gpt_run), ("novelai", observed.novelai_run)):
        target = branch if execution == "both" else execution
        mode = "gpt" if target == "gpt" else "precise"
        calls = sorted(
            (call for call in fake.calls if str(call[0].experiment.id) == run.id),
            key=lambda call: int(call[0].experiment.ordinal),
        )
        assert len(calls) == 3
        for index, (parameters, images) in enumerate(calls):
            expected = refs if mode == "gpt" else [refs[index]]
            assert parameters.reference.mode == mode
            assert [reference.id for reference in parameters.reference.images] == expected
            assert all(
                reference.origin == "workflow" for reference in parameters.reference.images
            )
            assert len(images) == len(expected)
            assert parameters.style_prompt == [
                f"{branch} synthetic style", f"{branch} alternate synthetic style"
            ][index % 2]
            assert parameters.positive_prompt.startswith("blue hair, amber eyes")
            assert f"{branch} synthetic pose {index}" in parameters.positive_prompt


def test_saved_advice_stale_apply_and_review_ack_without_provider(state):
    database, user, _manager, store, service, detail, _fake = state
    ready = selected(state)
    operation = WorkflowOperation(operation_id=uuid4(), expected_version=ready.version)
    advice = store.advice_create(user, detail.id, operation, available=True)

    class AdviceFake:
        async def run(self, _text, *, images=()):
            assert len(images) == 3
            return {
                "suggestion": "blue hair",
                "translations": [{"tag": "blue hair", "translation": "蓝发"}],
            }

    service.advice = AdviceService(AdviceFake())

    async def execute():
        await service._dispatch_advice()
        await asyncio.gather(*service._advice_tasks)

    asyncio.run(execute())
    result = store.advice_get(user, detail.id, advice.id)
    assert result.status == "succeeded" and result.result.suggestion == "blue hair"
    assert store.advice_create(user, detail.id, operation, available=False) == result
    changed = ready.draft.model_copy(deep=True)
    changed.selected_views.front = None
    saved = store.save(
        user,
        detail.id,
        WorkflowSave(expected_version=ready.version, name=detail.name, draft=changed),
    )
    with pytest.raises(WorkflowFailure, match="workflow_advice_stale"):
        store.save(
            user,
            detail.id,
            WorkflowSave(
                expected_version=saved.version,
                name=detail.name,
                draft=saved.draft,
                apply_advice_id=advice.id,
            ),
        )
    restored = saved.draft.model_copy(deep=True)
    restored.selected_views.front = ready.draft.selected_views.front
    reviewed = store.save(
        user,
        detail.id,
        WorkflowSave(
            expected_version=saved.version,
            name=detail.name,
            draft=restored,
            acknowledge_traits=True,
        ),
    )
    assert reviewed.draft.traits_reviewed_fingerprint == reviewed.selection_fingerprint
    assert reviewed.draft.traits == "blue hair, amber eyes"


def test_explicit_advice_apply_and_interrupted_advice(state):
    database, user, _manager, store, service, detail, _fake = state
    ready = selected(state)
    operation = WorkflowOperation(operation_id=uuid4(), expected_version=ready.version)
    store.advice_create(user, detail.id, operation, available=True)
    service._claim_advice()

    async def restart():
        service.start()
        await service.stop()

    asyncio.run(restart())
    assert (
        store.advice_get(user, detail.id, str(operation.operation_id)).error_code
        == "outcome_unknown"
    )
    assert service.advice.runner is None


def test_upgrade_15_is_additive_and_no_constructor_effects(tmp_path):
    absent = Database(tmp_path / "absent" / "state.sqlite3")
    manager = GenerationManager(absent, None)
    WorkflowStore(absent, manager, RunStore(absent))
    assert not absent.path.exists() and not absent.path.parent.exists()
    database = Database(tmp_path / "v15.sqlite3")
    with sqlite3.connect(database.path) as connection:
        for resource in sorted(
            files("novelai_api").joinpath("migrations").iterdir(), key=lambda p: p.name
        ):
            if resource.name <= "0015_provider_image_links.sql":
                connection.executescript(resource.read_text())
    user = owner(database)
    original = ReferenceImageStore(database).add(user, png(), source="upload")
    database.migrate()
    database.migrate()
    assert database.check_ready()
    assert (
        ReferenceImageStore(database).get(user, original.id).sha256
        == hashlib.sha256(png()).hexdigest()
    )


def test_schema18_dataset_mode_migration_preserves_launches_and_rolls_back_failure(
    tmp_path, monkeypatch,
):
    database = Database(tmp_path / "synthetic-v18.sqlite3")
    with sqlite3.connect(database.path) as connection:
        for resource in sorted(files("novelai_api").joinpath("migrations").iterdir(),
                               key=lambda resource: resource.name):
            if resource.name <= "0018_experiment_membership.sql":
                connection.executescript(resource.read_text())
                if resource.name == "0018_experiment_membership.sql":
                    Database._backfill_experiment_membership(connection)
                    connection.execute("PRAGMA user_version = 18")
                    connection.commit()
    user = owner(database)
    fake = ReferenceProvider()
    manager = GenerationManager(database, fake, gpt_provider=fake, cache=ResultCache())
    manager.start()
    try:
        store = WorkflowStore(database, manager, RunStore(database))
        service = WorkflowService(store, AdviceService(None))
        reference = ReferenceImageStore(database).add(user, png(), source="upload")
        detail = store.create(user, WorkflowCreate(
            id=uuid4(), name="Synthetic migration", draft=WorkflowDraft(
                source_reference_ids=[reference.id],
            ),
        ))
        ready = selected((database, user, manager, store, service, detail, fake),
                         review=True, configs=True)
        operations = [WorkflowOperation(operation_id=uuid4(), expected_version=ready.version)
                      for _ in range(2)]
        launches = [store.launch(user, detail.id, operation, gpt_model="synthetic-gpt")
                    for operation in operations]
        tables = ("character_workflows", "character_workflow_revisions",
                  "character_workflow_dependencies", "character_workflow_launches",
                  "style_experiment_runs", "generation_jobs")
        with database.connect(write=True) as connection:
            for rowid, launch in zip((7, 99), launches, strict=True):
                connection.execute(
                    "UPDATE character_workflow_launches SET rowid=?,created_at=123 WHERE id=?",
                    (rowid, launch.id),
                )
            before = {table: [tuple(row) for row in connection.execute(
                f"SELECT rowid,* FROM {table} ORDER BY rowid",
            )] for table in tables}
            constraints = {
                "pk": [tuple(row) for row in connection.execute(
                    "PRAGMA index_info(sqlite_autoindex_character_workflow_launches_1)",
                )],
                "fk": [tuple(row) for row in connection.execute(
                    "PRAGMA foreign_key_list(character_workflow_launches)",
                )],
            }
        assert not database.check_ready()
        real_files = db_module.files

        def interrupted_files(package):
            resources = real_files(package)

            def joinpath(*parts):
                resource = resources.joinpath(*parts)
                if parts[-1] == "0019_workflow_dataset_modes.sql":
                    return SimpleNamespace(read_text=lambda: resource.read_text().replace(
                        "PRAGMA user_version = 19;", "SELECT * FROM synthetic_missing_table;",
                    ))
                return resource

            return SimpleNamespace(joinpath=joinpath)

        with monkeypatch.context() as patch:
            patch.setattr(db_module, "files", interrupted_files)
            with pytest.raises(sqlite3.OperationalError, match="synthetic_missing_table"):
                database.migrate()
        with database.connect() as connection:
            assert connection.execute("PRAGMA user_version").fetchone()[0] == 18
            assert [tuple(row) for row in connection.execute(
                "SELECT rowid,* FROM character_workflow_launches ORDER BY rowid",
            )] == before["character_workflow_launches"]
            assert all(row["notnull"] for row in connection.execute(
                "PRAGMA table_info(character_workflow_launches)",
            ) if row["name"] in ("gpt_run_id", "novelai_run_id"))
        database.migrate()
        database.migrate()
        assert database.check_ready()
        with database.connect() as connection:
            assert connection.execute("PRAGMA user_version").fetchone()[0] == 34
            assert not connection.execute("PRAGMA foreign_key_check").fetchall()
            for table, expected in before.items():
                rows = [tuple(row) for row in connection.execute(
                    f"SELECT rowid,* FROM {table} ORDER BY rowid",
                )]
                if table == "character_workflow_launches":
                    # Schema 31 appends nullable gemini_run_id; historical columns stay identical.
                    assert [row[:-1] for row in rows] == expected
                    assert all(row[-1] is None for row in rows)
                else:
                    assert rows == expected
            assert [tuple(row) for row in connection.execute(
                "PRAGMA index_info(sqlite_autoindex_character_workflow_launches_1)",
            )] == constraints["pk"]
            assert [tuple(row) for row in connection.execute(
                "PRAGMA foreign_key_list(character_workflow_launches)",
            )] == constraints["fk"]
        assert [launch.id for launch in store.launch_list(
            user, detail.id, limit=20, offset=0,
        ).items] == [launch.id for launch in reversed(launches)]
        manager.provider = manager.gpt_provider = None
        for operation, original in zip(operations, launches, strict=True):
            replay = store.launch(user, detail.id, operation, gpt_model="changed")
            assert (replay.gpt_run_id, replay.novelai_run_id) == (
                original.gpt_run_id, original.novelai_run_id,
            )
        insert = (
            "INSERT INTO character_workflow_launches "
            "(user_id,workflow_id,id,request_json,snapshot_json,draft_version,"
            "gpt_run_id,novelai_run_id,created_at) VALUES (?,?,?,'{}','{}',1,?,?,1)"
        )
        with database.connect(write=True) as connection:
            for gpt_id, novelai_id in ((str(uuid4()), None), (None, str(uuid4()))):
                connection.execute(insert, (user, detail.id, str(uuid4()), gpt_id, novelai_id))
            with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
                connection.execute(insert, (user, detail.id, str(uuid4()), None, None))
            with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint"):
                connection.execute(insert, (user, detail.id, launches[0].id, "synthetic", None))
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint"):
                connection.execute(insert, (user, str(uuid4()), str(uuid4()), "synthetic", None))
            final_rows = [tuple(row) for row in connection.execute(
                "SELECT rowid,* FROM character_workflow_launches ORDER BY rowid",
            )]
        backup = tmp_path / "synthetic-backup.sqlite3"
        database.backup(backup)
        assert Database(backup).check_ready()
        with Database(backup).connect() as connection:
            assert [tuple(row) for row in connection.execute(
                "SELECT rowid,* FROM character_workflow_launches ORDER BY rowid",
            )] == final_rows
            assert len(final_rows) == 4
    finally:
        manager.stop()


def test_preparation_cannot_enter_ordinary_generation_or_run_api(state, tmp_path):
    database, user, _manager, store, _service, detail, _fake = state
    accepted = store.prepare(
        user,
        detail.id,
        WorkflowPreparation(operation_id=uuid4(), expected_version=1, views=["front"]),
        model="synthetic",
    )
    with database.connect() as connection:
        parameters = json.loads(
            connection.execute(
                "SELECT input_json FROM character_workflow_revisions WHERE id=?",
                (accepted.revisions[0].id,),
            ).fetchone()[0]
        )["parameters"]
    with pytest.raises(ValidationError):
        RunCreate(
            id=uuid4(),
            parameters=parameters,
            ranges=[{"tag_index": 0, "min": "1", "max": "1", "step": "1"}],
        )
    with pytest.raises(ValidationError):
        DatasetRunCreate(
            id=uuid4(), parameters=parameters, items=[{"id": "a", "prompt": "standing"}]
        )
    app = create_app(Settings(sqlite_path=tmp_path / "api.sqlite3", public_origin=ORIGIN["Origin"]))
    app.state.database.migrate()
    with TestClient(app, base_url=ORIGIN["Origin"]) as client:
        login(client, app.state.database, "synthetic")
        response = client.post("/api/generations", json=parameters, headers=ORIGIN)
        assert response.status_code == 422
        created = client.post(
            "/api/character-workflows",
            json={"id": str(uuid4()), "name": "Synthetic", "draft": {}},
            headers=ORIGIN,
        )
        assert created.status_code == 201
        assert created.headers["cache-control"] == "no-store"
        saved = created.json()
        assert client.get(f"/api/character-workflows/{saved['id']}").json() == saved


def test_large_owner_queue_does_not_hide_another_owner(state, monkeypatch):
    database, user, manager, store, service, detail, _fake = state
    # More than a row page from the first owner used to hide the next owner entirely.
    for index in range(66):
        created = store.create(
            user, WorkflowCreate(id=uuid4(), name=f"Synthetic {index}", draft=detail.draft)
        )
        store.prepare(
            user,
            created.id,
            WorkflowPreparation(operation_id=uuid4(), expected_version=1, views=["front"]),
            model="synthetic",
        )
    other = owner(database, "second-owner")
    reference = ReferenceImageStore(database).add(other, png(), source="upload")
    created = store.create(
        other,
        WorkflowCreate(
            id=uuid4(),
            name="Other synthetic",
            draft=WorkflowDraft(source_reference_ids=[reference.id]),
        ),
    )
    store.prepare(
        other,
        created.id,
        WorkflowPreparation(operation_id=uuid4(), expected_version=1, views=["front"]),
        model="synthetic",
    )
    admitted = []
    monkeypatch.setattr(
        manager, "submit", lambda user_id, _parameters, **_kwargs: admitted.append(user_id)
    )
    service.tick()
    assert admitted.count(user) == 1 and admitted.count(other) == 1
    first_order = list(admitted)
    admitted.clear()
    service.tick()
    assert admitted == list(reversed(first_order))


def test_explicit_apply_advice_and_manual_trait_edit_require_review(state):
    database, user, _manager, store, _service, detail, _fake = state
    ready = selected(state)
    operation = WorkflowOperation(operation_id=uuid4(), expected_version=ready.version)
    advice = store.advice_create(user, detail.id, operation, available=True)
    with database.connect(write=True) as connection:
        connection.execute(
            "UPDATE character_workflow_advice SET status='succeeded',result_json=? WHERE id=?",
            (
                json.dumps(
                    {
                        "suggestion": "blue hair",
                        "translations": [{"tag": "blue hair", "translation": "蓝发"}],
                    }
                ),
                advice.id,
            ),
        )
    applied = store.save(
        user,
        detail.id,
        WorkflowSave(
            expected_version=ready.version,
            name=ready.name,
            draft=ready.draft,
            apply_advice_id=advice.id,
        ),
    )
    assert applied.draft.traits == "blue hair"
    assert applied.draft.translations[0].translation == "蓝发"
    assert applied.draft.traits_reviewed_fingerprint == applied.selection_fingerprint
    changed = applied.draft.model_copy(deep=True)
    changed.traits = "red hair"
    edited = store.save(
        user,
        detail.id,
        WorkflowSave(expected_version=applied.version, name=ready.name, draft=changed),
    )
    assert edited.draft.traits_reviewed_fingerprint is None


def test_launch_refuses_incomplete_unreviewed_missing_media_and_unconfigured(state):
    _database, user, manager, store, _service, detail, _fake = state
    operation = WorkflowOperation(operation_id=uuid4(), expected_version=1)
    with pytest.raises(WorkflowFailure, match="workflow_views_incomplete"):
        store.launch(user, detail.id, operation, gpt_model="synthetic")
    ready = selected(state, configs=True)
    operation = operation.model_copy(update={"expected_version": ready.version})
    with pytest.raises(WorkflowFailure, match="workflow_traits_unreviewed"):
        store.launch(user, detail.id, operation, gpt_model="synthetic")
    ready = store.save(
        user,
        detail.id,
        WorkflowSave(
            expected_version=ready.version,
            name=ready.name,
            draft=ready.draft,
            acknowledge_traits=True,
        ),
    )
    operation = operation.model_copy(update={"expected_version": ready.version})
    provider = manager.provider
    manager.provider = None
    with pytest.raises(WorkflowFailure, match="provider_unavailable"):
        store.launch(user, detail.id, operation, gpt_model="synthetic")
    manager.provider = provider
    manager.cache.discard(ready.selected_revisions[0].job_id)
    with pytest.raises(WorkflowFailure, match="reference_not_found"):
        store.launch(user, detail.id, operation, gpt_model="synthetic")
    assert store.launch_list(user, detail.id, limit=20, offset=0).items == []


def test_api_background_preparation_images_auth_origin_and_deletion_guards(tmp_path, monkeypatch):
    database = Database(tmp_path / "api.sqlite3")
    database.migrate()
    fake = ReferenceProvider()
    app = create_app(
        Settings(sqlite_path=database.path, public_origin=ORIGIN["Origin"]),
        database,
        image_provider=fake,
        gpt_image_provider=fake,
        result_cache=ResultCache(),
    )
    app.state.workflow_service.interval = 0.01
    with TestClient(app, base_url=ORIGIN["Origin"]) as client:
        assert client.get("/api/character-workflows").status_code == 401
        _token, user_id, _cookie = login(client, database, "synthetic-owner")
        reference = ReferenceImageStore(database).add(user_id, png(), source="upload")
        payload = {
            "id": str(uuid4()),
            "name": "Synthetic",
            "draft": {"source_reference_ids": [reference.id]},
        }
        assert client.post("/api/character-workflows", json=payload).status_code == 403
        created = client.post("/api/character-workflows", json=payload, headers=ORIGIN).json()
        workflow_id = created["id"]
        operation = {"operation_id": str(uuid4()), "expected_version": 1, "views": ["front"]}
        response = client.post(
            f"/api/character-workflows/{workflow_id}/preparations", json=operation, headers=ORIGIN
        )
        assert response.status_code == 202
        revision_id = response.json()["revisions"][0]["id"]
        for _ in range(100):
            revision = client.get(
                f"/api/character-workflows/{workflow_id}/revisions/{revision_id}"
            ).json()
            if revision["status"] == "succeeded":
                break
            time.sleep(0.01)
        assert revision["status"] == "succeeded" and len(fake.calls) == 1
        image = client.get(revision["image_url"])
        assert image.status_code == 200 and image.content == png()
        assert image.headers["cache-control"] == "private, max-age=86400"
        assert (
            client.delete(f"/api/generations/{revision['job_id']}", headers=ORIGIN).status_code
            == 409
        )
        assert (
            client.delete(f"/api/reference-images/{reference.id}", headers=ORIGIN).status_code
            == 409
        )
        # Header-valid fixture intentionally has no decodable pixel body.
        assert client.get(revision["thumbnail_url"]).status_code == 404
        from novelai_api.thumbnails import ThumbnailBusy

        def busy(*_args, **_kwargs):
            raise ThumbnailBusy()

        monkeypatch.setattr(app.state.thumbnails, "render", busy)
        unavailable = client.get(revision["thumbnail_url"])
        assert unavailable.status_code == 503
        assert unavailable.json()["code"] == "thumbnail_busy"
        assert unavailable.json()["retryable"] is True
        login(client, database, "foreign-owner")
        assert client.get(f"/api/character-workflows/{workflow_id}").status_code == 404
        assert client.get(revision["image_url"]).status_code == 404
        assert (
            client.get(
                f"/api/character-workflows/{workflow_id}/revisions/{revision_id}"
            ).status_code
            == 404
        )
        assert client.get("/api/character-workflows").json()["items"] == []


@pytest.mark.parametrize("quality", ["low", "medium", "high"])
def test_gpt_preparation_transport_accepts_four_sources_and_one_base(quality):
    import base64

    import httpx

    from novelai_api.gpt_images import GptImageProvider

    references = [
        ReferenceImageUse(id=str(uuid4()), sha256=hashlib.sha256(png()).hexdigest())
        for _ in range(4)
    ]
    base = ReferenceImageUse(
        id=str(uuid4()), sha256=hashlib.sha256(png()).hexdigest(), origin="workflow"
    )
    parameters = GenerationRequest(
        positive_prompt="Preparation",
        model="synthetic-gpt",
        width=1024,
        height=1536,
        steps=1,
        cfg_scale=0,
        sampler="gpt-image",
        quality=False,
        sample_count=1,
        preparation={
            "workflow_id": str(uuid4()),
            "revision_id": str(uuid4()),
            "view": "back",
            "source_references": references,
            "base_reference": base,
            "instruction": "Adjust sleeves",
            "quality": quality,
        },
    )
    snapshots = []

    def transport(request):
        body = request.read()
        assert body.count(b'name="image[]"') == 5
        assert b"flat-color anime character design sheet" in body and b"back view" in body
        assert b"Adjust sleeves" in body
        assert b"standing A-pose" in body
        assert f'name="quality"\r\n\r\n{quality}\r\n'.encode() in body
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png()).decode()}]})

    provider = GptImageProvider(
        "https://synthetic.example/v1",
        "synthetic-key",
        "synthetic-model",
        transport=httpx.MockTransport(transport),
    )
    result = provider.generate_with_request(parameters, snapshots.append, references=[png()] * 5)
    assert len(result) == 1 and result[0].data == png()
    assert snapshots[0]["n"] == "1" and len(snapshots[0]["images"]) == 5
    assert snapshots[0]["quality"] == quality
    assert "synthetic-key" not in json.dumps(snapshots)


def test_key_and_avoided_traits_freeze_into_both_branches_without_legacy_drift(state):
    _database, user, _manager, store, _service, detail, _fake = state
    assert "key_traits" not in WorkflowDraft().model_dump(mode="json")
    assert "avoid_traits" not in WorkflowDraft().model_dump(mode="json")
    with pytest.raises(ValidationError):
        WorkflowDraft(key_traits="// hidden\ncenter part")
    ready = selected(state, review=True, configs=True)
    draft = ready.draft.model_dump(mode="json")
    draft.update(key_traits="center part, parted bangs", avoid_traits="hair between eyes")
    draft["novelai"]["parameters"]["negative_prompt"] = "lowres"
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=draft,
    ))
    # Editing key/avoided traits does not clear the trait review.
    assert ready.draft.traits_reviewed_fingerprint == ready.selection_fingerprint
    launch = store.launch(user, detail.id, WorkflowOperation(
        operation_id=uuid4(), expected_version=ready.version,
    ), gpt_model="server-selected-gpt")
    gpt, novelai = launch.gpt_run, launch.novelai_run
    assert gpt.character.traits == "blue hair, amber eyes"
    assert gpt.character.key_traits == "center part, parted bangs"
    assert gpt.character.avoid_traits == "hair between eyes"
    assert gpt.parameters.negative_prompt == ""
    assert novelai.character.traits == "blue hair, amber eyes, 1.2::center part, parted bangs::"
    assert novelai.character.key_traits is None and novelai.character.avoid_traits is None
    assert novelai.parameters.negative_prompt == "lowres, hair between eyes"


def test_overlong_weighted_traits_are_refused(state):
    _database, user, _manager, store, _service, detail, _fake = state
    ready = selected(state, review=True, configs=True)
    draft = ready.draft.model_dump(mode="json")
    draft.update(traits=", ".join(["blue hair"] * 90), key_traits="center part")
    draft["traits_reviewed_fingerprint"] = None
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=draft, acknowledge_traits=True,
    ))
    with pytest.raises(WorkflowFailure) as error:
        store.launch(user, detail.id, WorkflowOperation(
            operation_id=uuid4(), expected_version=ready.version,
        ), gpt_model="server-selected-gpt")
    assert error.value.code == "workflow_traits_too_long"


def test_similar_workflows_share_identity_tags_and_suggest_their_key_traits(state):
    database, user, _manager, store, _service, detail, _fake = state

    def create(name, **fields):
        return store.create(user, WorkflowCreate(
            id=uuid4(), name=name, draft=WorkflowDraft(**fields),
        ))

    mine = create("Mine", traits="blonde hair, long hair, golden eyes",
                  key_traits="(center part:1.4)")
    create("Blonde rival", traits="1.2::blonde hair::, green eyes, side braids",
           key_traits="hair between eyes, side braids")
    create("Unrelated", traits="black hair, red eyes")
    create("No key", traits="blonde hair, twin buns, white dress")
    other_owner = owner(database, "someone-else")
    store.create(other_owner, WorkflowCreate(
        id=uuid4(), name="Foreign", draft=WorkflowDraft(traits="blonde hair, ponytail"),
    ))
    result = store.similar(user, mine.id).items
    names = {item.name: item for item in result}
    assert set(names) == {"Blonde rival", "No key"}
    assert names["Blonde rival"].shared == ["blonde hair"]
    assert names["Blonde rival"].suggestions == ["hair between eyes", "side braids"]
    assert names["No key"].suggestions == ["twin buns"]
    with pytest.raises(WorkflowFailure):
        store.similar(other_owner, mine.id)
