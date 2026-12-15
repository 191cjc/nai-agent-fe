"""Four-view consistency with synthetic state, header fixtures and fake providers only."""

import base64
import hashlib
import json
import sqlite3
import time
from importlib.resources import files
from uuid import UUID, uuid4

import httpx
import pytest
from support.core import INPUT, owner, png
from support.runs import ReferenceProvider
from test_character_workflows import selected
from test_character_workflows import state as workflow_state

from novelai_api.advice import AdviceService
from novelai_api.character_workflows import (
    WorkflowCreate,
    WorkflowDraft,
    WorkflowFailure,
    WorkflowOperation,
    WorkflowPreparation,
    WorkflowRevisionImport,
    WorkflowRevisionTransform,
    WorkflowSave,
    WorkflowService,
    WorkflowStore,
    canonical,
)
from novelai_api.db import Database
from novelai_api.generations import GenerationManager, GenerationRequest, ReferenceImageUse
from novelai_api.gpt_images import GptImageProvider, preparation_prompt
from novelai_api.reference_images import ReferenceImageStore
from novelai_api.style_experiments import RunStore, StyleExperimentService

NOTES = "The left shoulder has a square badge; the rear coat hem is longer than the front."
state = workflow_state


def save(store, user, detail, draft, *, review=False):
    return store.save(user, detail.id, WorkflowSave(
        expected_version=detail.version, name=detail.name, draft=draft,
        acknowledge_traits=review,
    ))


def finish(store, service, user, workflow_id, accepted):
    wanted = {revision.id for revision in accepted.revisions}
    revisions = []
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        service.tick()
        revisions = [store.revision_get(user, workflow_id, value) for value in wanted]
        if all(revision.status == "succeeded" for revision in revisions):
            return revisions
        if any(revision.status == "failed" for revision in revisions):
            break
        time.sleep(0.005)
    states = [(revision.status, revision.error_code) for revision in revisions]
    raise AssertionError(f"Synthetic four-view preparation did not finish: {states}")


def front_ready(state, *, configs=False):
    _db, user, _manager, store, service, initial, _fake = state
    detail = selected(state, configs=True) if configs else initial
    draft = detail.draft.model_copy(deep=True)
    draft.view_mode = "four"
    detail = save(store, user, detail, draft)
    accepted = store.prepare(user, detail.id, WorkflowPreparation(
        operation_id=uuid4(), expected_version=detail.version, views=["front"],
    ), model="synthetic-gpt")
    front = finish(store, service, user, detail.id, accepted)[0]
    draft = detail.draft.model_copy(deep=True)
    draft.selected_views.front = UUID(front.id)
    draft.design_notes = NOTES
    return save(store, user, detail, draft), front


def four_ready(state, *, configs=False):
    _db, user, _manager, store, service, _initial, _fake = state
    detail, front = front_ready(state, configs=configs)
    accepted = store.prepare(user, detail.id, WorkflowPreparation(
        operation_id=uuid4(), expected_version=detail.version, views=["left", "back", "right"],
    ), model="synthetic-gpt")
    revisions = finish(store, service, user, detail.id, accepted)
    draft = detail.draft.model_copy(deep=True)
    for revision in revisions:
        setattr(draft.selected_views, revision.view, UUID(revision.id))
    draft.traits = "short hair, square badge"
    return save(store, user, detail, draft, review=True), front, revisions


def test_legacy_omission_keeps_canonical_create_and_preparation_identity():
    legacy = WorkflowDraft().model_dump(mode="json")
    assert legacy["selected_views"] == {"front": None, "side": None, "back": None}
    assert legacy["corrections"] == {"front": "", "side": "", "back": ""}
    assert "view_mode" not in legacy and "design_notes" not in legacy
    explicit = WorkflowDraft(
        view_mode="three", design_notes="", selected_views={"left": None, "right": None},
        corrections={"left": "", "right": ""},
    )
    assert canonical(explicit) == canonical(legacy)
    request = GenerationRequest.model_validate({
        **INPUT, "positive_prompt": "Synthetic preparation", "model": "synthetic-gpt",
        "width": 1024, "height": 1536, "sampler": "gpt-image", "steps": 1,
        "cfg_scale": 0, "quality": False, "negative_prompt": "", "sample_count": 1,
        "preparation": {"workflow_id": str(uuid4()), "revision_id": str(uuid4()),
                        "view": "side", "source_references": [
                            {"id": str(uuid4()), "sha256": "0" * 64}]},
    })
    purpose = request.model_dump(mode="json")["preparation"]
    assert "front_reference" not in purpose and "design_notes" not in purpose
    assert purpose["base_reference"] is None and purpose["quality"] == "high"


