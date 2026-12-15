"""Indexed experiment reads and upgrades use invented SQLite records only."""

import io
import json
import sqlite3
from pathlib import Path
from uuid import UUID

import pytest
from PIL import Image
from support.core import INPUT, ORIGIN, FakeProvider, client_for, login, wait_finished

from novelai_api import generations
from novelai_api.db import Database
from novelai_api.generations import (
    EXPERIMENT_ROWS,
    ExperimentConflict,
    GeneratedImage,
    GenerationRequest,
    JobStore,
)

EXPERIMENT = str(UUID(int=0xABC))
OTHER_EXPERIMENT = str(UUID(int=102))


def legacy_database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "synthetic.sqlite3")
    database.migrate()
    with database.connect(write=True) as connection:
        connection.execute("DROP TABLE mirrored_images")
        for scene_table in ("comfy_character_presets", "comfy_character_seeds",
                            "comfy_pose_presets", "comfy_scene_drafts"):
            connection.execute(f"DROP TABLE {scene_table}")
        connection.execute("DROP TABLE dataset_collection_members")
        connection.execute("DROP TABLE dataset_collections")
        for comfy_table in (
                "tag_glossary", "comfy_run_item_plans", "review_tag_filters", "image_caption_tags",
                "dataset_review_items",
                "dataset_review_requests",
                "comfy_training_sets", "comfy_base_uploads",
                "style_presets", "comfy_trainings", "comfy_images", "comfy_run_items", "comfy_runs",
                            "comfy_template_revisions", "comfy_templates", "comfy_provision_jobs",
                            "comfy_profiles", "comfy_servers"):
            connection.execute(f"DROP TABLE {comfy_table}")
        connection.execute("DROP TABLE experiment_membership")
        connection.execute("PRAGMA user_version = 17")
        connection.executemany(
            "INSERT INTO users VALUES (?, ?, 1)", [("alice", "alice"), ("bob", "bob")],
        )
    return database


def context(ordinal: str = "1", total: str = "9", *, dataset: bool = True) -> dict:
    result = {"id": EXPERIMENT, "ordinal": ordinal, "total": total}
    if dataset:
        result.update(kind="dataset", item={"id": "synthetic-item", "prompt": "fixture"})
    else:
        result["weights"] = [{"tag_index": 0, "label": "fixture", "weight": "1"}]
    return result


def insert_legacy(
    connection: sqlite3.Connection, index: int, experiment: dict | None, *,
    owner: str = "alice", status: str = "succeeded", count: int = 2,
    reference: bool = False, settings: str | None = None,
) -> str:
    # Reversed UUID ordering catches accidental replacement of creation rowid order.
    job_id = str(UUID(int=1_000_000 - index))
    parameters = {**INPUT, "seed": 77}
    if experiment is not None:
        parameters["experiment"] = experiment
    if reference:
        parameters["model"] = "nai-diffusion-4-5-full"
        parameters["reference"] = {
            "mode": "vibe", "images": [{"id": str(UUID(int=99)), "sha256": "a" * 64}],
        }
    connection.execute(
        "INSERT INTO generation_jobs (id, user_id, positive_prompt, negative_prompt, "
        "settings_json, effective_seed, status, image_count, created_at, updated_at) "
        "VALUES (?, ?, 'synthetic prompt', '', ?, 77, ?, ?, ?, ?)",
        (job_id, owner, settings if settings is not None else json.dumps(parameters),
         status, count, index + 10, index + 20),
    )
    return job_id


def test_backfill_preserves_valid_legacy_semantics_and_frozen_rows(tmp_path: Path) -> None:
    database = legacy_database(tmp_path)
    upper = {**context(), "id": EXPERIMENT.upper()}
    with database.connect(write=True) as connection:
        valid = [insert_legacy(connection, 1, context()),
                 insert_legacy(connection, 2, context(dataset=False)),
                 insert_legacy(connection, 3, upper, reference=True)]
        for index, settings in enumerate((
            "not-json", "[]", "{}", '{"experiment":null}',
            json.dumps({"experiment": {**context(), "ordinal": "0"}}),
            json.dumps({"experiment": {**context(), "ordinal": "10"}}),
            json.dumps({"experiment": {"id": EXPERIMENT, "ordinal": "1", "total": "1"}}),
        ), start=10):
            insert_legacy(connection, index, None, settings=settings)
        before = [tuple(row) for row in connection.execute("SELECT rowid,* FROM generation_jobs")]
    assert not database.check_ready()
    database.migrate()
    with database.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 34
        assert [tuple(row) for row in connection.execute(
            "SELECT rowid,* FROM generation_jobs",
        )] == before
        rows = connection.execute(
            "SELECT job_id, experiment_id, kind, has_reference, row_order "
            "FROM experiment_membership ORDER BY row_order",
        ).fetchall()
        assert [row["job_id"] for row in rows] == valid
        assert [tuple(row)[1:] for row in rows] == [
            (EXPERIMENT, "dataset", 0, 1), (EXPERIMENT, None, 0, 2),
            (EXPERIMENT.upper(), "dataset", 1, 3),
        ]
    database.migrate()
    assert database.check_ready()


