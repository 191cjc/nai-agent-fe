"""Gemini image groups: MockTransport and fakes only, never the paid relay."""

import base64
import io
import json
import re
import sqlite3
import time
from importlib.resources import files
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
from test_character_runs import (  # noqa: F401
    ReferenceProvider,
    database,
    owner,
    png,
    pump,
)
from test_character_workflows import selected
from test_generations import INPUT, ORIGIN, login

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
from novelai_api.gemini_images import GeminiImageProvider
from novelai_api.generations import (
    GenerationManager,
    GenerationRequest,
    ProviderFailure,
    ReferenceImageUse,
    ResultCache,
)
from novelai_api.reference_images import ReferenceImageStore
from novelai_api.style_experiments import RunStore, StyleExperimentService

GEMINI_INPUT = {
    **INPUT, "model": "gemini-3.1-flash-image", "sampler": "gemini-image", "steps": 1,
    "cfg_scale": 0, "quality": False, "negative_prompt": "", "width": 1024,
    "height": 1536, "sample_count": 1, "positive_prompt": "",
}


def real_png(width=8, height=12, color=(10, 20, 30)) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (width, height), color).save(output, format="PNG")
    return output.getvalue()


def real_jpeg(width=8, height=12) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (width, height), (200, 100, 50)).save(output, format="JPEG")
    return output.getvalue()


def gemini_run(reference_ids, **changes):
    return DatasetRunCreate.model_validate({
        "id": str(uuid4()),
        "parameters": {**GEMINI_INPUT, "style_prompt": "anime coloring", "seed": 3},
        "items": [{"id": "sit", "prompt": "sitting, park"}, {"id": "run", "prompt": "running"}],
        "character": {"traits": "1girl, katana", "mode": "gemini",
                      "reference_ids": [str(value) for value in reference_ids]},
        **changes,
    })


def gemini_group(images=1, samples=1, **reference):
    return GenerationRequest.model_validate({
        **GEMINI_INPUT, "style_prompt": "watercolor", "positive_prompt": "1girl, katana, sitting",
        "sample_count": samples,
        "experiment": {"id": str(uuid4()), "ordinal": "1", "total": "1", "kind": "dataset",
                       "item": {"id": "sit", "prompt": "sitting"}},
        "reference": {"mode": "gemini", "images": [
            {"id": str(uuid4()), "sha256": f"{index:064x}"} for index in range(images)
        ], **reference},
    })


def image_reply(data=None, mime="image/jpeg"):
    return {"candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [
        {"text": "thinking", "thought": True},
        {"inlineData": {"mimeType": mime,
                        "data": base64.b64encode(data or real_jpeg()).decode()},
         "thoughtSignature": "c2lnbmF0dXJl"},
    ]}}]}


def relay(status=200, body=None):
    calls = []

    def handler(request: httpx.Request):
        calls.append(request)
        return httpx.Response(status, json=body if body is not None else image_reply())

    return httpx.MockTransport(handler), calls


def provider(transport):
    return GeminiImageProvider(
        "https://relay.example/gemini/", "relay-token-secret", "gemini-x", transport=transport,
    )


def test_generate_content_request_converts_jpeg_and_redacts_snapshot() -> None:
    transport, calls = relay()
    recorded = []
    images = provider(transport).generate_with_request(
        gemini_group(images=2, samples=2, key_traits="red scarf"), recorded.append,
        references=[real_png(), real_jpeg()],
    )
    # Gemini allows one candidate: two images are two calls with the same body.
    assert len(calls) == 2 and calls[0].content == calls[1].content
    request = calls[0]
    assert str(request.url) == (
        "https://relay.example/gemini/v1beta/models/gemini-x:generateContent"
    )
    assert request.headers["authorization"] == "Bearer relay-token-secret"
    body = json.loads(request.content)
    parts = body["contents"][0]["parts"]
    assert [part["inlineData"]["mimeType"] for part in parts[:2]] == ["image/png", "image/jpeg"]
    assert base64.b64decode(parts[0]["inlineData"]["data"]) == real_png()
    assert "Scene and pose: sitting" in parts[2]["text"]
    assert "Key identity features (must be clearly visible and exact): red scarf" in (
        parts[2]["text"]
    )
    assert body["generationConfig"] == {
        "responseModalities": ["IMAGE"],
        "imageConfig": {"aspectRatio": "2:3", "imageSize": "1K"},
    }
    assert len(images) == 2
    for image in images:
        assert image.mime_type == "image/png" and image.data.startswith(b"\x89PNG")
        assert Image.open(io.BytesIO(image.data)).size == (8, 12)
    snapshot = recorded[0]
    assert len(recorded) == 1
    assert snapshot["provider"] == "gemini-image" and snapshot["model"] == "gemini-x"
    assert snapshot["aspect_ratio"] == "2:3" and snapshot["n"] == 2
    assert [image["byte_size"] for image in snapshot["images"]] == [
        len(real_png()), len(real_jpeg()),
    ]
    serialized = json.dumps(snapshot)
    assert "relay-token-secret" not in serialized
    assert base64.b64encode(real_png()).decode() not in serialized