def test_four_view_requires_separate_confirmed_front_and_shared_notes_before_admission(state):
    database, user, _manager, store, service, detail, fake = state
    draft = detail.draft.model_copy(deep=True)
    draft.view_mode = "four"
    detail = save(store, user, detail, draft)
    for views, code in [(["front", "left"], "workflow_view_invalid"),
                        (["side"], "workflow_view_invalid"),
                        (["left", "back", "right"], "workflow_front_required")]:
        with pytest.raises(WorkflowFailure, match=code):
            store.prepare(user, detail.id, WorkflowPreparation(
                operation_id=uuid4(), expected_version=detail.version, views=views,
            ), model="synthetic-gpt")
    assert not fake.calls
    with database.connect() as connection:
        assert connection.execute(
            "SELECT count(*) FROM character_workflow_revisions"
        ).fetchone()[0] == 0
    accepted = store.prepare(user, detail.id, WorkflowPreparation(
        operation_id=uuid4(), expected_version=detail.version, views=["front"],
    ), model="synthetic-gpt")
    front = finish(store, service, user, detail.id, accepted)[0]
    draft = detail.draft.model_copy(deep=True)
    draft.selected_views.front = UUID(front.id)
    detail = save(store, user, detail, draft)
    with pytest.raises(WorkflowFailure, match="workflow_design_notes_required"):
        store.prepare(user, detail.id, WorkflowPreparation(
            operation_id=uuid4(), expected_version=detail.version, views=["back"],
        ), model="synthetic-gpt")
    assert len(fake.calls) == 1
    downgrade = detail.draft.model_copy(deep=True)
    downgrade.view_mode = "three"
    with pytest.raises(WorkflowFailure, match="workflow_view_invalid"):
        save(store, user, detail, downgrade)
    draft = detail.draft.model_copy(deep=True)
    draft.design_notes = NOTES
    detail = save(store, user, detail, draft)
    _manager.cache.discard(front.job_id)
    with pytest.raises(WorkflowFailure, match="workflow_front_required"):
        store.prepare(user, detail.id, WorkflowPreparation(
            operation_id=uuid4(), expected_version=detail.version, views=["back"],
        ), model="synthetic-gpt")
    assert len(fake.calls) == 1


