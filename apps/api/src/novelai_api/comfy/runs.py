"""Durable ComfyUI runs: frozen definitions, one in-flight item per server, no resubmission.

Lifecycle per item: claim (persist prompt_id) -> POST /prompt -> poll /history ->
download outputs -> succeeded. After a restart or lost connection the stored
prompt_id is looked up on the host; an item that cannot be found is marked
``outcome_unknown`` and never submitted again. Failures continue with the next
ordinal; an unreachable host pauses the server lane with backoff.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import secrets
import time
import uuid
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from ..dataset_recipe_snapshots import (
    MAX_RECIPE_SNAPSHOTS,
    DatasetRecipeSnapshot,
    frozen_snapshots,
)
from ..db import Database
from ..generations import DatasetDraw, RecipeRef
from ..recipe_engine import MAX_DRAW_RECORDS
from . import scripts
from .colab import RECHECK_INTERVAL, ColabService, is_colab_target
from .images import FORMATS, ComfyImageStore, InvalidImage, StorageUnavailable, inspect_image
from .profiles import CUSTOM_IMAGE_DIR
from .scene import (
    CharacterPreset,
    ComfyScene,
    ComfySceneCanvas,
    SceneError,
    compile_scene,
    render_pose,
    rendered_conflicts,
    reseed_repaint,
)
from .servers import ComfyFailure, ServerStore, remote_failure
from .ssh import RemoteConnector, RemoteError, SshTarget
from .templates import (
    LOADER_MODEL_INPUTS,
    MODEL_INPUTS,
    SEED_MAX,
    ComfyBinding,
    ComfyBoundValue,
    TemplateStore,
    coerce_value,
    render,
    requirements,
    resolve_bindings,
)

logger = logging.getLogger(__name__)

POSE_FILE = ".pose.png"
BASE_FILE = ".base.png"

MAX_ACTIVE_RUNS = 50
MAX_COUNT = 500
MAX_IMAGES_PER_ITEM = 64
UNFINISHED = ("running", "stopping")
INFLIGHT = ("submitting", "running")
RunStatus = Literal["running", "stopping", "completed", "stopped", "failed"]
ItemStatus = Literal["submitting", "running", "succeeded", "failed", "outcome_unknown",
                     "stopped"]


AUTO_START_INTERVAL = 180.0  # seconds between automatic ComfyUI starts per server

class ComfyRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: uuid.UUID
    server_id: uuid.UUID
    template_id: uuid.UUID
    revision: int | None = Field(None, ge=1, le=1_000_000)
    values: dict[str, Any] = Field(default_factory=dict, max_length=100)
    count: int = Field(1, ge=1, le=MAX_COUNT)
    seed_mode: Literal["random", "increment", "fixed"] = "random"


class ComfySceneVariant(BaseModel):
    """Per-ordinal prompt/canvas override for a random-recipe ComfyUI scene run."""

    model_config = ConfigDict(extra="forbid")
    base_prompt: str | None = Field(None, max_length=20_000)
    negative: str | None = Field(None, max_length=20_000)
    quality: str | None = Field(None, max_length=2000)
    figure_prompts: list[str] | None = Field(None, max_length=8)
    canvas: ComfySceneCanvas | None = None
    draws: list[DatasetDraw] = Field(default_factory=list, max_length=MAX_DRAW_RECORDS)
    recipe: RecipeRef | None = None

    def override_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        if self.base_prompt is not None:
            data["base_prompt"] = self.base_prompt
        if self.negative is not None:
            data["negative"] = self.negative
        if self.quality is not None:
            data["quality"] = self.quality
        if self.figure_prompts is not None:
            data["figure_prompts"] = self.figure_prompts
        if self.canvas is not None:
            data["canvas"] = self.canvas.model_dump(mode="json")
        return data


def apply_scene_variant(scene: ComfyScene, override: dict[str, Any]) -> ComfyScene:
    """Merge one ordinal's override onto the frozen base scene."""
    data = scene.model_dump(mode="json")
    for key in ("base_prompt", "negative", "quality"):
        if key in override and override[key] is not None:
            data[key] = override[key]
    if "canvas" in override and override["canvas"] is not None:
        data["canvas"] = override["canvas"]
    if "figure_prompts" in override and override["figure_prompts"] is not None:
        prompts = override["figure_prompts"]
        if len(prompts) != len(data["figures"]):
            raise SceneError(
                "comfy_variant_figures_mismatch",
                "Variant figure_prompts count must match scene figures",
            )
        for figure, prompt in zip(data["figures"], prompts, strict=True):
            figure["prompt"] = prompt
    return ComfyScene.model_validate(data)


class ComfySceneRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: uuid.UUID
    server_id: uuid.UUID
    name: str | None = Field(None, max_length=80)
    scene: ComfyScene
    variants: list[ComfySceneVariant] | None = Field(None, min_length=1, max_length=MAX_COUNT)
    recipe_snapshots: list[DatasetRecipeSnapshot] = Field(
        default_factory=list, max_length=MAX_RECIPE_SNAPSHOTS,
    )


class ComfySceneCompileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: ComfyScene


class ComfySceneCompileResult(BaseModel):
    graph: dict[str, Any]
    pose_png_sha256: str | None
    outputs: dict[str, Literal["final", "first_pass"]]
    loras: list[str]
    warnings: list[str]
    # Per figure: the automatic conflict negatives as rendered into its region prompt.
    figure_negatives: list[list[str]] = []


class ComfyRequirementCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: uuid.UUID
    revision: int | None = Field(None, ge=1, le=1_000_000)
    values: dict[str, Any] = Field(default_factory=dict, max_length=100)


class ComfyRequirementResult(BaseModel):
    ready: bool
    missing_nodes: list[str]
    missing_models: list[str]


class ComfyImageView(BaseModel):
    id: str
    ordinal: int
    index: int
    width: int
    height: int
    content_type: str
    role: Literal["final", "first_pass"] = "final"
    url: str
    thumbnail_url: str


class ComfyItemView(BaseModel):
    ordinal: int
    status: ItemStatus
    seed: str | None
    error_code: str | None
    error_message: str | None
    images: list[ComfyImageView]
    started_at: int | None
    finished_at: int | None
    override: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)
    draws: list[DatasetDraw] = Field(default_factory=list, exclude_if=lambda value: not value)
    recipe: RecipeRef | None = Field(default=None, exclude_if=lambda value: value is None)


class ComfyRunView(BaseModel):
    id: str
    source_kind: Literal["template", "scene"] = "template"
    server_id: str | None
    server_name: str
    template_id: str | None
    template_name: str
    revision: int | None
    values: dict[str, Any]
    bindings: list[ComfyBoundValue]
    count: int
    seed_mode: Literal["random", "increment", "fixed"]
    base_seed: str | None
    status: RunStatus
    queue_position: int | None
    succeeded_count: int
    failed_count: int
    image_count: int
    phase: str | None
    remote_queue_position: int | None
    server_error: str | None
    error_code: str | None
    error_message: str | None
    cover_image_id: str | None
    has_variants: bool = False
    created_at: int
    updated_at: int
    finished_at: int | None


class ComfyRunDetail(ComfyRunView):
    items: list[ComfyItemView]
    scene: dict[str, Any] | None = None  # frozen scene spec of scene runs
    notes: list[str] = Field(default_factory=list)  # compile notes of scene runs
    recipe_snapshots: list[DatasetRecipeSnapshot] = Field(
        default_factory=list, exclude_if=lambda value: not value,
    )


class ComfyRunPage(BaseModel):
    items: list[ComfyRunView]
    next_offset: int | None


def _now() -> int:
    return int(time.time())


def _short(message: Any) -> str | None:
    if not isinstance(message, str) or not message.strip():
        return None
    return " ".join(message.split())[:500]


