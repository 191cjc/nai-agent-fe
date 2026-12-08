"""Owner review of imported training-set change requests (schema 28).

An offline scorer/tagger proposes changes to owned training-set images: discard,
add/remove training words, or mirror. Importing stores the proposals only; nothing
changes until the owner accepts an item. Accepting reuses the existing reversible
marks (``discarded_images``, ``mirrored_images``) and per-image training-word edits
(``image_caption_tags``); undo/reject restores the previous state.

Every decision runs in one short write transaction, serialized with purge intent:
an image whose permanent cleanup has started cannot be changed and reports a
per-item failure without affecting the other items.

Schema 29 adds tag filters: accepting a tag item drops tags matching the owner's global
filter or the request's own list and records the tags actually applied on the item.
"""

import json
import sqlite3
import time
import unicodedata
import uuid
from collections.abc import Callable, Sequence
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import Depends, Query, Response
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, Field, model_validator

from .db import Database
from .tag_filter import MAX_PATTERNS, clean_pattern, clean_patterns, compile_filter

MAX_REQUEST_ITEMS = 20_000
MAX_ITEM_TAGS = 64
MAX_TAG_LENGTH = 100
MAX_SCORES = 32
MAX_THRESHOLDS = 64
MAX_SCORE_KEYS = 100
MAX_DECISION_ITEMS = 1_000
MAX_REPORTED_ITEMS = 100

Action = Literal["discard", "add_tags", "remove_tags", "mirror"]
Status = Literal["pending", "accepted", "rejected"]
Decision = Literal["accept", "reject", "undo"]
TAG_ACTIONS = ("add_tags", "remove_tags")
TARGET_STATUS: dict[str, str] = {"accept": "accepted", "reject": "rejected", "undo": "pending"}


def _plain(value: str, *, limit: int, what: str, required: bool = True) -> str:
    text = " ".join(value.split())
    if any(unicodedata.category(char) in ("Cc", "Cf", "Cs", "Co", "Cn") for char in text):
        raise ValueError(f"{what} contains control characters")
    if len(text) > limit:
        raise ValueError(f"{what} is longer than {limit} characters")
    if required and not text:
        raise ValueError(f"{what} is required")
    return text


def _tag(value: str) -> str:
    text = _plain(value, limit=MAX_TAG_LENGTH, what="Tag")
    if "," in text or "，" in text:
        raise ValueError("A tag cannot contain commas")
    return text


def _score_key(value: str) -> str:
    return _plain(value, limit=64, what="Score name")


def _reason(value: str | None) -> str | None:
    if value is None:
        return None
    return _plain(value, limit=64, what="Reason", required=False) or None


Tag = Annotated[str, AfterValidator(_tag)]
ScoreKey = Annotated[str, AfterValidator(_score_key)]
Score = Annotated[float, Field(allow_inf_nan=False)]


def _bounded_scores(limit: int):
    def check(value: dict[str, float]) -> dict[str, float]:
        if len(value) > limit:
            raise ValueError(f"At most {limit} numbers are allowed")
        return value

    return AfterValidator(check)


class ReviewItemInput(BaseModel):
    job_id: UUID
    image_index: int = Field(ge=0, le=7)
    action: Action
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_ITEM_TAGS)
    scores: Annotated[dict[ScoreKey, Score], _bounded_scores(MAX_SCORES)] = Field(
        default_factory=dict,
    )
    reason: Annotated[str | None, AfterValidator(_reason)] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _tags_match_action(self) -> Self:
        # Exact duplicates inside one item carry no meaning; keep the first spelling.
        self.tags = list(dict.fromkeys(self.tags))
        if self.action in TAG_ACTIONS and not self.tags:
            raise ValueError("Tag actions need at least one tag")
        if self.action not in TAG_ACTIONS and self.tags:
            raise ValueError("Only tag actions carry tags")
        return self