def test_four_view_freezes_anchor_and_notes_and_requires_coherent_selected_versions(state):
    _db, user, manager, store, service, _initial, fake = state
    detail, front = front_ready(state)
    operation = WorkflowPreparation(
        operation_id=uuid4(), expected_version=detail.version, views=["left", "back", "right"],
    )
    accepted = store.prepare(user, detail.id, operation, model="synthetic-gpt")
    draft = detail.draft.model_copy(deep=True)
    draft.design_notes = "The confirmed coat now has a shorter rear hem."
    detail = save(store, user, detail, draft)
    # A recreated scheduler consumes frozen queued inputs, never the edited current draft.
    restarted = WorkflowService(store, AdviceService(None), interval=0.01)
    revisions = finish(store, restarted, user, detail.id, accepted)
    anchor = ReferenceImageUse(id=front.id, sha256=front.sha256, origin="workflow")
    for revision in revisions:
        assert revision.front_reference == anchor and revision.design_notes == NOTES
        parameters, images = next(call for call in fake.calls if
                                  str(call[0].preparation.revision_id) == revision.id)
        assert parameters.preparation.front_reference == anchor
        assert parameters.preparation.design_notes == NOTES and len(images) == 2
        assert parameters.preparation.attachments[-1] == anchor
    assert manager.store.delete(user, front.job_id) == "workflow_in_use"
    retry = store.prepare(user, detail.id, operation, model="changed-synthetic-model")
    assert {r.id for r in retry.revisions} == {r.id for r in revisions}
    draft = detail.draft.model_copy(deep=True)
    for revision in revisions:
        setattr(draft.selected_views, revision.view, UUID(revision.id))
    draft.traits = "short hair"
    stale = save(store, user, detail, draft)
    assert stale.selection_fingerprint is None and len(stale.selected_revisions) == 4
    for action in (lambda: store.advice_create(user, detail.id, WorkflowOperation(
        operation_id=uuid4(), expected_version=stale.version,
    ), available=True), lambda: store.launch(user, detail.id, WorkflowOperation(
        operation_id=uuid4(), expected_version=stale.version,
    ), gpt_model="synthetic-gpt")):
        with pytest.raises(WorkflowFailure, match="workflow_views_incomplete"):
            action()
    draft.design_notes = NOTES
    ready = save(store, user, stale, draft, review=True)
    assert ready.selection_fingerprint == ready.draft.traits_reviewed_fingerprint
    replacement = store.prepare(user, detail.id, WorkflowPreparation(
        operation_id=uuid4(), expected_version=ready.version, views=["front"],
    ), model="synthetic-gpt")
    new_front = finish(store, service, user, detail.id, replacement)[0]
    draft = ready.draft.model_copy(deep=True)
    draft.selected_views.front = UUID(new_front.id)
    changed = save(store, user, ready, draft)
    assert changed.selection_fingerprint is None
    assert changed.draft.traits_reviewed_fingerprint is None
    assert len(changed.selected_revisions) == 4 and changed.draft.traits == ready.draft.traits


def test_four_view_correction_keeps_original_front_and_same_view_base_order(state):
    _db, user, _manager, store, service, _initial, fake = state
    ready, front, revisions = four_ready(state)
    left = next(revision for revision in revisions if revision.view == "left")
    accepted = store.prepare(user, ready.id, WorkflowPreparation(
        operation_id=uuid4(), expected_version=ready.version, views=["left"],
        base_revision_id=left.id, instruction="Refine the square badge outline",
    ), model="synthetic-gpt")
    result = finish(store, service, user, ready.id, accepted)[0]
    parameters, images = fake.calls[-1]
    assert len(images) == 3
    assert [pin.id for pin in parameters.preparation.attachments] == [
        str(ready.draft.source_reference_ids[0]), front.id, left.id,
    ]
    assert result.front_reference.id == front.id and result.parent_revision_id == left.id
    assert store.get(user, ready.id).draft.selected_views.left == UUID(left.id)
    prompt = preparation_prompt(parameters)
    assert "Attached image 2 is the confirmed front view" in prompt
    assert "last attached image is the selected base version to correct" in prompt
    assert "Refine the square badge outline" in prompt
    assert "Corrections must also preserve" in prompt
    assert "flat-color anime character design sheet" in prompt
    assert "original art style" not in prompt
    assert "Do NOT replicate the source images' rendering style" in prompt
    assert "zero shading, zero shadows" in prompt
    assert "Do not draw cast shadows" in prompt
    assert "ground shadow" in prompt
    assert "flat unshaded character-sheet colouring" in prompt


