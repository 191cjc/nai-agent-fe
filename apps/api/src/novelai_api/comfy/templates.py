"""ComfyUI API-format workflow templates, editable input bindings and revisions."""

from __future__ import annotations

import copy
import json
import math
import re
import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..db import Database
from .servers import ComfyFailure

MAX_WORKFLOW_BYTES = 2 * 1024 * 1024
MAX_NODES = 2000
MAX_BINDINGS = 100
MAX_TEXT = 20_000
SEED_MAX = 2**64 - 1
OUTPUT_CLASSES = {"SaveImage", "PreviewImage"}
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")
_CLASS = re.compile(r"^[^\x00-\x1f\x7f]{1,200}$")

Role = Literal[
    "positive", "negative", "seed", "steps", "cfg", "sampler", "scheduler", "denoise",
    "width", "height", "batch_size", "checkpoint", "lora", "lora_strength", "other",
]
Kind = Literal["text", "string", "int", "float", "bool"]

# Inputs that name model files, mapped to their ComfyUI models/ folder.
MODEL_INPUTS = {
    "ckpt_name": "checkpoints", "lora_name": "loras", "vae_name": "vae",
    "unet_name": "diffusion_models", "clip_name": "text_encoders",
    "clip_name1": "text_encoders", "clip_name2": "text_encoders",
    "control_net_name": "controlnet",
}
# Loaders whose generic ``model_name`` input names a file in a fixed folder.
NAMED_MODEL_LOADERS = {"UpscaleModelLoader": "upscale_models",
                       "UltralyticsDetectorProvider": "ultralytics"}
LOADER_MODEL_INPUTS = {
    ("UpscaleModelLoader", "model_name"): "upscale_models",
    ("UltralyticsDetectorProvider", "model_name"): "ultralytics",
    ("ModelPatchLoader", "name"): "model_patches",
    ("AnimaLLLiteApply_sdscripts", "lllite_name"): "controlnet",
}
_SAMPLERS = {
    "KSampler": {"seed": "seed", "steps": "steps", "cfg": "cfg", "sampler_name": "sampler",
                 "scheduler": "scheduler", "denoise": "denoise"},
    "KSamplerAdvanced": {"noise_seed": "seed", "steps": "steps", "cfg": "cfg",
                         "sampler_name": "sampler", "scheduler": "scheduler"},
}
_LATENTS = {"EmptyLatentImage", "EmptySD3LatentImage"}
_LABELS = {
    "positive": "正向提示词", "negative": "负向提示词", "seed": "种子", "steps": "步数",
    "cfg": "CFG", "sampler": "采样器", "scheduler": "调度器", "denoise": "降噪强度",
    "width": "宽度", "height": "高度", "batch_size": "每次张数", "checkpoint": "模型",
    "lora": "LoRA", "lora_strength": "LoRA 强度",
}


class ComfyBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(max_length=40)
    label: str = Field(max_length=200)
    role: Role = "other"
    kind: Kind
    node_id: str = Field(max_length=100)
    input: str = Field(max_length=200)

    @field_validator("key")
    @classmethod
    def _key(cls, value: str) -> str:
        if not _KEY.match(value):
            raise ValueError("Key must be lowercase letters, digits or _")
        return value

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        value = value.strip()
        if not _NAME.match(value):
            raise ValueError("Label must be 1-80 printable characters")
        return value


class ComfyBoundValue(ComfyBinding):
    default: Any


class ComfyWorkflowAnalysis(BaseModel):
    node_count: int
    output_nodes: list[str]
    bindings: list[ComfyBoundValue]
    warnings: list[str]


class ComfyAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workflow: dict[str, Any]


class ComfyTemplateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    workflow: dict[str, Any]
    bindings: list[ComfyBinding] | None = Field(None, max_length=MAX_BINDINGS)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not _NAME.match(value):
            raise ValueError("Name must be 1-80 printable characters")
        return value


class ComfyTemplateUpdate(ComfyTemplateCreate):
    workflow: dict[str, Any] | None = None


class ComfyTemplateSummary(BaseModel):
    id: str
    name: str
    current_revision: int
    binding_count: int
    created_at: int
    updated_at: int