@pytest.mark.parametrize(("size", "aspect"), [
    ((1024, 1536), "2:3"), ((1024, 1024), "1:1"), ((1536, 1024), "3:2"),
    ((1152, 1536), "3:4"), ((1024, 1280), "4:5"), ((2048, 1152), "16:9"),
    ((1344, 576), "21:9"), ((256, 2048), "1:8"),
])
def test_canvas_maps_to_gemini_aspect_ratio(size, aspect) -> None:
    transport, calls = relay()
    group = gemini_group()
    group.width, group.height = size
    provider(transport).generate_with_request(group, lambda _a: None, references=[real_png()])
    assert json.loads(calls[0].content)["generationConfig"]["imageConfig"]["aspectRatio"] == (
        aspect
    )


@pytest.mark.parametrize(("status", "body", "code"), [
    (401, {"error": {"code": 401, "status": "UNAUTHENTICATED"}}, "provider_auth_error"),
    (403, {"error": {"code": 403, "status": "PERMISSION_DENIED"}}, "provider_auth_error"),
    (429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message":
                     "You exceeded your current quota. Quota exceeded for metric: "
                     "generate_content_free_tier_requests, limit: 0"}},
     "insufficient_balance"),
    (429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message":
                     "You exceeded your current quota. limit: 20, retry in 30s"}},
     "provider_rate_limited"),
    (400, {"error": {"code": 400, "message": "Request blocked by safety policy"}},
     "content_policy"),
    (400, {"error": {"code": 400, "status": "INVALID_ARGUMENT"}}, "invalid_request"),
    (500, {"error": {"code": 500, "status": "INTERNAL"}}, "outcome_unknown"),
    (503, {"error": {"code": 503, "status": "UNAVAILABLE"}}, "outcome_unknown"),
    (200, {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}, "content_policy"),
    (200, {"candidates": [{"finishReason": "IMAGE_SAFETY", "content": {"parts": []}}]},
     "content_policy"),
    (200, {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "no"}]}}]},
     "invalid_result"),
    (200, {"candidates": []}, "invalid_result"),
    (200, image_reply(b"not an image"), "invalid_result"),
])
def test_status_and_block_mapping(status, body, code, caplog) -> None:
    transport, _calls = relay(status, body)
    with pytest.raises(ProviderFailure) as raised:
        provider(transport).generate_with_request(
            gemini_group(), lambda _a: None, references=[real_png()],
        )
    assert raised.value.code == code
    assert "relay-token-secret" not in caplog.text


def test_transport_failures_distinguish_unsent_from_uncertain() -> None:
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    def connect_timeout(request):
        raise httpx.ConnectTimeout("handshake-slow", request=request)

    def stall(request):
        raise httpx.ReadTimeout("slow", request=request)

    for handler, code in (
        (refuse, "provider_unavailable"),
        (connect_timeout, "provider_unavailable"),
        (stall, "outcome_unknown"),
    ):
        with pytest.raises(ProviderFailure) as raised:
            provider(httpx.MockTransport(handler)).generate_with_request(
                gemini_group(), lambda _a: None, references=[real_png()],
            )
        assert raised.value.code == code


def test_later_sample_failure_fails_whole_group_without_retry() -> None:
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 2:
            return httpx.Response(500, json={"error": {"code": 500}})
        return httpx.Response(200, json=image_reply())

    with pytest.raises(ProviderFailure) as raised:
        provider(httpx.MockTransport(handler)).generate_with_request(
            gemini_group(samples=3), lambda _a: None, references=[real_png()],
        )
    assert raised.value.code == "outcome_unknown" and len(calls) == 2


def test_wrong_mode_or_missing_references_are_refused_before_sending() -> None:
    transport, calls = relay()
    with pytest.raises(ProviderFailure):
        provider(transport).generate_with_request(gemini_group(), lambda _a: None, references=[])
    gpt = GenerationRequest.model_validate({
        **gemini_group().model_dump(mode="json"), "sampler": "gpt-image", "width": 1024,
        "height": 1536, "reference": {"mode": "gpt", "images": [
            {"id": str(uuid4()), "sha256": "0" * 64}]},
    })
    with pytest.raises(ProviderFailure):
        provider(transport).generate_with_request(gpt, lambda _a: None, references=[real_png()])
    assert calls == []


@pytest.mark.parametrize("change", [
    {"width": 832, "height": 1216}, {"sampler": "gpt-image"}, {"steps": 28},
    {"cfg_scale": 5}, {"quality": True}, {"negative_prompt": "lowres"},
])
def test_gemini_groups_reject_novelai_and_gpt_settings(change) -> None:
    with pytest.raises(ValidationError):
        GenerationRequest.model_validate({**gemini_group().model_dump(mode="json"), **change})


@pytest.mark.parametrize("reference", [
    {"gpt_quality": "high"}, {"strength": 0.5}, {"reference_strength": 0.5},
])
def test_gemini_reference_rejects_other_mode_settings(reference) -> None:
    with pytest.raises(ValidationError):
        gemini_group(**reference)