def _image_view(row) -> ComfyImageView:
    kind = row["content_type"]
    return ComfyImageView(
        id=row["id"], ordinal=row["ordinal"], index=row["image_index"], width=row["width"],
        height=row["height"], content_type=kind, role=row["role"],
        url=f"/api/comfy/images/{row['id']}",
        thumbnail_url=f"/api/comfy/images/{row['id']}/thumbnail",
    )


class RunStore:
    def __init__(self, database: Database, servers: ServerStore, templates: TemplateStore):
        self._database = database
        self._servers = servers
        self._templates = templates

    # Creation ----------------------------------------------------------------
    def resolve_values(self, user_id: str, template_id: str, revision: int | None,
                       values: dict[str, Any]):
        template = self._templates.get(user_id, template_id, revision)
        bindings = template.bindings
        known = {binding.key: binding for binding in bindings}
        unknown = set(values) - set(known)
        if unknown:
            raise ComfyFailure(422, "comfy_value_invalid",
                               f"Unknown parameter: {sorted(unknown)[0][:40]}")
        resolved = {key: coerce_value(binding, values.get(key, binding.default))
                    for key, binding in known.items()}
        return template, resolved

    def create(self, user_id: str, payload: ComfyRunCreate) -> str:
        server = self._servers.get(user_id, str(payload.server_id))
        template, values = self.resolve_values(user_id, str(payload.template_id),
                                               payload.revision, payload.values)
        seed_binding = next((b for b in template.bindings if b.role == "seed"), None)
        base_seed = str(values[seed_binding.key]) if seed_binding else None
        definition = json.dumps({
            "server_id": server.id, "template_id": template.id, "revision": template.revision,
            "values": values, "count": payload.count, "seed_mode": payload.seed_mode,
        }, sort_keys=True, ensure_ascii=False)
        run_id = str(payload.id)
        now = _now()
        with self._database.connect(write=True) as connection:
            existing = connection.execute(
                "SELECT user_id, definition_json FROM comfy_runs WHERE id = ?", (run_id,),
            ).fetchone()
            if existing is not None:
                if existing["user_id"] == user_id and existing["definition_json"] == definition:
                    return run_id
                raise ComfyFailure(409, "comfy_run_conflict", "Run id already used")
            active = connection.execute(
                "SELECT COUNT(*) FROM comfy_runs WHERE user_id = ? AND status IN (?, ?)",
                (user_id, *UNFINISHED),
            ).fetchone()[0]
            if active >= MAX_ACTIVE_RUNS:
                raise ComfyFailure(409, "comfy_run_queue_full", "Too many unfinished runs")
            connection.execute(
                "INSERT INTO comfy_runs (id, user_id, server_id, server_name, template_id, "
                "template_name, revision, workflow_json, bindings_json, values_json, "
                "definition_json, count, seed_mode, base_seed, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?)",
                (run_id, user_id, server.id, server.name, template.id, template.name,
                 template.revision, json.dumps(template.workflow, ensure_ascii=False),
                 json.dumps([ComfyBinding(**b.model_dump(exclude={"default"})).model_dump()
                             for b in template.bindings], ensure_ascii=False),
                 json.dumps(values, ensure_ascii=False), definition, payload.count,
                 payload.seed_mode, base_seed, now, now),
            )
        return run_id

    def create_scene(self, user_id: str, payload: ComfySceneRunCreate,
                     characters, base_sha256: str | None = None,
                     pose3d_sha256: str | None = None,
                     ) -> tuple[str, bytes | None, dict[str, bytes]]:
        """Compile and freeze a scene run. Returns (run_id, pose PNG if newly created)."""
        server = self._servers.get(user_id, str(payload.server_id))
        scene = payload.scene
        variants = payload.variants
        if payload.recipe_snapshots and not variants:
            raise ComfyFailure(422, "comfy_variant_invalid",
                               "Recipe snapshots require scene variants")
        frozen_snaps: list[dict[str, Any]] = []
        if payload.recipe_snapshots:
            try:
                frozen_snaps = frozen_snapshots(payload.recipe_snapshots)
            except ValueError as exception:
                raise ComfyFailure(422, "comfy_variant_invalid", str(exception)) from None
        effective_count = len(variants) if variants else scene.count
        scene_json = scene.model_dump_json()
        name = (payload.name or "").strip() or "场景"
        def_body: dict[str, Any] = {
            "kind": "scene", "server_id": server.id, "name": name,
            "scene": json.loads(scene_json),
        }
        if variants is not None:
            def_body["variants"] = [v.model_dump(mode="json") for v in variants]
        if frozen_snaps:
            def_body["recipe_snapshots"] = frozen_snaps
        definition = json.dumps(def_body, sort_keys=True, ensure_ascii=False)
        run_id = str(payload.id)
        with self._database.connect() as connection:
            existing = connection.execute(
                "SELECT user_id, definition_json FROM comfy_runs WHERE id = ?", (run_id,),
            ).fetchone()
        if existing is not None:
            if existing["user_id"] == user_id and existing["definition_json"] == definition:
                return run_id, None, {}
            raise ComfyFailure(409, "comfy_run_conflict", "Run id already used")
        presets = characters.resolve(user_id, {
            str(figure.character_preset) for figure in scene.figures
            if figure.character_preset is not None})
        base_seed = scene.seeds.value if scene.seeds.value is not None \
            else secrets.randbelow(2**50)
        try:
            compiled = compile_scene(scene, presets, base_seed, base_sha256,
                                     pose3d_sha256=pose3d_sha256)
            if variants is not None:
                for idx, variant in enumerate(variants):
                    if variant.canvas is not None and (
                        scene.base is not None or compiled.pose_sha256 is not None
                    ):
                        raise SceneError(
                            "comfy_variant_canvas_locked",
                            "带底图、骨架或 3D 姿势的场景不能按条切换画布尺寸",
                        )
                    variant_scene = apply_scene_variant(scene, variant.override_dict())
                    variant_compiled = compile_scene(
                        variant_scene, presets, base_seed, base_sha256,
                        pose3d_sha256=pose3d_sha256,
                    )
                    if idx == 0:
                        compiled = variant_compiled
        except (SceneError, ValueError) as exception:
            code = exception.code if isinstance(exception, SceneError) else "comfy_variant_invalid"
            msg = exception.message if isinstance(exception, SceneError) else str(exception)
            raise ComfyFailure(422, code, msg) from None
        binding = ComfyBinding(key="seed", label="种子", role="seed", kind="int",
                               node_id=compiled.seed_node, input="seed")
        meta = {
            "outputs": compiled.outputs, "pose_image": compiled.pose_image_name,
            "base_image": compiled.base_image_name, "mask_images": compiled.mask_image_names,
            "loras": compiled.loras, "warnings": compiled.warnings,
            "presets": {key: vars(value) for key, value in sorted(presets.items())},
        }
        now = _now()
        with self._database.connect(write=True) as connection:
            existing = connection.execute(
                "SELECT user_id, definition_json FROM comfy_runs WHERE id = ?", (run_id,),
            ).fetchone()
            if existing is not None:
                if existing["user_id"] == user_id and existing["definition_json"] == definition:
                    return run_id, None, {}
                raise ComfyFailure(409, "comfy_run_conflict", "Run id already used")
            active = connection.execute(
                "SELECT COUNT(*) FROM comfy_runs WHERE user_id = ? AND status IN (?, ?)",
                (user_id, *UNFINISHED),
            ).fetchone()[0]
            if active >= MAX_ACTIVE_RUNS:
                raise ComfyFailure(409, "comfy_run_queue_full", "Too many unfinished runs")
            connection.execute(
                "INSERT INTO comfy_runs (id, user_id, server_id, server_name, template_id, "
                "template_name, revision, workflow_json, bindings_json, values_json, "
                "definition_json, count, seed_mode, base_seed, status, created_at, updated_at, "
                "source_kind, scene_json, compiled_json, pose_png_sha256, recipe_snapshots_json) "
                "VALUES (?, ?, ?, ?, '', ?, 0, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?, 'scene', "
                "?, ?, ?, ?)",
                (run_id, user_id, server.id, server.name, name,
                 json.dumps(compiled.graph, ensure_ascii=False),
                 json.dumps([binding.model_dump()], ensure_ascii=False),
                 json.dumps({"seed": base_seed}), definition, effective_count, scene.seeds.mode,
                 str(base_seed), now, now, scene_json, json.dumps(meta, ensure_ascii=False),
                 compiled.pose_sha256,
                 json.dumps(frozen_snaps, ensure_ascii=False) if frozen_snaps else None),
            )
            if variants is not None:
                connection.executemany(
                    "INSERT INTO comfy_run_item_plans "
                    "(run_id, ordinal, override_json, draws_json, recipe_json) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [
                        (
                            run_id,
                            ordinal,
                            json.dumps(variant.override_dict(), ensure_ascii=False),
                            json.dumps(
                                [draw.model_dump(mode="json") for draw in variant.draws],
                                ensure_ascii=False,
                            ) if variant.draws else None,
                            variant.recipe.model_dump_json() if variant.recipe else None,
                        )
                        for ordinal, variant in enumerate(variants, start=1)
                    ],
                )
        return run_id, compiled.pose_png, compiled.masks

    def discard_new_run(self, run_id: str) -> None:
        with self._database.connect(write=True) as connection:
            connection.execute("DELETE FROM comfy_runs WHERE id = ? AND next_ordinal = 1",
                               (run_id,))

    # Reads -------------------------------------------------------------------
    def _run_row(self, connection, user_id: str, run_id: str):
        row = connection.execute(
            "SELECT * FROM comfy_runs WHERE id = ? AND user_id = ?", (run_id, user_id),
        ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_run_not_found", "Run not found")
        return row

    def _queue_position(self, connection, row) -> int | None:
        if row["status"] not in UNFINISHED or row["server_id"] is None:
            return None
        return connection.execute(
            "SELECT COUNT(*) FROM comfy_runs WHERE server_id = ? AND status IN (?, ?) "
            "AND (created_at < ? OR (created_at = ? AND rowid < ?))",
            (row["server_id"], *UNFINISHED, row["created_at"], row["created_at"], row["rowid"]),
        ).fetchone()[0]

    def view(self, connection, row, live: dict[str, Any] | None = None) -> ComfyRunView:
        live = live or {}
        workflow = json.loads(row["workflow_json"])
        bindings = resolve_bindings(
            workflow, [ComfyBinding(**item) for item in json.loads(row["bindings_json"])])
        cover = connection.execute(
            "SELECT id FROM comfy_images WHERE run_id = ? ORDER BY ordinal, image_index LIMIT 1",
            (row["id"],),
        ).fetchone()
        scene = row["source_kind"] == "scene"
        return ComfyRunView(
            id=row["id"], source_kind=row["source_kind"], server_id=row["server_id"],
            server_name=row["server_name"],
            template_id=None if scene else row["template_id"], template_name=row["template_name"],
            revision=None if scene else row["revision"], values=json.loads(row["values_json"]),
            bindings=bindings,
            count=row["count"], seed_mode=row["seed_mode"], base_seed=row["base_seed"],
            status=row["status"], queue_position=self._queue_position(connection, row),
            succeeded_count=row["succeeded_count"], failed_count=row["failed_count"],
            image_count=row["image_count"], phase=live.get("phase"),
            remote_queue_position=live.get("remote_queue_position"),
            server_error=live.get("server_error"), error_code=row["error_code"],
            error_message=row["error_message"], cover_image_id=cover["id"] if cover else None,
            has_variants=connection.execute(
                "SELECT 1 FROM comfy_run_item_plans WHERE run_id = ? LIMIT 1", (row["id"],),
            ).fetchone() is not None,
            created_at=row["created_at"], updated_at=row["updated_at"],
            finished_at=row["finished_at"],
        )

    def get(self, user_id: str, run_id: str, live: dict[str, Any] | None = None) -> ComfyRunDetail:
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT rowid, * FROM comfy_runs WHERE id = ? AND user_id = ?", (run_id, user_id),
            ).fetchone()
            if row is None:
                raise ComfyFailure(404, "comfy_run_not_found", "Run not found")
            view = self.view(connection, row, live)
            items = connection.execute(
                "SELECT * FROM comfy_run_items WHERE run_id = ? ORDER BY ordinal", (run_id,),
            ).fetchall()
            images = connection.execute(
                "SELECT * FROM comfy_images WHERE run_id = ? ORDER BY ordinal, image_index",
                (run_id,),
            ).fetchall()
            plans = connection.execute(
                "SELECT ordinal, override_json, draws_json, recipe_json "
                "FROM comfy_run_item_plans WHERE run_id = ?",
                (run_id,),
            ).fetchall()
        by_ordinal: dict[int, list[ComfyImageView]] = {}
        for image in images:
            by_ordinal.setdefault(image["ordinal"], []).append(_image_view(image))
        plan_by_ordinal = {plan["ordinal"]: plan for plan in plans}
        scene = json.loads(row["scene_json"]) if row["scene_json"] else None
        notes = json.loads(row["compiled_json"] or "{}").get("warnings", []) if scene else []
        snapshots = (
            [DatasetRecipeSnapshot.model_validate(s)
             for s in json.loads(row["recipe_snapshots_json"])]
            if row["recipe_snapshots_json"] else []
        )
        detail_items: list[ComfyItemView] = []
        for item in items:
            plan = plan_by_ordinal.get(item["ordinal"])
            detail_items.append(ComfyItemView(
                ordinal=item["ordinal"], status=item["status"], seed=item["seed"],
                error_code=item["error_code"], error_message=item["error_message"],
                images=by_ordinal.get(item["ordinal"], []), started_at=item["started_at"],
                finished_at=item["finished_at"],
                override=json.loads(plan["override_json"]) if plan else None,
                draws=(
                    [DatasetDraw.model_validate(d) for d in json.loads(plan["draws_json"])]
                    if plan and plan["draws_json"] else []
                ),
                recipe=(
                    RecipeRef.model_validate(json.loads(plan["recipe_json"]))
                    if plan and plan["recipe_json"] else None
                ),
            ))
        return ComfyRunDetail(
            **view.model_dump(), scene=scene, notes=notes,
            recipe_snapshots=snapshots, items=detail_items,
        )

    def page(self, user_id: str, limit: int, offset: int, live) -> ComfyRunPage:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT rowid, * FROM comfy_runs WHERE user_id = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                (user_id, limit + 1, offset),
            ).fetchall()
            views = [self.view(connection, row, live(row["id"], row["server_id"]))
                     for row in rows[:limit]]
        return ComfyRunPage(items=views, next_offset=offset + limit if len(rows) > limit else None)

    def image(self, user_id: str, image_id: str):
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM comfy_images WHERE id = ? AND user_id = ?", (image_id, user_id),
            ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_image_not_found", "Image not found")
        return row

    # Mutations from the API -------------------------------------------------------
    def request_stop(self, user_id: str, run_id: str) -> None:
        with self._database.connect(write=True) as connection:
            row = self._run_row(connection, user_id, run_id)
            if row["status"] != "running":
                return
            inflight = connection.execute(
                "SELECT 1 FROM comfy_run_items WHERE run_id = ? AND status IN (?, ?)",
                (run_id, *INFLIGHT),
            ).fetchone()
            status = "stopping" if inflight else "stopped"
            connection.execute(
                "UPDATE comfy_runs SET status = ?, updated_at = ?, "
                "finished_at = CASE WHEN ? = 'stopped' THEN ? ELSE finished_at END WHERE id = ?",
                (status, _now(), status, _now(), run_id),
            )

    def delete_run(self, user_id: str, run_id: str) -> None:
        with self._database.connect(write=True) as connection:
            row = self._run_row(connection, user_id, run_id)
            if row["status"] in UNFINISHED:
                raise ComfyFailure(409, "comfy_run_active", "Stop the run before deleting it")
            connection.execute("DELETE FROM comfy_runs WHERE id = ?", (run_id,))

    def delete_image(self, user_id: str, image_id: str):
        with self._database.connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM comfy_images WHERE id = ? AND user_id = ?", (image_id, user_id),
            ).fetchone()
            if row is None:
                raise ComfyFailure(404, "comfy_image_not_found", "Image not found")
            connection.execute("DELETE FROM comfy_images WHERE id = ?", (image_id,))
            connection.execute(
                "UPDATE comfy_runs SET image_count = image_count - 1, updated_at = ? "
                "WHERE id = ?", (_now(), row["run_id"]),
            )
        return row

    def server_has_unfinished(self, server_id: str) -> bool:
        with self._database.connect() as connection:
            return connection.execute(
                "SELECT 1 FROM comfy_runs WHERE server_id = ? AND status IN (?, ?)",
                (server_id, *UNFINISHED),
            ).fetchone() is not None

    # Scheduler state ---------------------------------------------------------------
    def unfinished_servers(self) -> list[str]:
        with self._database.connect() as connection:
            return [row[0] for row in connection.execute(
                "SELECT DISTINCT server_id FROM comfy_runs WHERE status IN (?, ?) "
                "AND server_id IS NOT NULL", UNFINISHED,
            )]

    def next_run(self, server_id: str):
        with self._database.connect() as connection:
            return connection.execute(
                "SELECT rowid, * FROM comfy_runs WHERE server_id = ? AND status IN (?, ?) "
                "ORDER BY created_at, rowid LIMIT 1", (server_id, *UNFINISHED),
            ).fetchone()

    def run_status(self, run_id: str) -> str | None:
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT status FROM comfy_runs WHERE id = ?", (run_id,)).fetchone()
        return row["status"] if row else None

    def inflight_item(self, run_id: str):
        with self._database.connect() as connection:
            return connection.execute(
                "SELECT * FROM comfy_run_items WHERE run_id = ? AND status IN (?, ?) "
                "ORDER BY ordinal LIMIT 1", (run_id, *INFLIGHT),
            ).fetchone()

    def item_plan(self, run_id: str, ordinal: int) -> dict[str, Any] | None:
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT override_json FROM comfy_run_item_plans "
                "WHERE run_id = ? AND ordinal = ?", (run_id, ordinal),
            ).fetchone()
        return json.loads(row["override_json"]) if row else None

    def claim(self, run, seed_key: str | None):
        """Insert the next item with its prompt id before any remote call."""
        with self._database.connect(write=True) as connection:
            current = connection.execute(
                "SELECT status, next_ordinal FROM comfy_runs WHERE id = ?", (run["id"],),
            ).fetchone()
            if current is None or current["status"] != "running":
                return None
            ordinal = current["next_ordinal"]
            if ordinal > run["count"]:
                return None
            seed = None
            if seed_key is not None:
                base = int(run["base_seed"])
                seed = {
                    "fixed": base, "increment": (base + ordinal - 1) % (SEED_MAX + 1),
                    "random": secrets.randbelow(2**50),
                }[run["seed_mode"]]
            now = _now()
            connection.execute(
                "INSERT INTO comfy_run_items (run_id, ordinal, status, seed, prompt_id, "
                "client_id, started_at) VALUES (?, ?, 'submitting', ?, ?, ?, ?)",
                (run["id"], ordinal, None if seed is None else str(seed), str(uuid.uuid4()),
                 str(uuid.uuid4()), now),
            )
            connection.execute(
                "UPDATE comfy_runs SET next_ordinal = ?, updated_at = ? WHERE id = ?",
                (ordinal + 1, now, run["id"]),
            )
            return connection.execute(
                "SELECT * FROM comfy_run_items WHERE run_id = ? AND ordinal = ?",
                (run["id"], ordinal),
            ).fetchone()

    def set_item(self, run_id: str, ordinal: int, *, status: str, prompt_id: str | None = None,
                 error_code: str | None = None, error_message: str | None = None) -> None:
        terminal = status not in INFLIGHT
        now = _now()
        with self._database.connect(write=True) as connection:
            item = connection.execute(
                "SELECT status FROM comfy_run_items WHERE run_id = ? AND ordinal = ?",
                (run_id, ordinal),
            ).fetchone()
            if item is None or item["status"] not in INFLIGHT:
                return  # Count each terminal item exactly once.
            images = connection.execute(
                "SELECT COUNT(*) FROM comfy_images WHERE run_id = ? AND ordinal = ?",
                (run_id, ordinal),
            ).fetchone()[0]
            connection.execute(
                "UPDATE comfy_run_items SET status = ?, prompt_id = COALESCE(?, prompt_id), "
                "error_code = ?, error_message = ?, image_count = ?, "
                "finished_at = CASE WHEN ? THEN ? ELSE finished_at END "
                "WHERE run_id = ? AND ordinal = ?",
                (status, prompt_id, error_code, _short(error_message), images, terminal, now,
                 run_id, ordinal),
            )
            if terminal:
                succeeded = int(status == "succeeded")
                failed = int(status in ("failed", "outcome_unknown"))
                connection.execute(
                    "UPDATE comfy_runs SET succeeded_count = succeeded_count + ?, "
                    "failed_count = failed_count + ?, updated_at = ? WHERE id = ?",
                    (succeeded, failed, now, run_id),
                )

    def add_image(self, user_id: str, run_id: str, ordinal: int, index: int, name: str,
                  content_type: str, width: int, height: int, size: int,
                  role: str = "final") -> bool:
        with self._database.connect(write=True) as connection:
            inserted = connection.execute(
                "INSERT OR IGNORE INTO comfy_images (id, user_id, run_id, ordinal, image_index, "
                "file_name, content_type, width, height, bytes, created_at, role) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), user_id, run_id, ordinal, index, name, content_type, width,
                 height, size, _now(), role),
            ).rowcount
            if inserted:
                connection.execute(
                    "UPDATE comfy_runs SET image_count = image_count + 1, updated_at = ? "
                    "WHERE id = ?", (_now(), run_id),
                )
            return bool(inserted)

    def finish_run(self, run_id: str, status: str, error_code: str | None = None,
                   error_message: str | None = None) -> None:
        with self._database.connect(write=True) as connection:
            connection.execute(
                "UPDATE comfy_runs SET status = ?, error_code = COALESCE(?, error_code), "
                "error_message = COALESCE(?, error_message), updated_at = ?, finished_at = ? "
                "WHERE id = ? AND status IN (?, ?)",
                (status, error_code, _short(error_message), _now(), _now(), run_id,
                 *UNFINISHED),
            )
            if status in ("failed", "stopped"):
                connection.execute(
                    "UPDATE comfy_run_items SET status = 'stopped', finished_at = ? "
                    "WHERE run_id = ? AND status IN (?, ?)", (_now(), run_id, *INFLIGHT),
                )


