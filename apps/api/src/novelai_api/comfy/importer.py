"""Operator import of externally generated ComfyUI images as one completed run.

Used by ``novelai-admin comfy-import-images`` so images produced outside the web
flow (for example a batch run directly on a GPU host) can be reviewed and pruned
on the ComfyUI page. Image bytes are copied into the private image store; only
header metadata (format and size) is inspected.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..db import Database
from .images import FORMATS, ComfyImageStore, InvalidImage, inspect_image
from .runs import MAX_COUNT, _now
from .servers import ComfyFailure
from .templates import validate_workflow

IMPORT_SERVER_NAME = "导入"


@dataclass(frozen=True)
class ImportEntry:
    path: Path
    seed: int | None = None


class ImportRefused(ValueError):
    pass


def resolve_user(database: Database, user: str) -> str:
    """Accept a user id or a unique user label."""
    with database.connect() as connection:
        rows = connection.execute(
            "SELECT id FROM users WHERE id = ? OR label = ?", (user, user),
        ).fetchall()
    if len(rows) != 1:
        raise ImportRefused("User not found or label is ambiguous")
    return rows[0]["id"]


def load_manifest(path: Path) -> tuple[str, dict[str, Any] | None, list[ImportEntry]]:
    """Manifest: {"name": str, "workflow"?: API workflow, "images": [{"path", "seed"?}]}.

    Relative image paths are resolved against the manifest's directory.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ImportRefused("Manifest must be an object")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise ImportRefused("Manifest name must be 1..200 characters")
    workflow = data.get("workflow")
    if workflow is not None and not isinstance(workflow, dict):
        raise ImportRefused("Manifest workflow must be an API-format object")
    images = data.get("images")
    if not isinstance(images, list) or not 1 <= len(images) <= MAX_COUNT:
        raise ImportRefused(f"Manifest must list 1..{MAX_COUNT} images")
    entries = []
    for item in images:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise ImportRefused("Each image needs a path")
        seed = item.get("seed")
        if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)
                                 or seed < 0):
            raise ImportRefused("Seeds must be non-negative integers")
        entries.append(ImportEntry((path.parent / item["path"]).resolve(), seed))
    return name.strip(), workflow, entries


def import_images(database: Database, store: ComfyImageStore, user_id: str, name: str,
                  workflow: dict[str, Any] | None, entries: list[ImportEntry]) -> dict[str, Any]:
    """Create one completed run whose item N holds image N; all-or-nothing."""
    if not 1 <= len(entries) <= MAX_COUNT:
        raise ImportRefused(f"Import 1..{MAX_COUNT} images")
    if workflow is not None:
        try:
            validate_workflow(workflow)
        except ComfyFailure as error:
            raise ImportRefused("Workflow is not a valid API-format workflow") from error
    prepared = []
    for ordinal, entry in enumerate(entries, start=1):
        try:
            data = entry.path.read_bytes()
            kind, width, height = inspect_image(data)
        except (OSError, InvalidImage) as error:
            raise ImportRefused(f"Image {ordinal} is unreadable or unsupported") from error
        extension, content_type = FORMATS[kind]
        prepared.append((ordinal, entry.seed, data, extension, content_type, width, height))

    run_id = str(uuid.uuid4())
    now = _now()
    definition = json.dumps({"imported": True, "name": name, "count": len(prepared)},
                            sort_keys=True, ensure_ascii=False)
    written: list[str] = []
    try:
        for ordinal, _seed, data, extension, *_rest in prepared:
            file_name = store.file_name(ordinal, 0, extension)
            store.put(run_id, file_name, data)
            written.append(file_name)
        with database.connect(write=True) as connection:
            connection.execute(
                "INSERT INTO comfy_runs (id, user_id, server_id, server_name, template_id, "
                "template_name, revision, workflow_json, bindings_json, values_json, "
                "definition_json, count, seed_mode, base_seed, status, next_ordinal, "
                "succeeded_count, failed_count, image_count, created_at, updated_at, "
                "finished_at) VALUES (?, ?, NULL, ?, ?, ?, 1, ?, '[]', '{}', ?, ?, 'fixed', "
                "NULL, 'completed', ?, ?, 0, ?, ?, ?, ?)",
                (run_id, user_id, IMPORT_SERVER_NAME, f"import-{run_id}", name,
                 json.dumps(workflow or {}, ensure_ascii=False), definition, len(prepared),
                 len(prepared) + 1, len(prepared), len(prepared), now, now, now),
            )
            for ordinal, seed, data, extension, content_type, width, height in prepared:
                connection.execute(
                    "INSERT INTO comfy_run_items (run_id, ordinal, status, seed, prompt_id, "
                    "client_id, image_count, started_at, finished_at) "
                    "VALUES (?, ?, 'succeeded', ?, ?, ?, 1, ?, ?)",
                    (run_id, ordinal, None if seed is None else str(seed), str(uuid.uuid4()),
                     str(uuid.uuid4()), now, now),
                )
                connection.execute(
                    "INSERT INTO comfy_images (id, user_id, run_id, ordinal, image_index, "
                    "file_name, content_type, width, height, bytes, created_at) "
                    "VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
                    (str(uuid.uuid4()), user_id, run_id, ordinal,
                     store.file_name(ordinal, 0, extension), content_type, width, height,
                     len(data), now),
                )
    except BaseException:
        store.delete_run(run_id)
        raise
    return {"run_id": run_id, "images": len(prepared)}