def test_gemini_concurrency_and_traits_are_accepted_for_gemini_runs() -> None:
    run = gemini_run([uuid4()], gpt_concurrency=3)
    assert run.gpt_concurrency == 3
    with pytest.raises(ValidationError):
        DatasetRunCreate.model_validate({
            **run.model_dump(mode="json"),
            "character": {**run.character.model_dump(mode="json"), "gpt_quality": "high"},
        })


class GeminiFake(ReferenceProvider):
    pass


def test_runs_dispatch_gemini_groups_to_gemini_provider_only(database: Database) -> None:  # noqa: F811
    user = owner(database)
    store = ReferenceImageStore(database)
    images = [store.add(user, png(width=512 + 64 * index), source="upload") for index in range(2)]
    nai, gpt, gemini = ReferenceProvider(), ReferenceProvider(), GeminiFake()
    manager = GenerationManager(
        database, nai, cache=ResultCache(), gpt_provider=gpt, gemini_provider=gemini,
        gemini_parallelism=2,
    )
    service = StyleExperimentService(database, manager)
    run = service.store.create(
        user, gemini_run([image.id for image in images]),
        references=[ReferenceImageUse(id=image.id, sha256=image.sha256) for image in images],
    )
    assert run.lane == "gemini"
    manager.start()
    try:
        ended = pump(service, user, run.id)
    finally:
        service.stop()
        manager.stop()
    assert ended.succeeded_count == "2" and nai.calls == [] and gpt.calls == []
    assert [refs for _call, refs in gemini.calls] == [[png(512), png(576)]] * 2
    assert all(call.reference.mode == "gemini" for call, _refs in gemini.calls)


def test_unconfigured_gemini_groups_finish_unavailable(database: Database) -> None:  # noqa: F811
    user = owner(database)
    image = ReferenceImageStore(database).add(user, png(), source="upload")
    manager = GenerationManager(database, ReferenceProvider(), cache=ResultCache())
    service = StyleExperimentService(database, manager)
    run = service.store.create(
        user, gemini_run([image.id]),
        references=[ReferenceImageUse(id=image.id, sha256=image.sha256)],
    )
    manager.start()
    try:
        ended = pump(service, user, run.id)
    finally:
        service.stop()
        manager.stop()
    assert ended.failed_count == "2"
    with database.connect() as connection:
        codes = {row[0] for row in connection.execute("SELECT error_code FROM generation_jobs")}
    assert codes == {"gemini_image_unavailable"}


def test_api_capabilities_runs_concurrency_and_continuation(database: Database) -> None:  # noqa: F811
    for configured in (False, True):
        app = create_app(
            Settings(database.path, "https://testserver", gemini_image_concurrency=3,
                     gemini_image_model="gemini-server-model"),
            database, image_provider=ReferenceProvider(), result_cache=ResultCache(),
            gemini_image_provider=GeminiFake() if configured else None,
        )
        app.state.experiments._interval = 0.01
        with TestClient(app, base_url="https://testserver") as client:
            login(client, database, f"user-{configured}")
            capabilities = client.get("/api/capabilities").json()
            assert capabilities["gemini_image"] is configured
            assert capabilities["gemini_image_model"] == (
                "gemini-server-model" if configured else None
            )
            assert capabilities["gemini_concurrency_max"] == (3 if configured else None)
            assert capabilities["gpt_image"] is False
            reference = client.post(
                "/api/reference-images", content=png(),
                headers={**ORIGIN, "Content-Type": "image/png"},
            ).json()
            payload = gemini_run([reference["id"]]).model_dump(mode="json")
            created = client.post("/api/dataset-runs", json=payload, headers=ORIGIN)
            if not configured:
                assert created.status_code == 503
                assert created.json()["code"] == "gemini_image_unavailable"
                continue
            too_many = client.post("/api/dataset-runs", headers=ORIGIN, json={
                **payload, "id": str(uuid4()), "gpt_concurrency": 4,
            })
            assert too_many.status_code == 422
            assert too_many.json()["code"] == "gpt_concurrency_too_high"
            assert created.status_code == 202 and created.json()["lane"] == "gemini"
            run_id = created.json()["id"]
            changed = client.put(
                f"/api/style-experiment-runs/{run_id}/parallelism",
                json={"parallelism": 2}, headers=ORIGIN,
            )
            assert changed.status_code in (200, 409)
            deadline = time.monotonic() + 3
            while client.get(f"/api/style-experiment-runs/{run_id}").json()["status"] != (
                "completed"
            ):
                assert time.monotonic() < deadline
                time.sleep(0.01)