class RunService:
    def __init__(self, database: Database, store: RunStore, servers: ServerStore,
                 connector: RemoteConnector, images: ComfyImageStore, *, characters=None,
                 base_reader=None, uploads=None, pose_renders=None, sync_missing_loras=None,
                 colab: ColabService | None = None,
                 poll_interval: float = 2, tick: float = 1, item_timeout: float = 1800,
                 backoff: tuple[float, float] = (15, 120), missing_checks: int = 3):
        self._database = database
        self.store = store
        self._servers = servers
        self._connector = connector
        self._colab = colab
        self.images = images
        self.characters = characters
        # (user_id, generation_id, image_index) -> stored NovelAI PNG bytes or None
        self._base_reader = base_reader
        self._uploads = uploads  # BaseUploadStore: owner-uploaded bases
        self._pose_renders = pose_renders  # PoseRenderStore: browser/uploaded 3D pose PNGs
        self._sync_missing_loras = sync_missing_loras
        self._poll = poll_interval
        self._tick = tick
        self._item_timeout = item_timeout
        self._backoff = backoff
        self._missing_checks = missing_checks
        self._workers: dict[str, asyncio.Task] = {}
        self._wake: dict[str, asyncio.Event] = {}
        self._live: dict[str, dict[str, Any]] = {}
        # Scene runs whose base/pose/mask files are still being written (not drivable yet).
        self._preparing: set[str] = set()
        self._server_errors: dict[str, str] = {}
        self._auto_started: dict[str, float] = {}
        self._supervisor: asyncio.Task | None = None

    # Lifecycle -------------------------------------------------------------------
    def start(self) -> None:
        self._supervisor = asyncio.get_running_loop().create_task(self._supervise())

    async def stop(self) -> None:
        tasks = [task for task in (self._supervisor, *self._workers.values()) if task]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._workers.clear()

    def live(self, run_id: str, server_id: str | None) -> dict[str, Any]:
        state = dict(self._live.get(run_id, {}))
        if server_id and server_id in self._server_errors:
            state["server_error"] = self._server_errors[server_id]
        return state

    def wake(self, server_id: str | None) -> None:
        if server_id:
            self._wake.setdefault(server_id, asyncio.Event()).set()
            self._ensure_worker(server_id)

    async def _supervise(self) -> None:
        while True:
            try:
                for server_id in await asyncio.to_thread(self.store.unfinished_servers):
                    self._ensure_worker(server_id)
            except Exception:  # noqa: BLE001 - the supervisor must survive DB hiccups
                logger.warning("ComfyUI run supervisor tick failed")
            await asyncio.sleep(self._tick)

    def _ensure_worker(self, server_id: str) -> None:
        task = self._workers.get(server_id)
        if task is None or task.done():
            self._workers[server_id] = asyncio.get_running_loop().create_task(
                self._worker(server_id))

    async def _sleep(self, server_id: str, seconds: float) -> None:
        event = self._wake.setdefault(server_id, asyncio.Event())
        try:
            await asyncio.wait_for(event.wait(), seconds)
        except TimeoutError:
            pass
        event.clear()

    # API-facing actions ------------------------------------------------------------
    async def create(self, user_id: str, payload: ComfyRunCreate) -> ComfyRunDetail:
        run_id = await asyncio.to_thread(self.store.create, user_id, payload)
        self.wake(str(payload.server_id))
        return await asyncio.to_thread(self.store.get, user_id, run_id)

    def _base_image(self, user_id: str, scene: ComfyScene) -> tuple[bytes, str] | None:
        """Metadata-free copy of the owner's base image (NovelAI result, uploaded picture or
        ComfyUI gallery image); checks it fits the canvas."""
        if scene.base is None:
            return None
        data: bytes | None = None
        if scene.base.comfy_image_id is not None:
            try:
                row = self.store.image(user_id, str(scene.base.comfy_image_id))
            except ComfyFailure:
                row = None
            if row is not None:
                data = self.images.read(row["run_id"], row["file_name"])
        elif scene.base.upload_id is not None:
            data = self._uploads.read(user_id, str(scene.base.upload_id)) \
                if self._uploads else None
        elif self._base_reader:
            data = self._base_reader(user_id, str(scene.base.generation_id),
                                     scene.base.image_index)
        if data is None:
            raise ComfyFailure(404, "comfy_scene_base_unavailable",
                               "The base image is unavailable")
        with Image.open(io.BytesIO(data)) as source:
            size = source.size
            clean = source.convert("RGB")
        if size != (scene.canvas.w, scene.canvas.h):
            raise ComfyFailure(422, "comfy_scene_base_size",
                               "Canvas size must match the base image")
        output = io.BytesIO()
        clean.save(output, "PNG")
        png = output.getvalue()
        return png, hashlib.sha256(png).hexdigest()

    def read_run_pose(self, user_id: str, run_id: str) -> bytes | None:
        """Return the owner's frozen ``.pose.png`` for a historical scene run, if present."""
        self.store.get(user_id, run_id)
        return self.images.read(run_id, POSE_FILE)

    def _pose3d_image(self, user_id: str, scene: ComfyScene, *,
                      allow_missing: bool = False) -> tuple[bytes, str] | None:
        """Resolve and verify the owner's 3D pose render PNG matches the canvas."""
        if scene.pose3d is None or not scene.pose3d.enabled:
            return None
        data: bytes | None = None
        if scene.pose3d.render_id is not None and self._pose_renders is not None:
            data = self._pose_renders.read(user_id, str(scene.pose3d.render_id))
        if data is None and scene.pose3d.source_run_id is not None:
            try:
                data = self.read_run_pose(user_id, str(scene.pose3d.source_run_id))
            except ComfyFailure:
                data = None
        if data is None:
            if scene.pose3d.render_id is None and scene.pose3d.source_run_id is None:
                if allow_missing:
                    return b"", "0" * 64
                raise ComfyFailure(422, "comfy_scene_pose3d_unavailable",
                                   "3D 姿势渲染图未就绪，请重试")
            raise ComfyFailure(404, "comfy_scene_pose3d_unavailable",
                               "3D 姿势渲染图不可用，请重新渲染或上传姿势")
        with Image.open(io.BytesIO(data)) as source:
            size = source.size
            clean = source.convert("RGB")
        if size != (scene.canvas.w, scene.canvas.h):
            raise ComfyFailure(422, "comfy_scene_pose3d_size",
                               "3D 姿势图尺寸与画布不一致，请重新渲染")
        output = io.BytesIO()
        clean.save(output, "PNG")
        png = output.getvalue()
        return png, hashlib.sha256(png).hexdigest()

    async def create_scene(self, user_id: str, payload: ComfySceneRunCreate) -> ComfyRunDetail:
        if payload.scene.novelai is not None and payload.scene.base is None:
            raise ComfyFailure(422, "comfy_scene_auto_required",
                               "Start full-auto NovelAI scenes through /api/comfy/scene-autos")
        base = await asyncio.to_thread(self._base_image, user_id, payload.scene)
        pose3d = await asyncio.to_thread(self._pose3d_image, user_id, payload.scene)
        # The run is visible to a running worker as soon as it is inserted; keep the worker
        # off it until its files exist (else the upload finds no base and fails the run).
        self._preparing.add(str(payload.id))
        try:
            run_id, pose_png, masks = await asyncio.to_thread(
                self.store.create_scene, user_id, payload, self.characters,
                base[1] if base else None, pose3d[1] if pose3d else None)
            pose_bytes = pose_png if pose_png is not None else (pose3d[0] if pose3d else None)
            files = [(POSE_FILE, pose_bytes)] if pose_bytes is not None else []
            if base is not None:
                files.append((BASE_FILE, base[0]))
            files.extend((f".{name}", data) for name, data in masks.items())
            for name, data in files:
                try:
                    await asyncio.to_thread(self.images.put, run_id, name, data)
                except StorageUnavailable:
                    await asyncio.to_thread(self.store.discard_new_run, run_id)
                    raise ComfyFailure(503, "result_storage_unavailable",
                                       "Not enough storage for the run",
                                       retryable=True) from None
        finally:
            self._preparing.discard(str(payload.id))
        self.wake(str(payload.server_id))
        return await asyncio.to_thread(self.store.get, user_id, run_id)

    async def compile_preview(self, user_id: str, scene: ComfyScene) -> ComfySceneCompileResult:
        presets = await asyncio.to_thread(self.characters.resolve, user_id, {
            str(figure.character_preset) for figure in scene.figures
            if figure.character_preset is not None})
        base = await asyncio.to_thread(self._base_image, user_id, scene)
        pose3d = await asyncio.to_thread(self._pose3d_image, user_id, scene)
        try:
            compiled = compile_scene(scene, presets, scene.seeds.value or 0,
                                     base[1] if base else None,
                                     pose3d_sha256=pose3d[1] if pose3d else None)
        except SceneError as exception:
            raise ComfyFailure(422, exception.code, exception.message) from None
        return ComfySceneCompileResult(graph=compiled.graph,
                                       pose_png_sha256=compiled.pose_sha256,
                                       outputs=compiled.outputs, loras=compiled.loras,
                                       warnings=compiled.warnings,
                                       figure_negatives=rendered_conflicts(scene, presets))

    async def stop_run(self, user_id: str, run_id: str) -> ComfyRunDetail:
        await asyncio.to_thread(self.store.request_stop, user_id, run_id)
        detail = await asyncio.to_thread(self.store.get, user_id, run_id)
        self.wake(detail.server_id)
        return detail

    async def check(self, user_id: str, server_id: str,
                    payload: ComfyRequirementCheck) -> ComfyRequirementResult:
        target = await asyncio.to_thread(self._servers.target, user_id, server_id)
        template, values = await asyncio.to_thread(
            self.store.resolve_values, user_id, str(payload.template_id), payload.revision,
            payload.values)
        rendered = render(template.workflow, template.bindings, values)
        if self._colab is not None and is_colab_target(target):
            await self._colab.guard(user_id, target, drawing=True)
        try:
            async with self._connector.session(target) as session:
                return await check_requirements(session, rendered)
        except RemoteError as exception:
            raise remote_failure(exception) from None

    async def check_scene(self, user_id: str, server_id: str,
                          scene: ComfyScene) -> ComfyRequirementResult:
        """Compile a scene and verify every referenced node and model on the chosen server."""
        target = await asyncio.to_thread(self._servers.target, user_id, server_id)
        presets = await asyncio.to_thread(self.characters.resolve, user_id, {
            str(figure.character_preset) for figure in scene.figures
            if figure.character_preset is not None})
        base = await asyncio.to_thread(self._base_image, user_id, scene)
        pose3d = await asyncio.to_thread(self._pose3d_image, user_id, scene, allow_missing=True)
        try:
            compiled = compile_scene(scene, presets, scene.seeds.value or 0,
                                     base[1] if base else None,
                                     pose3d_sha256=pose3d[1] if pose3d else None)
        except SceneError as exception:
            raise ComfyFailure(422, exception.code, exception.message) from None
        if self._colab is not None and is_colab_target(target):
            await self._colab.guard(user_id, target, drawing=True)
        try:
            async with self._connector.session(target) as session:
                return await self._check_with_loras(session, user_id, server_id, compiled.graph,
                                                    target=target)
        except RemoteError as exception:
            raise remote_failure(exception) from None

    # Worker ------------------------------------------------------------------------
    async def _worker(self, server_id: str) -> None:
        delay = self._backoff[0]
        while True:
            run = await asyncio.to_thread(self.store.next_run, server_id)
            if run is None or run["id"] in self._preparing:
                self._server_errors.pop(server_id, None)
                return  # a preparing run: create_scene wakes the server once it is ready
            managed = False
            try:
                target = await asyncio.to_thread(self._servers.target, run["user_id"],
                                                 server_id)
                managed = self._colab is not None and is_colab_target(target)
                if managed:
                    await self._colab.guard(run["user_id"], target, drawing=True)
                async with self._connector.session(target) as session:
                    self._server_errors.pop(server_id, None)
                    delay = self._backoff[0]
                    await self._drive(session, server_id, target,
                                      managed_run=run["id"] if managed else None)
            except (RemoteError, ComfyFailure) as exception:
                rechecking = (managed and isinstance(exception, ComfyFailure)
                              and exception.code == "colab_not_ready" and exception.retryable)
                if (managed and isinstance(exception, ComfyFailure) and not rechecking
                        and await asyncio.to_thread(self.store.inflight_item, run["id"]) is None):
                    if run["status"] == "stopping":
                        await asyncio.to_thread(self.store.finish_run, run["id"], "stopped")
                    elif run["next_ordinal"] > run["count"]:
                        await asyncio.to_thread(self.store.finish_run, run["id"], "completed")
                    else:
                        await asyncio.to_thread(self.store.finish_run, run["id"], "failed",
                                                exception.code)
                    self._live.pop(run["id"], None)
                    self._server_errors.pop(server_id, None)
                    continue
                self._server_errors[server_id] = exception.code
                logger.warning("ComfyUI server %s unavailable: %s", server_id, exception.code)
                if exception.code == "comfy_unreachable":
                    await self._auto_start(run["user_id"], server_id)
                await self._settle_stopping_offline(server_id)
                if rechecking:
                    await self._sleep(server_id, min(delay, RECHECK_INTERVAL))
                    continue
                await self._sleep(server_id, delay)
                delay = min(delay * 2, self._backoff[1])
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the lane alive; never resubmit
                logger.exception("ComfyUI worker for server %s failed", server_id)
                await self._sleep(server_id, delay)
                delay = min(delay * 2, self._backoff[1])

    async def _auto_start(self, user_id: str, server_id: str) -> None:
        """SSH works but ComfyUI does not answer (e.g. the rental was restarted): start it
        with the provisioning START script, at most once per AUTO_START_INTERVAL."""
        now = time.monotonic()
        if now - self._auto_started.get(server_id, -AUTO_START_INTERVAL) < AUTO_START_INTERVAL:
            return
        self._auto_started[server_id] = now
        try:
            server = await asyncio.to_thread(self._servers.get, user_id, server_id)
            target = await asyncio.to_thread(self._servers.target, user_id, server_id)
            directory = server.install_dir or CUSTOM_IMAGE_DIR
            if self._colab is not None and is_colab_target(target):
                await self._colab.guard(user_id, target, drawing=True)
            async with self._connector.session(target) as session:
                result = await session.run(["bash", "-s", "--", directory,
                                            str(target.comfy_port)],
                                           timeout=60, stdin=scripts.START)
            logger.warning("ComfyUI on server %s was not reachable; start exited %s",
                           server_id, result.exit_status)
        except Exception as exception:  # noqa: BLE001 - best effort; the lane retries
            logger.warning("Could not start ComfyUI on server %s: %s", server_id,
                           getattr(exception, "code", type(exception).__name__))

    async def _settle_stopping_offline(self, server_id: str) -> None:
        run = await asyncio.to_thread(self.store.next_run, server_id)
        if run is not None and run["status"] == "stopping":
            await asyncio.to_thread(self.store.finish_run, run["id"], "stopped")
            self._live.pop(run["id"], None)

    async def _upload_pose(self, session, run) -> str | None:
        """Upload the frozen pose image under its content name; returns an error code."""
        meta = json.loads(run["compiled_json"] or "{}")
        name, sha = meta.get("pose_image"), run["pose_png_sha256"]
        if not name or not sha:
            return None
        data = await asyncio.to_thread(self.images.read, run["id"], POSE_FILE)
        if data is None or hashlib.sha256(data).hexdigest() != sha:
            # Re-render 2D skeletons from the frozen scene; 3D poses are browser-rendered.
            scene = ComfyScene.model_validate_json(run["scene_json"])
            if scene.pose3d is not None and scene.pose3d.enabled:
                return "comfy_pose_unavailable"
            data = render_pose(scene.canvas, [figure.joints for figure in scene.figures])
            if hashlib.sha256(data).hexdigest() != sha:
                return "comfy_pose_unavailable"
        response = await session.comfy_http(
            "POST", "/upload/image", timeout=120, max_bytes=64 * 1024,
            files={"image": (name, data, "image/png")},
            data={"overwrite": "true", "type": "input"},
        )
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status != 200 or not isinstance(body, dict) or body.get("name") != name \
                or body.get("subfolder") not in (None, ""):
            return "comfy_pose_upload_failed"
        return None

    async def _upload_base(self, session, run) -> str | None:
        meta = json.loads(run["compiled_json"] or "{}")
        name = meta.get("base_image")
        if not name:
            return None
        data = await asyncio.to_thread(self.images.read, run["id"], BASE_FILE)
        if data is None or f"base-{hashlib.sha256(data).hexdigest()}.png" != name:
            return "comfy_scene_base_unavailable"
        uploads = [(name, data)]
        for mask in meta.get("mask_images") or []:
            mask_data = await asyncio.to_thread(self.images.read, run["id"], f".{mask}")
            if mask_data is None or f"mask-{hashlib.sha256(mask_data).hexdigest()}.png" != mask:
                return "comfy_scene_base_unavailable"
            uploads.append((mask, mask_data))
        for name, data in uploads:
            error = await self._upload_input(session, name, data)
            if error:
                return error
        return None

    async def _upload_input(self, session, name: str, data: bytes) -> str | None:
        response = await session.comfy_http(
            "POST", "/upload/image", timeout=300, max_bytes=64 * 1024,
            files={"image": (name, data, "image/png")},
            data={"overwrite": "true", "type": "input"},
        )
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status != 200 or not isinstance(body, dict) or body.get("name") != name \
                or body.get("subfolder") not in (None, ""):
            return "comfy_base_upload_failed"
        return None

    async def _check_with_loras(self, session, user_id: str, server_id: str,
                                graph: dict[str, Any], *, target: SshTarget
                                ) -> ComfyRequirementResult:
        missing_loras: set[str] = set()
        result = await check_requirements(session, graph, missing_loras=missing_loras)
        if missing_loras and self._sync_missing_loras and await self._sync_missing_loras(
                session, user_id, server_id, missing_loras, target=target):
            return await check_requirements(session, graph)
        return result

    async def _drive(self, session, server_id: str, target: SshTarget, *,
                     managed_run: str | None) -> None:
        checked: set[str] = set()
        uploaded: set[str] = set()
        while True:
            run = await asyncio.to_thread(self.store.next_run, server_id)
            if run is None or run["id"] in self._preparing:
                return  # create_scene wakes the server again once the files are written
            if managed_run is not None and run["id"] != managed_run:
                return
            workflow = json.loads(run["workflow_json"])
            bindings = resolve_bindings(
                workflow, [ComfyBinding(**item) for item in json.loads(run["bindings_json"])])
            values = json.loads(run["values_json"])
            seed_key = next((b.key for b in bindings if b.role == "seed"), None)
            item = await asyncio.to_thread(self.store.inflight_item, run["id"])
            if run["status"] == "stopping":
                if item is not None:
                    await self._cancel_remote(session, item["prompt_id"])
                await asyncio.to_thread(self.store.finish_run, run["id"], "stopped")
                self._live.pop(run["id"], None)
                continue
            pending = run["next_ordinal"] <= run["count"]
            if (run["id"] not in checked and item is None and pending
                    and (managed_run is not None or run["next_ordinal"] == 1)):
                self._live[run["id"]] = {"phase": "checking"}
                result = await self._check_with_loras(
                    session, run["user_id"], server_id, render(workflow, bindings, values),
                    target=target)
                if not result.ready:
                    missing = result.missing_nodes + result.missing_models
                    await asyncio.to_thread(
                        self.store.finish_run, run["id"], "failed",
                        "comfy_requirements_missing", "缺少：" + "，".join(missing))
                    self._live.pop(run["id"], None)
                    continue
                checked.add(run["id"])
            if item is None and run["source_kind"] == "scene" and run["id"] not in uploaded:
                # Before the claim: a lost connection here leaves nothing to recover.
                self._live[run["id"]] = {"phase": "uploading"}
                error = await self._upload_pose(session, run)
                base_error = None if error else await self._upload_base(session, run)
                if error is not None or base_error is not None:
                    await asyncio.to_thread(self.store.finish_run, run["id"], "failed",
                                            error or base_error,
                                            "骨架图上传失败" if error else "底图上传失败")
                    self._live.pop(run["id"], None)
                    continue
                uploaded.add(run["id"])
            fresh = False
            if item is None:
                if managed_run is not None and pending:
                    await self._colab.guard(run["user_id"], target, drawing=True)
                item = await asyncio.to_thread(self.store.claim, run, seed_key)
                fresh = item is not None
            if item is None:
                if await asyncio.to_thread(self.store.run_status, run["id"]) == "running":
                    await asyncio.to_thread(self.store.finish_run, run["id"], "completed")
                self._live.pop(run["id"], None)
                continue
            item_override = (
                await asyncio.to_thread(self.store.item_plan, run["id"], item["ordinal"])
                if run["source_kind"] == "scene" else None
            )
            if item_override is not None:
                base_scene = ComfyScene.model_validate_json(run["scene_json"])
                meta = json.loads(run["compiled_json"] or "{}")
                frozen_presets = {
                    key: CharacterPreset(**val)
                    for key, val in (meta.get("presets") or {}).items()
                }
                base_name = meta.get("base_image")
                base_sha = (
                    base_name[:-4]
                    if isinstance(base_name, str) and base_name.endswith(".png")
                    else None
                )
                item_seed_int = (
                    int(item["seed"]) if item["seed"] is not None
                    else int(run["base_seed"] or 0)
                )
                variant_scene = apply_scene_variant(base_scene, item_override)
                pose3d_sha = (
                    run["pose_png_sha256"]
                    if variant_scene.pose3d is not None and variant_scene.pose3d.enabled
                    else None
                )
                rendered = compile_scene(
                    variant_scene, frozen_presets, item_seed_int, base_sha,
                    pose3d_sha256=pose3d_sha,
                ).graph
            else:
                item_values = dict(values)
                if seed_key is not None and item["seed"] is not None:
                    item_values[seed_key] = int(item["seed"])
                rendered = render(workflow, bindings, item_values)
                if run["source_kind"] == "scene" and item["seed"] is not None:
                    # One seed binding only covers the first sampler; repaint passes follow it.
                    reseed_repaint(rendered, int(item["seed"]))
            await self._process(session, run, item, rendered, fresh)

    async def _process(self, session, run, item, rendered: dict[str, Any], fresh: bool) -> None:
        run_id, ordinal, prompt_id = run["id"], item["ordinal"], item["prompt_id"]
        live = self._live[run_id] = {"phase": "submitting", "ordinal": ordinal}
        if item["status"] == "submitting":
            if fresh:
                prompt_id = await self._submit(session, run_id, ordinal, item, rendered)
                if prompt_id is None:
                    return
            else:
                state = await self._remote_state(session, prompt_id)
                if state is None:
                    await asyncio.to_thread(self.store.set_item, run_id, ordinal,
                                            status="outcome_unknown",
                                            error_code="outcome_unknown")
                    return
                await asyncio.to_thread(self.store.set_item, run_id, ordinal, status="running")
        deadline = (item["started_at"] or _now()) + self._item_timeout
        misses = 0
        while True:
            if await asyncio.to_thread(self.store.run_status, run_id) == "stopping":
                await self._cancel_remote(session, prompt_id)
                await asyncio.to_thread(self.store.set_item, run_id, ordinal, status="stopped")
                return
            history = await session.comfy_http("GET", f"/history/{prompt_id}", timeout=30,
                                               max_bytes=8 * 1024 * 1024)
            entry = history.json().get(prompt_id) if history.status == 200 else None
            if isinstance(entry, dict):
                break
            state = await self._remote_state(session, prompt_id)
            if state is None:
                misses += 1
                if misses >= self._missing_checks:
                    await asyncio.to_thread(self.store.set_item, run_id, ordinal,
                                            status="outcome_unknown",
                                            error_code="outcome_unknown")
                    return
            else:
                misses = 0
                live.update(phase=state[0], remote_queue_position=state[1])
            if time.time() > deadline:
                await self._cancel_remote(session, prompt_id)
                await asyncio.to_thread(self.store.set_item, run_id, ordinal, status="failed",
                                        error_code="comfy_item_timeout")
                return
            await self._sleep(run["server_id"], self._poll)
        live.update(phase="collecting", remote_queue_position=None)
        status = entry.get("status") if isinstance(entry.get("status"), dict) else {}
        if status.get("status_str") == "error":
            await asyncio.to_thread(
                self.store.set_item, run_id, ordinal, status="failed",
                error_code="comfy_execution_failed", error_message=_execution_error(status))
            return
        error = await self._collect(session, run, ordinal, entry.get("outputs"))
        if error is None:
            await asyncio.to_thread(self.store.set_item, run_id, ordinal, status="succeeded")
        else:
            await asyncio.to_thread(self.store.set_item, run_id, ordinal, status="failed",
                                    error_code=error)

    async def _submit(self, session, run_id, ordinal, item, rendered) -> str | None:
        try:
            response = await session.comfy_http(
                "POST", "/prompt", timeout=60, max_bytes=4 * 1024 * 1024,
                json={"prompt": rendered, "client_id": item["client_id"],
                      "prompt_id": item["prompt_id"]},
            )
        except RemoteError:
            raise  # Outcome uncertain: the stored prompt_id is looked up after reconnecting.
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status == 200 and isinstance(body, dict):
            prompt_id = str(body.get("prompt_id") or item["prompt_id"])[:100]
            await asyncio.to_thread(self.store.set_item, run_id, ordinal, status="running",
                                    prompt_id=prompt_id)
            return prompt_id
        code = "comfy_prompt_rejected" if response.status == 400 else "comfy_submit_failed"
        await asyncio.to_thread(self.store.set_item, run_id, ordinal, status="failed",
                                error_code=code, error_message=_prompt_error(body))
        return None

    async def _remote_state(self, session, prompt_id: str) -> tuple[str, int | None] | None:
        """('executing'|'queued', position) when the host knows the prompt, else None."""
        history = await session.comfy_http("GET", f"/history/{prompt_id}", timeout=30,
                                           max_bytes=8 * 1024 * 1024)
        if history.status == 200 and isinstance(history.json().get(prompt_id), dict):
            return ("collecting", None)
        queue = await session.comfy_http("GET", "/queue", timeout=30, max_bytes=16 * 1024 * 1024)
        if queue.status != 200:
            return None
        body = queue.json()
        for entry in body.get("queue_running", []):
            if len(entry) > 1 and entry[1] == prompt_id:
                return ("executing", 0)
        pending = sorted((entry for entry in body.get("queue_pending", []) if len(entry) > 1),
                         key=lambda entry: entry[0] if isinstance(entry[0], int | float) else 0)
        for position, entry in enumerate(pending, start=1):
            if entry[1] == prompt_id:
                return ("queued", position)
        return None

    async def _cancel_remote(self, session, prompt_id: str | None) -> None:
        if not prompt_id:
            return
        try:
            state = await self._remote_state(session, prompt_id)
            if state is not None and state[0] == "executing":
                await session.comfy_http("POST", "/interrupt", json={"prompt_id": prompt_id},
                                         timeout=30, max_bytes=64 * 1024)
            elif state is not None and state[0] == "queued":
                await session.comfy_http("POST", "/queue", json={"delete": [prompt_id]},
                                         timeout=30, max_bytes=64 * 1024)
        except RemoteError:
            pass  # Stop must settle even if the host is gone.

    async def _collect(self, session, run, ordinal: int, outputs: Any) -> str | None:
        files = []
        roles = json.loads(run["compiled_json"] or "{}").get("outputs") or {}
        if isinstance(outputs, dict):
            for node_id in sorted(outputs, key=lambda key: (not key.isdigit(),
                                                            int(key) if key.isdigit() else key)):
                node = outputs[node_id]
                for image in (node.get("images") or []) if isinstance(node, dict) else []:
                    if isinstance(image, dict) and isinstance(image.get("filename"), str):
                        files.append({**image, "_role": roles.get(node_id, "final")})
        files = files[:MAX_IMAGES_PER_ITEM]
        for index, image in enumerate(files):
            params = {"filename": image["filename"][:500],
                      "subfolder": str(image.get("subfolder") or "")[:500],
                      "type": str(image.get("type") or "output")[:20]}
            response = await session.comfy_http("GET", "/view", params=params, timeout=300,
                                                max_bytes=64 * 1024 * 1024)
            if response.status != 200:
                return "comfy_download_failed"
            try:
                kind, width, height = inspect_image(response.body)
            except InvalidImage:
                return "comfy_invalid_image"
            extension, content_type = FORMATS[kind]
            name = self.images.file_name(ordinal, index, extension)
            try:
                await asyncio.to_thread(self.images.put, run["id"], name, response.body)
            except StorageUnavailable:
                return "result_storage_unavailable"
            await asyncio.to_thread(self.store.add_image, run["user_id"], run["id"], ordinal,
                                    index, name, content_type, width, height,
                                    len(response.body),
                                    "first_pass" if image["_role"] == "first_pass" else "final")
        return None


