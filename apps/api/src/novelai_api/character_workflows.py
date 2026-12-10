"""Saved owner-private character preparation, advice and atomic selected-provider datasets."""

import asyncio
import hashlib
import io
import json
import re
import time
from typing import Literal, Self
from uuid import UUID, uuid4

from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .advice import (
    TRAIT_TIMEOUT_SECONDS,
    AdviceFailure,
    AdviceService,
    TraitAdviceResult,
    TraitTranslation,
    trait_advice_text,
)
from .dataset_plan import DatasetRunCreate, has_comment_line
from .db import Database
from .generations import (
    EXTERNAL_IMAGE_LABELS,
    EXTERNAL_IMAGE_SAMPLERS,
    EXTERNAL_IMAGE_SIZES,
    MAX_IMAGE_BYTES,
    DatasetDraw,
    DatasetItem,
    GeneratedImage,
    GenerationManager,
    GenerationNotConfigured,
    GenerationRequest,
    JobStore,
    ReferenceImageUse,
    ResultStorageUnavailable,
)
from .prompt_weights import strip_prompt_weights
from .recipe_engine import MAX_ITEMS
from .recipe_style import StyleEdits
from .style_experiments import ReferenceMissing, RunConflict, RunState, RunStore
from .workflow_references import PinnedReferenceResolver, reference_exists

View = Literal["front", "left", "back", "right", "side"]
OperationStatus = Literal["queued", "claimed", "succeeded", "failed"]
VIEWS = ("front", "left", "back", "right", "side")
LEGACY_VIEWS = ("front", "side", "back")
FOUR_VIEWS = ("front", "left", "back", "right")
VIEW_LABELS_ZH = {
    "front": "正面", "left": "角色左侧", "back": "背面", "right": "角色右侧", "side": "原侧面",
}
LOCAL_IMAGE_MAX_SIDE = 4096


def canonical(value) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class WorkflowFailure(Exception):
    def __init__(self, status: int, code: str, message: str, *, retryable: bool = False):
        self.status, self.code, self.message = status, code, message
        self.retryable = retryable
        super().__init__(code)


def fail(status: int, code: str, message: str):
    raise WorkflowFailure(status, code, message)


class WorkflowSelections(BaseModel):
    model_config = ConfigDict(extra="forbid")
    front: UUID | None = None
    side: UUID | None = None
    back: UUID | None = None
    left: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    right: UUID | None = Field(default=None, exclude_if=lambda value: value is None)


class WorkflowCorrections(BaseModel):
    model_config = ConfigDict(extra="forbid")
    front: str = Field(default="", max_length=2000)
    side: str = Field(default="", max_length=2000)
    back: str = Field(default="", max_length=2000)
    left: str = Field(default="", max_length=2000, exclude_if=lambda value: not value)
    right: str = Field(default="", max_length=2000, exclude_if=lambda value: not value)


# Run canvases per execution provider: portrait, square, landscape.
NOVELAI_CANVASES = ((832, 1216), (1024, 1024), (1216, 832))
WORKFLOW_CANVASES = {
    "gpt": ((1024, 1536), (1024, 1024), (1536, 1024)),
    "gemini": ((1024, 1536), (1024, 1024), (1536, 1024)),
    "novelai": NOVELAI_CANVASES,
}


def orientation(width: int, height: int) -> int:
    return 0 if width < height else 1 if width == height else 2


class PreparationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width: int = 1024
    height: int = 1536
    # GPT only; Gemini has no quality setting and ignores it.
    quality: Literal["low", "medium", "high"] = "high"
    # Image model that renders the views; omitted for GPT so saved drafts keep their bytes.
    provider: Literal["gpt", "gemini"] = Field(
        default="gpt", exclude_if=lambda value: value == "gpt",
    )

    @model_validator(mode="after")
    def valid_size(self) -> Self:
        if (self.width, self.height) not in EXTERNAL_IMAGE_SIZES[self.provider]:
            raise ValueError(
                f"Unsupported {EXTERNAL_IMAGE_LABELS[self.provider]} preparation size",
            )
        return self


class WorkflowEditorEntry(BaseModel):
    """Saved editor state; never projected into the provider definition."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=200)
    category: str = Field(max_length=200)
    prompt: str = Field(max_length=1000)
    selected: bool
    characters: list[str] | None = Field(default=None, max_length=6)
    draws: list[DatasetDraw] | None = Field(default=None, max_length=128)
    styleEdits: dict[str, list[str]] | None = None
    negativeEdits: StyleEdits | None = Field(
        default=None, exclude_if=lambda value: value is None or not (value.add or value.remove),
    )
    recipe: dict[str, str] | None = None
    shape: Literal["portrait", "square", "landscape"] | None = None

    @model_validator(mode="after")
    def bounded_metadata(self) -> Self:
        if len(canonical(self)) > 20000:
            raise ValueError("Editor entry metadata exceeds budget")
        return self


class WorkflowProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parameters: GenerationRequest
    items: list[DatasetItem] = Field(default_factory=list, max_length=MAX_ITEMS)
    styles: list[str] = Field(min_length=1, max_length=12)
    editor_entries: list[WorkflowEditorEntry] | None = Field(default=None, max_length=MAX_ITEMS)
    gpt_concurrency: int | None = Field(default=None, ge=1, le=16)
    gpt_quality: Literal["low", "medium", "high"] | None = None
    precise_type: Literal["character", "style", "character&style"] | None = None
    precise_strength: float | None = Field(default=None, ge=0.01, le=1, allow_inf_nan=False)
    precise_fidelity: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def no_server_purpose(self) -> Self:
        p = self.parameters
        if p.preparation is not None or p.experiment is not None or p.reference is not None:
            raise ValueError("Workflow configuration cannot inherit server identities")
        if any(len(style) > 3000 for style in self.styles):
            raise ValueError("Style exceeds budget")
        return self


class WorkflowDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Execution provider routing for dataset launch:
    # - "both": pool 1 on GPT, pool 2 on NovelAI (default, omitted for legacy canonical bytes)
    # - "gpt_gemini": pool 1 on GPT, pool 2 on Gemini
    # - "all": pool 1 on GPT, pool 3 on Gemini, pool 2 on NovelAI (3 atomic runs)
    # - "gpt" / "gemini" / "novelai": both pools 1 & 2 on the chosen single provider
    dataset_mode: Literal["both", "gpt_gemini", "all", "gpt", "novelai", "gemini"] = Field(
        default="both", exclude_if=lambda value: value == "both",
    )
    view_mode: Literal["three", "four"] = Field(
        default="three", exclude_if=lambda value: value == "three",
    )
    design_notes: str = Field(default="", max_length=4000, exclude_if=lambda value: not value)
    source_reference_ids: list[UUID] = Field(default_factory=list, max_length=4)
    selected_views: WorkflowSelections = Field(default_factory=WorkflowSelections)
    corrections: WorkflowCorrections = Field(default_factory=WorkflowCorrections)
    traits: str = Field(default="", max_length=1000)
    # Optional identity emphasis and exclusions; empty values keep legacy canonical bytes.
    key_traits: str = Field(default="", max_length=300, exclude_if=lambda value: not value)
    avoid_traits: str = Field(default="", max_length=500, exclude_if=lambda value: not value)
    translations: list[TraitTranslation] = Field(default_factory=list, max_length=100)
    traits_reviewed_fingerprint: str | None = Field(default=None, max_length=64)
    preparation: PreparationSettings = Field(default_factory=PreparationSettings)
    gpt: WorkflowProviderConfig | None = None
    gemini: WorkflowProviderConfig | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )
    novelai: WorkflowProviderConfig | None = None

    @model_validator(mode="after")
    def distinct_sources(self) -> Self:
        if len(set(self.source_reference_ids)) != len(self.source_reference_ids):
            raise ValueError("Duplicate source reference")
        if any(has_comment_line(text) for text in (self.key_traits, self.avoid_traits)):
            raise ValueError("Key and avoided traits must be visible tags")
        if len(canonical(self)) > 12 * 1024 * 1024:
            raise ValueError("Workflow draft exceeds budget")
        return self

    @property
    def required_views(self) -> tuple[str, ...]:
        return FOUR_VIEWS if self.view_mode == "four" else LEGACY_VIEWS


class WorkflowCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    name: str = Field(min_length=1, max_length=80)
    draft: WorkflowDraft


class WorkflowSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1, le=9_007_199_254_740_991)
    name: str = Field(min_length=1, max_length=80)
    draft: WorkflowDraft
    apply_advice_id: UUID | None = None
    acknowledge_traits: bool = False


class WorkflowOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: UUID
    expected_version: int = Field(ge=1, le=9_007_199_254_740_991)


class WorkflowPreparation(WorkflowOperation):
    views: list[View] = Field(min_length=1, max_length=3)
    base_revision_id: UUID | None = None
    instruction: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def distinct_views(self) -> Self:
        if len(set(self.views)) != len(self.views):
            raise ValueError("Duplicate view")
        if len(self.views) != 1 and (self.base_revision_id or self.instruction):
            raise ValueError("Corrections require one view")
        return self


class WorkflowRevisionTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: UUID
    action: Literal["mirror", "copy"]
    target_view: View | None = None


class WorkflowRevisionImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: UUID
    view: View
    reference_id: UUID


def _render_local_png(data: bytes, *, mirror: bool = False) -> tuple[bytes, int, int]:
    """Decode image bytes, apply EXIF orientation and optional horizontal flip, re-encode PNG."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            if max(source.size) > LOCAL_IMAGE_MAX_SIDE:
                fail(422, "invalid_image", "Image dimensions exceed supported bounds")
            image = ImageOps.exif_transpose(source)
            if mirror:
                image = ImageOps.mirror(image)
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            width, height = image.size
            output = io.BytesIO()
            image.save(output, format="PNG", optimize=False, compress_level=6)
    except WorkflowFailure:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        fail(422, "invalid_image", "Image could not be decoded")
    encoded = output.getvalue()
    if len(encoded) > MAX_IMAGE_BYTES:
        fail(422, "invalid_image", "Transformed image exceeds size limit")
    return encoded, width, height