def test_continuation_records_current_gemini_model(database: Database) -> None:  # noqa: F811
    user = owner(database)
    image = ReferenceImageStore(database).add(user, png(), source="upload")
    store = RunStore(database)
    run = store.create(
        user, gemini_run([image.id], gpt_concurrency=2),
        references=[ReferenceImageUse(id=image.id, sha256=image.sha256)],
    )
    with database.connect(write=True) as connection:
        connection.execute(
            "UPDATE style_experiment_runs SET status = 'stopped' WHERE id = ?", (run.id,),
        )
    continued = store.continue_run(
        user, run.id, uuid4(), lambda _user, _id: image.sha256,
        gpt_model="gpt-now", gemini_model="gemini-now",
    )
    assert continued.lane == "gemini" and continued.parameters.model == "gemini-now"
    assert continued.parallelism == 2


def test_schema29_upgrade_rebuilds_lane_check_and_keeps_runs_and_inflight(tmp_path) -> None:
    path = tmp_path / "upgrade.sqlite3"
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    for version, filename in MIGRATIONS:
        if version <= 29:
            connection.executescript(
                files("novelai_api").joinpath("migrations", filename).read_text(),
            )
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 29
    connection.execute("INSERT INTO users (id, label, created_at) VALUES ('u1', 'synthetic', 1)")
    rows = [("r1", "gpt", 3, "1", "job-1"), ("r2", "novelai", None, None, None)]
    for run_id, lane, parallelism, ordinal, job in rows:
        connection.execute(
            "INSERT INTO style_experiment_runs (user_id, id, definition_json, total, seed, "
            "status, created_at, updated_at, lane, parallelism, current_ordinal, "
            "current_job_id) VALUES ('u1', ?, '{}', '2', 5, 'running', 1, 1, ?, ?, ?, ?)",
            (run_id, lane, parallelism, ordinal, job),
        )
    connection.execute(
        "INSERT INTO style_experiment_inflight VALUES ('u1', 'r1', 'job-1', '1')",
    )
    before = connection.execute(
        "SELECT rowid, * FROM style_experiment_runs ORDER BY rowid",
    ).fetchall()
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "UPDATE style_experiment_runs SET lane = 'gemini' WHERE id = 'r2'",
        )
    connection.close()
    upgraded = Database(path)
    upgraded.migrate()
    with upgraded.connect(write=True) as migrated:
        assert migrated.execute("PRAGMA user_version").fetchone()[0] == 32
        after = [tuple(row) for row in migrated.execute(
            "SELECT rowid, * FROM style_experiment_runs ORDER BY rowid",
        ).fetchall()]
        assert after == [tuple(row) for row in before]
        assert [tuple(row) for row in migrated.execute(
            "SELECT * FROM style_experiment_inflight",
        )] == [("u1", "r1", "job-1", "1")]
        migrated.execute("UPDATE style_experiment_runs SET lane = 'gemini' WHERE id = 'r2'")
        with pytest.raises(sqlite3.IntegrityError):
            migrated.execute("UPDATE style_experiment_runs SET lane = 'other' WHERE id = 'r2'")
        migrated.execute("DELETE FROM style_experiment_runs WHERE id = 'r1'")
        assert migrated.execute(
            "SELECT count(*) FROM style_experiment_inflight",
        ).fetchone()[0] == 0
    assert upgraded.check_ready()


# The migration list as registered in db.py (version, file); the test replays 1..29.
MIGRATIONS = [
    (int(version), name) for version, name in re.findall(
        r'\((\d+), "(\d{4}_[a-z0-9_]+\.sql)"\)',
        files("novelai_api").joinpath("db.py").read_text(),
    )
]


@pytest.fixture
def gstate(tmp_path):
    database = Database(tmp_path / "synthetic.sqlite3")  # noqa: F811
    database.migrate()
    user = owner(database)
    fake = ReferenceProvider()
    manager = GenerationManager(
        database, fake, gpt_provider=fake, gemini_provider=fake, cache=ResultCache(),
        gpt_parallelism=3, gemini_parallelism=2,
    )
    manager.start()
    store = WorkflowStore(database, manager, RunStore(database))
    service = WorkflowService(store, AdviceService(None), interval=0.01)
    reference = ReferenceImageStore(database).add(user, png(), source="upload")
    draft = WorkflowDraft(source_reference_ids=[reference.id])
    detail = store.create(user, WorkflowCreate(id=uuid4(), name="Synthetic character", draft=draft))
    yield database, user, manager, store, service, detail, fake
    manager.stop()