def test_four_view_advice_and_paired_runs_keep_four_frozen_references(state):
    database, user, manager, store, _service, _initial, fake = state
    ready, _front, _revisions = four_ready(state, configs=True)
    refs = [str(getattr(ready.draft.selected_views, view)) for view in ready.draft.required_views]
    advice = store.advice_create(user, ready.id, WorkflowOperation(
        operation_id=uuid4(), expected_version=ready.version,
    ), available=True)
    with database.connect() as connection:
        frozen = json.loads(connection.execute(
            "SELECT input_json FROM character_workflow_advice WHERE id=?", (advice.id,),
        ).fetchone()[0])
        assert [pin["id"] for pin in frozen["references"]] == refs
    draft = ready.draft.model_copy(deep=True)
    for config in (draft.gpt, draft.novelai):
        config.items = [config.items[0].model_copy(update={"id": f"synthetic-{i}"})
                        for i in range(4)]
    ready = save(store, user, ready, draft)
    pair = store.launch(user, ready.id, WorkflowOperation(
        operation_id=uuid4(), expected_version=ready.version,
    ), gpt_model="synthetic-gpt")
    assert [pin.id for pin in pair.gpt_run.character.references] == refs
    assert [pin.id for pin in pair.novelai_run.character.references] == refs
    draft.selected_views.front = None
    save(store, user, ready, draft)
    fake.calls.clear()
    scheduler = StyleExperimentService(database, manager)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        scheduler.tick()
        observed = store.launch_get(user, ready.id, pair.id)
        if all(run.status == "completed" for run in (observed.gpt_run, observed.novelai_run)):
            break
        time.sleep(0.005)
    for branch, mode in ((observed.gpt_run, "gpt"), (observed.novelai_run, "precise")):
        assert branch.status == "completed"
        calls = [call for call in fake.calls if call[0].reference.mode == mode]
        assert len(calls) == 4
        if mode == "gpt":
            assert all([pin.id for pin in call[0].reference.images] == refs for call in calls)
            assert all(len(call[1]) == 4 for call in calls)
        else:
            assert {call[0].reference.images[0].id for call in calls} == set(refs)
            assert all(len(call[1]) == 1 for call in calls)
    scheduler.stop()


@pytest.mark.parametrize(("view", "side", "facing"), [
    ("left", "LEFT", "image-left"), ("right", "RIGHT", "image-right"),
])
def test_four_view_multipart_preserves_six_attachment_order_and_structure(view, side, facing):
    data = [png(payload=f"synthetic-{i}".encode()) for i in range(6)]
    pins = [ReferenceImageUse(id=str(uuid4()), sha256=hashlib.sha256(image).hexdigest(),
                              **({"origin": "workflow"} if i >= 4 else {}))
            for i, image in enumerate(data)]
    parameters = GenerationRequest.model_validate({
        **INPUT, "positive_prompt": "Synthetic preparation", "model": "synthetic-gpt",
        "width": 1024, "height": 1536, "sampler": "gpt-image", "steps": 1,
        "cfg_scale": 0, "quality": False, "negative_prompt": "", "sample_count": 1,
        "preparation": {"workflow_id": str(uuid4()), "revision_id": str(uuid4()),
                        "view": view, "source_references": pins[:4],
                        "front_reference": pins[4], "base_reference": pins[5],
                        "design_notes": NOTES, "instruction": "Refine the coat buttons"},
    })
    captured = []

    def transport(request):
        body = request.read()
        assert body.count(b'name="image[]"') == 6
        assert [body.index(image) for image in data] == sorted(body.index(image) for image in data)
        assert b'name="quality"\r\n\r\nhigh\r\n' in body
        assert b'name="response_format"' not in body
        assert f"anatomical {side} side".encode() in body and facing.encode() in body
        for clause in ("Never mirror, swap sides, duplicate or relocate", "Respect occlusion",
                       "front-facing ornament", "front/back hem lengths", "side-only panels",
                       "near-side arm hangs straight and relaxed naturally down",
                       "Never use a T-pose or A-pose in side view", "Attached image 5",
                       "last attached image", NOTES):
            assert clause.encode() in body
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png()).decode()}]})

    provider = GptImageProvider("https://synthetic.example/v1", "synthetic-key", "synthetic-gpt",
                                transport=httpx.MockTransport(transport))
    result = provider.generate_with_request(parameters, captured.append, references=data)
    assert result[0].data == png()
    assert [image["sha256"] for image in captured[0]["images"]] == [pin.sha256 for pin in pins]


