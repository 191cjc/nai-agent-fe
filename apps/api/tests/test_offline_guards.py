"""Self-checks for the offline test safety net and pre-migrated SQLite template."""

import asyncio
import os
import re
import socket
import sqlite3
import stat
import subprocess
import urllib.request
from contextlib import closing
from pathlib import Path

import asyncssh
import httpx
import pytest
from support.db import clone_migrated_db

from novelai_api.db import Database

pytestmark = [pytest.mark.unit, pytest.mark.contract, pytest.mark.security]


def test_httpx_and_urllib_are_blocked() -> None:
    with pytest.raises(AssertionError, match="Live HTTP"):
        httpx.get("https://example.invalid")
    with pytest.raises(AssertionError, match="Live HTTP"):
        urllib.request.urlopen("https://example.invalid")


@pytest.mark.parametrize("address", [("192.0.2.1", 443), ("127.0.0.1", 2302), ("127.0.0.1", 2400)])
def test_external_and_reserved_bridge_sockets_are_blocked(address: tuple[str, int]) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with pytest.raises(AssertionError, match="forbidden"):
            sock.connect(address)
        with pytest.raises(AssertionError, match="forbidden"):
            sock.connect_ex(address)


def test_asyncssh_is_blocked_by_default() -> None:
    with pytest.raises(AssertionError, match="asyncssh"):
        asyncssh.connect("127.0.0.1", 2222)


@pytest.mark.allow_loopback_ssh
@pytest.mark.parametrize(
    ("host", "port"),
    [("example.invalid", 22), ("127.0.0.1", 2302), ("127.0.0.1", 2405)],
)
def test_asyncssh_rejects_external_and_reserved_ports_even_when_loopback_allowed(
    host: str, port: int
) -> None:
    with pytest.raises(AssertionError, match="SSH target forbidden"):
        asyncssh.connect(host, port)


def test_subprocess_is_blocked_by_default() -> None:
    with pytest.raises(AssertionError, match="subprocess"):
        subprocess.run(["true"], check=False)
    with pytest.raises(AssertionError, match="subprocess"):
        asyncio.run(asyncio.create_subprocess_exec("true"))


@pytest.mark.allow_subprocess
def test_subprocess_allowed_with_explicit_marker() -> None:
    result = subprocess.run(["/usr/bin/env", "true"], check=False)
    assert result.returncode == 0


def test_sensitive_ambient_env_vars_are_absent() -> None:
    leaked = [
        key for key in os.environ
        if key.startswith("NAI_") or key in {"OPENAI_API_KEY", "CODEX_API_KEY"}
    ]
    assert leaked == []


def test_clone_migrated_db_matches_fresh_migrate_and_isolates_writes(tmp_path: Path) -> None:
    fresh = Database(tmp_path / "fresh" / "a.sqlite3")
    fresh.migrate()
    cloned_a = clone_migrated_db(tmp_path / "cloned_a" / "a.sqlite3")
    cloned_b = clone_migrated_db(tmp_path / "cloned_b" / "b.sqlite3")

    if os.name == "posix":
        assert stat.S_IMODE(cloned_a.path.stat().st_mode) == 0o600
        assert stat.S_IMODE(cloned_a.path.parent.stat().st_mode) == 0o700

    def snapshot(db_path: Path):
        with closing(sqlite3.connect(db_path)) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
            schema = conn.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_schema "
                "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
            ).fetchall()
            return version, journal, schema

    assert snapshot(cloned_a.path) == snapshot(fresh.path)

    with cloned_a.connect(write=True) as conn:
        conn.execute("INSERT INTO users VALUES ('u1', 'alice', 1)")
    with cloned_b.connect() as conn:
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 0


def test_env_examples_cover_all_config_vars() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    config_text = (repo_root / "apps/api/src/novelai_api/config.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'"(NAI_[A-Z0-9_]+)"', config_text))
    assert keys
    for rel in (".env.example", "deploy/.env.api.example"):
        env_text = (repo_root / rel).read_text(encoding="utf-8")
        missing = sorted(key for key in keys if not re.search(rf"\b{key}\s*=", env_text))
        assert not missing, f"{rel} is missing config.py keys: {missing}"


def test_multiple_create_app_instances_remain_isolated(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient
    from support.core import FakeProvider

    from novelai_api.app import create_app
    from novelai_api.auth import create_token
    from novelai_api.config import Settings

    db_a = clone_migrated_db(tmp_path / "a" / "ws.sqlite3")
    db_b = clone_migrated_db(tmp_path / "b" / "ws.sqlite3")
    _, tok_a = create_token(db_a, "alice")
    _, tok_b = create_token(db_b, "bob")

    app_a = create_app(
        Settings(db_a.path, "https://a.example", gpt_image_model="model-a"),
        db_a,
        gpt_image_provider=FakeProvider(),
    )
    app_b = create_app(
        Settings(db_b.path, "https://b.example", gpt_image_model="model-b"),
        db_b,
        gpt_image_provider=FakeProvider(),
    )

    with (
        TestClient(app_a, base_url="https://a.example") as ca,
        TestClient(app_b, base_url="https://b.example") as cb,
    ):
        assert ca.post(
            "/api/auth/session", json={"token": tok_b}, headers={"Origin": "https://a.example"},
        ).status_code == 401
        assert ca.post(
            "/api/auth/session", json={"token": tok_a}, headers={"Origin": "https://a.example"},
        ).status_code == 200
        assert cb.post(
            "/api/auth/session", json={"token": tok_b}, headers={"Origin": "https://b.example"},
        ).status_code == 200

        def check_a(_i: int) -> str:
            r = ca.get("/api/capabilities")
            assert r.status_code == 200
            return r.json()["gpt_image_model"]

        def check_b(_i: int) -> str:
            r = cb.get("/api/capabilities")
            assert r.status_code == 200
            return r.json()["gpt_image_model"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            futs_a = [pool.submit(check_a, i) for i in range(6)]
            futs_b = [pool.submit(check_b, i) for i in range(6)]
            assert all(f.result() == "model-a" for f in futs_a)
            assert all(f.result() == "model-b" for f in futs_b)