def test_all_gemini_launch_runs_both_pools_on_gemini_with_gpt_slot_settings(gstate):
    database, user, manager, store, _service, detail, _fake = gstate  # noqa: F811
    ready = selected(gstate, review=True, configs=True)
    draft = ready.draft.model_dump(mode="json")
    draft["dataset_mode"] = "gemini"
    draft["gpt"].update(gpt_quality="high", gpt_concurrency=2)
    draft["gpt"]["parameters"]["sample_count"] = 2
    draft["novelai"]["items"] = [
        {"id": "wide", "prompt": "lying", "width": 1216, "height": 832},
        {"id": "plain", "prompt": "standing"},
    ]
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=draft,
    ))
    assert ready.draft.dataset_mode == "gemini"
    manager.provider = manager.gpt_provider = None
    launch = store.launch(user, detail.id, WorkflowOperation(
        operation_id=uuid4(), expected_version=ready.version,
    ), gpt_model="server-gpt", gemini_model="server-gemini")
    for branch, run in (("gpt", launch.gpt_run), ("novelai", launch.novelai_run)):
        assert run.lane == "gemini" and run.character.mode == "gemini"
        assert run.character.gpt_quality is None
        assert run.parameters.model == "server-gemini"
        assert run.parameters.sampler == "gemini-image"
        assert (run.parameters.width, run.parameters.height) == (1024, 1536)
        assert run.sample_count == 2 and run.parallelism == 2
        assert store.runs.name(user, run.id).endswith(
            f"内容库{'一' if branch == 'gpt' else '二'} · Gemini",
        )
    assert [(item.width, item.height) for item in launch.novelai_run.items] == [
        (1536, 1024), (None, None),
    ]
    manager.gemini_provider = None
    with pytest.raises(WorkflowFailure) as refused:
        store.launch(user, detail.id, WorkflowOperation(
            operation_id=uuid4(), expected_version=ready.version,
        ), gpt_model="server-gpt", gemini_model="server-gemini")
    assert refused.value.code == "provider_unavailable"
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM style_experiment_runs").fetchone()[0] == 2


def test_gemini_preparation_uses_gemini_lane_sizes_and_model(gstate):
    _db, user, manager, store, service, detail, fake = gstate
    draft = detail.draft.model_dump(mode="json")
    draft["preparation"] = {"provider": "gemini", "width": 1536, "height": 1024,
                            "quality": "low"}
    saved = store.save(user, detail.id, WorkflowSave(
        expected_version=detail.version, name=detail.name, draft=draft,
    ))
    assert saved.draft.preparation.provider == "gemini"
    with pytest.raises(ValidationError):
        WorkflowDraft.model_validate({**draft, "preparation": {
            "provider": "gemini", "width": 832, "height": 1216}})
    manager.gpt_provider = None
    store.prepare(user, detail.id, WorkflowPreparation(
        operation_id=uuid4(), expected_version=saved.version, views=["front"],
    ), model="server-gpt", gemini_model="server-gemini")
    for _ in range(200):
        service.tick()
        revisions = store.revisions(user, detail.id, limit=10, offset=0).items
        if revisions and all(r.status == "succeeded" for r in revisions):
            break
        time.sleep(0.01)
    else:
        raise AssertionError("Gemini preparation did not finish")
    parameters = fake.calls[-1][0]
    assert parameters.preparation.provider == "gemini"
    assert parameters.preparation.quality == "high"
    assert parameters.model == "server-gemini" and parameters.sampler == "gemini-image"
    assert (parameters.width, parameters.height) == (1536, 1024)
    assert manager.lane(parameters) == "gemini"
    manager.gemini_provider = None
    with pytest.raises(WorkflowFailure) as refused:
        store.prepare(user, detail.id, WorkflowPreparation(
            operation_id=uuid4(), expected_version=saved.version, views=["side"],
        ), model="server-gpt", gemini_model="server-gemini")
    assert refused.value.code == "gemini_image_unavailable"


def test_gpt_preparation_and_dataset_modes_keep_legacy_canonical_bytes():
    draft = WorkflowDraft.model_validate({"preparation": {"width": 1024, "height": 1536}})
    assert "provider" not in draft.model_dump_json()
    assert "dataset_mode" not in draft.model_dump_json()
    gemini = WorkflowDraft.model_validate({"dataset_mode": "gemini", "preparation": {
        "provider": "gemini", "width": 1024, "height": 1536}})
    assert '"provider":"gemini"' in gemini.model_dump_json()
    assert '"dataset_mode":"gemini"' in gemini.model_dump_json()


def test_schema30_to_31_adds_nullable_gemini_run_id_idempotently(tmp_path) -> None:
    path = tmp_path / "upgrade30.sqlite3"
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    for version, filename in MIGRATIONS:
        if version <= 30:
            connection.executescript(
                files("novelai_api").joinpath("migrations", filename).read_text(),
            )
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 30
    connection.execute("INSERT INTO users (id, label, created_at) VALUES ('u1', 'synthetic', 1)")
    wf_id, launch_id, gpt_id, nai_id = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
    connection.execute(
        "INSERT INTO character_workflows (user_id, id, name, version, draft_json, create_json, "
        "created_at, updated_at) VALUES ('u1', ?, 'Hero', 1, '{}', '{}', 1, 1)",
        (wf_id,),
    )
    connection.execute(
        "INSERT INTO character_workflow_launches (user_id, workflow_id, id, request_json, "
        "snapshot_json, draft_version, gpt_run_id, novelai_run_id, created_at) "
        "VALUES ('u1', ?, ?, '{}', '{}', 1, ?, ?, 1)",
        (wf_id, launch_id, gpt_id, nai_id),
    )
    connection.close()
    upgraded = Database(path)
    upgraded.migrate()
    upgraded.migrate()
    with upgraded.connect() as migrated:
        assert migrated.execute("PRAGMA user_version").fetchone()[0] == 32
        row = migrated.execute(
            "SELECT gpt_run_id, gemini_run_id, novelai_run_id FROM character_workflow_launches "
            "WHERE id = ?",
            (launch_id,),
        ).fetchone()
        assert (row["gpt_run_id"], row["gemini_run_id"], row["novelai_run_id"]) == (
            gpt_id, None, nai_id,
        )