class ReviewRequestCreate(BaseModel):
    version: Literal[1]
    title: Annotated[str, AfterValidator(
        lambda value: _plain(value, limit=200, what="Title"),
    )] = Field(max_length=1000)
    source: Annotated[str, AfterValidator(
        lambda value: _plain(value, limit=200, what="Source", required=False),
    )] = Field(default="", max_length=1000)
    thresholds: Annotated[dict[ScoreKey, Score], _bounded_scores(MAX_THRESHOLDS)] = Field(
        default_factory=dict,
    )
    items: list[ReviewItemInput] = Field(min_length=1, max_length=MAX_REQUEST_ITEMS)


class TagFilterUpdate(BaseModel):
    # Whole-tag patterns; ``*`` is the only wildcard. Validated and deduplicated.
    patterns: Annotated[
        list[Annotated[str, Field(max_length=1000), AfterValidator(clean_pattern)]],
        AfterValidator(clean_patterns),
    ] = Field(max_length=MAX_PATTERNS * 4)


class TagFilter(BaseModel):
    patterns: list[str]
    updated_at: int | None


class ReviewRequestSummary(BaseModel):
    id: str
    title: str
    source: str
    thresholds: dict[str, float]
    # Score names present in the items (first MAX_SCORE_KEYS, sorted), for sorting.
    score_keys: list[str]
    # This request's additions to the owner's global tag filter.
    tag_filter: list[str]
    created_at: int
    item_count: int
    pending_count: int
    accepted_count: int
    rejected_count: int
    action_counts: dict[str, int]


class ReviewRequestPage(BaseModel):
    items: list[ReviewRequestSummary]
    next_offset: int | None


class ReviewItem(BaseModel):
    item_no: int
    job_id: str
    image_index: int
    action: Action
    tags: list[str]
    scores: dict[str, float]
    reason: str | None
    status: Status
    decided_at: int | None
    # Accepted tag items: the tags actually applied (item tags minus filtered); else null.
    applied_tags: list[str] | None
    # Original result route of the target image (thumbnail: append ``/thumbnail``).
    image_url: str
    experiment_id: str | None
    ordinal: str | None
    # Current image state, independent of this item's decision.
    discarded: bool
    mirrored: bool
    purged: bool


class ReviewItemPage(BaseModel):
    items: list[ReviewItem]
    total: int
    next_offset: int | None


class DecisionFilter(BaseModel):
    action: Action | None = None
    status: Status | None = None


class DecisionRequest(BaseModel):
    decision: Decision
    item_nos: list[Annotated[int, Field(ge=1, le=MAX_REQUEST_ITEMS)]] | None = Field(
        default=None, min_length=1, max_length=MAX_DECISION_ITEMS,
    )
    filter: DecisionFilter | None = None

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.item_nos is None) == (self.filter is None):
            raise ValueError("Give either item_nos or filter")
        return self


class ItemFailure(BaseModel):
    item_no: int
    code: str


class ItemState(BaseModel):
    item_no: int
    status: Status
    decided_at: int | None


class DecisionResult(BaseModel):
    accepted: int = 0
    rejected: int = 0
    reset: int = 0
    unchanged: int = 0
    failed: int = 0
    # Tags dropped by the tag filter across the items accepted by this call, and how many
    # of those items had every tag filtered (accepted, but they change nothing).
    filtered_tags: int = 0
    fully_filtered: int = 0
    # First failures (image_purged / not_found), at most MAX_REPORTED_ITEMS.
    failures: list[ItemFailure] = Field(default_factory=list)
    # item_nos decisions only: the resulting state of each named item.
    items: list[ItemState] = Field(default_factory=list)


class InvalidReviewItems(Exception):
    """Some targets are unknown, foreign, unfinished, not training-set images or repeated."""

    def __init__(self, failures: list[tuple[int, str]]):
        super().__init__(f"{len(failures)} invalid items")
        self.failures = failures


class RequestHasAccepted(Exception):
    pass