def _prompt_error(body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    parts = []
    error = body.get("error")
    if isinstance(error, dict):
        parts.append(str(error.get("message") or ""))
    nodes = body.get("node_errors")
    if isinstance(nodes, dict):
        for node_id, detail in list(nodes.items())[:3]:
            for item in (detail.get("errors") or [])[:2] if isinstance(detail, dict) else []:
                if isinstance(item, dict):
                    parts.append(f"#{node_id}: {item.get('message', '')} {item.get('details', '')}")
    return _short(" | ".join(part for part in parts if part.strip()))


def _execution_error(status: dict[str, Any]) -> str | None:
    for message in status.get("messages") or []:
        if isinstance(message, list) and len(message) == 2 and message[0] == "execution_error":
            detail = message[1] if isinstance(message[1], dict) else {}
            return _short(f"{detail.get('node_type', '')}: {detail.get('exception_message', '')}")
    return None


async def check_requirements(session, rendered: dict[str, Any], *,
                             missing_loras: set[str] | None = None) -> ComfyRequirementResult:
    classes, _models = requirements(rendered)
    missing_nodes, missing_models = [], []
    info: dict[str, Any] = {}
    for class_type in classes:
        response = await session.comfy_http("GET", f"/object_info/{class_type}", timeout=60,
                                            max_bytes=8 * 1024 * 1024)
        body = response.json() if response.status == 200 else {}
        if isinstance(body, dict) and isinstance(body.get(class_type), dict):
            info[class_type] = body[class_type]
        else:
            missing_nodes.append(f"节点 {class_type}")
    for node in rendered.values():
        definition = info.get(node["class_type"])
        if definition is None:
            continue
        inputs = definition.get("input") or {}
        for name, value in node["inputs"].items():
            if name not in MODEL_INPUTS and (
                    node["class_type"], name) not in LOADER_MODEL_INPUTS:
                continue
            spec = (inputs.get("required") or {}).get(name) or (inputs.get("optional") or {}).get(
                name)
            choices = spec[0] if isinstance(spec, list) and spec else None
            if isinstance(choices, list) and isinstance(value, str) and value not in choices:
                missing_models.append(f"模型 {value}")
                if name == "lora_name" and missing_loras is not None:
                    missing_loras.add(value)
    return ComfyRequirementResult(ready=not missing_nodes and not missing_models,
                             missing_nodes=sorted(set(missing_nodes)),
                             missing_models=sorted(set(missing_models)))