def test_schema16_upgrade_preserves_legacy_rows_rowids_dependencies_and_retries(tmp_path):
    database = Database(tmp_path / "synthetic-v16.sqlite3")
    with sqlite3.connect(database.path) as connection:
        for resource in sorted(files("novelai_api").joinpath("migrations").iterdir(),
                               key=lambda resource: resource.name):
            if resource.name <= "0016_character_workflows.sql":
                connection.executescript(resource.read_text())
    user = owner(database)
    reference = ReferenceImageStore(database).add(user, png(), source="upload")
    manager = GenerationManager(database, ReferenceProvider(), gpt_provider=ReferenceProvider())
    store = WorkflowStore(database, manager, RunStore(database))
    create = WorkflowCreate(id=uuid4(), name="Synthetic legacy", draft=WorkflowDraft(
        source_reference_ids=[reference.id],
    ))
    detail = store.create(user, create)
    operation = WorkflowPreparation(operation_id=uuid4(), expected_version=1,
                                    views=["front", "side", "back"])
    accepted = store.prepare(user, detail.id, operation, model="synthetic-gpt")
    job_id = manager.store.create(user, GenerationRequest.model_validate({**INPUT, "seed": 7}))
    with database.connect(write=True) as connection:
        for rowid, revision in zip((8, 30, 75), accepted.revisions, strict=True):
            connection.execute("UPDATE character_workflow_revisions SET rowid=? WHERE id=?",
                               (rowid, revision.id))
        connection.execute("UPDATE character_workflow_revisions SET job_id=?,status='claimed',"
                           "parent_revision_id=? WHERE id=?",
                           (job_id, accepted.revisions[0].id, accepted.revisions[1].id))
        before = {table: [tuple(row) for row in connection.execute(f"SELECT rowid,* FROM {table}")]
                  for table in ("character_workflows", "character_workflow_revisions",
                                "character_workflow_dependencies", "generation_jobs")}
        indexes = {row[1] for row in connection.execute(
            "PRAGMA index_list(character_workflow_revisions)"
        )}
    database.migrate()
    database.migrate()
    assert database.check_ready()
    with database.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 34
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
        for table, expected in before.items():
            observed = [tuple(row) for row in connection.execute(f"SELECT rowid,* FROM {table}")]
            assert observed == expected
        assert {row[1] for row in connection.execute(
            "PRAGMA index_list(character_workflow_revisions)"
        )} == indexes
    assert store.create(user, create).id == detail.id
    assert [revision.id for revision in store.prepare(user, detail.id, operation,
                                                    model="changed-synthetic").revisions] == [
        revision.id for revision in accepted.revisions]
    assert store.get(user, detail.id).draft.view_mode == "three"


