"""Owner-scoped style presets, listed per target and model.

The same look needs different words and parameters on NovelAI V4.5 and V5, or on another
ComfyUI checkpoint, so every preset belongs to one ``(target, model)``:

- ``novelai``: model = NovelAI model id; settings = style prompt, negative prompt, steps,
  CFG, sampler and the quality-tags switch of the generation page.
- ``comfy``: model = checkpoint file; settings = style LoRA, strength, trigger, quality
  tags, negative prompt and sampler settings of the scene builder.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..db import Database
from .scene import MAX_TEXT, _clean_text, _lora_name
from .servers import ComfyFailure

MAX_STYLE_PRESETS = 500
_NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,199}$")
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_+.-]{1,80}$")


class NovelAiStyleSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["novelai"] = "novelai"
    style_prompt: str = Field("", max_length=3000)
    negative_prompt: str = Field("", max_length=3000)
    steps: int = Field(28, ge=1, le=50)
    cfg_scale: float = Field(5, ge=0, le=20)
    sampler: str = Field("k_euler_ancestral", max_length=80)
    quality: bool = True

    @field_validator("style_prompt", "negative_prompt")
    @classmethod
    def check_text(cls, value: str) -> str:
        return _clean_text(value)

    @field_validator("sampler")
    @classmethod
    def check_sampler(cls, value: str) -> str:
        if not _IDENTIFIER.match(value.strip()):
            raise ValueError("Invalid sampler")
        return value.strip()


class ComfyStyleSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["comfy"] = "comfy"
    lora: str | None = Field(None, max_length=160)
    strength: float = Field(1, ge=-4, le=4)
    negative_lora: str | None = Field(None, max_length=160)
    negative_strength: float = Field(0.0, ge=-4, le=4)
    trigger: str = Field("", max_length=200)
    quality: str = Field("", max_length=2000)
    negative: str = Field("", max_length=MAX_TEXT)
    steps: int = Field(28, ge=1, le=150)
    cfg: float = Field(5, ge=0, le=30)
    sampler: str = Field("euler_ancestral", max_length=80)
    scheduler: str = Field("normal", max_length=80)

    @field_validator("lora", "negative_lora")
    @classmethod
    def check_lora(cls, value: str | None) -> str | None:
        return _lora_name(value)

    @field_validator("trigger", "quality", "negative")
    @classmethod
    def check_text(cls, value: str) -> str:
        return _clean_text(value)

    @field_validator("sampler", "scheduler")
    @classmethod
    def check_identifier(cls, value: str) -> str:
        if not _IDENTIFIER.match(value.strip()):
            raise ValueError("Invalid sampler or scheduler")
        return value.strip()


class StylePresetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    target: Literal["novelai", "comfy"]
    model: str = Field(max_length=200)
    settings: NovelAiStyleSettings | ComfyStyleSettings = Field(discriminator="kind")

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        value = value.strip()
        if not _NAME.match(value):
            raise ValueError("Name must be 1-80 printable characters")
        return value

    @field_validator("model")
    @classmethod
    def check_model(cls, value: str) -> str:
        value = value.strip()
        if not _MODEL.match(value):
            raise ValueError("Invalid model name")
        return value

    @model_validator(mode="after")
    def _matching_settings(self) -> StylePresetCreate:
        if self.settings.kind != self.target:
            raise ValueError("Settings kind must match the target")
        return self


class StylePresetView(StylePresetCreate):
    id: str
    created_at: int
    updated_at: int


class StylePresetList(BaseModel):
    items: list[StylePresetView]


class StylePresetStore:
    def __init__(self, database: Database):
        self._database = database

    @staticmethod
    def _view(row) -> StylePresetView:
        return StylePresetView(
            id=row["id"], name=row["name"], target=row["target"], model=row["model"],
            settings=json.loads(row["settings_json"]), created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _row(self, connection, user_id: str, preset_id: str):
        row = connection.execute("SELECT * FROM style_presets WHERE id = ? AND user_id = ?",
                                 (preset_id, user_id)).fetchone()
        if row is None:
            raise ComfyFailure(404, "style_preset_not_found", "Style preset not found")
        return row

    def _name_taken(self, connection, user_id: str, payload: StylePresetCreate,
                    exclude: str = "") -> None:
        if connection.execute(
            "SELECT 1 FROM style_presets WHERE user_id = ? AND target = ? AND model = ? "
            "AND name = ? AND id != ?",
            (user_id, payload.target, payload.model, payload.name, exclude),
        ).fetchone():
            raise ComfyFailure(409, "style_preset_name_taken",
                               "This model already has a style preset with that name")

    def list(self, user_id: str, target: str | None = None) -> list[StylePresetView]:
        query = "SELECT * FROM style_presets WHERE user_id = ?"
        params: list[str] = [user_id]
        if target is not None:
            query += " AND target = ?"
            params.append(target)
        with self._database.connect() as connection:
            rows = connection.execute(query + " ORDER BY target, model, created_at, rowid",
                                      params).fetchall()
        return [self._view(row) for row in rows]

    def create(self, user_id: str, payload: StylePresetCreate) -> StylePresetView:
        now = int(time.time())
        preset_id = str(uuid.uuid4())
        with self._database.connect(write=True) as connection:
            self._name_taken(connection, user_id, payload)
            if connection.execute("SELECT COUNT(*) FROM style_presets WHERE user_id = ?",
                                  (user_id,)).fetchone()[0] >= MAX_STYLE_PRESETS:
                raise ComfyFailure(409, "style_preset_limit", "Too many style presets")
            connection.execute(
                "INSERT INTO style_presets (id, user_id, target, model, name, settings_json, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (preset_id, user_id, payload.target, payload.model, payload.name,
                 payload.settings.model_dump_json(), now, now),
            )
            return self._view(self._row(connection, user_id, preset_id))

    def update(self, user_id: str, preset_id: str,
               payload: StylePresetCreate) -> StylePresetView:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, preset_id)
            self._name_taken(connection, user_id, payload, preset_id)
            connection.execute(
                "UPDATE style_presets SET target = ?, model = ?, name = ?, settings_json = ?, "
                "updated_at = ? WHERE id = ? AND user_id = ?",
                (payload.target, payload.model, payload.name, payload.settings.model_dump_json(),
                 int(time.time()), preset_id, user_id),
            )
            return self._view(self._row(connection, user_id, preset_id))

    def delete(self, user_id: str, preset_id: str) -> None:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, preset_id)
            connection.execute("DELETE FROM style_presets WHERE id = ? AND user_id = ?",
                               (preset_id, user_id))
