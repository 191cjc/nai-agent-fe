"""Owner-scoped character presets and pose presets for the scene builder.

Character presets: the three verified Aoqi characters are offered once per owner
(lazily on first list); deleting them does not bring them back. Pose presets: the
tested poses ship read-only from ``builtin_poses.json``; owners save their own.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
import time
import uuid
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..db import Database
from .scene import (
    JOINTS,
    MAX_FIGURES,
    MAX_TEXT,
    CharacterPreset,
    ComfyScenePose3DBody,
    ComfySceneRegion,
    Joint,
    _clean_text,
    _lora_name,
    validate_joints,
)
from .servers import ComfyFailure

_NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")
MAX_PRESETS = 500
BUILTIN_NAMESPACE = uuid.UUID("0b5e8a52-3f0c-4f53-9f39-7a4c1d0e2b61")
CHARACTER_BODY_DIRECTORY = "comfy-character-bodies"
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _name(value: str) -> str:
    value = value.strip()
    if not _NAME.match(value):
        raise ValueError("Name must be 1-80 printable characters")
    return value


# Character presets ----------------------------------------------------------------------
class ComfyCharacterPresetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    lora_name: str | None = Field(None, max_length=160)
    anima_lora_name: str | None = Field(None, max_length=160)
    anima_negative_lora: str | None = Field(None, max_length=160)
    trigger: str = Field("", max_length=200)
    strength: float = Field(0.7, ge=-4, le=4)
    anima_strength: float = Field(1.0, ge=-4, le=4)
    anima_negative_strength: float = Field(-1.0, ge=-4, le=4)
    positive: str = Field("", max_length=MAX_TEXT)
    negative: str = Field("", max_length=MAX_TEXT)
    pose3d_body: ComfyScenePose3DBody | None = None

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return _name(value)

    @field_validator("lora_name", "anima_lora_name", "anima_negative_lora")
    @classmethod
    def check_lora(cls, value: str | None) -> str | None:
        return _lora_name(value)

    @field_validator("trigger", "positive", "negative")
    @classmethod
    def check_text(cls, value: str) -> str:
        return _clean_text(value)


class ComfyCharacterPresetView(ComfyCharacterPresetCreate):
    id: str
    created_at: int
    updated_at: int


class ComfyCharacterPresetList(BaseModel):
    items: list[ComfyCharacterPresetView]


# Verified prompt dictionaries (11-19/11-20 test pages; task research notes).
SEED_CHARACTERS = (
    ComfyCharacterPresetCreate(
        name="Heilong", lora_name="aoqiheilong_v2.safetensors", trigger="aoqiheilong",
        strength=0.7,
        positive="white hair, very long hair, wavy hair, yellow eyes, pointy ears, dragon horns, "
                 "purple wings, demon wings, demon tail, heart tail, brown leotard, "
                 "frilled leotard, detached sleeves, see-through sleeves, single thighhigh, "
                 "brown thighhighs, leg ribbon, cross-laced footwear, high heels, huge breasts",
        negative="brown hair, blonde hair, double bun, braid, hair flower, purple eyes, "
                 "green eyes, pink wings, white leotard, elbow gloves, white thighhighs, sweater",
    ),
    ComfyCharacterPresetCreate(
        name="Bailong", lora_name="aoqibailong_v2.safetensors", trigger="aoqibailong",
        strength=0.7,
        positive="brown hair, very long hair, double bun, purple eyes, dragon horns, white horns, "
                 "hair flower, white flower, pink wings, dragon wings, white leotard, gold trim, "
                 "frilled leotard, white ascot, elbow gloves, white gloves, single thighhigh, "
                 "white thighhighs, thigh strap, leg ribbon, white high heels, huge breasts",
        negative="white hair, blonde hair, wavy hair, braid, yellow eyes, green eyes, "
                 "pointy ears, demon tail, heart tail, purple wings, brown leotard, "
                 "detached sleeves, brown thighhighs, sweater",
    ),
    ComfyCharacterPresetCreate(
        name="Miya", lora_name="aoqimiya_v2.safetensors", trigger="aoqimiya", strength=0.7,
        positive="mature female, blonde hair, very long hair, wavy hair, side braids, "
                 "hair ribbon, white ribbon, hair between eyes, green eyes, white sweater, "
                 "sleeveless turtleneck, sweater dress, aran sweater, cleavage cutout, "
                 "white thighhighs, barefoot, huge breasts",
        negative="white hair, brown hair, double bun, horns, wings, tail, leotard, gloves, "
                 "yellow eyes, purple eyes, brown thighhighs, single thighhigh",
    ),
)


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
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


class CharacterPresetStore:
    def __init__(self, database: Database):
        self._database = database
        self._body_root = database.path.expanduser().resolve().parent / CHARACTER_BODY_DIRECTORY
        self._body_lock = threading.Lock()

    def _body_path(self, user_id: str, *, create: bool) -> Path:
        digest = hashlib.sha256(user_id.encode("utf-8")).hexdigest()
        if create:
            self._body_root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._body_root.mkdir(mode=0o700, exist_ok=True)
        return self._body_root / f"{digest}.json"

    def _read_bodies(self, user_id: str) -> dict[str, ComfyScenePose3DBody]:
        path = self._body_path(user_id, create=False)
        try:
            descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW)
        except OSError:
            return {}
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                return {}
            raw = os.read(descriptor, 1024 * 1024)
        finally:
            os.close(descriptor)
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}
        if not isinstance(data, dict):
            return {}
        out: dict[str, ComfyScenePose3DBody] = {}
        for key, value in data.items():
            if not isinstance(key, str):
                continue
            try:
                out[key] = ComfyScenePose3DBody.model_validate(value)
            except ValueError:
                continue
        return out

    def _set_body(self, user_id: str, preset_id: str,
                  body: ComfyScenePose3DBody | None) -> None:
        with self._body_lock:
            bodies = self._read_bodies(user_id)
            if body is None:
                if preset_id not in bodies:
                    return
                bodies.pop(preset_id, None)
            else:
                bodies[preset_id] = body
            path = self._body_path(user_id, create=True)
            _write_private_json(
                path,
                {key: val.model_dump(mode="json") for key, val in bodies.items()},
            )

    @staticmethod
    def _view(row, body: ComfyScenePose3DBody | None = None) -> ComfyCharacterPresetView:
        return ComfyCharacterPresetView(
            id=row["id"], name=row["name"], lora_name=row["lora_name"],
            anima_lora_name=row["anima_lora_name"],
            anima_negative_lora=row["anima_negative_lora"], trigger=row["trigger"],
            strength=row["strength"], anima_strength=row["anima_strength"],
            anima_negative_strength=row["anima_negative_strength"],
            positive=row["positive"], negative=row["negative"],
            pose3d_body=body,
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def _row(self, connection, user_id: str, preset_id: str):
        row = connection.execute(
            "SELECT * FROM comfy_character_presets WHERE id = ? AND user_id = ?",
            (preset_id, user_id),
        ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_character_not_found", "Character preset not found")
        return row

    def _seed(self, user_id: str) -> None:
        with self._database.connect() as connection:
            if connection.execute("SELECT 1 FROM comfy_character_seeds WHERE user_id = ?",
                                  (user_id,)).fetchone():
                return
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            if connection.execute("SELECT 1 FROM comfy_character_seeds WHERE user_id = ?",
                                  (user_id,)).fetchone():
                return
            for offset, preset in enumerate(SEED_CHARACTERS):
                connection.execute(
                    "INSERT OR IGNORE INTO comfy_character_presets (id, user_id, name, lora_name, "
                    "trigger, strength, positive, negative, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (str(uuid.uuid4()), user_id, preset.name, preset.lora_name, preset.trigger,
                     preset.strength, preset.positive, preset.negative, now + offset,
                     now + offset),
                )
            connection.execute(
                "INSERT INTO comfy_character_seeds (user_id, seeded_at) VALUES (?, ?)",
                (user_id, now))

    def list(self, user_id: str) -> list[ComfyCharacterPresetView]:
        self._seed(user_id)
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM comfy_character_presets WHERE user_id = ? "
                "ORDER BY created_at, rowid", (user_id,),
            ).fetchall()
        with self._body_lock:
            bodies = self._read_bodies(user_id)
        return [self._view(row, bodies.get(row["id"])) for row in rows]

    def get(self, user_id: str, preset_id: str) -> ComfyCharacterPresetView:
        with self._database.connect() as connection:
            row = self._row(connection, user_id, preset_id)
        with self._body_lock:
            body = self._read_bodies(user_id).get(preset_id)
        return self._view(row, body)

    def resolve(self, user_id: str, preset_ids: set[str]) -> dict[str, CharacterPreset]:
        """Compile-time snapshots of the referenced presets; unknown ids are a 422."""
        if not preset_ids:
            return {}
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM comfy_character_presets WHERE user_id = ? AND id IN ("
                + ",".join("?" * len(preset_ids)) + ")", (user_id, *sorted(preset_ids)),
            ).fetchall()
        found = {row["id"]: CharacterPreset(
            id=row["id"], name=row["name"], lora_name=row["lora_name"],
            anima_lora_name=row["anima_lora_name"],
            anima_negative_lora=row["anima_negative_lora"], trigger=row["trigger"],
            strength=row["strength"], anima_strength=row["anima_strength"],
            anima_negative_strength=row["anima_negative_strength"],
            positive=row["positive"], negative=row["negative"],
        ) for row in rows}
        if set(found) != preset_ids:
            raise ComfyFailure(422, "comfy_scene_preset_missing",
                               "A figure uses a missing character preset")
        return found

    def lora_names(self, user_id: str) -> list[str]:
        with self._database.connect() as connection:
            return [row[0] for row in connection.execute(
                "SELECT DISTINCT lora_name FROM comfy_character_presets "
                "WHERE user_id = ? AND lora_name IS NOT NULL ORDER BY lora_name", (user_id,),
            )]

    def anima_lora_names(self, user_id: str) -> list[str]:
        with self._database.connect() as connection:
            names = [row[0] for row in connection.execute(
                "SELECT DISTINCT anima_lora_name FROM comfy_character_presets "
                "WHERE user_id = ? AND anima_lora_name IS NOT NULL "
                "ORDER BY anima_lora_name", (user_id,),
            )]
            negatives = [row[0] for row in connection.execute(
                "SELECT DISTINCT anima_negative_lora FROM comfy_character_presets "
                "WHERE user_id = ? AND anima_negative_lora IS NOT NULL "
                "ORDER BY anima_negative_lora", (user_id,),
            )]
            return list(dict.fromkeys([*names, *negatives]))

    def _name_taken(self, connection, user_id: str, name: str, exclude: str = "") -> None:
        if connection.execute(
            "SELECT 1 FROM comfy_character_presets WHERE user_id = ? AND name = ? AND id != ?",
            (user_id, name, exclude),
        ).fetchone():
            raise ComfyFailure(409, "comfy_character_name_taken", "Preset name already used")

    def create(self, user_id: str,
               payload: ComfyCharacterPresetCreate) -> ComfyCharacterPresetView:
        self._seed(user_id)  # an explicit create must not later be joined by the defaults
        now = int(time.time())
        preset_id = str(uuid.uuid4())
        with self._database.connect(write=True) as connection:
            self._name_taken(connection, user_id, payload.name)
            if connection.execute("SELECT COUNT(*) FROM comfy_character_presets "
                                  "WHERE user_id = ?", (user_id,)).fetchone()[0] >= MAX_PRESETS:
                raise ComfyFailure(409, "comfy_preset_limit", "Too many presets")
            connection.execute(
                "INSERT INTO comfy_character_presets (id, user_id, name, lora_name, "
                "anima_lora_name, anima_negative_lora, trigger, strength, anima_strength, "
                "anima_negative_strength, positive, negative, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (preset_id, user_id, payload.name, payload.lora_name, payload.anima_lora_name,
                 payload.anima_negative_lora, payload.trigger, payload.strength,
                 payload.anima_strength, payload.anima_negative_strength, payload.positive,
                 payload.negative, now, now),
            )
            row = self._row(connection, user_id, preset_id)
        if payload.pose3d_body is not None:
            self._set_body(user_id, preset_id, payload.pose3d_body)
        return self._view(row, payload.pose3d_body)

    def update(self, user_id: str, preset_id: str,
               payload: ComfyCharacterPresetCreate) -> ComfyCharacterPresetView:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, preset_id)
            self._name_taken(connection, user_id, payload.name, preset_id)
            connection.execute(
                "UPDATE comfy_character_presets SET name = ?, lora_name = ?, "
                "anima_lora_name = ?, anima_negative_lora = ?, trigger = ?, strength = ?, "
                "anima_strength = ?, anima_negative_strength = ?, positive = ?, negative = ?, "
                "updated_at = ? WHERE id = ? AND user_id = ?",
                (payload.name, payload.lora_name, payload.anima_lora_name,
                 payload.anima_negative_lora, payload.trigger, payload.strength,
                 payload.anima_strength, payload.anima_negative_strength, payload.positive,
                 payload.negative, int(time.time()), preset_id, user_id),
            )
            row = self._row(connection, user_id, preset_id)
        if "pose3d_body" in payload.model_fields_set:
            self._set_body(user_id, preset_id, payload.pose3d_body)
            body = payload.pose3d_body
        else:
            with self._body_lock:
                body = self._read_bodies(user_id).get(preset_id)
        return self._view(row, body)

    def delete(self, user_id: str, preset_id: str) -> None:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, preset_id)
            connection.execute("DELETE FROM comfy_character_presets WHERE id = ? AND user_id = ?",
                               (preset_id, user_id))
        self._set_body(user_id, preset_id, None)


# Pose presets ---------------------------------------------------------------------------
class ComfyPoseFigure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    joints: list[Joint] = Field(min_length=JOINTS, max_length=JOINTS)
    region: ComfySceneRegion | None = None
    action: str = Field("", max_length=2000)

    @field_validator("joints")
    @classmethod
    def check_joints(cls, value: list[Joint]) -> list[Joint]:
        return validate_joints(value)

    @field_validator("action")
    @classmethod
    def check_action(cls, value: str) -> str:
        return _clean_text(value)


class ComfyPosePresetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    aspect_w: int = Field(ge=1, le=16384)
    aspect_h: int = Field(ge=1, le=16384)
    line_width: float | None = Field(None, ge=0.001, le=0.05)
    base_prompt: str = Field("", max_length=MAX_TEXT)
    figures: list[ComfyPoseFigure] = Field(min_length=1, max_length=MAX_FIGURES)

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return _name(value)

    @field_validator("base_prompt")
    @classmethod
    def check_text(cls, value: str) -> str:
        return _clean_text(value)


class ComfyPosePresetView(ComfyPosePresetCreate):
    id: str
    key: str | None
    builtin: bool
    created_at: int
    updated_at: int


class ComfyPosePresetList(BaseModel):
    items: list[ComfyPosePresetView]


@cache
def builtin_poses() -> tuple[ComfyPosePresetView, ...]:
    raw: list[dict[str, Any]] = json.loads(
        files("novelai_api").joinpath("comfy", "builtin_poses.json").read_text())
    return tuple(ComfyPosePresetView(
        id=str(uuid.uuid5(BUILTIN_NAMESPACE, item["key"])), key=item["key"], builtin=True,
        name=item["name"], aspect_w=item["w"], aspect_h=item["h"],
        line_width=item["line_width"], base_prompt=item["base_prompt"],
        figures=[ComfyPoseFigure(**figure) for figure in item["figures"]],
        created_at=0, updated_at=0,
    ) for item in raw)


class PosePresetStore:
    def __init__(self, database: Database):
        self._database = database

    @staticmethod
    def _view(row) -> ComfyPosePresetView:
        return ComfyPosePresetView(
            id=row["id"], key=None, builtin=False, name=row["name"], aspect_w=row["aspect_w"],
            aspect_h=row["aspect_h"], line_width=row["line_width"],
            base_prompt=row["base_prompt"],
            figures=[ComfyPoseFigure(**figure) for figure in json.loads(row["figures_json"])],
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    @staticmethod
    def _builtin(preset_id: str) -> ComfyPosePresetView | None:
        return next((item for item in builtin_poses() if item.id == preset_id), None)

    def _row(self, connection, user_id: str, preset_id: str):
        if self._builtin(preset_id) is not None:
            raise ComfyFailure(409, "comfy_pose_builtin", "Built-in poses are read-only")
        row = connection.execute(
            "SELECT * FROM comfy_pose_presets WHERE id = ? AND user_id = ?", (preset_id, user_id),
        ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_pose_not_found", "Pose preset not found")
        return row

    def list(self, user_id: str) -> list[ComfyPosePresetView]:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM comfy_pose_presets WHERE user_id = ? ORDER BY created_at, rowid",
                (user_id,),
            ).fetchall()
        return [*builtin_poses(), *(self._view(row) for row in rows)]

    def get(self, user_id: str, preset_id: str) -> ComfyPosePresetView:
        builtin = self._builtin(preset_id)
        if builtin is not None:
            return builtin
        with self._database.connect() as connection:
            return self._view(self._row(connection, user_id, preset_id))

    @staticmethod
    def _figures(payload: ComfyPosePresetCreate) -> str:
        return json.dumps([figure.model_dump(mode="json") for figure in payload.figures],
                          ensure_ascii=False, allow_nan=False)

    def _name_taken(self, connection, user_id: str, name: str, exclude: str = "") -> None:
        if connection.execute(
            "SELECT 1 FROM comfy_pose_presets WHERE user_id = ? AND name = ? AND id != ?",
            (user_id, name, exclude),
        ).fetchone():
            raise ComfyFailure(409, "comfy_pose_name_taken", "Pose name already used")

    def create(self, user_id: str, payload: ComfyPosePresetCreate) -> ComfyPosePresetView:
        now = int(time.time())
        preset_id = str(uuid.uuid4())
        with self._database.connect(write=True) as connection:
            self._name_taken(connection, user_id, payload.name)
            if connection.execute("SELECT COUNT(*) FROM comfy_pose_presets WHERE user_id = ?",
                                  (user_id,)).fetchone()[0] >= MAX_PRESETS:
                raise ComfyFailure(409, "comfy_preset_limit", "Too many presets")
            connection.execute(
                "INSERT INTO comfy_pose_presets (id, user_id, name, aspect_w, aspect_h, "
                "line_width, base_prompt, figures_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (preset_id, user_id, payload.name, payload.aspect_w, payload.aspect_h,
                 payload.line_width, payload.base_prompt, self._figures(payload), now, now),
            )
            return self._view(self._row(connection, user_id, preset_id))

    def update(self, user_id: str, preset_id: str,
               payload: ComfyPosePresetCreate) -> ComfyPosePresetView:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, preset_id)
            self._name_taken(connection, user_id, payload.name, preset_id)
            connection.execute(
                "UPDATE comfy_pose_presets SET name = ?, aspect_w = ?, aspect_h = ?, "
                "line_width = ?, base_prompt = ?, figures_json = ?, updated_at = ? "
                "WHERE id = ? AND user_id = ?",
                (payload.name, payload.aspect_w, payload.aspect_h, payload.line_width,
                 payload.base_prompt, self._figures(payload), int(time.time()), preset_id,
                 user_id),
            )
            return self._view(self._row(connection, user_id, preset_id))

    def delete(self, user_id: str, preset_id: str) -> None:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, preset_id)
            connection.execute("DELETE FROM comfy_pose_presets WHERE id = ? AND user_id = ?",
                               (preset_id, user_id))

