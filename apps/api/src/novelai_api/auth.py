"""Token issuance and revocable, database-backed browser sessions."""

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .db import Database
from .security import (
    SESSION_LIFETIME_SECONDS,
    SESSION_RENEW_THRESHOLD_SECONDS,
    digest_secret,
    new_secret,
)

SESSION_CACHE_TTL_SECONDS = 30.0
_SESSION_CACHE_MAX = 64
_REVOKED_RETENTION_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class _CachedSession:
    stamp: tuple[int, tuple[int, int, int] | None, tuple[int, int, int] | None]
    user_id: str
    label: str
    expires_at: int
    cached_at: float


_CACHE_LOCK = threading.Lock()
_SESSION_CACHE: dict[tuple[Path, str], _CachedSession] = {}


def clear_session_cache(database: Database, *, session_digest: str | None = None) -> None:
    with _CACHE_LOCK:
        if session_digest is not None:
            _SESSION_CACHE.pop((database.path, session_digest), None)
            return
        stale = [key for key in _SESSION_CACHE if key[0] == database.path]
        for key in stale:
            _SESSION_CACHE.pop(key, None)


def _prune_sessions_in_tx(
    connection: sqlite3.Connection, now: int, revoked_retention_seconds: int
) -> int:
    cutoff = now - revoked_retention_seconds
    cursor = connection.execute(
        "DELETE FROM browser_sessions "
        "WHERE expires_at <= ? OR (revoked_at IS NOT NULL AND revoked_at <= ?)",
        (now, cutoff),
    )
    return cursor.rowcount


def prune_sessions(
    database: Database, *, revoked_retention_seconds: int = _REVOKED_RETENTION_SECONDS
) -> int:
    """Remove expired browser sessions and revoked rows past the retention window."""
    now = int(time.time())
    with database.connect(write=True) as connection:
        return _prune_sessions_in_tx(connection, now, revoked_retention_seconds)


def resolve_user_id(database: Database, user: str | None = None) -> str:
    """Resolve a user id/unique label, or default to the sole user when omitted."""
    with database.connect() as connection:
        if user is None:
            rows = connection.execute("SELECT id FROM users LIMIT 2").fetchall()
            if len(rows) != 1:
                raise ValueError("Specify --user (expected exactly one user in database)")
            return str(rows[0]["id"])
        rows = connection.execute(
            "SELECT id FROM users WHERE id = ? OR label = ? LIMIT 2", (user, user)
        ).fetchall()
    if len(rows) != 1:
        raise ValueError("User not found or label is ambiguous")
    return str(rows[0]["id"])


def create_token(database: Database, label: str) -> tuple[str, str]:
    label = label.strip()
    if not 1 <= len(label) <= 80 or not label.isprintable():
        raise ValueError("Label must be 1–80 printable characters")
    token = new_secret()
    user_id = str(uuid4())
    token_id = str(uuid4())
    now = int(time.time())
    with database.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO users(id, label, created_at) VALUES (?, ?, ?)",
            (user_id, label, now),
        )
        connection.execute(
            "INSERT INTO access_tokens(id, user_id, token_digest, created_at) "
            "VALUES (?, ?, ?, ?)",
            (token_id, user_id, digest_secret(token), now),
        )
    return token_id, token


def issue_token_for_user(database: Database, user_id: str) -> tuple[str, str]:
    """Issue an additional access token attached to an existing user_id."""
    token = new_secret()
    token_id = str(uuid4())
    now = int(time.time())
    with database.connect(write=True) as connection:
        exists = connection.execute(
            "SELECT 1 FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if exists is None:
            raise ValueError("User not found")
        connection.execute(
            "INSERT INTO access_tokens(id, user_id, token_digest, created_at) "
            "VALUES (?, ?, ?, ?)",
            (token_id, user_id, digest_secret(token), now),
        )
    return token_id, token


def rotate_token(database: Database, token_id: str) -> tuple[str, str, str] | None:
    """Atomically revoke an active token (and its sessions) and issue a replacement."""
    new_token = new_secret()
    new_token_id = str(uuid4())
    now = int(time.time())
    with database.connect(write=True) as connection:
        row = connection.execute(
            "SELECT user_id FROM access_tokens WHERE id = ? AND revoked_at IS NULL",
            (token_id,),
        ).fetchone()
        if row is None:
            return None
        user_id = str(row["user_id"])
        connection.execute(
            "UPDATE access_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (now, token_id),
        )
        connection.execute(
            "UPDATE browser_sessions SET revoked_at = ? "
            "WHERE token_id = ? AND revoked_at IS NULL",
            (now, token_id),
        )
        connection.execute(
            "INSERT INTO access_tokens(id, user_id, token_digest, created_at) "
            "VALUES (?, ?, ?, ?)",
            (new_token_id, user_id, digest_secret(new_token), now),
        )
    clear_session_cache(database)
    return user_id, new_token_id, new_token


def list_tokens(database: Database) -> list[dict]:
    with database.connect() as connection:
        rows = connection.execute(
            "SELECT access_tokens.id, access_tokens.user_id, users.label, "
            "access_tokens.created_at, access_tokens.revoked_at FROM access_tokens "
            "JOIN users ON users.id = access_tokens.user_id "
            "ORDER BY access_tokens.created_at DESC, access_tokens.id"
        ).fetchall()
    return [dict(row) for row in rows]


def revoke_token(database: Database, token_id: str) -> bool:
    now = int(time.time())
    with database.connect(write=True) as connection:
        result = connection.execute(
            "UPDATE access_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (now, token_id),
        )
        if result.rowcount:
            connection.execute(
                "UPDATE browser_sessions SET revoked_at = ? "
                "WHERE token_id = ? AND revoked_at IS NULL",
                (now, token_id),
            )
        revoked = bool(result.rowcount)
    if revoked:
        clear_session_cache(database)
    return revoked


def issue_session(database: Database, token: str) -> tuple[str, dict] | None:
    now = int(time.time())
    with database.connect(write=True) as connection:
        row = connection.execute(
            "SELECT access_tokens.id AS token_id, users.id AS user_id, users.label "
            "FROM access_tokens JOIN users ON users.id = access_tokens.user_id "
            "WHERE token_digest = ? AND access_tokens.revoked_at IS NULL",
            (digest_secret(token),),
        ).fetchone()
        if row is None:
            return None
        _prune_sessions_in_tx(connection, now, _REVOKED_RETENTION_SECONDS)
        session = new_secret()
        connection.execute(
            "INSERT INTO browser_sessions "
            "(id, user_id, token_id, session_digest, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                str(uuid4()),
                row["user_id"],
                row["token_id"],
                digest_secret(session),
                now,
                now + SESSION_LIFETIME_SECONDS,
            ),
        )
    return session, {"id": row["user_id"], "label": row["label"]}