def _chunks(values: Sequence[Any], size: int = 500):
    for start in range(0, len(values), size):
        yield list(values[start:start + size])


def _purged(connection: sqlite3.Connection, user_id: str, job_id: str, index: int) -> bool:
    return connection.execute(
        "SELECT 1 FROM purged_images WHERE user_id = ? AND job_id = ? AND image_index = ?",
        (user_id, job_id, index),
    ).fetchone() is not None


MARK_TABLES = {"discard": "discarded_images", "mirror": "mirrored_images"}


class DatasetReviewStore:
    def __init__(self, database: Database):
        self.database = database

    # -- import -----------------------------------------------------------------

    def create(self, user_id: str, payload: ReviewRequestCreate) -> ReviewRequestSummary:
        failures: list[tuple[int, str]] = []
        seen: set[tuple[str, int, str]] = set()
        for number, item in enumerate(payload.items, start=1):
            key = (str(item.job_id), item.image_index, item.action)
            if key in seen:
                failures.append((number, "duplicate"))
            seen.add(key)
        score_keys = sorted({key for item in payload.items for key in item.scores})
        request_id = str(uuid.uuid4())
        now = int(time.time())
        with self.database.connect(write=True) as connection:
            # Target checks and the insert share one transaction: a concurrently deleted
            # set cannot leave items pointing at a vanished or replaced job.
            jobs: dict[str, sqlite3.Row] = {}
            for chunk in _chunks(sorted({str(item.job_id) for item in payload.items})):
                for row in connection.execute(
                    "SELECT jobs.id, jobs.status, jobs.image_count, membership.kind "
                    "FROM generation_jobs AS jobs LEFT JOIN experiment_membership AS membership "
                    "ON membership.job_id = jobs.id AND membership.user_id = jobs.user_id "
                    f"WHERE jobs.user_id = ? AND jobs.id IN ({','.join('?' * len(chunk))})",
                    (user_id, *chunk),
                ).fetchall():
                    jobs[row["id"]] = row
            for number, item in enumerate(payload.items, start=1):
                row = jobs.get(str(item.job_id))
                # Missing, foreign, unfinished and out-of-range targets look identical.
                if (row is None or row["status"] != "succeeded"
                        or item.image_index >= row["image_count"]):
                    failures.append((number, "not_found"))
                elif row["kind"] != "dataset":
                    failures.append((number, "not_dataset"))
            if failures:
                raise InvalidReviewItems(sorted(failures))
            connection.execute(
                "INSERT INTO dataset_review_requests (id, user_id, title, source, "
                "thresholds_json, score_keys_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (request_id, user_id, payload.title, payload.source,
                 json.dumps(payload.thresholds, sort_keys=True),
                 json.dumps(score_keys[:MAX_SCORE_KEYS], ensure_ascii=False), now),
            )
            connection.executemany(
                "INSERT INTO dataset_review_items (request_id, item_no, user_id, job_id, "
                "image_index, action, tags_json, scores_json, reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(request_id, number, user_id, str(item.job_id), item.image_index, item.action,
                  json.dumps(item.tags, ensure_ascii=False),
                  json.dumps(item.scores, ensure_ascii=False), item.reason)
                 for number, item in enumerate(payload.items, start=1)],
            )
        summary = self.get(user_id, request_id)
        assert summary is not None
        return summary

    def delete(self, user_id: str, request_id: str) -> bool:
        """Remove an owner's request whose items were never accepted (effects stay exact)."""
        with self.database.connect(write=True) as connection:
            if connection.execute(
                "SELECT 1 FROM dataset_review_requests WHERE user_id = ? AND id = ?",
                (user_id, request_id),
            ).fetchone() is None:
                return False
            if connection.execute(
                "SELECT 1 FROM dataset_review_items WHERE request_id = ? AND status = 'accepted' "
                "LIMIT 1", (request_id,),
            ).fetchone() is not None:
                raise RequestHasAccepted()
            connection.execute(
                "DELETE FROM dataset_review_requests WHERE user_id = ? AND id = ?",
                (user_id, request_id),
            )
        return True

    # -- tag filters ------------------------------------------------------------

    def tag_filter(self, user_id: str) -> TagFilter:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT patterns_json, updated_at FROM review_tag_filters WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return TagFilter(patterns=[], updated_at=None)
        return TagFilter(patterns=json.loads(row["patterns_json"]), updated_at=row["updated_at"])

    def set_tag_filter(self, user_id: str, patterns: list[str]) -> TagFilter:
        """Replace the owner's global list; already accepted items keep what they applied."""
        now = int(time.time())
        with self.database.connect(write=True) as connection:
            connection.execute(
                "INSERT INTO review_tag_filters (user_id, patterns_json, updated_at) "
                "VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
                "patterns_json = excluded.patterns_json, updated_at = excluded.updated_at",
                (user_id, json.dumps(patterns, ensure_ascii=False), now),
            )
        return TagFilter(patterns=patterns, updated_at=now)

    def set_request_filter(
        self, user_id: str, request_id: str, patterns: list[str],
    ) -> ReviewRequestSummary | None:
        with self.database.connect(write=True) as connection:
            updated = connection.execute(
                "UPDATE dataset_review_requests SET tag_filter_json = ? "
                "WHERE user_id = ? AND id = ?",
                (json.dumps(patterns, ensure_ascii=False), user_id, request_id),
            ).rowcount
        return self.get(user_id, request_id) if updated else None

    # -- reads ------------------------------------------------------------------

    @staticmethod
    def _summaries(
        connection: sqlite3.Connection, rows: Sequence[sqlite3.Row],
    ) -> list[ReviewRequestSummary]:
        counts: dict[str, list[sqlite3.Row]] = {row["id"]: [] for row in rows}
        for chunk in _chunks([row["id"] for row in rows]):
            for count in connection.execute(
                "SELECT request_id, action, status, COUNT(*) AS n FROM dataset_review_items "
                f"WHERE request_id IN ({','.join('?' * len(chunk))}) "
                "GROUP BY request_id, action, status", chunk,
            ).fetchall():
                counts[count["request_id"]].append(count)
        summaries = []
        for row in rows:
            by_status = {"pending": 0, "accepted": 0, "rejected": 0}
            by_action: dict[str, int] = {}
            for count in counts[row["id"]]:
                by_status[count["status"]] += count["n"]
                by_action[count["action"]] = by_action.get(count["action"], 0) + count["n"]
            summaries.append(ReviewRequestSummary(
                id=row["id"], title=row["title"], source=row["source"],
                thresholds=json.loads(row["thresholds_json"]),
                score_keys=json.loads(row["score_keys_json"]),
                tag_filter=json.loads(row["tag_filter_json"]), created_at=row["created_at"],
                item_count=sum(by_status.values()), pending_count=by_status["pending"],
                accepted_count=by_status["accepted"], rejected_count=by_status["rejected"],
                action_counts=by_action,
            ))
        return summaries

    def list(self, user_id: str, *, limit: int, offset: int) -> ReviewRequestPage:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM dataset_review_requests WHERE user_id = ? "
                "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (user_id, limit + 1, offset),
            ).fetchall()
            summaries = self._summaries(connection, rows[:limit])
        return ReviewRequestPage(
            items=summaries, next_offset=offset + limit if len(rows) > limit else None,
        )

    def get(self, user_id: str, request_id: str) -> ReviewRequestSummary | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM dataset_review_requests WHERE user_id = ? AND id = ?",
                (user_id, request_id),
            ).fetchone()
            return self._summaries(connection, [row])[0] if row is not None else None

    def items(
        self, user_id: str, request_id: str, *, action: str | None, status: str | None,
        sort: str, score_key: str | None, limit: int, offset: int,
    ) -> ReviewItemPage | None:
        where = "i.request_id = ? AND i.user_id = ?"
        parameters: list[Any] = [request_id, user_id]
        if action is not None:
            where += " AND i.action = ?"
            parameters.append(action)
        if status is not None:
            where += " AND i.status = ?"
            parameters.append(status)
        if sort in ("score_asc", "score_desc") and score_key:
            # Items without the score sort last in both directions.
            direction = "ASC" if sort == "score_asc" else "DESC"
            score = "(SELECT value FROM json_each(i.scores_json) WHERE key = ?)"
            select_parameters: list[Any] = [score_key]
            order = f"score IS NULL, score {direction}, i.item_no"
        else:
            score = "NULL"
            select_parameters = []
            order = "i.item_no"
        with self.database.connect() as connection:
            if connection.execute(
                "SELECT 1 FROM dataset_review_requests WHERE user_id = ? AND id = ?",
                (user_id, request_id),
            ).fetchone() is None:
                return None
            total = connection.execute(
                f"SELECT COUNT(*) FROM dataset_review_items AS i WHERE {where}", parameters,
            ).fetchone()[0]
            rows = connection.execute(
                f"SELECT i.*, {score} AS score, membership.experiment_id, membership.ordinal "
                "FROM dataset_review_items AS i LEFT JOIN experiment_membership AS membership "
                "ON membership.job_id = i.job_id AND membership.user_id = i.user_id "
                f"WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                (*select_parameters, *parameters, limit, offset),
            ).fetchall()
            marks: dict[str, set[tuple[str, int]]] = {
                table: set() for table in ("discarded_images", "mirrored_images", "purged_images")
            }
            for chunk in _chunks(sorted({row["job_id"] for row in rows})):
                for table, found in marks.items():
                    found.update((mark["job_id"], mark["image_index"])
                                 for mark in connection.execute(
                        f"SELECT job_id, image_index FROM {table} WHERE user_id = ? "
                        f"AND job_id IN ({','.join('?' * len(chunk))})", (user_id, *chunk),
                    ).fetchall())
        items = []
        for row in rows:
            target = (row["job_id"], row["image_index"])
            items.append(ReviewItem(
                item_no=row["item_no"], job_id=row["job_id"], image_index=row["image_index"],
                action=row["action"], tags=json.loads(row["tags_json"]),
                scores=json.loads(row["scores_json"]), reason=row["reason"],
                status=row["status"], decided_at=row["decided_at"],
                applied_tags=(json.loads(row["applied_tags_json"])
                              if row["applied_tags_json"] is not None else None),
                image_url=f"/api/generation-results/{row['job_id']}/images/{row['image_index']}",
                experiment_id=row["experiment_id"], ordinal=row["ordinal"],
                discarded=target in marks["discarded_images"],
                mirrored=target in marks["mirrored_images"],
                purged=target in marks["purged_images"],
            ))
        return ReviewItemPage(
            items=items, total=total,
            next_offset=offset + len(rows) if offset + len(rows) < total else None,
        )

    # -- decisions --------------------------------------------------------------

    def decide(
        self, user_id: str, request_id: str, payload: DecisionRequest,
    ) -> DecisionResult | None:
        target = TARGET_STATUS[payload.decision]
        result = DecisionResult()
        now = int(time.time())
        with self.database.connect(write=True) as connection:
            if connection.execute(
                "SELECT 1 FROM dataset_review_requests WHERE user_id = ? AND id = ?",
                (user_id, request_id),
            ).fetchone() is None:
                return None
            matches = self._effective_filter(connection, user_id, request_id)
            if payload.item_nos is not None:
                wanted = list(dict.fromkeys(payload.item_nos))
                found: dict[int, sqlite3.Row] = {}
                for chunk in _chunks(wanted):
                    found.update((row["item_no"], row) for row in connection.execute(
                        "SELECT * FROM dataset_review_items WHERE request_id = ? "
                        f"AND item_no IN ({','.join('?' * len(chunk))})", (request_id, *chunk),
                    ).fetchall())
                rows = [found[number] for number in wanted if number in found]
                for number in wanted:
                    if number not in found:
                        self._fail(result, number, "not_found")
            else:
                where = "request_id = ?"
                parameters: list[Any] = [request_id]
                assert payload.filter is not None
                if payload.filter.action is not None:
                    where += " AND action = ?"
                    parameters.append(payload.filter.action)
                if payload.filter.status is not None:
                    where += " AND status = ?"
                    parameters.append(payload.filter.status)
                rows = connection.execute(
                    f"SELECT * FROM dataset_review_items WHERE {where} ORDER BY item_no",
                    parameters,
                ).fetchall()
            sequence = connection.execute(
                "SELECT COALESCE(MAX(decided_seq), 0) FROM dataset_review_items WHERE user_id = ?",
                (user_id,),
            ).fetchone()[0]
            states: dict[int, ItemState] = {}
            for row in rows:
                status, decided_at = row["status"], row["decided_at"]
                if status == target:
                    result.unchanged += 1
                else:
                    sequence += 1
                    code = self._transition(
                        connection, user_id, row, target, now, sequence, matches, result,
                    )
                    if code is not None:
                        self._fail(result, row["item_no"], code)
                    else:
                        status, decided_at = target, (None if target == "pending" else now)
                        if target == "accepted":
                            result.accepted += 1
                        elif target == "rejected":
                            result.rejected += 1
                        else:
                            result.reset += 1
                states[row["item_no"]] = ItemState(
                    item_no=row["item_no"], status=status, decided_at=decided_at,
                )
            if payload.item_nos is not None:
                result.items = [states[number] for number in dict.fromkeys(payload.item_nos)
                                if number in states]
        return result

    @staticmethod
    def _effective_filter(
        connection: sqlite3.Connection, user_id: str, request_id: str,
    ) -> Callable[[str], bool]:
        """The owner's global list ∪ this request's list, read inside the decision transaction."""
        patterns: list[str] = []
        for row in connection.execute(
            "SELECT patterns_json FROM review_tag_filters WHERE user_id = ? "
            "UNION ALL SELECT tag_filter_json FROM dataset_review_requests "
            "WHERE user_id = ? AND id = ?", (user_id, user_id, request_id),
        ).fetchall():
            patterns.extend(json.loads(row[0]))
        return compile_filter(patterns)

    @staticmethod
    def _fail(result: DecisionResult, item_no: int, code: str) -> None:
        result.failed += 1
        if len(result.failures) < MAX_REPORTED_ITEMS:
            result.failures.append(ItemFailure(item_no=item_no, code=code))

    def _transition(
        self, connection: sqlite3.Connection, user_id: str, row: sqlite3.Row, target: str,
        now: int, sequence: int, matches: Callable[[str], bool], result: DecisionResult,
    ) -> str | None:
        """Move one item to ``target``, applying or reverting its effect; return a failure code."""
        action, job_id, index = row["action"], row["job_id"], row["image_index"]
        identity = (row["request_id"], row["item_no"])
        applied = row["applied"]
        if row["status"] == "accepted":
            # Leaving accepted (undo or reject) reverts this item's effect first.
            if action in MARK_TABLES and applied:
                table = MARK_TABLES[action]
                heir = connection.execute(
                    "SELECT request_id, item_no FROM dataset_review_items WHERE user_id = ? "
                    "AND job_id = ? AND image_index = ? AND status = 'accepted' AND action = ? "
                    "AND NOT (request_id = ? AND item_no = ?) LIMIT 1",
                    (user_id, job_id, index, action, *identity),
                ).fetchone()
                if heir is not None:
                    # Another accepted item still wants the mark: it now owns removal.
                    connection.execute(
                        "UPDATE dataset_review_items SET applied = 1 "
                        "WHERE request_id = ? AND item_no = ?", tuple(heir),
                    )
                else:
                    if _purged(connection, user_id, job_id, index):
                        return "image_purged"
                    connection.execute(
                        f"DELETE FROM {table} WHERE user_id = ? AND job_id = ? "
                        "AND image_index = ?", (user_id, job_id, index),
                    )
            applied = 0
        if target == "accepted":
            if _purged(connection, user_id, job_id, index):
                return "image_purged"
            if action in MARK_TABLES:
                created = connection.execute(
                    f"INSERT OR IGNORE INTO {MARK_TABLES[action]} "
                    "(user_id, job_id, image_index, created_at) VALUES (?, ?, ?, ?)",
                    (user_id, job_id, index, now),
                ).rowcount
                applied = 1 if created else 0
        applied_tags: str | None = None
        if target == "accepted" and action in TAG_ACTIONS:
            # The filter in force now decides what this acceptance applies; changing the
            # filter later leaves it alone until the owner undoes and accepts again.
            tags = json.loads(row["tags_json"])
            kept = [tag for tag in tags if not matches(tag)]
            result.filtered_tags += len(tags) - len(kept)
            if tags and not kept:
                result.fully_filtered += 1
            applied_tags = json.dumps(kept, ensure_ascii=False)
        connection.execute(
            "UPDATE dataset_review_items SET status = ?, decided_at = ?, decided_seq = ?, "
            "applied = ?, applied_tags_json = ? WHERE request_id = ? AND item_no = ?",
            (target, None if target == "pending" else now,
             sequence if target == "accepted" else None, applied, applied_tags, *identity),
        )
        if action in TAG_ACTIONS:
            self._replay_tags(connection, user_id, job_id, index, now)
        return None

    @staticmethod
    def _replay_tags(
        connection: sqlite3.Connection, user_id: str, job_id: str, index: int, now: int,
    ) -> None:
        """Rebuild one image's edits from the tags its accepted items applied; later wins."""
        add: dict[str, None] = {}
        remove: dict[str, None] = {}
        for row in connection.execute(
            "SELECT action, COALESCE(applied_tags_json, tags_json) AS tags_json "
            "FROM dataset_review_items WHERE user_id = ? "
            "AND job_id = ? AND image_index = ? AND status = 'accepted' "
            "AND action IN ('add_tags', 'remove_tags') ORDER BY decided_seq, request_id, item_no",
            (user_id, job_id, index),
        ).fetchall():
            wanted, other = (add, remove) if row["action"] == "add_tags" else (remove, add)
            for tag in json.loads(row["tags_json"]):
                other.pop(tag, None)
                wanted.pop(tag, None)
                wanted[tag] = None
        if add or remove:
            connection.execute(
                "INSERT INTO image_caption_tags (user_id, job_id, image_index, add_json, "
                "remove_json, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(user_id, job_id, image_index) DO UPDATE SET "
                "add_json = excluded.add_json, remove_json = excluded.remove_json, "
                "updated_at = excluded.updated_at",
                (user_id, job_id, index, json.dumps(list(add), ensure_ascii=False),
                 json.dumps(list(remove), ensure_ascii=False), now),
            )
        else:
            connection.execute(
                "DELETE FROM image_caption_tags WHERE user_id = ? AND job_id = ? "
                "AND image_index = ?", (user_id, job_id, index),
            )