class ComfyTemplateDetail(BaseModel):
    id: str
    name: str
    revision: int
    current_revision: int
    workflow: dict[str, Any]
    bindings: list[ComfyBoundValue]
    output_nodes: list[str]
    warnings: list[str]
    created_at: int
    updated_at: int


class ComfyTemplateList(BaseModel):
    items: list[ComfyTemplateSummary]


class ComfyRevisionSummary(BaseModel):
    revision: int
    binding_count: int
    created_at: int


class ComfyRevisionList(BaseModel):
    items: list[ComfyRevisionSummary]


def _invalid(message: str) -> ComfyFailure:
    return ComfyFailure(422, "comfy_workflow_invalid", message)


def _is_link(value: Any) -> bool:
    return (isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)
            and isinstance(value[1], int) and not isinstance(value[1], bool))


def validate_workflow(workflow: dict[str, Any]) -> dict[str, Any]:
    if isinstance(workflow.get("nodes"), list) and "links" in workflow:
        raise ComfyFailure(
            422, "comfy_workflow_ui_format",
            "This is a UI-format workflow; in ComfyUI use 'Export (API)' and upload that file",
        )
    try:
        size = len(json.dumps(workflow, ensure_ascii=False, allow_nan=False).encode())
    except (TypeError, ValueError):
        raise _invalid("Workflow must be plain JSON") from None
    if size > MAX_WORKFLOW_BYTES:
        raise _invalid("Workflow is larger than 2 MiB")
    if not workflow or len(workflow) > MAX_NODES:
        raise _invalid(f"Workflow must contain 1-{MAX_NODES} nodes")
    for node_id, node in workflow.items():
        if not isinstance(node, dict) or not isinstance(node.get("class_type"), str) \
                or not _CLASS.match(node["class_type"]) or not isinstance(node.get("inputs"), dict):
            raise _invalid(f"Node {node_id[:40]} must have class_type and inputs")
        if len(node_id) > 100:
            raise _invalid("Node ids must be at most 100 characters")
        for name, value in node["inputs"].items():
            if _is_link(value) and value[0] not in workflow:
                raise _invalid(f"Node {node_id[:40]} input {name[:40]} links to a missing node")
    return workflow


def _kind(input_name: str, value: Any) -> Kind | None:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "text" if input_name in ("text", "text_g", "text_l") else "string"
    return None


def _sort_key(node_id: str) -> tuple[int, int | str]:
    return (0, int(node_id)) if node_id.isdigit() else (1, node_id)


_DEFAULT_TITLES = {
    "CLIPTextEncode": "CLIP Text Encode (Prompt)", "KSampler": "KSampler",
    "KSamplerAdvanced": "KSampler (Advanced)", "LoraLoader": "Load LoRA",
    "LoraLoaderModelOnly": "LoraLoaderModelOnly", "CheckpointLoaderSimple": "Load Checkpoint",
    "EmptyLatentImage": "Empty Latent Image",
}