def test_failed_backfill_rolls_back_schema_and_version_then_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = legacy_database(tmp_path)
    with database.connect(write=True) as connection:
        for index in range(1, 4):
            insert_legacy(connection, index, context(str(index)))
    validate = generations._valid_experiment
    calls = 0

    def interrupted(settings: str) -> int:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("synthetic backfill interruption")
        return validate(settings)

    with monkeypatch.context() as patch:
        patch.setattr(generations, "_valid_experiment", interrupted)
        with pytest.raises(sqlite3.OperationalError):
            database.migrate()
    with database.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 17
        assert connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='experiment_membership'",
        ).fetchone() is None
        assert connection.execute("SELECT count(*) FROM generation_jobs").fetchone()[0] == 3
    database.migrate()
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM experiment_membership").fetchone()[0] == 3
    assert database.check_ready()


@pytest.mark.parametrize(("history_size", "target_size"), [
    pytest.param(1000, 3, id="1000"),
    pytest.param(10000, 3, id="10000"),
    pytest.param(10000, 10000, id="10000-member-target"),
])
def test_reads_validate_only_returned_requests_and_use_experiment_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, history_size: int, target_size: int,
) -> None:
    database = legacy_database(tmp_path)
    with database.connect(write=True) as connection:
        for index in range(1, history_size + 1):
            member = context(str(index), str(history_size))
            if index > target_size:
                member["id"] = OTHER_EXPERIMENT
            insert_legacy(connection, index, member)
        insert_legacy(connection, history_size + 1, context(), owner="bob")
    database.migrate()
    store = JobStore(database)
    parsed = []
    original = GenerationRequest.model_validate

    def page_only(value, *args, **kwargs):
        parsed.append(value["experiment"]["ordinal"])
        return original(value, *args, **kwargs)

    def no_history_validation(_value):
        pytest.fail("A read must not validate unreturned experiment JSON")

    monkeypatch.setattr(GenerationRequest, "model_validate", page_only)
    monkeypatch.setattr(generations, "_valid_experiment", no_history_validation)
    summary, items, next_offset = store.experiment("alice", EXPERIMENT, limit=1, offset=1)
    assert summary.group_count == summary.member_count == target_size
    assert len(items) == 1 and next_offset == 2 and parsed == ["2"]
    assert len(store.experiments("alice", limit=20, offset=0).items) == (
        1 if target_size == history_size else 2
    )
    assert parsed == ["2"]
    assert store.rename_experiment("alice", EXPERIMENT, "synthetic name")
    assert store.experiment("bob", OTHER_EXPERIMENT, limit=1, offset=0) is None
    with database.connect() as connection:
        plan = connection.execute(
            "EXPLAIN QUERY PLAN " + EXPERIMENT_ROWS
            + "SELECT * FROM experiment_rows WHERE experiment_id = ? "
            "ORDER BY length(ordinal), ordinal, row_order LIMIT ? OFFSET ?",
            ("alice", EXPERIMENT, 2, 1),
        ).fetchall()
    descriptions = [row["detail"] for row in plan]
    assert any("experiment_membership_owner_order" in item for item in descriptions)
    assert not any("TEMP B-TREE FOR ORDER BY" in item for item in descriptions)