def _cache_put(
    database: Database,
    digest: str,
    stamp: tuple[int, tuple[int, int, int] | None, tuple[int, int, int] | None],
    user: dict,
    expires_at: int,
    now_mono: float,
) -> None:
    key = (database.path, digest)
    entry = _CachedSession(
        stamp=stamp,
        user_id=user["id"],
        label=user["label"],
        expires_at=expires_at,
        cached_at=now_mono,
    )
    with _CACHE_LOCK:
        _SESSION_CACHE.pop(key, None)
        _SESSION_CACHE[key] = entry
        if len(_SESSION_CACHE) > _SESSION_CACHE_MAX:
            _SESSION_CACHE.pop(next(iter(_SESSION_CACHE)))


def _lookup_session(
    database: Database, digest: str, now: int, *, use_cache: bool = True
) -> tuple[dict, int] | None:
    now_mono = time.monotonic()
    stamp = database.cache_stamp()
    key = (database.path, digest)
    if use_cache:
        with _CACHE_LOCK:
            cached = _SESSION_CACHE.get(key)
        if (
            cached is not None
            and cached.stamp == stamp
            and now_mono - cached.cached_at < SESSION_CACHE_TTL_SECONDS
        ):
            if cached.expires_at > now:
                return {"id": cached.user_id, "label": cached.label}, cached.expires_at
            clear_session_cache(database, session_digest=digest)
            return None
    with database.connect() as connection:
        row = connection.execute(
            "SELECT users.id, users.label, browser_sessions.expires_at "
            "FROM browser_sessions "
            "JOIN access_tokens ON access_tokens.id = browser_sessions.token_id "
            "JOIN users ON users.id = browser_sessions.user_id "
            "WHERE browser_sessions.session_digest = ? "
            "AND browser_sessions.revoked_at IS NULL "
            "AND browser_sessions.expires_at > ? "
            "AND access_tokens.revoked_at IS NULL",
            (digest, now),
        ).fetchone()
    if row is None:
        clear_session_cache(database, session_digest=digest)
        return None
    user = {"id": row["id"], "label": row["label"]}
    expires_at = int(row["expires_at"])
    after_stamp = database.cache_stamp()
    if after_stamp == stamp:
        _cache_put(database, digest, stamp, user, expires_at, now_mono)
    return user, expires_at


def current_user(database: Database, session: str) -> dict | None:
    """Read-only lookup of the active user for a browser session."""
    found = _lookup_session(database, digest_secret(session), int(time.time()))
    return found[0] if found is not None else None


def authenticate_session(database: Database, session: str) -> tuple[dict, bool] | None:
    """Validate a session and slide its expiry forward when past half its lifetime."""
    digest = digest_secret(session)
    now = int(time.time())
    found = _lookup_session(database, digest, now)
    if found is None:
        return None
    user, expires_at = found
    renew_before = now + SESSION_RENEW_THRESHOLD_SECONDS
    if expires_at >= renew_before:
        return user, False
    new_expires_at = now + SESSION_LIFETIME_SECONDS
    with database.connect(write=True) as connection:
        result = connection.execute(
            "UPDATE browser_sessions SET expires_at = ? "
            "WHERE session_digest = ? "
            "AND revoked_at IS NULL "
            "AND expires_at > ? "
            "AND expires_at < ? "
            "AND EXISTS ("
            "  SELECT 1 FROM access_tokens "
            "  WHERE id = browser_sessions.token_id AND revoked_at IS NULL"
            ")",
            (new_expires_at, digest, now, renew_before),
        )
        renewed = result.rowcount == 1
    if renewed:
        clear_session_cache(database, session_digest=digest)
        return user, True
    refreshed = _lookup_session(database, digest, now, use_cache=False)
    return (refreshed[0], False) if refreshed is not None else None


def revoke_session(database: Database, session: str) -> None:
    digest = digest_secret(session)
    with database.connect(write=True) as connection:
        connection.execute(
            "UPDATE browser_sessions SET revoked_at = ? "
            "WHERE session_digest = ? AND revoked_at IS NULL",
            (int(time.time()), digest),
        )
    clear_session_cache(database, session_digest=digest)