def _asymmetric_png() -> bytes:
    import io

    from PIL import Image

    image = Image.new("RGB", (64, 64))
    for x in range(64):
        for y in range(64):
            image.putpixel((x, y), (220, 30, 30) if x < 32 else (30, 60, 220))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def test_local_mirror_and_cross_view_copy_preserve_history_and_flip_pixels(state):
    import io

    from PIL import Image

    _db, user, manager, store, _service, _initial, _fake = state
    ready, front, _revisions = four_ready(state, configs=True)
    left_id = str(ready.draft.selected_views.left)
    # Replace stored left image with an asymmetric red-left / blue-right PNG to verify exact flip.
    asym = _asymmetric_png()
    asym_sha = hashlib.sha256(asym).hexdigest()
    left_rev = store.revision_get(user, ready.id, left_id)
    assert manager.cache.put(
        left_rev.job_id, user,
        [__import__("novelai_api.generations", fromlist=["GeneratedImage"]).GeneratedImage(
            data=asym, mime_type="image/png",
        )],
    )
    with store.database.connect(write=True) as connection:
        connection.execute(
            "UPDATE character_workflow_revisions SET sha256 = ? WHERE user_id = ? AND id = ?",
            (asym_sha, user, left_id),
        )

    # 1. In-place horizontal mirror on left view.
    op_mirror = uuid4()
    mirrored = store.transform_revision(
        user, ready.id, left_id,
        WorkflowRevisionTransform(operation_id=op_mirror, action="mirror"),
    )
    assert mirrored.view == "left" and mirrored.status == "succeeded"
    assert mirrored.parent_revision_id == left_id and mirrored.id != left_id
    assert mirrored.front_reference is not None and mirrored.front_reference.id == front.id
    assert mirrored.design_notes == NOTES
    # Never auto-selects itself.
    assert str(store.get(user, ready.id).draft.selected_views.left) == left_id
    mirrored_bytes = store.resolver.read(
        user, ReferenceImageUse(id=mirrored.id, sha256=mirrored.sha256, origin="workflow"),
    )
    assert mirrored_bytes is not None
    with Image.open(io.BytesIO(mirrored_bytes)) as img:
        # Left side is now blue, right side is now red.
        assert img.getpixel((4, 4)) == (30, 60, 220)
        assert img.getpixel((60, 4)) == (220, 30, 30)
    # Idempotent replay returns exact same revision; changed payload conflicts.
    assert store.transform_revision(
        user, ready.id, left_id,
        WorkflowRevisionTransform(operation_id=op_mirror, action="mirror"),
    ).id == mirrored.id
    with pytest.raises(WorkflowFailure) as conflict:
        store.transform_revision(
            user, ready.id, left_id,
            WorkflowRevisionTransform(operation_id=op_mirror, action="mirror", target_view="left"),
        )
    assert conflict.value.status == 409

    # 2. Cross-view mirror left -> right and direct copy left -> right.
    mirrored_right = store.transform_revision(
        user, ready.id, left_id,
        WorkflowRevisionTransform(operation_id=uuid4(), action="mirror", target_view="right"),
    )
    assert mirrored_right.view == "right" and mirrored_right.front_reference.id == front.id
    copied_right = store.transform_revision(
        user, ready.id, left_id,
        WorkflowRevisionTransform(operation_id=uuid4(), action="copy", target_view="right"),
    )
    assert copied_right.view == "right" and copied_right.sha256 != mirrored_right.sha256
    copied_bytes = store.resolver.read(
        user,
        ReferenceImageUse(id=copied_right.id, sha256=copied_right.sha256, origin="workflow"),
    )
    with Image.open(io.BytesIO(copied_bytes)) as img:
        assert img.getpixel((4, 4)) == (220, 30, 30)
        assert img.getpixel((60, 4)) == (30, 60, 220)
    # In-place copy is rejected.
    with pytest.raises(WorkflowFailure) as bad_copy:
        store.transform_revision(
            user, ready.id, left_id,
            WorkflowRevisionTransform(operation_id=uuid4(), action="copy", target_view="left"),
        )
    assert bad_copy.value.status == 422

    # Selecting the mirrored right revision keeps four-view selection fingerprint valid.
    draft = store.get(user, ready.id).draft.model_copy(deep=True)
    draft.selected_views.right = UUID(mirrored_right.id)
    updated = save(store, user, store.get(user, ready.id), draft)
    assert updated.selection_fingerprint is not None


def test_import_reference_as_workflow_revision_converts_and_binds_front(state):
    import io

    from PIL import Image

    db, user, _manager, store, _service, _initial, _fake = state
    ready, front, _revisions = four_ready(state, configs=True)
    # Upload a JPEG into the owner's reference library.
    buf = io.BytesIO()
    Image.new("RGB", (96, 128), (40, 180, 90)).save(buf, format="JPEG", quality=92)
    ref = ReferenceImageStore(db).add(user, buf.getvalue(), source="upload")

    op_import = uuid4()
    imported = store.import_reference_revision(
        user, ready.id,
        WorkflowRevisionImport(operation_id=op_import, view="back", reference_id=UUID(ref.id)),
    )
    assert imported.view == "back" and imported.status == "succeeded"
    assert imported.front_reference is not None and imported.front_reference.id == front.id
    assert imported.design_notes == NOTES
    data = store.resolver.read(
        user, ReferenceImageUse(id=imported.id, sha256=imported.sha256, origin="workflow"),
    )
    assert data is not None and data.startswith(b"\x89PNG\r\n\x1a\n")
    # Replay is idempotent.
    assert store.import_reference_revision(
        user, ready.id,
        WorkflowRevisionImport(operation_id=op_import, view="back", reference_id=UUID(ref.id)),
    ).id == imported.id
    # Foreign owner's reference is rejected with 404.
    other = owner(db)
    other_ref = ReferenceImageStore(db).add(other, png(), source="upload")
    with pytest.raises(WorkflowFailure) as foreign:
        store.import_reference_revision(
            user, ready.id,
            WorkflowRevisionImport(
                operation_id=uuid4(), view="front", reference_id=UUID(other_ref.id),
            ),
        )
    assert foreign.value.status == 404