def detect_bindings(workflow: dict[str, Any]) -> list[ComfyBoundValue]:
    found: list[tuple[Role, str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(role: Role, node_id: str, name: str) -> None:
        inputs = workflow[node_id]["inputs"]
        if name in inputs and not _is_link(inputs[name]) and (node_id, name) not in seen:
            if _kind(name, inputs[name]) is not None:
                seen.add((node_id, name))
                found.append((role, node_id, name))

    for node_id in sorted(workflow, key=_sort_key):
        node = workflow[node_id]
        mapping = _SAMPLERS.get(node["class_type"])
        if mapping is None:
            continue
        for polarity in ("positive", "negative"):
            link = node["inputs"].get(polarity)
            if _is_link(link) and workflow[link[0]]["class_type"] == "CLIPTextEncode":
                add(polarity, link[0], "text")
        for name, role in mapping.items():
            add(role, node_id, name)
    # Regional / multi-character workflows feed extra prompts through conditioning
    # nodes (combine, area, attention couple). Bind every remaining prompt text;
    # prompts upstream of a sampler's negative input are negative, others positive.
    negative_sources: set[str] = set()
    pending = [node["inputs"].get("negative") for node in workflow.values()
               if node["class_type"] in _SAMPLERS]
    while pending:
        link = pending.pop()
        if not _is_link(link) or link[0] in negative_sources:
            continue
        negative_sources.add(link[0])
        pending.extend(value for value in workflow[link[0]]["inputs"].values() if _is_link(value))
    for node_id in sorted(workflow, key=_sort_key):
        if workflow[node_id]["class_type"] == "CLIPTextEncode":
            add("negative" if node_id in negative_sources else "positive", node_id, "text")
    for node_id in sorted(workflow, key=_sort_key):
        node = workflow[node_id]
        if node["class_type"] in _LATENTS:
            for name in ("width", "height", "batch_size"):
                add(name, node_id, name)  # type: ignore[arg-type]
        elif node["class_type"] == "CheckpointLoaderSimple":
            add("checkpoint", node_id, "ckpt_name")
        elif node["class_type"] in ("LoraLoader", "LoraLoaderModelOnly"):
            add("lora", node_id, "lora_name")
            add("lora_strength", node_id, "strength_model")

    counts: dict[str, int] = {}
    bindings = []
    for role, node_id, name in found:
        counts[role] = counts.get(role, 0) + 1
        suffix = "" if counts[role] == 1 else f"_{counts[role]}"
        value = workflow[node_id]["inputs"][name]
        label = _LABELS.get(role, name) + (f" {counts[role]}" if suffix else "")
        title = (workflow[node_id].get("_meta") or {}).get("title")
        title = title.strip()[:80] if isinstance(title, str) else ""
        if title and title != _DEFAULT_TITLES.get(workflow[node_id]["class_type"]):
            # Custom node titles name the field: whole label for prompts, prefix otherwise.
            label = title if role in ("positive", "negative") else \
                f"{title} · {_LABELS.get(role, name)}"
        bindings.append(ComfyBoundValue(
            key=f"{role}{suffix}", label=label, role=role, kind=_kind(name, value),
            node_id=node_id, input=name, default=value,
        ))
    return bindings


def resolve_bindings(workflow: dict[str, Any],
                     bindings: list[ComfyBinding]) -> list[ComfyBoundValue]:
    if len({binding.key for binding in bindings}) != len(bindings):
        raise ComfyFailure(422, "comfy_binding_invalid", "ComfyBinding keys must be unique")
    if len({(b.node_id, b.input) for b in bindings}) != len(bindings):
        raise ComfyFailure(422, "comfy_binding_invalid", "Each node input can be bound once")
    resolved = []
    for binding in bindings:
        node = workflow.get(binding.node_id)
        if node is None or binding.input not in node["inputs"]:
            raise ComfyFailure(422, "comfy_binding_invalid",
                               f"ComfyBinding {binding.key} targets a missing node input")
        value = node["inputs"][binding.input]
        kind = _kind(binding.input, value)
        compatible = kind == binding.kind or (kind == "string" and binding.kind == "text") or (
            kind == "text" and binding.kind == "string") or (
            kind == "int" and binding.kind == "float")
        if _is_link(value) or not compatible:
            raise ComfyFailure(422, "comfy_binding_invalid",
                               f"ComfyBinding {binding.key} does not match the input value type")
        resolved.append(ComfyBoundValue(**binding.model_dump(), default=value))
    return resolved


def output_nodes(workflow: dict[str, Any]) -> list[str]:
    return sorted((node_id for node_id, node in workflow.items()
                   if node["class_type"] in OUTPUT_CLASSES), key=_sort_key)


def _warnings(outputs: list[str], bindings: list[ComfyBinding]) -> list[str]:
    warnings = []
    if not outputs:
        warnings.append("No SaveImage/PreviewImage node: runs will produce no images")
    if not any(binding.role == "positive" for binding in bindings):
        warnings.append("No prompt text is bound; add a binding for the prompt node")
    return warnings


def analyze(workflow: dict[str, Any]) -> ComfyWorkflowAnalysis:
    validate_workflow(workflow)
    outputs = output_nodes(workflow)
    bindings = detect_bindings(workflow)
    return ComfyWorkflowAnalysis(node_count=len(workflow), output_nodes=outputs,
                            bindings=bindings, warnings=_warnings(outputs, bindings))


def coerce_value(binding: ComfyBoundValue, value: Any) -> Any:
    """Validate one run value against its binding; raises ComfyFailure(422)."""
    def bad() -> ComfyFailure:
        return ComfyFailure(422, "comfy_value_invalid", f"Invalid value for {binding.key}")

    if binding.kind in ("text", "string"):
        if not isinstance(value, str) or len(value) > MAX_TEXT or "\x00" in value:
            raise bad()
        return value
    if binding.kind == "bool":
        if not isinstance(value, bool):
            raise bad()
        return value
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise bad()
    if binding.kind == "int":
        if isinstance(value, float):
            if not value.is_integer():
                raise bad()
            value = int(value)
        low = 0 if binding.role in ("seed", "steps", "width", "height", "batch_size") else -2**63
        high = SEED_MAX if binding.role == "seed" else 2**63 - 1
        if binding.role in ("steps", "width", "height", "batch_size"):
            low = 1
            high = {"steps": 1000, "width": 16384, "height": 16384, "batch_size": 64}[binding.role]
        if not low <= value <= high:
            raise bad()
        return value
    if not math.isfinite(float(value)) or abs(float(value)) > 1e9:
        raise bad()
    return float(value)


def render(workflow: dict[str, Any], bindings: list[ComfyBoundValue],
           values: dict[str, Any]) -> dict[str, Any]:
    rendered = copy.deepcopy(workflow)
    for binding in bindings:
        if binding.key in values:
            rendered[binding.node_id]["inputs"][binding.input] = values[binding.key]
    return rendered


def requirements(workflow: dict[str, Any]) -> tuple[list[str], list[tuple[str, str]]]:
    """Node class types and (folder, file) model references used by a rendered workflow."""
    classes = sorted({node["class_type"] for node in workflow.values()})
    models = set()
    for node in workflow.values():
        for name, value in node["inputs"].items():
            folder = MODEL_INPUTS.get(name) or LOADER_MODEL_INPUTS.get(
                (node["class_type"], name)
            )
            if folder and isinstance(value, str):
                models.add((folder, value))
    return classes, sorted(models)


class TemplateStore:
    def __init__(self, database: Database):
        self._database = database

    def _template(self, connection, user_id: str, template_id: str):
        row = connection.execute(
            "SELECT * FROM comfy_templates WHERE id = ? AND user_id = ?",
            (template_id, user_id),
        ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_template_not_found", "Workflow not found")
        return row

    def _name_taken(self, connection, user_id: str, name: str, exclude: str = "") -> None:
        if connection.execute(
            "SELECT 1 FROM comfy_templates WHERE user_id = ? AND name = ? AND id != ?",
            (user_id, name, exclude),
        ).fetchone():
            raise ComfyFailure(409, "comfy_template_name_taken", "Workflow name already used")

    @staticmethod
    def _prepare(workflow: dict[str, Any], bindings: list[ComfyBinding] | None):
        analysis = analyze(workflow)
        resolved = analysis.bindings if bindings is None else resolve_bindings(workflow,
                                                                               bindings)
        stored = [ComfyBinding(**binding.model_dump(exclude={"default"})) for binding in resolved]
        return analysis, stored

    def create(self, user_id: str, payload: ComfyTemplateCreate) -> ComfyTemplateDetail:
        _, bindings = self._prepare(payload.workflow, payload.bindings)
        template_id = str(uuid.uuid4())
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            self._name_taken(connection, user_id, payload.name)
            connection.execute(
                "INSERT INTO comfy_templates (id, user_id, name, current_revision, created_at, "
                "updated_at) VALUES (?, ?, ?, 1, ?, ?)",
                (template_id, user_id, payload.name, now, now),
            )
            self._insert_revision(connection, template_id, 1, payload.workflow, bindings, now)
        return self.get(user_id, template_id)

    @staticmethod
    def _insert_revision(connection, template_id, revision, workflow, bindings, now) -> None:
        connection.execute(
            "INSERT INTO comfy_template_revisions (template_id, revision, workflow_json, "
            "bindings_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (template_id, revision, json.dumps(workflow, ensure_ascii=False),
             json.dumps([binding.model_dump() for binding in bindings], ensure_ascii=False),
             now),
        )

    def update(self, user_id: str, template_id: str,
               payload: ComfyTemplateUpdate) -> ComfyTemplateDetail:
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            row = self._template(connection, user_id, template_id)
            self._name_taken(connection, user_id, payload.name, template_id)
            current = connection.execute(
                "SELECT * FROM comfy_template_revisions WHERE template_id = ? AND revision = ?",
                (template_id, row["current_revision"]),
            ).fetchone()
            workflow = payload.workflow if payload.workflow is not None else json.loads(
                current["workflow_json"])
            if payload.bindings is None and payload.workflow is None:
                bindings = [ComfyBinding(**item) for item in json.loads(current["bindings_json"])]
            else:
                _, bindings = self._prepare(workflow, payload.bindings)
            changed = (
                json.dumps(workflow, ensure_ascii=False) != current["workflow_json"]
                or json.dumps([b.model_dump() for b in bindings], ensure_ascii=False)
                != current["bindings_json"]
            )
            revision = row["current_revision"] + (1 if changed else 0)
            if changed:
                self._insert_revision(connection, template_id, revision, workflow, bindings, now)
            connection.execute(
                "UPDATE comfy_templates SET name = ?, current_revision = ?, updated_at = ? "
                "WHERE id = ? AND user_id = ?",
                (payload.name, revision, now, template_id, user_id),
            )
        return self.get(user_id, template_id)

    def get(self, user_id: str, template_id: str,
            revision: int | None = None) -> ComfyTemplateDetail:
        with self._database.connect() as connection:
            row = self._template(connection, user_id, template_id)
            stored = connection.execute(
                "SELECT * FROM comfy_template_revisions WHERE template_id = ? AND revision = ?",
                (template_id, revision or row["current_revision"]),
            ).fetchone()
        if stored is None:
            raise ComfyFailure(404, "comfy_template_not_found", "Workflow revision not found")
        workflow = json.loads(stored["workflow_json"])
        bindings = [ComfyBinding(**item) for item in json.loads(stored["bindings_json"])]
        outputs = output_nodes(workflow)
        return ComfyTemplateDetail(
            id=row["id"], name=row["name"], revision=stored["revision"],
            current_revision=row["current_revision"], workflow=workflow,
            bindings=resolve_bindings(workflow, bindings), output_nodes=outputs,
            warnings=_warnings(outputs, bindings),
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def list(self, user_id: str) -> list[ComfyTemplateSummary]:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT t.*, r.bindings_json FROM comfy_templates t "
                "JOIN comfy_template_revisions r ON r.template_id = t.id "
                "AND r.revision = t.current_revision WHERE t.user_id = ? "
                "ORDER BY t.updated_at DESC, t.id", (user_id,),
            ).fetchall()
        return [ComfyTemplateSummary(
            id=row["id"], name=row["name"], current_revision=row["current_revision"],
            binding_count=len(json.loads(row["bindings_json"])),
            created_at=row["created_at"], updated_at=row["updated_at"],
        ) for row in rows]

    def revisions(self, user_id: str, template_id: str) -> list[ComfyRevisionSummary]:
        with self._database.connect() as connection:
            self._template(connection, user_id, template_id)
            rows = connection.execute(
                "SELECT revision, bindings_json, created_at FROM comfy_template_revisions "
                "WHERE template_id = ? ORDER BY revision DESC", (template_id,),
            ).fetchall()
        return [ComfyRevisionSummary(revision=row["revision"],
                                binding_count=len(json.loads(row["bindings_json"])),
                                created_at=row["created_at"]) for row in rows]

    def delete(self, user_id: str, template_id: str) -> None:
        with self._database.connect(write=True) as connection:
            self._template(connection, user_id, template_id)
            connection.execute(
                "DELETE FROM comfy_templates WHERE id = ? AND user_id = ?", (template_id, user_id),
            )