def test_gpt_gemini_dual_mix_uses_independent_or_fallback_config(gstate):
    db, user, manager, store, _service, detail, _fake = gstate
    ready = selected(gstate, review=True, configs=True)
    draft = ready.draft.model_dump(mode="json")
    draft["dataset_mode"] = "gpt_gemini"
    draft["gpt"].update(gpt_quality="high", gpt_concurrency=1)
    draft["gpt"]["parameters"]["sample_count"] = 2
    draft["gemini"] = {
        **draft["gpt"],
        "gpt_quality": None,
        "gpt_concurrency": 2,
        "parameters": {
            **draft["gpt"]["parameters"],
            "sampler": "gemini-image",
            "model": "gemini-3.1-flash-image",
            "sample_count": 1,
        },
    }
    draft["novelai"]["items"] = [
        {"id": "wide", "prompt": "lying", "width": 1216, "height": 832},
        {"id": "plain", "prompt": "standing"},
    ]
    ready = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=draft,
    ))
    manager.provider = None
    op_id = uuid4()
    launch = store.launch(user, detail.id, WorkflowOperation(
        operation_id=op_id, expected_version=ready.version,
    ), gpt_model="server-gpt", gemini_model="server-gemini")
    assert launch.gpt_run is not None and launch.novelai_run is not None
    assert launch.gemini_run_id is None and launch.gemini_run is None
    assert launch.gpt_run.lane == "gpt" and launch.gpt_run.character.mode == "gpt"
    assert launch.gpt_run.sample_count == 2 and launch.gpt_run.parallelism == 1
    assert launch.novelai_run.lane == "gemini" and launch.novelai_run.character.mode == "gemini"
    assert launch.novelai_run.sample_count == 1 and launch.novelai_run.parallelism == 2
    assert launch.novelai_run.parameters.model == "server-gemini"
    assert [(item.width, item.height) for item in launch.novelai_run.items] == [
        (1536, 1024), (None, None),
    ]
    assert store.runs.name(user, launch.gpt_run.id).endswith(" · GPT")
    assert store.runs.name(user, launch.novelai_run.id).endswith(" · Gemini")
    # Replay returns original launch even if providers are gone.
    manager.gpt_provider = manager.gemini_provider = None
    replayed = store.launch(user, detail.id, WorkflowOperation(
        operation_id=op_id, expected_version=ready.version,
    ), gpt_model="server-gpt", gemini_model="server-gemini")
    assert (replayed.gpt_run_id, replayed.gemini_run_id, replayed.novelai_run_id) == (
        launch.gpt_run_id, None, launch.novelai_run_id,
    )
    with db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM style_experiment_runs").fetchone()[0] == 2