def test_preparation_prompts_front_load_priority_and_enforce_outfit_fidelity():
    from novelai_api.gemini_images import gemini_preparation_parts

    src1, src2, front_id, base_id = (str(uuid4()) for _ in range(4))
    req = GenerationRequest.model_validate({
        **INPUT,
        "positive_prompt": "Character reference preparation",
        "model": "synthetic-gpt",
        "width": 1024,
        "height": 1536,
        "sampler": "gpt-image",
        "steps": 1,
        "cfg_scale": 0,
        "quality": False,
        "negative_prompt": "",
        "sample_count": 1,
        "preparation": {
            "workflow_id": str(uuid4()),
            "revision_id": str(uuid4()),
            "view": "front",
            "source_references": [
                {"id": src1, "sha256": "1" * 64},
                {"id": src2, "sha256": "2" * 64},
            ],
            "base_reference": {"id": base_id, "sha256": "3" * 64, "origin": "workflow"},
            "design_notes": "Bare right leg with gold rings; white stocking on left leg only.",
            "instruction": "Remove the white stocking from the right leg.",
        },
    })
    gpt_text = preparation_prompt(req)
    # GPT front-loads user instruction and design notes ahead of view/rendering boilerplate.
    assert (
        gpt_text.index("HIGHEST PRIORITY USER REVISION INSTRUCTION")
        < gpt_text.index("VIEW ANGLE:")
    )
    assert gpt_text.index("CONFIRMED SHARED DESIGN NOTES") < gpt_text.index("VIEW ANGLE:")
    assert "Attached images 1 to 2 are the original character design references" in gpt_text
    assert "Preserve all already-accurate regions of the base version" in gpt_text
    for clause in (
        "OUTFIT FIDELITY (CRITICAL — ZERO REDESIGN)",
        "PRESERVE ASYMMETRY (DO NOT AUTO-SYMMETRIZE)",
        "SLEEVES, CAPES & BARE SKIN",
        "SEPARATE CLOTHING FROM SCENERY & PROPS",
        "HAIR & DRAPE UNDER NATURAL GRAVITY",
        "floating butterflies/creatures",
        "Natural gravity & clean silhouette",
        "Flat colouring removes directional light and cast shadows ONLY",
        "FINAL MANDATORY CHECK",
    ):
        assert clause in gpt_text
    assert "Create one brand-new" not in gpt_text
    assert "completely discard" not in gpt_text

    # Dependent views designate the confirmed front as PRIMARY visual anchor in both engines.
    dep_req = GenerationRequest.model_validate({
        **INPUT,
        "positive_prompt": "Character reference preparation",
        "model": "gemini-3.1-flash-image",
        "width": 1024,
        "height": 1536,
        "sampler": "gemini-image",
        "steps": 1,
        "cfg_scale": 0,
        "quality": False,
        "negative_prompt": "",
        "sample_count": 1,
        "preparation": {
            "workflow_id": str(uuid4()),
            "revision_id": str(uuid4()),
            "view": "back",
            "provider": "gemini",
            "source_references": [{"id": src1, "sha256": "1" * 64}],
            "front_reference": {"id": front_id, "sha256": "4" * 64, "origin": "workflow"},
            "design_notes": "Cape hangs behind bare arms; long solid rear hem.",
        },
    })
    dep_gpt = preparation_prompt(dep_req)
    _parts, dep_gem = gemini_preparation_parts(dep_req, [png(), png()])
    for prompt_text in (dep_gpt, dep_gem):
        assert "PRIMARY visual anchor" in prompt_text
        assert "OUTFIT FIDELITY (CRITICAL — ZERO REDESIGN)" in prompt_text
        assert "NEVER symmetrize asymmetric clothing" in prompt_text
        assert "NEVER merge a rear cape" in prompt_text
        assert "HAIR & DRAPE UNDER NATURAL GRAVITY" in prompt_text
        assert "floating butterflies/creatures" in prompt_text
        assert "Natural gravity & clean silhouette" in prompt_text
        assert "FINAL MANDATORY CHECK" in prompt_text
        assert "Create one brand-new" not in prompt_text
