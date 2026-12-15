"""Built-in and owner-scoped 3D VRM pose presets for single-figure Anima scenes.

Built-in presets live in ``builtin_poses3d.json`` (read-only, deterministic UUIDv5).
Owner-saved presets live privately under ``<state>/comfy-pose3d-presets/<user_id>.json``
(dir 0700, file 0600, atomic write-then-rename).
"""

from __future__ import annotations

import json
import os
import stat
import threading
import time
import uuid
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .presets import BUILTIN_NAMESPACE, _name
from .scene import ComfyScenePose3DState, _clean_text
from .servers import ComfyFailure

POSE3D_PRESET_DIRECTORY = "comfy-pose3d-presets"
MAX_USER_POSE3D_PRESETS = 200
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class ComfyPose3DPresetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    aspect_w: int = Field(ge=1, le=16384)
    aspect_h: int = Field(ge=1, le=16384)
    action: str = Field("", max_length=2000)
    state: ComfyScenePose3DState

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return _name(value)

    @field_validator("action")
    @classmethod
    def check_action(cls, value: str) -> str:
        return _clean_text(value)


class ComfyPose3DPresetView(ComfyPose3DPresetCreate):
    id: str
    key: str | None
    builtin: bool
    created_at: int
    updated_at: int


class ComfyPose3DPresetList(BaseModel):
    items: list[ComfyPose3DPresetView]


@cache
def builtin_poses3d() -> tuple[ComfyPose3DPresetView, ...]:
    raw: list[dict[str, Any]] = json.loads(
        files("novelai_api").joinpath("comfy", "builtin_poses3d.json").read_text())
    return tuple(ComfyPose3DPresetView(
        id=str(uuid.uuid5(BUILTIN_NAMESPACE, "pose3d:" + item["key"])),
        key=item["key"],
        builtin=True,
        name=item["name"],
        aspect_w=item["w"],
        aspect_h=item["h"],
        action=item.get("action", ""),
        state=ComfyScenePose3DState.model_validate(item["state"]),
        created_at=0,
        updated_at=0,
    ) for item in raw)


def _write_atomic(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".tmp-{uuid.uuid4()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
    try:
        os.write(descriptor, data)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    try:
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


class Pose3DPresetStore:
    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.Lock()

    @staticmethod
    def _builtin(preset_id: str) -> ComfyPose3DPresetView | None:
        return next((item for item in builtin_poses3d() if item.id == preset_id), None)

    def _path(self, user_id: str, *, create: bool) -> Path:
        uuid.UUID(user_id)
        if create:
            self.root.mkdir(mode=0o700, exist_ok=True)
        return self.root / f"{user_id}.json"

    def _read_user(self, user_id: str) -> list[ComfyPose3DPresetView]:
        path = self._path(user_id, create=False)
        try:
            descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW)
        except FileNotFoundError:
            return []
        except OSError:
            raise ComfyFailure(503, "pose3d_preset_storage_unavailable",
                               "3D pose preset storage unavailable", retryable=True) from None
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                return []
            raw = os.read(descriptor, 4 * 1024 * 1024)
        finally:
            os.close(descriptor)
        try:
            items = json.loads(raw.decode("utf-8"))
        except ValueError:
            return []
        out: list[ComfyPose3DPresetView] = []
        for entry in items if isinstance(items, list) else []:
            try:
                out.append(ComfyPose3DPresetView.model_validate(entry))
            except ValueError:
                continue
        return out

    def _save_user(self, user_id: str, items: list[ComfyPose3DPresetView]) -> None:
        path = self._path(user_id, create=True)
        payload = json.dumps([item.model_dump(mode="json") for item in items],
                             ensure_ascii=False).encode("utf-8")
        try:
            _write_atomic(path, payload)
        except OSError:
            raise ComfyFailure(503, "pose3d_preset_storage_unavailable",
                               "Could not save 3D pose presets", retryable=True) from None

    def list(self, user_id: str) -> list[ComfyPose3DPresetView]:
        with self._lock:
            saved = self._read_user(user_id)
        return [*builtin_poses3d(), *saved]

    def get(self, user_id: str, preset_id: str) -> ComfyPose3DPresetView:
        builtin = self._builtin(preset_id)
        if builtin is not None:
            return builtin
        with self._lock:
            saved = self._read_user(user_id)
        for item in saved:
            if item.id == preset_id:
                return item
        raise ComfyFailure(404, "comfy_pose3d_not_found", "3D pose preset not found")

    def create(self, user_id: str, payload: ComfyPose3DPresetCreate) -> ComfyPose3DPresetView:
        with self._lock:
            saved = self._read_user(user_id)
            if len(saved) >= MAX_USER_POSE3D_PRESETS:
                raise ComfyFailure(409, "comfy_pose3d_limit", "Too many saved 3D pose presets")
            if any(item.name == payload.name for item in saved):
                raise ComfyFailure(409, "comfy_pose3d_name_taken",
                                   "A 3D pose preset with this name already exists")
            now = int(time.time())
            view = ComfyPose3DPresetView(
                id=str(uuid.uuid4()),
                key=None,
                builtin=False,
                name=payload.name,
                aspect_w=payload.aspect_w,
                aspect_h=payload.aspect_h,
                action=payload.action,
                state=payload.state,
                created_at=now,
                updated_at=now,
            )
            saved.append(view)
            self._save_user(user_id, saved)
            return view

    def update(self, user_id: str, preset_id: str,
               payload: ComfyPose3DPresetCreate) -> ComfyPose3DPresetView:
        if self._builtin(preset_id) is not None:
            raise ComfyFailure(409, "comfy_pose3d_builtin", "Built-in 3D poses are read-only")
        with self._lock:
            saved = self._read_user(user_id)
            index = next((i for i, item in enumerate(saved) if item.id == preset_id), None)
            if index is None:
                raise ComfyFailure(404, "comfy_pose3d_not_found", "3D pose preset not found")
            if any(item.name == payload.name and item.id != preset_id for item in saved):
                raise ComfyFailure(409, "comfy_pose3d_name_taken",
                                   "A 3D pose preset with this name already exists")
            now = int(time.time())
            updated = ComfyPose3DPresetView(
                id=preset_id,
                key=None,
                builtin=False,
                name=payload.name,
                aspect_w=payload.aspect_w,
                aspect_h=payload.aspect_h,
                action=payload.action,
                state=payload.state,
                created_at=saved[index].created_at,
                updated_at=now,
            )
            saved[index] = updated
            self._save_user(user_id, saved)
            return updated

    def delete(self, user_id: str, preset_id: str) -> None:
        if self._builtin(preset_id) is not None:
            raise ComfyFailure(409, "comfy_pose3d_builtin", "Built-in 3D poses are read-only")
        with self._lock:
            saved = self._read_user(user_id)
            remaining = [item for item in saved if item.id != preset_id]
            if len(remaining) == len(saved):
                raise ComfyFailure(404, "comfy_pose3d_not_found", "3D pose preset not found")
            self._save_user(user_id, remaining)