def test_triple_mix_all_launch_is_atomic_and_requires_three_queue_slots(gstate):
    db, user, manager, store, _service, detail, _fake = gstate
    ready = selected(gstate, review=True, configs=True)
    draft = ready.draft.model_dump(mode="json")
    draft["dataset_mode"] = "all"
    # Missing gemini slot fails 422 before creating any runs.
    saved_no_gemini = store.save(user, detail.id, WorkflowSave(
        expected_version=ready.version, name=ready.name, draft=draft,
    ))
    with pytest.raises(WorkflowFailure) as missing_slot:
        store.launch(user, detail.id, WorkflowOperation(
            operation_id=uuid4(), expected_version=saved_no_gemini.version,
        ), gpt_model="server-gpt", gemini_model="server-gemini")
    assert missing_slot.value.code == "workflow_configuration_invalid"

    draft["gemini"] = {
        **draft["gpt"],
        "gpt_quality": None,
        "gpt_concurrency": 2,
        "parameters": {
            **draft["gpt"]["parameters"],
            "style_prompt": "anime screencap, cel shading, lineart",
            "sampler": "gemini-image",
            "model": "gemini-3.1-flash-image",
            "sample_count": 1,
        },
        "items": [{"id": "gem-1", "prompt": "sitting, looking back"}],
        "styles": ["anime screencap, cel shading, lineart"],
    }
    saved = store.save(user, detail.id, WorkflowSave(
        expected_version=saved_no_gemini.version, name=ready.name, draft=draft,
    ))
    # Fill 8 of 10 unfinished slots -> only 2 slots free -> triple mix must roll back atomically.
    with db.connect(write=True) as connection:
        for index in range(8):
            connection.execute(
                "INSERT INTO style_experiment_runs (user_id, id, definition_json, total, seed, "
                "status, created_at, updated_at, lane) VALUES (?, ?, '{}', '1', 1, 'running', "
                "1, 1, 'novelai')",
                (user, f"busy-{index}"),
            )
    with pytest.raises(WorkflowFailure) as busy:
        store.launch(user, detail.id, WorkflowOperation(
            operation_id=uuid4(), expected_version=saved.version,
        ), gpt_model="server-gpt", gemini_model="server-gemini")
    assert busy.value.status == 409
    with db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM style_experiment_runs").fetchone()[0] == 8
        launches = connection.execute(
            "SELECT count(*) FROM character_workflow_launches"
        ).fetchone()[0]
        assert launches == 0

    # Free 1 slot (7 busy -> 3 free) -> all three branches succeed atomically.
    with db.connect(write=True) as connection:
        connection.execute("DELETE FROM style_experiment_runs WHERE id = 'busy-7'")
    op_id = uuid4()
    launch = store.launch(user, detail.id, WorkflowOperation(
        operation_id=op_id, expected_version=saved.version,
    ), gpt_model="server-gpt", gemini_model="server-gemini")
    assert launch.gpt_run and launch.gemini_run and launch.novelai_run
    assert launch.gpt_run.lane == "gpt" and launch.gpt_run.character.mode == "gpt"
    assert launch.gemini_run.lane == "gemini" and launch.gemini_run.character.mode == "gemini"
    assert launch.gemini_run.items[0].id == "gem-1"
    assert launch.novelai_run.lane == "novelai" and launch.novelai_run.character.mode == "precise"
    assert store.runs.name(user, launch.gpt_run.id).endswith(" · GPT")
    assert store.runs.name(user, launch.gemini_run.id).endswith(" · Gemini")
    assert store.runs.name(user, launch.novelai_run.id).endswith(" · NovelAI")
    # Replay returns all three branch IDs intact.
    replayed = store.launch(user, detail.id, WorkflowOperation(
        operation_id=op_id, expected_version=saved.version,
    ), gpt_model="server-gpt", gemini_model="server-gemini")
    assert (replayed.gpt_run_id, replayed.gemini_run_id, replayed.novelai_run_id) == (
        launch.gpt_run_id, launch.gemini_run_id, launch.novelai_run_id,
    )
    # Missing any provider refuses a new launch with 503.
    manager.provider = None
    with pytest.raises(WorkflowFailure) as no_nai:
        store.launch(user, detail.id, WorkflowOperation(
            operation_id=uuid4(), expected_version=saved.version,
        ), gpt_model="server-gpt", gemini_model="server-gemini")
    assert no_nai.value.code == "provider_unavailable"


def test_gemini_preparation_interleaves_labels_prioritizes_instructions_and_thinking() -> None:
    transport, calls = relay()
    recorded: list[dict] = []
    source_id, front_id, base_id = uuid4(), uuid4(), uuid4()
    request = GenerationRequest.model_validate({
        **GEMINI_INPUT,
        "positive_prompt": "Character reference preparation",
        "style_prompt": "",
        "preparation": {
            "workflow_id": str(uuid4()),
            "revision_id": str(uuid4()),
            "view": "left",
            "provider": "gemini",
            "source_references": [{"id": str(source_id), "sha256": "1" * 64}],
            "front_reference": {"id": str(front_id), "sha256": "2" * 64, "origin": "workflow"},
            "base_reference": {"id": str(base_id), "sha256": "3" * 64, "origin": "workflow"},
            "design_notes": "Gold brooch on anatomical left lapel; no sword.",
            "instruction": "Remove the cape completely and shorten the boots.",
        },
    })
    flash = GeminiImageProvider(
        "https://relay.example/gemini", "relay-token-secret", "gemini-3.1-flash-image",
        transport=transport,
    )
    images = flash.generate_with_request(
        request, recorded.append, references=[real_png(), real_jpeg(), real_png()],
    )
    assert len(images) == 1
    body = json.loads(calls[0].content)
    assert body["generationConfig"] == {
        "responseModalities": ["TEXT", "IMAGE"],
        "thinkingConfig": {"thinkingLevel": "HIGH"},
        "imageConfig": {"aspectRatio": "2:3", "imageSize": "1K"},
    }
    parts = body["contents"][0]["parts"]
    # Part 0 front-loads task + priority user instruction + confirmed design notes before any image.
    assert "text" in parts[0]
    assert "HIGHEST PRIORITY USER REVISION INSTRUCTION" in parts[0]["text"]
    assert "Remove the cape completely and shorten the boots." in parts[0]["text"]
    assert "Gold brooch on anatomical left lapel; no sword." in parts[0]["text"]
    # Images are interleaved with explicit role labels: source, confirmed front, base to revise.
    assert "completely unshaded anime character design sheet" in parts[0]["text"]
    assert "Source reference 1" in parts[1]["text"] and "inlineData" in parts[2]
    assert "ignore its rendering/art style" in parts[1]["text"]
    assert "pure flat local base colors" in parts[7]["text"]
    assert "Confirmed FRONT view anchor" in parts[3]["text"] and "inlineData" in parts[4]
    assert "BASE VERSION TO REVISE" in parts[5]["text"] and "inlineData" in parts[6]
    # Final part repeats user instruction & design notes for recency focus.
    assert "LEFT SIDE PROFILE facing image-left" in parts[0]["text"]
    assert "near arm hanging straight down at the side" in parts[0]["text"]
    assert "RIGHT half of this front view = NEAR side facing camera" in parts[3]["text"]
    assert "SIDE PROFILE ARMS & HANDS (CRITICAL)" in parts[7]["text"]
    assert "NEVER draw a T-pose or A-pose in side view" in parts[7]["text"]
    assert "NEVER draw floating, detached or extra hands" in parts[7]["text"]
    assert "standing T-pose" not in parts[0]["text"] and "standing T-pose" not in parts[7]["text"]
    assert "FINAL MANDATORY CHECK" in parts[7]["text"]
    assert "Remove the cape completely and shorten the boots." in parts[7]["text"]
    assert "Gold brooch on anatomical left lapel; no sword." in parts[7]["text"]
    assert recorded[0]["thinking_level"] == "HIGH"
    assert "Remove the cape completely" in recorded[0]["prompt"]

    # Non-3.1-flash models (e.g. pro or 2.5-flash) omit thinkingConfig while keeping labeled parts.
    pro_calls: list[httpx.Request] = []
    pro_transport, pro_calls = relay()
    pro = GeminiImageProvider(
        "https://relay.example/gemini", "relay-token-secret", "gemini-3-pro-image",
        transport=pro_transport,
    )
    pro_recorded: list[dict] = []
    pro.generate_with_request(
        request, pro_recorded.append, references=[real_png(), real_jpeg(), real_png()],
    )
    pro_body = json.loads(pro_calls[0].content)
    assert "thinkingConfig" not in pro_body["generationConfig"]
    assert pro_body["generationConfig"]["responseModalities"] == ["IMAGE"]
    assert "thinking_level" not in pro_recorded[0]


