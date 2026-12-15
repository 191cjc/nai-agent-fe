"""Site-wide shared custom tag translation glossary (display-only)."""

import re
import time
from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .db import Database

MAX_GLOSSARY_ENTRIES = 10_000
MAX_IMPORT_ENTRIES = 5_000
MAX_TAG_LENGTH = 300
MAX_ZH_LENGTH = 100

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_ESCAPED_BRACKET = re.compile(r"\\([()\[\]{}])")
_WHITESPACE = re.compile(r"\s+")


class GlossaryLimitExceeded(Exception):
    """Raised when saving or importing would push the shared glossary over its cap."""


def normalize_glossary_tag(raw: str) -> str:
    """Normalize a tag to match the built-in prompt-zh dictionary key format."""
    text = _ESCAPED_BRACKET.sub(r"\1", raw.strip()).replace("_", " ")
    return _WHITESPACE.sub(" ", text).strip().lower()


def clean_glossary_tag(raw: str) -> str:
    """Validate and normalize one glossary tag key."""
    if _CONTROL_CHARS.search(raw):
        raise ValueError("Tag must not contain control characters")
    tag = normalize_glossary_tag(raw)
    if not 1 <= len(tag) <= MAX_TAG_LENGTH:
        raise ValueError(f"Tag must be 1-{MAX_TAG_LENGTH} characters after normalization")
    return tag


def clean_glossary_zh(raw: str) -> str:
    """Validate and trim one Chinese gloss."""
    if _CONTROL_CHARS.search(raw):
        raise ValueError("Translation must not contain control characters")
    zh = raw.strip()
    if not 1 <= len(zh) <= MAX_ZH_LENGTH:
        raise ValueError(f"Translation must be 1-{MAX_ZH_LENGTH} characters")
    return zh


class GlossaryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tag: str
    zh: str
    updated_at: int


class GlossarySnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[GlossaryEntry]
    count: int
    limit: int


class GlossaryEntryUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tag: str = Field(max_length=600)
    zh: str = Field(max_length=200)

    @field_validator("tag")
    @classmethod
    def check_tag(cls, value: str) -> str:
        return clean_glossary_tag(value)

    @field_validator("zh")
    @classmethod
    def check_zh(cls, value: str) -> str:
        return clean_glossary_zh(value)


GlossaryImportMode = Literal["merge", "skip_existing"]


class GlossaryImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[GlossaryEntryUpsert] = Field(min_length=1, max_length=MAX_IMPORT_ENTRIES)
    mode: GlossaryImportMode = "merge"


class GlossaryImportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    added: int
    updated: int
    skipped: int
    count: int
    entries: list[GlossaryEntry]


def _select_entries(connection: Any) -> list[GlossaryEntry]:
    rows = connection.execute(
        "SELECT tag, zh, updated_at FROM tag_glossary ORDER BY updated_at DESC, tag ASC"
    ).fetchall()
    return [
        GlossaryEntry(tag=row["tag"], zh=row["zh"], updated_at=row["updated_at"])
        for row in rows
    ]


