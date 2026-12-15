"""Site-wide shared tag translation glossary; synthetic fixtures and temp SQLite only."""

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support.core import ORIGIN, login

from novelai_api import tag_glossary
from novelai_api.app import create_app
from novelai_api.config import Settings
from novelai_api.db import SCHEMA_VERSION, Database
from novelai_api.tag_glossary import (
    MAX_GLOSSARY_ENTRIES,
    clean_glossary_tag,
    clean_glossary_zh,
    normalize_glossary_tag,
)

FIXTURE = (
    Path(__file__).resolve().parents[2] / "web" / "src" / "test-fixtures" / "glossary-cases.json"
)


def make_client(database: Database) -> TestClient:
    return TestClient(
        create_app(Settings(database.path, "https://testserver"), database),
        base_url="https://testserver",
    )


@pytest.mark.contract
def test_glossary_normalization_matches_shared_fixture() -> None:
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for case in cases["normalize"]:
        assert normalize_glossary_tag(case["raw"]) == case["expected"], case
    for bad in cases["invalid_tags"]:
        with pytest.raises(ValueError):
            clean_glossary_tag(bad)
    for bad in cases["invalid_zh"]:
        with pytest.raises(ValueError):
            clean_glossary_zh(bad)


@pytest.mark.security
def test_glossary_requires_auth_and_origin(database: Database) -> None:
    with make_client(database) as client:
        assert client.get("/api/glossary").status_code == 401
        assert client.put(
            "/api/glossary/entries", json={"tag": "1girl", "zh": "一名女性"}, headers=ORIGIN,
        ).status_code == 401
        assert client.delete("/api/glossary/entries?tag=1girl", headers=ORIGIN).status_code == 401
        assert client.post(
            "/api/glossary/import",
            json={"entries": [{"tag": "1girl", "zh": "一名女性"}]},
            headers=ORIGIN,
        ).status_code == 401

        login(client, database, "alice")
        assert client.put(
            "/api/glossary/entries", json={"tag": "1girl", "zh": "一名女性"},
        ).status_code == 403
        assert client.put(
            "/api/glossary/entries",
            json={"tag": "1girl", "zh": "一名女性"},
            headers={"Origin": "https://evil.example"},
        ).status_code == 403
        assert client.delete("/api/glossary/entries?tag=1girl").status_code == 403
        assert client.post(
            "/api/glossary/import",
            json={"entries": [{"tag": "1girl", "zh": "一名女性"}]},
        ).status_code == 403


def test_glossary_shared_crud_and_special_tags(database: Database) -> None:
    with make_client(database) as alice, make_client(database) as bob:
        _, alice_id, _ = login(alice, database, "alice")
        login(bob, database, "bob")

        empty = alice.get("/api/glossary")
        assert empty.status_code == 200
        assert empty.headers["cache-control"] == "no-store"
        assert empty.json() == {"entries": [], "count": 0, "limit": MAX_GLOSSARY_ENTRIES}

        special_tags = [
            ("  White_Hair ", "white hair", "白发"),
            (r"1990s \(style\)", "1990s (style)", "90年代画风"),
            ("50/50", "50/50", "五五开"),
            ("a?b#c%d", "a?b#c%d", "特殊符号"),
            ("...", "...", "省略号"),
        ]
        for raw, canonical, zh in special_tags:
            res = alice.put("/api/glossary/entries", json={"tag": raw, "zh": zh}, headers=ORIGIN)
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["tag"] == canonical
            assert body["zh"] == zh
            assert isinstance(body["updated_at"], int)
            assert set(body) == {"tag", "zh", "updated_at"}

        bob_list = bob.get("/api/glossary")
        assert bob_list.status_code == 200
        assert bob_list.json()["count"] == len(special_tags)
        by_tag = {item["tag"]: item["zh"] for item in bob_list.json()["entries"]}
        assert by_tag["white hair"] == "白发"
        assert by_tag["1990s (style)"] == "90年代画风"
        assert by_tag["50/50"] == "五五开"

        updated = bob.put(
            "/api/glossary/entries", json={"tag": "WHITE  HAIR", "zh": "雪白长发"}, headers=ORIGIN,
        )
        assert updated.status_code == 200
        assert updated.json()["tag"] == "white hair"
        assert updated.json()["zh"] == "雪白长发"
        assert alice.get("/api/glossary").json()["count"] == len(special_tags)

        for _, canonical, _ in special_tags:
            deleted = bob.delete("/api/glossary/entries", params={"tag": canonical}, headers=ORIGIN)
            assert deleted.status_code == 204
            again = bob.delete("/api/glossary/entries", params={"tag": canonical}, headers=ORIGIN)
            assert again.status_code == 404

        assert alice.get("/api/glossary").json()["count"] == 0

        # Deleting a referenced user preserves the shared glossary entry (ON DELETE SET NULL).
        assert alice.put(
            "/api/glossary/entries", json={"tag": "blue eyes", "zh": "蓝眼"}, headers=ORIGIN,
        ).status_code == 200
        with database.connect(write=True) as connection:
            connection.execute("DELETE FROM browser_sessions WHERE user_id = ?", (alice_id,))
            connection.execute("DELETE FROM access_tokens WHERE user_id = ?", (alice_id,))
            connection.execute("DELETE FROM users WHERE id = ?", (alice_id,))
        remaining = bob.get("/api/glossary").json()
        assert [item["tag"] for item in remaining["entries"]] == ["blue eyes"]