def test_summary_order_and_live_review_state_match_legacy_contract(tmp_path: Path) -> None:
    database = legacy_database(tmp_path)
    huge = "9" * 1000
    with database.connect(write=True) as connection:
        failed = insert_legacy(connection, 1, context("2", huge), status="failed", count=0)
        original = insert_legacy(connection, 2, context("1", huge), reference=True)
        rerun = insert_legacy(connection, 3, {
            **context("1", huge), "rerun_of": original,
        }, count=3)
        last = insert_legacy(connection, 4, context(huge, huge), count=1)
        differing_total = insert_legacy(connection, 5, context("3", "3"), count=4)
        pending = insert_legacy(connection, 6, context("4", huge), status="queued", count=0)
        insert_legacy(connection, 7, context("1", huge), owner="bob")
    database.migrate()
    store = JobStore(database)
    summaries = {item.total: item for item in store.experiments("alice", limit=20, offset=0).items}
    main = summaries[huge]
    assert main.kind == "dataset" and main.dataset_type == "character"
    assert (main.group_count, main.member_count, main.completed_count, main.image_count) == (
        4, 6, 3, 6,
    )
    assert (main.created_at, main.updated_at, main.cover_job_id) == (11, 26, original)
    assert summaries["3"].group_count == 1 and summaries["3"].member_count == 6
    _summary, items, _next = store.experiment("alice", EXPERIMENT, limit=20, offset=0)
    assert [item.id for item in items] == [original, rerun, failed, differing_total, pending, last]
    store.set_discarded("alice", original, 0, True)
    with database.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO purged_images (user_id,job_id,image_index,created_at) VALUES (?, ?, 0, 1)",
            ("alice", rerun),
        )
    assert store.rename_experiment("alice", EXPERIMENT, "renamed")
    main = {item.total: item for item in store.experiments("alice", limit=20, offset=0).items}[huge]
    assert main.cover_job_id == last and main.image_count == 6 and main.name == "renamed"
    assert store.set_captions("alice", EXPERIMENT, [(original, "synthetic caption")]) is None
    assert store.set_captions("bob", EXPERIMENT, [(original, "other caption")]) == original
    assert store.delete("alice", last) == "deleted"
    with database.connect() as connection:
        assert connection.execute(
            "SELECT 1 FROM experiment_membership WHERE job_id = ?", (last,),
        ).fetchone() is None
    assert store.image_metadata("bob", original) is None
    assert store.image_metadata("alice", original).image_count == 2


def test_job_and_membership_publish_in_one_transaction(tmp_path: Path) -> None:
    database = legacy_database(tmp_path)
    database.migrate()
    store = JobStore(database)
    parameters = GenerationRequest(**INPUT, seed=77, experiment=context(dataset=False))
    with database.connect(write=True) as connection:
        connection.execute(
            "CREATE TRIGGER synthetic_reject_membership BEFORE INSERT ON experiment_membership "
            "BEGIN SELECT RAISE(ABORT, 'synthetic rejection'); END",
        )
    with pytest.raises(sqlite3.IntegrityError, match="synthetic rejection"):
        store.create("alice", parameters)
    with database.connect(write=True) as connection:
        assert connection.execute("SELECT count(*) FROM generation_jobs").fetchone()[0] == 0
        connection.execute("DROP TRIGGER synthetic_reject_membership")
    job = store.create("alice", parameters)
    with pytest.raises(ExperimentConflict):
        store.create("alice", parameters)
    with pytest.raises(ExperimentConflict):
        store.create("alice", parameters.model_copy(update={
            "experiment": parameters.experiment.model_copy(update={"ordinal": "2", "total": "10"}),
        }))
    assert store.delete("alice", job) == "active"


def test_generated_image_routes_do_not_load_full_request_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(tmp_path / "image-route.sqlite3")
    database.migrate()
    output = io.BytesIO()
    Image.new("RGB", (32, 32), (70, 90, 110)).save(output, format="PNG")
    provider = FakeProvider([GeneratedImage(output.getvalue(), "image/png")])
    with client_for(database, provider) as client:
        login(client, database, "alice")
        job = client.post(
            "/api/generations", json={**INPUT, "sample_count": 1}, headers=ORIGIN,
        ).json()["id"]
        assert wait_finished(client, job)["status"] == "succeeded"

        def reject_request(*_args, **_kwargs):
            pytest.fail("Serving retained bytes must not load a generation request")

        monkeypatch.setattr(GenerationRequest, "model_validate", reject_request)
        path = f"/api/generation-results/{job}/images/0"
        assert client.get(path).status_code == 200
        assert client.get(path + "/thumbnail").status_code == 200
        assert client.get(f"/api/generation-results/{job}/images/1").status_code == 404
        assert client.get(f"/api/generation-results/{job}/images/-1/thumbnail").status_code == 404
        login(client, database, "bob")
        assert client.get(path).status_code == 404
        assert client.get(path + "/thumbnail").status_code == 404
