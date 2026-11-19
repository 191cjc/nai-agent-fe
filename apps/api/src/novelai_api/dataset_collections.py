"""Owner-named collections (合集) of saved training sets reviewed as one view.

A collection stores only experiment ids, their order and a display name. Review
marks (discards, mirrors, purges, caption overrides) remain keyed by job/image, so
reviewing inside a collection writes exactly what the source set would write and
source sets are never changed by collection edits.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from collections.abc import Sequence
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field

from .dataset_recipe_snapshots import DatasetRecipeSnapshot
from .db import Database
from .generations import (
    EXPERIMENT_ROWS,
    EXPERIMENT_SUMMARY,
    ExperimentName,
    ExperimentSummary,
    GenerationView,
    HistoryItem,
    JobStore,
)

MAX_COLLECTION_MEMBERS = 100


def _required_name(value: str | None) -> str:
    if value is None:
        raise ValueError("Name is required")
    return value


CollectionName = Annotated[ExperimentName, AfterValidator(_required_name)]


class CollectionMember(BaseModel):
    id: str
    name: str | None = None


class CollectionSummary(ExperimentSummary):
    kind: Literal["style", "dataset"] = "dataset"
    # Ordered member set ids; members whose set no longer exists are omitted.
    members: list[CollectionMember] = Field(default_factory=list)


class CollectionDetail(BaseModel):
    """Same shape as ``ExperimentDetail`` so review clients page it identically."""

    summary: CollectionSummary
    items: list[GenerationView]
    next_offset: int | None
    recipe_snapshots: list[DatasetRecipeSnapshot] = Field(
        default_factory=list, exclude_if=lambda value: not value,
    )


class CollectionPage(BaseModel):
    items: list[CollectionSummary]


class CollectionCreate(BaseModel):
    name: CollectionName = Field(max_length=400)
    experiment_ids: list[UUID] = Field(min_length=1, max_length=MAX_COLLECTION_MEMBERS)


class CollectionUpdate(BaseModel):
    name: CollectionName | None = Field(default=None, max_length=400)
    # Full ordered replacement of the member list when present.
    experiment_ids: list[UUID] | None = Field(
        default=None, min_length=1, max_length=MAX_COLLECTION_MEMBERS,
    )


class InvalidMembers(Exception):
    """A requested member is duplicated, unknown, foreign or not a training set."""

    def __init__(self, experiment_id: str, reason: str):
        super().__init__(experiment_id)
        self.experiment_id = experiment_id
        self.reason = reason


def _chunks(values: Sequence[str], size: int = 500):
    for start in range(0, len(values), size):
        yield list(values[start:start + size])


class CollectionStore:
    def __init__(self, database: Database, jobs: JobStore):
        self.database = database
        self.jobs = jobs

    # -- writes -----------------------------------------------------------------

    def create(self, user_id: str, name: str, experiment_ids: Sequence[str]) -> CollectionSummary:
        collection_id = str(uuid.uuid4())
        now = int(time.time())
        with self.database.connect(write=True) as connection:
            self._validate_members(connection, user_id, experiment_ids)
            connection.execute(
                "INSERT INTO dataset_collections (id, user_id, name, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)", (collection_id, user_id, name, now, now),
            )
            self._write_members(connection, user_id, collection_id, experiment_ids)
        summary = self.get(user_id, collection_id)
        assert summary is not None
        return summary

    def update(
        self, user_id: str, collection_id: str, *, name: str | None,
        experiment_ids: Sequence[str] | None,
    ) -> CollectionSummary | None:
        with self.database.connect(write=True) as connection:
            if not self._owned(connection, user_id, collection_id):
                return None
            if experiment_ids is not None:
                self._validate_members(connection, user_id, experiment_ids)
                connection.execute(
                    "DELETE FROM dataset_collection_members WHERE collection_id = ?",
                    (collection_id,),
                )
                self._write_members(connection, user_id, collection_id, experiment_ids)
            connection.execute(
                "UPDATE dataset_collections SET name = COALESCE(?, name), updated_at = ? "
                "WHERE id = ? AND user_id = ?",
                (name, int(time.time()), collection_id, user_id),
            )
        return self.get(user_id, collection_id)

    def delete(self, user_id: str, collection_id: str) -> bool:
        """Remove only the grouping; sets, jobs and images are untouched."""
        with self.database.connect(write=True) as connection:
            return connection.execute(
                "DELETE FROM dataset_collections WHERE id = ? AND user_id = ?",
                (collection_id, user_id),
            ).rowcount > 0

    @staticmethod
    def _owned(connection: sqlite3.Connection, user_id: str, collection_id: str) -> bool:
        return connection.execute(
            "SELECT 1 FROM dataset_collections WHERE id = ? AND user_id = ?",
            (collection_id, user_id),
        ).fetchone() is not None

    @staticmethod
    def _write_members(
        connection: sqlite3.Connection, user_id: str, collection_id: str,
        experiment_ids: Sequence[str],
    ) -> None:
        connection.executemany(
            "INSERT INTO dataset_collection_members "
            "(collection_id, user_id, experiment_id, position) VALUES (?, ?, ?, ?)",
            [(collection_id, user_id, experiment_id, position)
             for position, experiment_id in enumerate(experiment_ids)],
        )

    @staticmethod
    def _validate_members(
        connection: sqlite3.Connection, user_id: str, experiment_ids: Sequence[str],
    ) -> None:
        if not 1 <= len(experiment_ids) <= MAX_COLLECTION_MEMBERS:
            raise InvalidMembers("", "count")
        seen: set[str] = set()
        for experiment_id in experiment_ids:
            if experiment_id in seen:
                raise InvalidMembers(experiment_id, "duplicate")
            seen.add(experiment_id)
            # Identity/kind metadata only; never materialize stored requests.
            run = connection.execute(
                "SELECT json_extract(definition_json, '$.kind') AS kind "
                "FROM style_experiment_runs WHERE user_id = ? AND id = ?",
                (user_id, experiment_id),
            ).fetchone()
            groups = connection.execute(
                "SELECT DISTINCT kind FROM experiment_membership "
                "WHERE user_id = ? AND experiment_id = ?",
                (user_id, experiment_id),
            ).fetchall()
            if run is None and not groups:
                raise InvalidMembers(experiment_id, "unknown")
            if (run is not None and run["kind"] != "dataset") or any(
                group["kind"] != "dataset" for group in groups
            ):
                raise InvalidMembers(experiment_id, "not_dataset")

    # -- reads ------------------------------------------------------------------

    def members(self, user_id: str, collection_id: str) -> list[str] | None:
        with self.database.connect() as connection:
            if not self._owned(connection, user_id, collection_id):
                return None
            return [row["experiment_id"] for row in connection.execute(
                "SELECT experiment_id FROM dataset_collection_members "
                "WHERE collection_id = ? AND user_id = ? ORDER BY position",
                (collection_id, user_id),
            ).fetchall()]

    def list(self, user_id: str) -> CollectionPage:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM dataset_collections WHERE user_id = ? "
                "ORDER BY created_at DESC, id DESC", (user_id,),
            ).fetchall()
            return CollectionPage(items=self._summaries(connection, user_id, rows))

    def get(self, user_id: str, collection_id: str) -> CollectionSummary | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM dataset_collections WHERE id = ? AND user_id = ?",
                (collection_id, user_id),
            ).fetchone()
            if row is None:
                return None
            return self._summaries(connection, user_id, [row])[0]

    def page(
        self, user_id: str, collection_id: str, *, limit: int, offset: int,
    ) -> tuple[CollectionSummary, list[HistoryItem], int | None] | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM dataset_collections WHERE id = ? AND user_id = ?",
                (collection_id, user_id),
            ).fetchone()
            if row is None:
                return None
            summary = self._summaries(connection, user_id, [row])[0]
            rows = connection.execute(
                EXPERIMENT_ROWS + "SELECT experiment_rows.* FROM experiment_rows "
                "JOIN dataset_collection_members AS cm ON cm.user_id = experiment_rows.user_id "
                "AND cm.experiment_id = experiment_rows.experiment_id "
                "WHERE cm.collection_id = ? "
                # Member order, then each set's own group order (re-runs follow their group).
                "ORDER BY cm.position, length(experiment_rows.ordinal), experiment_rows.ordinal, "
                "experiment_rows.row_order LIMIT ? OFFSET ?",
                (user_id, collection_id, limit + 1, offset),
            ).fetchall()
        return (
            summary,
            [JobStore._item(item) for item in rows[:limit]],
            offset + limit if len(rows) > limit else None,
        )

    def recipe_snapshots(
        self, user_id: str, experiment_ids: Sequence[str],
    ) -> list[DatasetRecipeSnapshot]:
        snapshots: dict[str, DatasetRecipeSnapshot] = {}
        for experiment_id in experiment_ids:
            for snapshot in self.jobs.recipe_snapshots(user_id, experiment_id):
                snapshots.setdefault(snapshot.id, snapshot)
        return list(snapshots.values())

    def _summaries(
        self, connection: sqlite3.Connection, user_id: str, collections: Sequence[sqlite3.Row],
    ) -> list[CollectionSummary]:
        if not collections:
            return []
        ids = [row["id"] for row in collections]
        members: dict[str, list[str]] = {collection_id: [] for collection_id in ids}
        for chunk in _chunks(ids):
            for row in connection.execute(
                "SELECT collection_id, experiment_id FROM dataset_collection_members "
                f"WHERE user_id = ? AND collection_id IN ({','.join('?' * len(chunk))}) "
                "ORDER BY collection_id, position", (user_id, *chunk),
            ).fetchall():
                members[row["collection_id"]].append(row["experiment_id"])
        experiment_ids = sorted({value for values in members.values() for value in values})
        sets: dict[str, ExperimentSummary] = {}
        for chunk in _chunks(experiment_ids):
            for row in connection.execute(
                EXPERIMENT_ROWS + EXPERIMENT_SUMMARY
                + f" WHERE experiment_id IN ({','.join('?' * len(chunk))})"
                " GROUP BY experiment_id, total",
                (user_id, *chunk),
            ).fetchall():
                summary = ExperimentSummary(**dict(row))
                previous = sets.get(summary.id)
                # A set has one total; if legacy data split it, add the parts.
                sets[summary.id] = summary if previous is None else previous.model_copy(update={
                    "group_count": previous.group_count + summary.group_count,
                    "member_count": previous.member_count + summary.member_count,
                    "completed_count": previous.completed_count + summary.completed_count,
                    "image_count": previous.image_count + summary.image_count,
                    "cover_job_id": previous.cover_job_id or summary.cover_job_id,
                })
        # Sets with a run but no groups yet still have a name and stay listed.
        names: dict[str, str] = {}
        for chunk in _chunks(experiment_ids):
            names.update((row["run_id"], row["name"]) for row in connection.execute(
                "SELECT run_id, name FROM experiment_names "
                f"WHERE user_id = ? AND run_id IN ({','.join('?' * len(chunk))})",
                (user_id, *chunk),
            ).fetchall())
        result = []
        for row in collections:
            parts = [sets[value] for value in members[row["id"]] if value in sets]
            types = {part.dataset_type for part in parts}
            group_count = sum(part.group_count for part in parts)
            result.append(CollectionSummary(
                id=row["id"], kind="dataset", name=row["name"],
                total=str(sum(int(part.total) if part.total.isdigit() else part.group_count
                              for part in parts)),
                group_count=group_count,
                member_count=sum(part.member_count for part in parts),
                completed_count=sum(part.completed_count for part in parts),
                image_count=sum(part.image_count for part in parts),
                created_at=row["created_at"], updated_at=row["updated_at"],
                dataset_type=types.pop() if len(types) == 1 else None,
                cover_job_id=next((part.cover_job_id for part in parts if part.cover_job_id), None),
                members=[CollectionMember(id=value, name=names.get(value))
                         for value in members[row["id"]]],
            ))
        covers = [summary.cover_job_id for summary in result if summary.cover_job_id]
        marks = self.jobs.mirrored(user_id, covers) if covers else {}
        return [summary.model_copy(update={
            "cover_mirrored": 0 in marks.get(summary.cover_job_id or "", []),
        }) for summary in result]