def test_glossary_import_modes_validation_and_cap(
    database: Database, monkeypatch: pytest.MonkeyPatch,
) -> None:
    with make_client(database) as client:
        login(client, database, "editor")

        first = client.post(
            "/api/glossary/import",
            json={
                "entries": [
                    {"tag": "red_hair", "zh": "红发"},
                    {"tag": "Red Hair", "zh": "绯红发"},
                    {"tag": "smile", "zh": "微笑"},
                ],
                "mode": "merge",
            },
            headers=ORIGIN,
        )
        assert first.status_code == 200
        body = first.json()
        assert (body["added"], body["updated"], body["skipped"], body["count"]) == (2, 0, 1, 2)
        assert {e["tag"]: e["zh"] for e in body["entries"]} == {
            "red hair": "绯红发",
            "smile": "微笑",
        }

        skip = client.post(
            "/api/glossary/import",
            json={
                "entries": [
                    {"tag": "red hair", "zh": "不应该覆盖"},
                    {"tag": "blush", "zh": "脸红"},
                    {"tag": "blush", "zh": "第二次跳过"},
                ],
                "mode": "skip_existing",
            },
            headers=ORIGIN,
        )
        assert skip.status_code == 200
        body = skip.json()
        assert (body["added"], body["updated"], body["skipped"], body["count"]) == (1, 0, 2, 3)
        assert {e["tag"]: e["zh"] for e in body["entries"]}["red hair"] == "绯红发"
        assert {e["tag"]: e["zh"] for e in body["entries"]}["blush"] == "脸红"

        merge = client.post(
            "/api/glossary/import",
            json={
                "entries": [
                    {"tag": "red hair", "zh": "深红发"},
                    {"tag": "smile", "zh": "微笑"},
                ],
                "mode": "merge",
            },
            headers=ORIGIN,
        )
        assert merge.status_code == 200
        body = merge.json()
        assert (body["added"], body["updated"], body["skipped"], body["count"]) == (0, 1, 1, 3)

        # Updating existing stays allowed; adding new or overflowing import rolls back atomically.
        monkeypatch.setattr(tag_glossary, "MAX_GLOSSARY_ENTRIES", 4)
        overflow = client.post(
            "/api/glossary/import",
            json={
                "entries": [
                    {"tag": "red hair", "zh": "不该写入"},
                    {"tag": "new one", "zh": "新1"},
                    {"tag": "new two", "zh": "新2"},
                ],
                "mode": "merge",
            },
            headers=ORIGIN,
        )
        assert overflow.status_code == 409
        assert overflow.json()["code"] == "glossary_full"
        assert client.get("/api/glossary").json()["count"] == 3
        assert {e["tag"]: e["zh"] for e in client.get("/api/glossary").json()["entries"]}[
            "red hair"
        ] == "深红发"

        assert client.put(
            "/api/glossary/entries", json={"tag": "fourth", "zh": "第四"}, headers=ORIGIN,
        ).status_code == 200
        assert client.put(
            "/api/glossary/entries", json={"tag": "fifth", "zh": "第五"}, headers=ORIGIN,
        ).status_code == 409
        assert client.put(
            "/api/glossary/entries", json={"tag": "fourth", "zh": "第四改"}, headers=ORIGIN,
        ).status_code == 200

        for bad_payload in (
            {"tag": "   ", "zh": "空"},
            {"tag": "ok", "zh": "   "},
            {"tag": "a\nb", "zh": "换行"},
            {"tag": "x" * 301, "zh": "过长"},
            {"tag": "ok", "zh": "中" * 101},
            {"tag": "ok", "zh": "好", "extra": 1},
        ):
            res = client.put("/api/glossary/entries", json=bad_payload, headers=ORIGIN)
            assert res.status_code == 422, bad_payload
            assert res.json()["code"] == "glossary_invalid"

        assert client.post(
            "/api/glossary/import", json={"entries": []}, headers=ORIGIN,
        ).status_code == 422
        assert client.delete(
            "/api/glossary/entries", params={"tag": "   "}, headers=ORIGIN,
        ).status_code == 422


@pytest.mark.migration
def test_migration_33_to_34_and_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "glossary.sqlite3"
    db = Database(db_path)
    db.migrate()
    assert SCHEMA_VERSION == 34
    with db.connect(write=True) as connection:
        connection.execute("DROP TABLE tag_glossary")
        connection.execute("PRAGMA user_version = 33")
    assert not db.check_ready()

    db.migrate()
    db.migrate()
    assert db.check_ready()
    with db.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 34
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()

    with make_client(db) as client:
        login(client, db, "backup-user")
        assert client.put(
            "/api/glossary/entries",
            json={"tag": "halo", "zh": "光环"},
            headers=ORIGIN,
        ).status_code == 200

    backup_path = tmp_path / "backup.sqlite3"
    db.backup(backup_path)
    with sqlite3.connect(backup_path) as snapshot:
        assert snapshot.execute("SELECT tag, zh FROM tag_glossary").fetchall() == [("halo", "光环")]