class WorkflowRevision(BaseModel):
    id: str
    workflow_id: str
    operation_id: str
    view: View
    parent_revision_id: str | None
    status: OperationStatus
    job_id: str | None
    instruction: str
    source_references: list[ReferenceImageUse]
    front_reference: ReferenceImageUse | None = None
    design_notes: str = ""
    sha256: str | None
    error_code: str | None
    created_at: int
    updated_at: int
    image_url: str | None = None
    thumbnail_url: str | None = None


class PreparationAccepted(BaseModel):
    operation_id: str
    revisions: list[WorkflowRevision]


class WorkflowSummary(BaseModel):
    id: str
    name: str
    version: int
    created_at: int
    updated_at: int


class SimilarWorkflow(BaseModel):
    id: str
    name: str
    shared: list[str]
    suggestions: list[str]


class SimilarWorkflowList(BaseModel):
    items: list[SimilarWorkflow]


# Hair/eye/hairstyle tags are what makes two characters merge in one image.
_DISTINGUISHING = ("hair", "eyes", "bangs", "part", "braid", "bun", "ponytail", "twintails")


def trait_tags(text: str) -> list[str]:
    """Ordered, lower-cased, weight-free tags of a comma-separated trait text."""
    tags: list[str] = []
    plain = re.sub(r"\(([^():]+):\s*[\d.]+\)", r"\1", text or "")  # ComfyUI (tag:1.3)
    for raw in strip_prompt_weights(plain).split(","):
        tag = " ".join(raw.replace("_", " ").split()).lower()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def _distinguishing(tag: str) -> bool:
    return any(word in tag for word in _DISTINGUISHING)


class WorkflowDetail(WorkflowSummary):
    draft: WorkflowDraft
    selection_fingerprint: str | None
    selected_revisions: list[WorkflowRevision]
    active_revisions: list[WorkflowRevision]


class WorkflowAdvice(BaseModel):
    id: str
    workflow_id: str
    status: OperationStatus
    fingerprint: str
    result: TraitAdviceResult | None
    error_code: str | None
    created_at: int
    updated_at: int


class WorkflowLaunch(BaseModel):
    id: str
    workflow_id: str
    draft_version: int
    gpt_run_id: str | None
    gemini_run_id: str | None = None
    novelai_run_id: str | None
    gpt_run: RunState | None
    gemini_run: RunState | None = None
    novelai_run: RunState | None
    created_at: int

    @model_validator(mode="after")
    def requested_branch(self) -> Self:
        if not any((self.gpt_run_id, self.gemini_run_id, self.novelai_run_id)):
            raise ValueError("A launch requires at least one dataset branch")
        return self


class WorkflowPage(BaseModel):
    items: list[WorkflowSummary]
    next_offset: int | None


class RevisionPage(BaseModel):
    items: list[WorkflowRevision]
    next_offset: int | None


class AdvicePage(BaseModel):
    items: list[WorkflowAdvice]
    next_offset: int | None


class LaunchPage(BaseModel):
    items: list[WorkflowLaunch]
    next_offset: int | None


