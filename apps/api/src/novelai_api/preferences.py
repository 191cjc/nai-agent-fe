"""Durable owner-scoped UI preference IDs stored privately beside SQLite.

Stores only opaque selection IDs (never prompts, credentials, or comic lettering text)
so a single user switching across devices (e.g. desktop and iPad) keeps their last
recipe and fallback ComfyUI server choice without requiring a schema migration.
"""

from __future__ import annotations

import os
import stat
import threading
import unicodedata
import uuid
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

PREFERENCES_DIRECTORY = "user-preferences"
_MAX_ID_LENGTH = 80
_MAX_FILE_BYTES = 16 * 1024
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class PreferencesStorageError(OSError):
    """Raised when the private user-preferences sidecar cannot be read or written."""


def _validate_id(value: str | None) -> str | None:
    if value is None:
        return None
    if (
        not value
        or len(value) > _MAX_ID_LENGTH
        or any(ch.isspace() or unicodedata.category(ch) in {"Cc", "Cf"} for ch in value)
    ):
        raise ValueError(
            f"Preference identifier must be 1–{_MAX_ID_LENGTH} non-whitespace characters"
        )
    return value


class UserPreferences(BaseModel):
    last_recipe_novelai: str | None = None
    last_recipe_comfy: str | None = None
    last_comfy_server_id: str | None = None

    @field_validator("last_recipe_novelai", "last_recipe_comfy", "last_comfy_server_id")
    @classmethod
    def _check_id(cls, value: str | None) -> str | None:
        return _validate_id(value)


class UserPreferencesUpdate(UserPreferences):
    model_config = ConfigDict(extra="forbid")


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


class UserPreferencesStore:
    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.Lock()

    def _path(self, user_id: str, *, create: bool) -> Path:
        uuid.UUID(user_id)
        if create:
            self.root.mkdir(mode=0o700, exist_ok=True)
        return self.root / f"{user_id}.json"

    def _read(self, user_id: str) -> UserPreferences:
        path = self._path(user_id, create=False)
        try:
            descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW)
        except FileNotFoundError:
            return UserPreferences()
        except OSError as exception:
            raise PreferencesStorageError("Preferences storage unavailable") from exception
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                return UserPreferences()
            raw = os.read(descriptor, _MAX_FILE_BYTES)
        finally:
            os.close(descriptor)
        try:
            return UserPreferences.model_validate_json(raw)
        except ValueError:
            return UserPreferences()

    def get(self, user_id: str) -> UserPreferences:
        with self._lock:
            return self._read(user_id)

    def update(self, user_id: str, patch: UserPreferencesUpdate) -> UserPreferences:
        with self._lock:
            current = self._read(user_id)
            updates = {field: getattr(patch, field) for field in patch.model_fields_set}
            merged = current.model_copy(update=updates)
            try:
                path = self._path(user_id, create=True)
                _write_atomic(path, merged.model_dump_json().encode("utf-8"))
            except OSError as exception:
                raise PreferencesStorageError("Could not save preferences") from exception
            return merged