def register_dataset_review_routes(app, store: DatasetReviewStore, *, require_user, error_model,
                                   error) -> None:
    read_errors = {code: {"model": error_model} for code in (401, 404, 422, 503)}
    write_errors = {code: {"model": error_model} for code in (401, 403, 404, 409, 422, 503)}

    def not_found() -> JSONResponse:
        return error(404, "not_found", "Review request not found")

    @app.post(
        "/api/dataset-review-requests",
        status_code=201,
        response_model=ReviewRequestSummary,
        responses={code: {"model": error_model} for code in (401, 403, 422, 503)},
    )
    def review_request_create(
        payload: ReviewRequestCreate, user: Annotated[Any, Depends(require_user)],
    ):
        try:
            return store.create(user.id, payload)
        except InvalidReviewItems as invalid:
            response = error(
                422, "invalid_review_items",
                f"{len(invalid.failures)} items do not name an owned training-set image",
            )
            body = json.loads(response.body)
            body["items"] = [{"item_no": number, "reason": reason}
                             for number, reason in invalid.failures[:MAX_REPORTED_ITEMS]]
            body["invalid_count"] = len(invalid.failures)
            return JSONResponse(status_code=422, content=body,
                                headers={"Cache-Control": "no-store"})

    @app.get(
        "/api/dataset-review-requests",
        response_model=ReviewRequestPage,
        responses={code: {"model": error_model} for code in (401, 422, 503)},
    )
    def review_request_list(
        user: Annotated[Any, Depends(require_user)],
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=9_007_199_254_740_991),
    ):
        return store.list(user.id, limit=limit, offset=offset)

    @app.get(
        "/api/dataset-review-requests/{request_id}",
        response_model=ReviewRequestSummary,
        responses=read_errors,
    )
    def review_request_get(request_id: UUID, user: Annotated[Any, Depends(require_user)]):
        summary = store.get(user.id, str(request_id))
        return summary if summary is not None else not_found()

    @app.delete(
        "/api/dataset-review-requests/{request_id}",
        status_code=204,
        responses=write_errors,
    )
    def review_request_delete(request_id: UUID, user: Annotated[Any, Depends(require_user)]):
        try:
            deleted = store.delete(user.id, str(request_id))
        except RequestHasAccepted:
            return error(409, "request_has_accepted",
                         "Undo the accepted items before deleting this request")
        return Response(status_code=204) if deleted else not_found()

    @app.put(
        "/api/dataset-review-requests/{request_id}/tag-filter",
        response_model=ReviewRequestSummary,
        responses=write_errors,
    )
    def review_request_tag_filter(
        request_id: UUID, payload: TagFilterUpdate, user: Annotated[Any, Depends(require_user)],
    ):
        summary = store.set_request_filter(user.id, str(request_id), payload.patterns)
        return summary if summary is not None else not_found()

    @app.get(
        "/api/dataset-review-requests/{request_id}/items",
        response_model=ReviewItemPage,
        responses=read_errors,
    )
    def review_request_items(
        request_id: UUID, user: Annotated[Any, Depends(require_user)],
        action: Action | None = None,
        status: Status | None = None,
        sort: Literal["item", "score_asc", "score_desc"] = "item",
        score_key: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
        limit: int = Query(default=60, ge=1, le=200),
        offset: int = Query(default=0, ge=0, le=MAX_REQUEST_ITEMS),
    ):
        page = store.items(
            user.id, str(request_id), action=action, status=status, sort=sort,
            score_key=score_key, limit=limit, offset=offset,
        )
        return page if page is not None else not_found()

    @app.post(
        "/api/dataset-review-requests/{request_id}/decisions",
        response_model=DecisionResult,
        responses=write_errors,
    )
    def review_request_decide(
        request_id: UUID, payload: DecisionRequest, user: Annotated[Any, Depends(require_user)],
    ):
        result = store.decide(user.id, str(request_id), payload)
        return result if result is not None else not_found()

    @app.get(
        "/api/dataset-review-tag-filter",
        response_model=TagFilter,
        responses={code: {"model": error_model} for code in (401, 422, 503)},
    )
    def review_tag_filter_get(user: Annotated[Any, Depends(require_user)]):
        return store.tag_filter(user.id)

    @app.put(
        "/api/dataset-review-tag-filter",
        response_model=TagFilter,
        responses={code: {"model": error_model} for code in (401, 403, 422, 503)},
    )
    def review_tag_filter_put(
        payload: TagFilterUpdate, user: Annotated[Any, Depends(require_user)],
    ):
        return store.set_tag_filter(user.id, payload.patterns)