def test_preparation_prompts_use_arms_down_profiles_and_front_back_a_pose() -> None:
    from novelai_api.gemini_images import gemini_preparation_parts
    from novelai_api.gpt_images import preparation_prompt

    src, front_id = str(uuid4()), str(uuid4())
    for view in ("front", "left", "right", "back"):
        prep = {
            "workflow_id": str(uuid4()),
            "revision_id": str(uuid4()),
            "view": view,
            "provider": "gemini",
            "source_references": [{"id": src, "sha256": "1" * 64}],
            **(
                {"front_reference": {"id": front_id, "sha256": "2" * 64, "origin": "workflow"}}
                if view != "front" else {}
            ),
        }
        req = GenerationRequest.model_validate({
            **GEMINI_INPUT, "positive_prompt": "Character reference preparation",
            "style_prompt": "", "preparation": prep,
        })
        refs = [real_png()] if view == "front" else [real_png(), real_png()]
        parts, g_text = gemini_preparation_parts(req, refs)
        gpt_text = preparation_prompt(req)
        assert "standing T-pose" not in g_text and "standing T-pose" not in gpt_text
        assert "horizontally at shoulder height" not in g_text
        assert "horizontally at shoulder height" not in gpt_text
        if view in ("left", "right"):
            expected_dir = "image-left" if view == "left" else "image-right"
            expected_front_half = "RIGHT half" if view == "left" else "LEFT half"
            assert expected_dir in parts[0]["text"] and expected_dir in gpt_text
            assert expected_front_half in g_text and expected_front_half in gpt_text
            assert "hangs straight and relaxed naturally down" in g_text
            assert "hangs straight and relaxed naturally down" in gpt_text
            assert "floating, detached or extra hands" in g_text
            assert "floating, detached or extra hands" in gpt_text
            assert "FINAL MANDATORY CHECK" in parts[-1]["text"]
        else:
            assert "standing A-pose" in parts[0]["text"] and "standing A-pose" in gpt_text
            assert "30 to 45 degrees" in g_text and "30 to 45 degrees" in gpt_text
            if view == "back":
                assert "LEFT half of the back view" in g_text
                assert "LEFT half of the back view" in gpt_text


def test_gemini_policy_and_empty_responses_log_safe_enum_reasons(caplog) -> None:
    caplog.set_level("WARNING", logger="novelai_api.gemini_images")
    for payload, expected_code, expected_log in (
        ({"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}, "content_policy",
         "blockReason=PROHIBITED_CONTENT"),
        ({"candidates": [{"finishReason": "IMAGE_SAFETY", "content": {"parts": []}}]},
         "content_policy", "finishReason=IMAGE_SAFETY"),
        ({"candidates": [{"finishReason": "NO_IMAGE", "content": {"parts": [{"text": "secret"}]}}]},
         "invalid_result", "finishReason=NO_IMAGE"),
    ):
        caplog.clear()
        transport = httpx.MockTransport(lambda _r, body=payload: httpx.Response(200, json=body))
        with pytest.raises(ProviderFailure) as raised:
            provider(transport).generate_with_request(
                gemini_group(), lambda _a: None, references=[real_png()],
            )
        assert raised.value.code == expected_code
        assert expected_log in caplog.text
        assert "secret" not in caplog.text