class TagGlossaryStore:
    """SQLite-backed shared glossary shared across all authenticated workspace users."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def list(self) -> GlossarySnapshot:
        with self.database.connect() as connection:
            entries = _select_entries(connection)
        return GlossarySnapshot(entries=entries, count=len(entries), limit=MAX_GLOSSARY_ENTRIES)

    def upsert(self, user_id: str, tag: str, zh: str) -> GlossaryEntry:
        clean_tag = clean_glossary_tag(tag)
        clean_zh = clean_glossary_zh(zh)
        now = int(time.time())
        with self.database.connect(write=True) as connection:
            exists = connection.execute(
                "SELECT 1 FROM tag_glossary WHERE tag = ?", (clean_tag,)
            ).fetchone()
            if exists is None:
                total = connection.execute("SELECT COUNT(*) FROM tag_glossary").fetchone()[0]
                if total >= MAX_GLOSSARY_ENTRIES:
                    raise GlossaryLimitExceeded
            connection.execute(
                """
                INSERT INTO tag_glossary (tag, zh, updated_by, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(tag) DO UPDATE SET
                    zh = excluded.zh,
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (clean_tag, clean_zh, user_id, now),
            )
        return GlossaryEntry(tag=clean_tag, zh=clean_zh, updated_at=now)

    def delete(self, tag: str) -> bool:
        clean_tag = clean_glossary_tag(tag)
        with self.database.connect(write=True) as connection:
            cursor = connection.execute("DELETE FROM tag_glossary WHERE tag = ?", (clean_tag,))
            return cursor.rowcount > 0

    def import_entries(
        self,
        user_id: str,
        items: list[GlossaryEntryUpsert],
        mode: GlossaryImportMode,
    ) -> GlossaryImportResult:
        deduped: dict[str, str] = {}
        duplicate_skips = 0
        for item in items:
            if item.tag in deduped:
                duplicate_skips += 1
                if mode == "skip_existing":
                    continue
            deduped[item.tag] = item.zh

        now = int(time.time())
        with self.database.connect(write=True) as connection:
            existing = {
                row["tag"]: row["zh"]
                for row in connection.execute("SELECT tag, zh FROM tag_glossary").fetchall()
            }
            new_rows: list[tuple[str, str, str, int]] = []
            update_rows: list[tuple[str, str, int, str]] = []
            skipped = duplicate_skips
            for tag, zh in deduped.items():
                current = existing.get(tag)
                if current is None:
                    new_rows.append((tag, zh, user_id, now))
                elif mode == "skip_existing" or current == zh:
                    skipped += 1
                else:
                    update_rows.append((zh, user_id, now, tag))
            if len(existing) + len(new_rows) > MAX_GLOSSARY_ENTRIES:
                raise GlossaryLimitExceeded
            if new_rows:
                connection.executemany(
                    "INSERT INTO tag_glossary (tag, zh, updated_by, updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    new_rows,
                )
            if update_rows:
                connection.executemany(
                    "UPDATE tag_glossary SET zh = ?, updated_by = ?, updated_at = ? WHERE tag = ?",
                    update_rows,
                )
            entries = _select_entries(connection)
        return GlossaryImportResult(
            added=len(new_rows),
            updated=len(update_rows),
            skipped=skipped,
            count=len(entries),
            entries=entries,
        )


def register_glossary_routes(
    app: FastAPI,
    store: TagGlossaryStore,
    *,
    require_user: Callable[..., Any],
    error_model: type[BaseModel],
    error: Callable[..., Any],
) -> None:
    read_errors = {code: {"model": error_model} for code in (401, 422, 503)}
    write_errors = {code: {"model": error_model} for code in (401, 403, 409, 422, 503)}

    @app.get(
        "/api/glossary",
        response_model=GlossarySnapshot,
        responses=read_errors,
    )
    def glossary_list(_user: Annotated[Any, Depends(require_user)]):
        return store.list()

    @app.put(
        "/api/glossary/entries",
        response_model=GlossaryEntry,
        responses=write_errors,
    )
    def glossary_upsert(
        payload: GlossaryEntryUpsert,
        user: Annotated[Any, Depends(require_user)],
    ):
        try:
            return store.upsert(user.id, payload.tag, payload.zh)
        except GlossaryLimitExceeded:
            return error(
                409,
                "glossary_full",
                f"Shared glossary holds at most {MAX_GLOSSARY_ENTRIES} entries",
            )

    @app.delete(
        "/api/glossary/entries",
        status_code=204,
        responses={code: {"model": error_model} for code in (401, 403, 404, 422, 503)},
    )
    def glossary_delete(
        _user: Annotated[Any, Depends(require_user)],
        tag: str = Query(min_length=1, max_length=600),
    ):
        try:
            deleted = store.delete(tag)
        except ValueError as exc:
            return error(422, "glossary_invalid", str(exc)[:500])
        if not deleted:
            return error(404, "not_found", "Glossary entry not found")
        return Response(status_code=204)

    @app.post(
        "/api/glossary/import",
        response_model=GlossaryImportResult,
        responses=write_errors,
    )
    def glossary_import(
        payload: GlossaryImportRequest,
        user: Annotated[Any, Depends(require_user)],
    ):
        try:
            return store.import_entries(user.id, payload.entries, payload.mode)
        except GlossaryLimitExceeded:
            return error(
                409,
                "glossary_full",
                f"Shared glossary holds at most {MAX_GLOSSARY_ENTRIES} entries",
            )
