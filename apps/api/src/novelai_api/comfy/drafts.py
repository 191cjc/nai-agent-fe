"""Owner-scoped scene-builder draft: one validated ``ComfyScene`` per owner.

The draft follows the owner across devices. Saves use optimistic concurrency: the
client sends the revision it last saw and a stale one is refused with the current
server draft so the browser can offer "load server" or "overwrite". ``actions`` holds
the editor-only pose action text per figure (index-aligned; runs never see it).
"""

from __future__ import annotations

import json
import time

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..db import Database
from .scene import MAX_FIGURES, ComfyScene, _clean_text
from .servers import ComfyFailure

# Canonical UTF-8 JSON bound; far above any realistic draft, below abuse.
MAX_DRAFT_BYTES = 2 * 1024 * 1024
MAX_REVISION = 2**53 - 1
MAX_ACTION = 2000


class ComfySceneDraftView(BaseModel):
    scene: ComfyScene | None  # null = no draft yet (or one no longer valid)
    actions: list[str] = Field(default_factory=list)
    revision: int = Field(ge=0)  # 0 = no draft saved yet
    updated_at: int | None


class ComfySceneDraftSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: ComfyScene
    actions: list[str] = Field(default_factory=list, max_length=MAX_FIGURES)
    base_revision: int = Field(ge=0, le=MAX_REVISION)

    @model_validator(mode="after")
    def _actions(self) -> ComfySceneDraftSave:
        if len(self.actions) > len(self.scene.figures):
            raise ValueError("More actions than figures")
        for action in self.actions:
            if len(action) > MAX_ACTION:
                raise ValueError("Action text is too long")
            _clean_text(action)
        return self


class SceneDraftStore:
    def __init__(self, database: Database):
        self._database = database

    @staticmethod
    def _view(row) -> ComfySceneDraftView:
        if row is None:
            return ComfySceneDraftView(scene=None, revision=0, updated_at=None)
        try:
            scene = ComfyScene.model_validate_json(row["scene_json"])
            actions = [str(item)[:MAX_ACTION] for item in json.loads(row["actions_json"])]
        except (ValidationError, ValueError, TypeError):  # stored under older rules
            scene, actions = None, []
        return ComfySceneDraftView(scene=scene, actions=actions, revision=row["revision"],
                                   updated_at=row["updated_at"])

    @staticmethod
    def _row(connection, user_id: str):
        return connection.execute(
            "SELECT scene_json, actions_json, revision, updated_at FROM comfy_scene_drafts "
            "WHERE user_id = ?", (user_id,),
        ).fetchone()

    def get(self, user_id: str) -> ComfySceneDraftView:
        with self._database.connect() as connection:
            return self._view(self._row(connection, user_id))

    def save(self, user_id: str, payload: ComfySceneDraftSave) -> ComfySceneDraftView:
        scene_json = payload.scene.model_dump_json()
        actions_json = json.dumps(payload.actions, ensure_ascii=False)
        if len(scene_json.encode()) + len(actions_json.encode()) > MAX_DRAFT_BYTES:
            raise ComfyFailure(413, "comfy_scene_draft_too_large", "Scene draft is too large")
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            row = self._row(connection, user_id)
            current = 0 if row is None else row["revision"]
            if payload.base_revision != current:
                raise ComfyFailure(
                    409, "comfy_scene_draft_conflict", "The scene draft was changed elsewhere",
                    extra={"current": self._view(row).model_dump(mode="json")},
                )
            connection.execute(
                "INSERT INTO comfy_scene_drafts (user_id, scene_json, actions_json, revision, "
                "updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
                "scene_json = excluded.scene_json, actions_json = excluded.actions_json, "
                "revision = excluded.revision, updated_at = excluded.updated_at",
                (user_id, scene_json, actions_json, current + 1, now),
            )
            return self._view(self._row(connection, user_id))