class WorkflowStore:
    def __init__(self, database: Database, manager: GenerationManager, runs: RunStore):
        self.database, self.manager, self.runs = database, manager, runs
        self.resolver = PinnedReferenceResolver(database, manager.cache)

    @staticmethod
    def own(connection, user_id: str, workflow_id: str, version: int | None = None):
        row = connection.execute(
            "SELECT * FROM character_workflows WHERE user_id = ? AND id = ?",
            (user_id, workflow_id),
        ).fetchone()
        if row is None:
            fail(404, "not_found", "Workflow not found")
        if version is not None and row["version"] != version:
            fail(409, "workflow_version_conflict", "Workflow changed; reload before saving")
        return row

    @staticmethod
    def revision(row) -> WorkflowRevision:
        frozen = json.loads(row["input_json"])
        fields = {
            key: row[key]
            for key in (
                "id",
                "workflow_id",
                "operation_id",
                "view",
                "parent_revision_id",
                "status",
                "job_id",
                "sha256",
                "error_code",
                "created_at",
                "updated_at",
            )
        }
        success = row["status"] == "succeeded"
        return WorkflowRevision(
            **fields,
            instruction=frozen["instruction"],
            source_references=frozen["source_references"],
            front_reference=frozen.get("front_reference"),
            design_notes=frozen.get("design_notes", ""),
            image_url=f"/api/character-workflow-references/{row['id']}/image" if success else None,
            thumbnail_url=(
                f"/api/character-workflow-references/{row['id']}/thumbnail" if success else None
            ),
        )

    def selections(self, connection, user_id, workflow_id, draft):
        selected = []
        for view in draft.required_views:
            revision_id = getattr(draft.selected_views, view)
            if revision_id is None:
                continue
            row = connection.execute(
                "SELECT * FROM character_workflow_revisions WHERE user_id = ? "
                "AND workflow_id = ? AND id = ? AND view = ? AND status = 'succeeded'",
                (user_id, workflow_id, str(revision_id), view),
            ).fetchone()
            if row is None:
                fail(422, "workflow_view_invalid", "Select a successful revision for each view")
            selected.append(self.revision(row))
        fingerprint = None
        if len(selected) == len(draft.required_views):
            view_ids = [{"id": r.id, "sha256": r.sha256, "view": r.view} for r in selected]
            if draft.view_mode == "four":
                front = selected[0]
                anchor = ReferenceImageUse(id=front.id, sha256=front.sha256, origin="workflow")
                if not draft.design_notes.strip() or any(
                    r.front_reference != anchor or r.design_notes != draft.design_notes
                    for r in selected[1:]
                ):
                    return selected, None
                view_ids = {"views": view_ids, "design_notes": draft.design_notes}
            fingerprint = hashlib.sha256(
                canonical(view_ids).encode()
            ).hexdigest()
        return selected, fingerprint

    def _detail(self, connection, user_id, row):
        draft = WorkflowDraft.model_validate_json(row["draft_json"])
        selected, fingerprint = self.selections(connection, user_id, row["id"], draft)
        active = connection.execute(
            "SELECT * FROM character_workflow_revisions WHERE user_id = ? AND workflow_id = ? "
            "AND status IN ('queued','claimed') ORDER BY created_at,id LIMIT 5",
            (user_id, row["id"]),
        ).fetchall()
        return WorkflowDetail(
            **{key: row[key] for key in WorkflowSummary.model_fields},
            draft=draft,
            selection_fingerprint=fingerprint,
            selected_revisions=selected,
            active_revisions=[self.revision(r) for r in active],
        )

    def get(self, user_id, workflow_id):
        with self.database.connect() as connection:
            return self._detail(connection, user_id, self.own(connection, user_id, workflow_id))

    def list(self, user_id, *, limit, offset):
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM character_workflows WHERE user_id = ? "
                "ORDER BY updated_at DESC,id DESC LIMIT ? OFFSET ?",
                (user_id, limit + 1, offset),
            ).fetchall()
        return WorkflowPage(
            items=[WorkflowSummary(**dict(r)) for r in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def similar(self, user_id, workflow_id) -> SimilarWorkflowList:
        """Other own workflows whose identity tags overlap; read-only, no provider call."""
        with self.database.connect() as connection:
            own = self.own(connection, user_id, workflow_id)
            rows = connection.execute(
                "SELECT id,name,json_extract(draft_json,'$.traits') AS traits,"
                "json_extract(draft_json,'$.key_traits') AS key_traits "
                "FROM character_workflows WHERE user_id = ? AND id != ? "
                "ORDER BY updated_at DESC,id DESC",
                (user_id, own["id"]),
            ).fetchall()
            mine_row = connection.execute(
                "SELECT json_extract(draft_json,'$.traits') AS traits,"
                "json_extract(draft_json,'$.key_traits') AS key_traits "
                "FROM character_workflows WHERE user_id = ? AND id = ?",
                (user_id, own["id"]),
            ).fetchone()
        mine = set(trait_tags(f"{mine_row['traits'] or ''}, {mine_row['key_traits'] or ''}"))
        found = []
        for row in rows:
            key = trait_tags(row["key_traits"] or "")
            theirs = trait_tags(f"{row['traits'] or ''}, {row['key_traits'] or ''}")
            shared = [tag for tag in theirs if tag in mine]
            if not (len(shared) >= 3 or any(_distinguishing(tag) for tag in shared)):
                continue
            pool = key or [tag for tag in theirs if _distinguishing(tag)]
            suggestions = [tag for tag in pool if tag not in mine][:10]
            found.append(SimilarWorkflow(
                id=row["id"], name=row["name"], shared=shared[:20], suggestions=suggestions,
            ))
        found.sort(key=lambda item: -len(item.shared))
        return SimilarWorkflowList(items=found[:5])

    def _sources(self, connection, user_id, draft):
        result = []
        for ref_id in draft.source_reference_ids:
            row = connection.execute(
                "SELECT id,sha256 FROM reference_images WHERE user_id = ? AND id = ?",
                (user_id, str(ref_id)),
            ).fetchone()
            if row is None:
                fail(422, "reference_not_found", "Original reference is unavailable")
            result.append(ReferenceImageUse(**dict(row)))
        return result

    @staticmethod
    def _dependencies(connection, user_id, workflow_id, references):
        for reference in references:
            if not reference_exists(connection, user_id, reference):
                fail(422, "reference_not_found", "Reference is unavailable")
            connection.execute(
                "INSERT OR IGNORE INTO character_workflow_dependencies "
                "(user_id,workflow_id,reference_id,origin,sha256) VALUES (?,?,?,?,?)",
                (user_id, workflow_id, reference.id, reference.origin, reference.sha256),
            )

    def create(self, user_id, payload: WorkflowCreate):
        workflow_id = str(payload.id)
        with self.database.connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM character_workflows WHERE user_id = ? AND id = ?",
                (user_id, workflow_id),
            ).fetchone()
            if row:
                if row["create_json"] != canonical(payload):
                    fail(409, "workflow_operation_conflict", "Workflow identity already used")
                return self._detail(connection, user_id, row)
            if not payload.name.strip():
                fail(422, "validation_error", "Workflow name cannot be blank")
            draft = payload.draft.model_copy(deep=True)
            if any(getattr(draft.selected_views, v) for v in VIEWS):
                fail(422, "workflow_view_invalid", "A new workflow has no prepared revisions")
            draft.traits_reviewed_fingerprint = None
            sources = self._sources(connection, user_id, draft)
            now = int(time.time())
            connection.execute(
                "INSERT INTO character_workflows "
                "(user_id,id,name,version,draft_json,create_json,created_at,updated_at) "
                "VALUES (?,?,?,1,?,?,?,?)",
                (
                    user_id,
                    workflow_id,
                    payload.name.strip(),
                    canonical(draft),
                    canonical(payload),
                    now,
                    now,
                ),
            )
            self._dependencies(connection, user_id, workflow_id, sources)
            return self._detail(connection, user_id, self.own(connection, user_id, workflow_id))

    def save(self, user_id, workflow_id, payload: WorkflowSave):
        with self.database.connect(write=True) as connection:
            row = self.own(connection, user_id, workflow_id, payload.expected_version)
            if not payload.name.strip():
                fail(422, "validation_error", "Workflow name cannot be blank")
            old = WorkflowDraft.model_validate_json(row["draft_json"])
            draft = payload.draft.model_copy(deep=True)
            if old.view_mode == "four" and draft.view_mode != "four":
                fail(422, "workflow_view_invalid", "A four-view workflow cannot be downgraded")
            selected, fingerprint = self.selections(connection, user_id, workflow_id, draft)
            sources = self._sources(connection, user_id, draft)
            # A client cannot forge the server's review marker or carry it across edited tags.
            draft.traits_reviewed_fingerprint = (
                old.traits_reviewed_fingerprint
                if (draft.selected_views == old.selected_views and draft.traits == old.traits
                    and draft.design_notes == old.design_notes and draft.view_mode == old.view_mode)
                else None
            )
            if payload.apply_advice_id:
                advice = connection.execute(
                    "SELECT * FROM character_workflow_advice WHERE user_id = ? "
                    "AND workflow_id = ? AND id = ? AND status = 'succeeded'",
                    (user_id, workflow_id, str(payload.apply_advice_id)),
                ).fetchone()
                if advice is None or advice["fingerprint"] != fingerprint:
                    fail(409, "workflow_advice_stale", "Advice belongs to different selected views")
                result = TraitAdviceResult.model_validate_json(advice["result_json"])
                draft.traits, draft.translations = result.suggestion, result.translations
                draft.traits_reviewed_fingerprint = fingerprint
            if payload.acknowledge_traits:
                if fingerprint is None or not draft.traits.strip():
                    fail(422, "workflow_traits_unreviewed", "Confirm consistent views and traits")
                draft.traits_reviewed_fingerprint = fingerprint
            self._dependencies(
                connection,
                user_id,
                workflow_id,
                sources
                + [
                    ReferenceImageUse(id=r.id, sha256=r.sha256, origin="workflow") for r in selected
                ],
            )
            connection.execute(
                "UPDATE character_workflows SET name = ?, draft_json = ?, version = version + 1, "
                "updated_at = ? WHERE user_id = ? AND id = ?",
                (payload.name.strip(), canonical(draft), int(time.time()), user_id, workflow_id),
            )
            return self._detail(connection, user_id, self.own(connection, user_id, workflow_id))

    def revisions(self, user_id, workflow_id, *, limit, offset, view=None):
        with self.database.connect() as connection:
            self.own(connection, user_id, workflow_id)
            query = (
                "SELECT * FROM character_workflow_revisions WHERE user_id = ? AND workflow_id = ? "
            )
            values = [user_id, workflow_id]
            if view:
                query += "AND view = ? "
                values.append(view)
            rows = connection.execute(
                query + "ORDER BY created_at DESC,rowid DESC LIMIT ? OFFSET ?",
                (*values, limit + 1, offset),
            ).fetchall()
        return RevisionPage(
            items=[self.revision(r) for r in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def revision_get(self, user_id, workflow_id, revision_id):
        with self.database.connect() as connection:
            self.own(connection, user_id, workflow_id)
            row = connection.execute(
                "SELECT * FROM character_workflow_revisions WHERE user_id = ? "
                "AND workflow_id = ? AND id = ?",
                (user_id, workflow_id, revision_id),
            ).fetchone()
            if row is None:
                fail(404, "not_found", "Revision not found")
            return self.revision(row)

    def prepare(
        self, user_id, workflow_id, payload: WorkflowPreparation, *, model: str,
        gemini_model: str | None = None,
    ):
        with self.database.connect(write=True) as connection:
            self.own(connection, user_id, workflow_id)
            existing = connection.execute(
                "SELECT * FROM character_workflow_revisions WHERE user_id = ? AND workflow_id = ? "
                "AND operation_id = ? ORDER BY rowid",
                (user_id, workflow_id, str(payload.operation_id)),
            ).fetchall()
            if existing:
                if existing[0]["request_json"] != canonical(payload):
                    fail(409, "workflow_operation_conflict", "Preparation identity already used")
                return PreparationAccepted(
                    operation_id=str(payload.operation_id),
                    revisions=[self.revision(r) for r in existing],
                )
            row = self.own(connection, user_id, workflow_id, payload.expected_version)
            draft = WorkflowDraft.model_validate_json(row["draft_json"])
            provider = draft.preparation.provider
            if self.manager.external_provider(provider) is None:
                label = EXTERNAL_IMAGE_LABELS[provider]
                fail(503, f"{provider}_image_unavailable",
                     f"{label} image generation is not configured")
            if any(view not in draft.required_views for view in payload.views):
                fail(422, "workflow_view_invalid", "View does not belong to this workflow mode")
            front = None
            if draft.view_mode == "four":
                if "front" in payload.views and len(payload.views) != 1:
                    fail(422, "workflow_view_invalid", "Confirm the front before other views")
                if "front" not in payload.views:
                    front_row = connection.execute(
                        "SELECT id,sha256 FROM character_workflow_revisions WHERE user_id = ? "
                        "AND workflow_id = ? AND id = ? AND view = 'front' "
                        "AND status = 'succeeded'",
                        (user_id, workflow_id, str(draft.selected_views.front)),
                    ).fetchone()
                    if front_row is None:
                        fail(422, "workflow_front_required", "Confirm a successful front view")
                    front = ReferenceImageUse(**dict(front_row), origin="workflow")
                    if self.resolver.read(user_id, front) is None:
                        fail(422, "workflow_front_required", "Confirmed front is unavailable")
                    if not draft.design_notes.strip():
                        fail(422, "workflow_design_notes_required", "Confirm shared design notes")
            sources = self._sources(connection, user_id, draft)
            if not sources:
                fail(422, "reference_not_found", "Choose at least one original reference")
            base = None
            if payload.base_revision_id:
                base_row = connection.execute(
                    "SELECT * FROM character_workflow_revisions WHERE user_id = ? "
                    "AND workflow_id = ? AND id = ? AND view = ? AND status = 'succeeded'",
                    (user_id, workflow_id, str(payload.base_revision_id), payload.views[0]),
                ).fetchone()
                if base_row is None:
                    fail(422, "workflow_view_invalid", "Correction base is unavailable")
                base = ReferenceImageUse(
                    id=base_row["id"], sha256=base_row["sha256"], origin="workflow"
                )
            self._dependencies(
                connection, user_id, workflow_id,
                sources + ([front] if front else []) + ([base] if base else []),
            )
            revisions = []
            for view in payload.views:
                if connection.execute(
                    "SELECT 1 FROM character_workflow_revisions WHERE user_id = ? "
                    "AND workflow_id = ? AND view = ? AND status IN ('queued','claimed')",
                    (user_id, workflow_id, view),
                ).fetchone():
                    fail(409, "workflow_preparation_active", "This view already has queued work")
                revision_id = str(uuid4())
                purpose = {
                    "workflow_id": workflow_id,
                    "revision_id": revision_id,
                    "view": view,
                    "source_references": [r.model_dump(mode="json") for r in sources],
                    "base_reference": base.model_dump(mode="json") if base else None,
                    "instruction": payload.instruction,
                    # Gemini has no quality setting: keep the neutral default.
                    "quality": draft.preparation.quality if provider == "gpt" else "high",
                    **({"provider": provider} if provider != "gpt" else {}),
                    **({"front_reference": front.model_dump(mode="json")} if front else {}),
                    **({"design_notes": draft.design_notes} if draft.design_notes else {}),
                }
                parameters = GenerationRequest(
                    positive_prompt="Character reference preparation",
                    model=(gemini_model or model) if provider == "gemini" else model,
                    width=draft.preparation.width,
                    height=draft.preparation.height,
                    steps=1,
                    cfg_scale=0,
                    sampler=EXTERNAL_IMAGE_SAMPLERS[provider],
                    sample_count=1,
                    quality=False,
                    preparation=purpose,
                )
                now = int(time.time())
                connection.execute(
                    "INSERT INTO character_workflow_revisions (user_id,workflow_id,id,operation_id,"
                    "request_json,input_json,view,parent_revision_id,status,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,'queued',?,?)",
                    (
                        user_id,
                        workflow_id,
                        revision_id,
                        str(payload.operation_id),
                        canonical(payload),
                        canonical({**purpose, "parameters": parameters.model_dump(mode="json")}),
                        view,
                        str(payload.base_revision_id) if base else None,
                        now,
                        now,
                    ),
                )
                revisions.append(
                    self.revision(
                        connection.execute(
                            "SELECT * FROM character_workflow_revisions "
                            "WHERE user_id = ? AND id = ?",
                            (user_id, revision_id),
                        ).fetchone()
                    )
                )
            return PreparationAccepted(operation_id=str(payload.operation_id), revisions=revisions)

    def _resolve_four_mode_anchor(
        self, connection, user_id: str, workflow_id: str, draft: WorkflowDraft,
        target_view: str, fallback_front: ReferenceImageUse | None, fallback_notes: str,
    ) -> tuple[ReferenceImageUse | None, str]:
        if draft.view_mode != "four" or target_view == "front":
            return None, draft.design_notes or fallback_notes
        if draft.selected_views.front is not None:
            front_row = connection.execute(
                "SELECT id,sha256 FROM character_workflow_revisions WHERE user_id = ? "
                "AND workflow_id = ? AND id = ? AND view = 'front' AND status = 'succeeded'",
                (user_id, workflow_id, str(draft.selected_views.front)),
            ).fetchone()
            if front_row is not None:
                front = ReferenceImageUse(**dict(front_row), origin="workflow")
                if self.resolver.read(user_id, front) is not None:
                    return front, draft.design_notes
        return fallback_front, fallback_notes

    def _create_local_revision(
        self, user_id: str, workflow_id: str, *, operation_id: UUID, request_payload,
        target_view: View, png_bytes: bytes, width: int, height: int,
        sources: list[ReferenceImageUse], front: ReferenceImageUse | None,
        design_notes: str, parent_revision_id: str | None, instruction: str,
        local_model: str,
    ) -> WorkflowRevision:
        revision_id = str(uuid4())
        digest = hashlib.sha256(png_bytes).hexdigest()
        canvas_w, canvas_h = WORKFLOW_CANVASES["gpt"][orientation(width, height)]
        purpose = {
            "workflow_id": workflow_id,
            "revision_id": revision_id,
            "view": target_view,
            "source_references": [r.model_dump(mode="json") for r in sources],
            "base_reference": None,
            "instruction": instruction,
            "quality": "high",
            **({"front_reference": front.model_dump(mode="json")} if front else {}),
            **({"design_notes": design_notes} if design_notes else {}),
        }
        parameters = GenerationRequest(
            positive_prompt=f"Character reference {local_model}",
            model=local_model,
            width=canvas_w,
            height=canvas_h,
            steps=1,
            cfg_scale=0,
            sampler=EXTERNAL_IMAGE_SAMPLERS["gpt"],
            seed=1,
            sample_count=1,
            quality=False,
            preparation=purpose,
        )
        now = int(time.time())
        stored_job_id: str | None = None
        try:
            with self.database.connect(write=True) as connection:
                self.own(connection, user_id, workflow_id)
                existing = connection.execute(
                    "SELECT * FROM character_workflow_revisions WHERE user_id = ? "
                    "AND workflow_id = ? AND operation_id = ? AND view = ?",
                    (user_id, workflow_id, str(operation_id), target_view),
                ).fetchone()
                if existing:
                    if existing["request_json"] != canonical(request_payload):
                        fail(409, "workflow_operation_conflict", "Operation identity already used")
                    return self.revision(existing)
                job_id = JobStore.create_in_transaction(connection, user_id, parameters)
                if not self.manager.cache.put(
                    job_id, user_id, [GeneratedImage(data=png_bytes, mime_type="image/png")],
                ):
                    fail(503, "result_storage_unavailable", "Image storage is unavailable")
                stored_job_id = job_id
                connection.execute(
                    "UPDATE generation_jobs SET status = 'succeeded', image_count = 1, "
                    "updated_at = ? WHERE id = ?",
                    (now, job_id),
                )
                self._dependencies(
                    connection, user_id, workflow_id,
                    sources + ([front] if front else []),
                )
                connection.execute(
                    "INSERT INTO character_workflow_revisions (user_id,workflow_id,id,"
                    "operation_id,request_json,input_json,view,parent_revision_id,status,"
                    "job_id,sha256,error_code,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,'succeeded',?,?,NULL,?,?)",
                    (
                        user_id,
                        workflow_id,
                        revision_id,
                        str(operation_id),
                        canonical(request_payload),
                        canonical({**purpose, "parameters": parameters.model_dump(mode="json")}),
                        target_view,
                        parent_revision_id,
                        job_id,
                        digest,
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM character_workflow_revisions WHERE user_id = ? AND id = ?",
                    (user_id, revision_id),
                ).fetchone()
                return self.revision(row)
        except BaseException:
            if stored_job_id is not None:
                self.manager.cache.discard(stored_job_id)
            raise

    def transform_revision(
        self, user_id: str, workflow_id: str, revision_id: str,
        payload: WorkflowRevisionTransform,
    ) -> WorkflowRevision:
        with self.database.connect() as connection:
            wf_row = self.own(connection, user_id, workflow_id)
            draft = WorkflowDraft.model_validate_json(wf_row["draft_json"])
            source_row = connection.execute(
                "SELECT * FROM character_workflow_revisions WHERE user_id = ? "
                "AND workflow_id = ? AND id = ?",
                (user_id, workflow_id, revision_id),
            ).fetchone()
            if source_row is None:
                fail(404, "not_found", "Revision not found")
            source_view: View = source_row["view"]
            target_view: View = payload.target_view or source_view
            existing = connection.execute(
                "SELECT * FROM character_workflow_revisions WHERE user_id = ? "
                "AND workflow_id = ? AND operation_id = ? AND view = ?",
                (user_id, workflow_id, str(payload.operation_id), target_view),
            ).fetchone()
            if existing:
                if existing["request_json"] != canonical(payload):
                    fail(409, "workflow_operation_conflict", "Operation identity already used")
                return self.revision(existing)
            if target_view not in draft.required_views:
                fail(422, "workflow_view_invalid", "Target view does not belong to this mode")
            if payload.action == "copy" and target_view == source_view:
                fail(422, "workflow_view_invalid", "Copy requires a different target view")
            if source_row["status"] != "succeeded" or not source_row["sha256"]:
                fail(422, "workflow_view_invalid", "Only succeeded revisions can be transformed")
            source_info = self.revision(source_row)
            front, notes = self._resolve_four_mode_anchor(
                connection, user_id, workflow_id, draft, target_view,
                source_info.front_reference, source_info.design_notes,
            )
        raw = self.resolver.read(
            user_id,
            ReferenceImageUse(id=revision_id, sha256=source_row["sha256"], origin="workflow"),
        )
        if raw is None:
            fail(422, "reference_not_found", "Source revision image is unavailable")
        png_bytes, width, height = _render_local_png(raw, mirror=(payload.action == "mirror"))
        if payload.action == "mirror":
            instruction = (
                "本地左右镜像"
                if target_view == source_view
                else f"由{VIEW_LABELS_ZH[source_view]}左右镜像生成"
            )
        else:
            instruction = f"由{VIEW_LABELS_ZH[source_view]}直接复制"
        return self._create_local_revision(
            user_id, workflow_id,
            operation_id=payload.operation_id,
            request_payload=payload,
            target_view=target_view,
            png_bytes=png_bytes,
            width=width,
            height=height,
            sources=source_info.source_references,
            front=front,
            design_notes=notes,
            parent_revision_id=revision_id,
            instruction=instruction,
            local_model=f"local-{payload.action}",
        )

    def import_reference_revision(
        self, user_id: str, workflow_id: str, payload: WorkflowRevisionImport,
    ) -> WorkflowRevision:
        with self.database.connect() as connection:
            wf_row = self.own(connection, user_id, workflow_id)
            draft = WorkflowDraft.model_validate_json(wf_row["draft_json"])
            existing = connection.execute(
                "SELECT * FROM character_workflow_revisions WHERE user_id = ? "
                "AND workflow_id = ? AND operation_id = ? AND view = ?",
                (user_id, workflow_id, str(payload.operation_id), payload.view),
            ).fetchone()
            if existing:
                if existing["request_json"] != canonical(payload):
                    fail(409, "workflow_operation_conflict", "Operation identity already used")
                return self.revision(existing)
            if payload.view not in draft.required_views:
                fail(422, "workflow_view_invalid", "View does not belong to this workflow mode")
            front, notes = self._resolve_four_mode_anchor(
                connection, user_id, workflow_id, draft, payload.view, None, draft.design_notes,
            )
        loaded = self.resolver.library.read(user_id, str(payload.reference_id))
        if loaded is None:
            fail(404, "reference_not_found", "Reference image not found")
        ref_meta, raw = loaded
        png_bytes, width, height = _render_local_png(raw, mirror=False)
        return self._create_local_revision(
            user_id, workflow_id,
            operation_id=payload.operation_id,
            request_payload=payload,
            target_view=payload.view,
            png_bytes=png_bytes,
            width=width,
            height=height,
            sources=[ReferenceImageUse(id=ref_meta.id, sha256=ref_meta.sha256)],
            front=front,
            design_notes=notes,
            parent_revision_id=None,
            instruction="从参考图库导入",
            local_model="local-import",
        )

    @staticmethod
    def advice_item(row):
        return WorkflowAdvice(
            **{
                key: row[key]
                for key in (
                    "id",
                    "workflow_id",
                    "status",
                    "fingerprint",
                    "error_code",
                    "created_at",
                    "updated_at",
                )
            },
            result=TraitAdviceResult.model_validate_json(row["result_json"])
            if row["result_json"]
            else None,
        )

    def advice_get(self, user_id, workflow_id, operation_id):
        with self.database.connect() as connection:
            self.own(connection, user_id, workflow_id)
            row = connection.execute(
                "SELECT * FROM character_workflow_advice WHERE user_id = ? "
                "AND workflow_id = ? AND id = ?",
                (user_id, workflow_id, operation_id),
            ).fetchone()
            if row is None:
                fail(404, "not_found", "Advice operation not found")
            return self.advice_item(row)

    def advice_create(self, user_id, workflow_id, payload, *, available):
        with self.database.connect(write=True) as connection:
            self.own(connection, user_id, workflow_id)
            row = connection.execute(
                "SELECT * FROM character_workflow_advice WHERE user_id = ? AND workflow_id = ? "
                "AND id = ?",
                (user_id, workflow_id, str(payload.operation_id)),
            ).fetchone()
            if row:
                if row["request_json"] != canonical(payload):
                    fail(409, "workflow_operation_conflict", "Advice identity already used")
                return self.advice_item(row)
            if not available:
                fail(503, "advice_unavailable", "Trait advice is not configured")
            row = self.own(connection, user_id, workflow_id, payload.expected_version)
            draft = WorkflowDraft.model_validate_json(row["draft_json"])
            selected, fingerprint = self.selections(connection, user_id, workflow_id, draft)
            if fingerprint is None:
                fail(422, "workflow_views_incomplete", "Confirm all consistent workflow views")
            if connection.execute(
                "SELECT 1 FROM character_workflow_advice WHERE user_id = ? AND workflow_id = ? "
                "AND status IN ('queued','claimed')",
                (user_id, workflow_id),
            ).fetchone():
                fail(409, "workflow_advice_active", "Advice is already queued")
            refs = [
                ReferenceImageUse(id=r.id, sha256=r.sha256, origin="workflow") for r in selected
            ]
            self._dependencies(connection, user_id, workflow_id, refs)
            now = int(time.time())
            connection.execute(
                "INSERT INTO character_workflow_advice (user_id,workflow_id,id,request_json,"
                "input_json,fingerprint,status,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,'queued',?,?)",
                (
                    user_id,
                    workflow_id,
                    str(payload.operation_id),
                    canonical(payload),
                    canonical(
                        {"traits": draft.traits, "references": [r.model_dump() for r in refs]}
                    ),
                    fingerprint,
                    now,
                    now,
                ),
            )
        return self.advice_get(user_id, workflow_id, str(payload.operation_id))

    def advice_list(self, user_id, workflow_id, *, limit, offset):
        with self.database.connect() as connection:
            self.own(connection, user_id, workflow_id)
            rows = connection.execute(
                "SELECT * FROM character_workflow_advice WHERE user_id = ? AND workflow_id = ? "
                "ORDER BY created_at DESC,rowid DESC LIMIT ? OFFSET ?",
                (user_id, workflow_id, limit + 1, offset),
            ).fetchall()
        return AdvicePage(
            items=[self.advice_item(r) for r in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def launch_item(self, user_id, row):
        gemini_run_id = row["gemini_run_id"] if "gemini_run_id" in row.keys() else None
        return WorkflowLaunch(
            **{
                key: row[key]
                for key in (
                    "id",
                    "workflow_id",
                    "draft_version",
                    "gpt_run_id",
                    "novelai_run_id",
                    "created_at",
                )
            },
            gemini_run_id=gemini_run_id,
            gpt_run=self.runs.get(user_id, row["gpt_run_id"]) if row["gpt_run_id"] else None,
            gemini_run=self.runs.get(user_id, gemini_run_id) if gemini_run_id else None,
            novelai_run=(
                self.runs.get(user_id, row["novelai_run_id"]) if row["novelai_run_id"] else None
            ),
        )

    def launch_get(self, user_id, workflow_id, launch_id):
        with self.database.connect() as connection:
            self.own(connection, user_id, workflow_id)
            row = connection.execute(
                "SELECT * FROM character_workflow_launches WHERE user_id = ? AND workflow_id = ? "
                "AND id = ?",
                (user_id, workflow_id, launch_id),
            ).fetchone()
        if row is None:
            fail(404, "not_found", "Launch not found")
        return self.launch_item(user_id, row)

    def launch_list(self, user_id, workflow_id, *, limit, offset):
        with self.database.connect() as connection:
            self.own(connection, user_id, workflow_id)
            rows = connection.execute(
                "SELECT * FROM character_workflow_launches WHERE user_id = ? AND workflow_id = ? "
                "ORDER BY created_at DESC,rowid DESC LIMIT ? OFFSET ?",
                (user_id, workflow_id, limit + 1, offset),
            ).fetchall()
        return LaunchPage(
            items=[self.launch_item(user_id, r) for r in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def launch(
        self, user_id, workflow_id, payload: WorkflowOperation, *, gpt_model: str,
        gemini_model: str | None = None,
    ):
        # Idempotent reconciliation comes before today's draft/provider checks.
        with self.database.connect() as connection:
            self.own(connection, user_id, workflow_id)
            row = connection.execute(
                "SELECT * FROM character_workflow_launches WHERE user_id = ? AND workflow_id = ? "
                "AND id = ?",
                (user_id, workflow_id, str(payload.operation_id)),
            ).fetchone()
        if row:
            if row["request_json"] != canonical(payload):
                fail(409, "workflow_operation_conflict", "Launch identity already used")
            return self.launch_item(user_id, row)
        detail = self.get(user_id, workflow_id)
        if detail.version != payload.expected_version:
            fail(409, "workflow_version_conflict", "Workflow changed; reload before launching")
        draft, fingerprint = detail.draft, detail.selection_fingerprint
        providers = {
            "gpt": self.manager.gpt_provider, "novelai": self.manager.provider,
            "gemini": self.manager.gemini_provider,
        }
        # Each entry is (launch_slot, content_slot, execution_provider, config_slot).
        gemini_cfg = "gemini" if draft.gemini is not None else "gpt"
        branch_plan = {
            "both": (("gpt", "gpt", "gpt", "gpt"), ("novelai", "novelai", "novelai", "novelai")),
            "gpt_gemini": (
                ("gpt", "gpt", "gpt", "gpt"),
                ("novelai", "novelai", "gemini", gemini_cfg),
            ),
            "all": (
                ("gpt", "gpt", "gpt", "gpt"),
                ("gemini", "gemini", "gemini", "gemini"),
                ("novelai", "novelai", "novelai", "novelai"),
            ),
            "gpt": (("gpt", "gpt", "gpt", "gpt"), ("novelai", "novelai", "gpt", "gpt")),
            "gemini": (("gpt", "gpt", "gemini", "gpt"), ("novelai", "novelai", "gemini", "gpt")),
            "novelai": (
                ("gpt", "gpt", "novelai", "novelai"),
                ("novelai", "novelai", "novelai", "novelai"),
            ),
        }[draft.dataset_mode]
        used = tuple(dict.fromkeys(provider for _, _, provider, _ in branch_plan))
        if any(providers[provider] is None for provider in used):
            fail(503, "provider_unavailable", "Selected image providers must be configured")
        if fingerprint is None:
            fail(422, "workflow_views_incomplete", "Confirm all consistent workflow views")
        if not draft.traits.strip() or draft.traits_reviewed_fingerprint != fingerprint:
            fail(422, "workflow_traits_unreviewed", "Review traits against selected views")
        refs = [
            ReferenceImageUse(id=r.id, sha256=r.sha256, origin="workflow")
            for r in detail.selected_revisions
        ]
        for reference in refs:
            if self.resolver.read(user_id, reference) is None:
                fail(422, "reference_not_found", "Selected view image is unavailable")
        distinct_providers = draft.dataset_mode in ("both", "gpt_gemini", "all")
        requests = {}
        for branch, content_slot, provider, config_slot in branch_plan:
            content = getattr(draft, content_slot)
            config = getattr(draft, config_slot)
            if content is None or config is None:
                fail(
                    422, "workflow_configuration_invalid",
                    "Configure all required dataset content pools",
                )
            mode = provider if provider in ("gpt", "gemini") else "precise"
            external = mode != "precise"
            label = EXTERNAL_IMAGE_LABELS.get(mode, "NovelAI")
            key, avoid = draft.key_traits.strip(), draft.avoid_traits.strip()
            traits = draft.traits
            if mode == "precise" and key:
                # NovelAI reads emphasis; the whole prefix still binds to the trigger in captions.
                traits = f"{traits.strip().rstrip(',')}, 1.2::{key}::"
                if len(traits) > 1000:
                    fail(422, "workflow_traits_too_long", "Traits with key features are too long")
            character = {
                "mode": mode,
                "traits": traits,
                **(
                    {
                        **({"key_traits": key} if key else {}),
                        **({"avoid_traits": avoid} if avoid else {}),
                    }
                    if external
                    else {}
                ),
                "reference_ids": [r.id for r in refs],
                **(
                    {"gpt_quality": config.gpt_quality}
                    if mode == "gpt"
                    else {}
                    if mode == "gemini"
                    else {
                        "precise_type": config.precise_type or "character",
                        "precise_strength": config.precise_strength
                        if config.precise_strength is not None
                        else 1.0,
                        "precise_fidelity": config.precise_fidelity
                        if config.precise_fidelity is not None
                        else 1.0,
                    }
                ),
            }
            parameters = config.parameters.model_dump(mode="json")
            if mode == "precise" and avoid:
                negative = parameters.get("negative_prompt", "").strip().rstrip(",")
                parameters["negative_prompt"] = f"{negative}, {avoid}" if negative else avoid
            items = content.items
            if content_slot != config_slot or provider != content_slot:
                # Content and its styles remain independent of execution settings.
                parameters["style_prompt"] = content.styles[0]
            if provider != content_slot:
                canvases = WORKFLOW_CANVASES.get(provider, NOVELAI_CANVASES)
                items = []
                for item in content.items:
                    if item.width is None:
                        items.append(item)
                        continue
                    width, height = canvases[orientation(item.width, item.height)]
                    items.append(item.model_copy(update={"width": width, "height": height}))
            if mode == "gemini":
                canvases = WORKFLOW_CANVASES["gemini"]
                if (
                    config_slot != "gemini"
                    or (parameters["width"], parameters["height"])
                    not in EXTERNAL_IMAGE_SIZES["gemini"]
                ):
                    width, height = canvases[
                        orientation(parameters["width"], parameters["height"])
                    ]
                    parameters.update({"width": width, "height": height})
                parameters.update({
                    "sampler": EXTERNAL_IMAGE_SAMPLERS["gemini"], "steps": 1,
                    "cfg_scale": 0, "quality": False, "negative_prompt": "",
                })
            if mode == "gpt":
                parameters["model"] = gpt_model
            if mode == "gemini":
                parameters["model"] = gemini_model or parameters["model"]
            try:
                request = DatasetRunCreate.model_validate(
                    {
                        "id": str(uuid4()),
                        "parameters": parameters,
                        "items": items,
                        "styles": content.styles,
                        "character": character,
                        "name": (
                            f"{detail.name[:64]} · {label}"
                            if distinct_providers
                            else (
                                f"{detail.name[:64]} · "
                                f"内容库{'一' if content_slot == 'gpt' else '二'} · {label}"
                            )
                        ),
                        **({"gpt_concurrency": config.gpt_concurrency} if external else {}),
                    }
                )
            except ValidationError:
                fail(422, "workflow_configuration_invalid", "Dataset configuration is invalid")
            if request.gpt_concurrency and request.gpt_concurrency > self.manager.parallelism(
                mode
            ):
                fail(
                    422, "gpt_concurrency_too_high",
                    f"{label} concurrency exceeds the server limit",
                )
            requests[branch] = request
        with self.database.connect(write=True) as connection:
            # Recheck retry inside the same transaction before the mutable draft/version.
            row = connection.execute(
                "SELECT * FROM character_workflow_launches WHERE user_id = ? AND workflow_id = ? "
                "AND id = ?",
                (user_id, workflow_id, str(payload.operation_id)),
            ).fetchone()
            if row:
                if row["request_json"] != canonical(payload):
                    fail(409, "workflow_operation_conflict", "Launch identity already used")
            else:
                self.own(connection, user_id, workflow_id, payload.expected_version)
                self._dependencies(connection, user_id, workflow_id, refs)
                try:
                    runs = {
                        branch: self.runs.create_in_transaction(
                            connection, user_id, request, references=refs
                        )
                        for branch, request in requests.items()
                    }
                except RunConflict as exc:
                    fail(409, exc.code, "Selected runs need available queue space")
                except ReferenceMissing:
                    fail(422, "reference_not_found", "Selected view is unavailable")
                if "gemini" in runs:
                    connection.execute(
                        "INSERT INTO character_workflow_launches (user_id,workflow_id,id,"
                        "request_json,snapshot_json,draft_version,gpt_run_id,gemini_run_id,"
                        "novelai_run_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            user_id,
                            workflow_id,
                            str(payload.operation_id),
                            canonical(payload),
                            canonical(draft),
                            payload.expected_version,
                            runs["gpt"].id if "gpt" in runs else None,
                            runs["gemini"].id,
                            runs["novelai"].id if "novelai" in runs else None,
                            int(time.time()),
                        ),
                    )
                else:
                    connection.execute(
                        "INSERT INTO character_workflow_launches (user_id,workflow_id,id,"
                        "request_json,snapshot_json,draft_version,gpt_run_id,novelai_run_id,"
                        "created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            user_id,
                            workflow_id,
                            str(payload.operation_id),
                            canonical(payload),
                            canonical(draft),
                            payload.expected_version,
                            runs["gpt"].id if "gpt" in runs else None,
                            runs["novelai"].id if "novelai" in runs else None,
                            int(time.time()),
                        ),
                    )
        return self.launch_get(user_id, workflow_id, str(payload.operation_id))


class WorkflowService:
    """Bounded durable dispatch; claims are persisted before using existing paid executors."""

    def __init__(self, store: WorkflowStore, advice: AdviceService, *, interval: float = 1):
        self.store, self.advice, self.interval = store, advice, interval
        self._task: asyncio.Task | None = None
        self._advice_tasks: set[asyncio.Task] = set()
        self._stop = asyncio.Event()
        self._cursor: str | None = None
        self._claimed_cursor: tuple[str, str] | None = None

    def start(self):
        if self._task is not None:
            return
        with self.store.database.connect(write=True) as connection:
            connection.execute(
                "UPDATE character_workflow_advice SET status = 'failed', "
                "error_code = 'outcome_unknown', updated_at = ? WHERE status = 'claimed'",
                (int(time.time()),),
            )
        self._stop.clear()
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        self._stop.set()
        if self._task:
            await self._task
            self._task = None
        tasks = list(self._advice_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _loop(self):
        while not self._stop.is_set():
            try:
                await asyncio.to_thread(self.tick)
                await self._dispatch_advice()
            except Exception:
                # Persistent identities survive transient DB/storage faults. No input logging.
                pass
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.interval)
            except TimeoutError:
                pass

    def _terminal_revision(self, user_id, revision_id, *, sha256=None, error=None):
        with self.store.database.connect(write=True) as connection:
            connection.execute(
                "UPDATE character_workflow_revisions SET status = ?, sha256 = ?, error_code = ?, "
                "updated_at = ? WHERE user_id = ? AND id = ? AND status IN ('queued','claimed')",
                (
                    "succeeded" if sha256 else "failed",
                    sha256,
                    error,
                    int(time.time()),
                    user_id,
                    revision_id,
                ),
            )

    def tick(self):
        # Pick one queued row per owner before paging; one large owner's queue cannot
        # hide other owners behind a row window. Claimed reconciliation has its own cursor.
        with self.store.database.connect() as connection:
            owners = connection.execute(
                "SELECT user_id FROM character_workflow_revisions WHERE status = 'queued' "
                "GROUP BY user_id ORDER BY (user_id <= ?),user_id LIMIT 65",
                (self._cursor or "",),
            ).fetchall()
            more_owners = len(owners) > 64
            owners = owners[:64]
            queued = []
            for owner in owners:
                queued.append(
                    connection.execute(
                        "SELECT * FROM character_workflow_revisions WHERE user_id = ? "
                        "AND status = 'queued' ORDER BY created_at,rowid LIMIT 1",
                        (owner["user_id"],),
                    ).fetchone()
                )
            self._cursor = owners[-1 if more_owners else 0]["user_id"] if owners else None
            query = "SELECT * FROM character_workflow_revisions WHERE status = 'claimed' "
            if self._claimed_cursor is None:
                claimed = connection.execute(query + "ORDER BY user_id,id LIMIT 64").fetchall()
            else:
                claimed = connection.execute(
                    query + "AND (user_id,id) > (?,?) ORDER BY user_id,id LIMIT 64",
                    self._claimed_cursor,
                ).fetchall()
                if len(claimed) < 64:
                    claimed += connection.execute(
                        query + "AND (user_id,id) <= (?,?) ORDER BY user_id,id LIMIT ?",
                        (*self._claimed_cursor, 64 - len(claimed)),
                    ).fetchall()
            self._claimed_cursor = (claimed[-1]["user_id"], claimed[-1]["id"]) if claimed else None
        rows = claimed + queued
        admitted_owners = set()
        for row in rows:
            user_id, revision_id = row["user_id"], row["id"]
            try:
                if row["status"] == "claimed":
                    job = self.store.manager.store.get(user_id, row["job_id"])
                    if job and job.status == "succeeded":
                        image = self.store.manager.cache.image(job.id, user_id, 0)
                        if image is None:
                            self._terminal_revision(
                                user_id, revision_id, error="reference_unavailable"
                            )
                        else:
                            self._terminal_revision(
                                user_id, revision_id, sha256=hashlib.sha256(image.data).hexdigest()
                            )
                    elif job and job.status == "failed":
                        self._terminal_revision(
                            user_id, revision_id, error=job.error_code or "outcome_unknown"
                        )
                    elif job is None or not self.store.manager.is_inflight(job.id):
                        if job:
                            self.store.manager.store.finish(job.id, error_code="outcome_unknown")
                        self._terminal_revision(user_id, revision_id, error="outcome_unknown")
                    continue
                if user_id in admitted_owners:
                    continue
                parameters = GenerationRequest.model_validate(
                    json.loads(row["input_json"])["parameters"]
                )
                if not self.store.manager.lane_ready(self.store.manager.lane(parameters)):
                    continue

                def claim(owner, request, *, current_id=revision_id):
                    with self.store.database.connect(write=True) as connection:
                        current = connection.execute(
                            "SELECT status FROM character_workflow_revisions WHERE user_id = ? "
                            "AND id = ?",
                            (owner, current_id),
                        ).fetchone()
                        if current is None or current["status"] != "queued":
                            return None
                        job_id = JobStore.create_in_transaction(connection, owner, request)
                        connection.execute(
                            "UPDATE character_workflow_revisions SET status = 'claimed', "
                            "job_id = ?, "
                            "updated_at = ? WHERE user_id = ? AND id = ?",
                            (job_id, int(time.time()), owner, current_id),
                        )
                        return job_id

                job_id = self.store.manager.submit(user_id, parameters, create=claim)
                if job_id:
                    admitted_owners.add(user_id)
            except (GenerationNotConfigured, ResultStorageUnavailable):
                # No claim was made: retain queued identity until capacity/provider recovers.
                continue
            except Exception:
                # If admission failed after claim, reconciliation marks uncertain, never replay.
                continue

    def _claim_advice(self):
        with self.store.database.connect(write=True) as connection:
            rows = connection.execute(
                "SELECT * FROM character_workflow_advice WHERE status = 'queued' "
                "ORDER BY created_at,rowid LIMIT ?",
                (max(0, 2 - len(self._advice_tasks)),),
            ).fetchall()
            for row in rows:
                connection.execute(
                    "UPDATE character_workflow_advice SET status = 'claimed', updated_at = ? "
                    "WHERE user_id = ? AND workflow_id = ? AND id = ? AND status = 'queued'",
                    (int(time.time()), row["user_id"], row["workflow_id"], row["id"]),
                )
            return rows

    async def _dispatch_advice(self):
        if len(self._advice_tasks) >= 2:
            return
        rows = await asyncio.to_thread(self._claim_advice)
        for row in rows:
            task = asyncio.create_task(self._run_advice(row))
            self._advice_tasks.add(task)
            task.add_done_callback(self._advice_tasks.discard)

    async def _run_advice(self, row):
        result, error = None, None
        try:
            frozen = json.loads(row["input_json"])
            images = []
            for pinned in frozen["references"]:
                data = await asyncio.to_thread(
                    self.store.resolver.read,
                    row["user_id"],
                    ReferenceImageUse.model_validate(pinned),
                )
                if data is None:
                    raise AdviceFailure(422, "reference_unavailable", "Reference is unavailable")
                images.append(data)
            result = await self.advice.advise(
                trait_advice_text(frozen["traits"]),
                images=images,
                timeout=TRAIT_TIMEOUT_SECONDS,
            )
            result = TraitAdviceResult.model_validate(result.model_dump())
        except asyncio.CancelledError:
            error = "outcome_unknown"
        except AdviceFailure as exc:
            error = exc.code
        except Exception:
            error = "advice_failed"
        with self.store.database.connect(write=True) as connection:
            connection.execute(
                "UPDATE character_workflow_advice SET status = ?, result_json = ?, error_code = ?, "
                "updated_at = ? WHERE user_id = ? AND workflow_id = ? AND id = ? "
                "AND status = 'claimed'",
                (
                    "succeeded" if result else "failed",
                    canonical(result) if result else None,
                    error,
                    int(time.time()),
                    row["user_id"],
                    row["workflow_id"],
                    row["id"],
                ),
            )
