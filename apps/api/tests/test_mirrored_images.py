"""Reversible dataset image edits; synthetic records/images and offline providers only."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_character_runs import ReferenceProvider, database  # noqa: F401
from test_generations import INPUT, login
from test_reruns import ORIGIN, finished_run, wait

from novelai_api import db as db_module
from novelai_api.app import create_app
from novelai_api.config import Settings
from novelai_api.db import Database
from novelai_api.generations import GenerationRequest, JobStore, ResultCache
from novelai_api.security import SESSION_COOKIE


def test_mirror_restore_keeps_originals_and_publishes_group_and_cover_metadata(
    database: Database,  # noqa: F811
) -> None:
    provider = ReferenceProvider()
    app = create_app(
        Settings(database.path, "https://testserver"), database,
        image_provider=provider, result_cache=ResultCache(),
    )
    app.state.experiments._interval = 0.01
    with TestClient(app, base_url="https://testserver") as client:
        login(client, database, "alice")
        run = finished_run(client, sample_count=3)
        page_url = f"/api/style-experiments/{run['id']}?limit=10"
        original_page = client.get(page_url).json()
        source, sibling = original_page["items"][:2]
        original_bytes = [client.get(path).content for path in source["image_urls"]]
        calls = len(provider.calls)
        url = f"/api/generations/{source['id']}/images/1/mirror"
        assert source["mirrored_images"] == []
        assert original_page["summary"]["cover_mirrored"] is False

        for _ in range(2):
            assert client.put(url, headers=ORIGIN).status_code == 204
        view = client.get(f"/api/generations/{source['id']}").json()
        assert view["mirrored_images"] == [1]
        assert {key: value for key, value in view.items() if key != "mirrored_images"} == {
            key: value for key, value in source.items() if key != "mirrored_images"
        }
        assert [client.get(path).content for path in view["image_urls"]] == original_bytes
        assert client.get(f"/api/generations/{sibling['id']}").json()["mirrored_images"] == []

        cover_url = f"/api/generations/{source['id']}/images/0/mirror"
        assert client.put(cover_url, headers=ORIGIN).status_code == 204
        page = client.get(page_url).json()
        assert page["items"][0]["mirrored_images"] == [0, 1]
        assert page["summary"] == {**original_page["summary"], "cover_mirrored": True}
        listed = client.get("/api/style-experiments").json()["items"][0]
        assert listed == page["summary"]
        for _ in range(2):
            assert client.delete(cover_url, headers=ORIGIN).status_code == 204
            assert client.delete(url, headers=ORIGIN).status_code == 204
        assert client.get(page_url).json() == original_page
        assert len(provider.calls) == calls

        # A paid rerun is a distinct, initially unedited slot that can be corrected too.
        accepted = client.post(f"/api/generations/{source['id']}/rerun", json={}, headers=ORIGIN)
        assert accepted.status_code == 202
        rerun_id = accepted.json()["id"]
        rerun = wait(client, f"/api/generations/{rerun_id}",
                     lambda job: job["status"] == "succeeded")
        assert rerun["mirrored_images"] == []
        calls = len(provider.calls)
        assert client.put(f"/api/generations/{rerun_id}/images/0/mirror",
                          headers=ORIGIN).status_code == 204
        assert client.get(f"/api/generations/{rerun_id}").json()["mirrored_images"] == [0]
        assert client.get(f"/api/generations/{source['id']}").json()["mirrored_images"] == []
        assert len(provider.calls) == calls


def test_mirror_protects_origin_owner_dataset_and_available_original_indexes(
    database: Database,  # noqa: F811
) -> None:
    provider = ReferenceProvider()
    cache = ResultCache()
    app = create_app(
        Settings(database.path, "https://testserver"), database,
        image_provider=provider, result_cache=cache,
    )
    app.state.experiments._interval = 0.01
    with TestClient(app, base_url="https://testserver") as client:
        assert client.put("/api/generations/missing/images/0/mirror",
                          headers=ORIGIN).status_code == 401
        _token, _user, session = login(client, database, "alice")
        run = finished_run(client, sample_count=2)
        source = client.get(f"/api/style-experiments/{run['id']}").json()["items"][0]
        url = f"/api/generations/{source['id']}/images/0/mirror"
        calls = len(provider.calls)
        assert client.put(url).status_code == 403
        assert client.delete(url, headers={"Origin": "https://foreign.example"}).status_code == 403
        for index in (-1, 2, 8):
            invalid = f"/api/generations/{source['id']}/images/{index}/mirror"
            assert client.put(invalid, headers=ORIGIN).status_code == 404
        assert client.delete("/api/generations/missing/images/0/mirror",
                             headers=ORIGIN).status_code == 404
        login(client, database, "bob")
        assert client.put(url, headers=ORIGIN).status_code == 404
        client.cookies.clear()
        client.cookies.set(SESSION_COOKIE, session)
        assert len(provider.calls) == calls

        ordinary = client.post("/api/generations", json=INPUT, headers=ORIGIN).json()["id"]
        wait(client, f"/api/generations/{ordinary}", lambda job: job["status"] == "succeeded")
        unsupported = client.put(f"/api/generations/{ordinary}/images/0/mirror", headers=ORIGIN)
        assert (unsupported.status_code, unsupported.json()["code"]) == (
            422, "mirror_dataset_required",
        )
        cache.discard(source["id"])
        assert client.put(url, headers=ORIGIN).status_code == 404
        with database.connect(write=True) as connection:
            connection.execute("UPDATE generation_jobs SET status = 'failed' WHERE id = ?",
                               (source["id"],))
        assert client.delete(url, headers=ORIGIN).status_code == 404


def test_mirror_survives_restart_and_backup_and_cascades_with_dataset(
    database: Database, tmp_path: Path,  # noqa: F811
) -> None:
    cache = ResultCache()
    app = create_app(
        Settings(database.path, "https://testserver"), database,
        image_provider=ReferenceProvider(), result_cache=cache,
    )
    app.state.experiments._interval = 0.01
    with TestClient(app, base_url="https://testserver") as client:
        _token, user, session = login(client, database, "alice")
        run = finished_run(client)
        source = client.get(f"/api/style-experiments/{run['id']}").json()["items"][0]
        url = f"/api/generations/{source['id']}/images/0/mirror"
        assert client.put(url, headers=ORIGIN).status_code == 204
    backup = tmp_path / "synthetic-backup.sqlite3"
    database.backup(backup)
    restored_databases = (Database(database.path), Database(backup))
    for restored in restored_databases:
        restored.migrate()
        assert restored.check_ready()
        assert JobStore(restored).mirrored(user, [source["id"]]) == {source["id"]: [0]}
        restarted = create_app(Settings(restored.path, "https://testserver"), restored,
                               result_cache=cache)
        with TestClient(restarted, base_url="https://testserver") as client:
            client.cookies.set(SESSION_COOKIE, session)
            detail = client.get(f"/api/generations/{source['id']}").json()
            assert detail["mirrored_images"] == [0]
            assert detail["image_urls"] == source["image_urls"]
            assert detail["parameters"] == source["parameters"]
    for restored in restored_databases:
        restarted = create_app(Settings(restored.path, "https://testserver"), restored,
                               result_cache=cache)
        with TestClient(restarted, base_url="https://testserver") as client:
            client.cookies.set(SESSION_COOKIE, session)
            assert client.delete(f"/api/style-experiments/{run['id']}",
                                 headers=ORIGIN).status_code == 200
        with restored.connect() as connection:
            assert connection.execute("SELECT COUNT(*) FROM mirrored_images").fetchone()[0] == 0


def test_purge_intent_serializes_mirror_writes_and_prevents_restore(
    database: Database,  # noqa: F811
) -> None:
    app = create_app(
        Settings(database.path, "https://testserver"), database,
        image_provider=ReferenceProvider(), result_cache=ResultCache(),
    )
    app.state.experiments._interval = 0.01
    with TestClient(app, base_url="https://testserver") as client:
        _token, user, _session = login(client, database, "alice")
        run = finished_run(client, sample_count=2)
        source = client.get(f"/api/style-experiments/{run['id']}").json()["items"][0]
        store = JobStore(database)
        assert store.set_discarded(user, source["id"], 1, True)
        barrier = threading.Barrier(2)

        def mirror():
            barrier.wait(timeout=3)
            return store.set_mirrored(user, source["id"], 1, True)

        def cleanup():
            barrier.wait(timeout=3)
            return store.begin_discarded_cleanup(user, run["id"])

        with ThreadPoolExecutor(max_workers=2) as executor:
            mirror_work = executor.submit(mirror)
            cleanup_work = executor.submit(cleanup)
            assert mirror_work.result(timeout=5) in ("ready", "purged")
            assert cleanup_work.result(timeout=5) == ("ready", [(source["id"], 1)])
        assert store.set_mirrored(user, source["id"], 1, True) == "purged"
        assert store.set_mirrored(user, source["id"], 1, False) == "purged"
        url = f"/api/generations/{source['id']}/images/1/mirror"
        for request in (client.put, client.delete):
            refused = request(url, headers=ORIGIN)
            assert (refused.status_code, refused.json()["code"]) == (409, "image_purged")
        assert client.get(source["image_urls"][1]).status_code == 404
        assert client.get(source["image_urls"][0]).status_code == 200


def test_schema19_upgrade_is_additive_atomic_retryable_and_metadata_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(tmp_path / "synthetic-schema19.sqlite3")  # noqa: F811
    with sqlite3.connect(database.path) as connection:
        for resource in sorted(files("novelai_api").joinpath("migrations").iterdir(),
                               key=lambda resource: resource.name):
            if resource.name <= "0019_workflow_dataset_modes.sql":
                connection.executescript(resource.read_text())
                if resource.name == "0018_experiment_membership.sql":
                    Database._backfill_experiment_membership(connection)
                    connection.execute("PRAGMA user_version = 18")
                    connection.commit()
        connection.execute("INSERT INTO users VALUES ('synthetic-owner', 'Synthetic', 1)")
    store = JobStore(database)
    job_id = store.create("synthetic-owner", GenerationRequest(**INPUT, seed=22))
    with database.connect() as connection:
        before = [tuple(row) for row in connection.execute("SELECT rowid,* FROM generation_jobs")]
    assert not database.check_ready()
    real_files = db_module.files

    def interrupted_files(package):
        resources = real_files(package)

        def joinpath(*parts):
            resource = resources.joinpath(*parts)
            if parts[-1] == "0020_mirrored_images.sql":
                return SimpleNamespace(read_text=lambda: resource.read_text().replace(
                    "PRAGMA user_version = 20;", "SELECT * FROM synthetic_missing_table;",
                ))
            return resource

        return SimpleNamespace(joinpath=joinpath)

    with monkeypatch.context() as patch:
        patch.setattr(db_module, "files", interrupted_files)
        with pytest.raises(sqlite3.OperationalError, match="synthetic_missing_table"):
            database.migrate()
    with database.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 19
        assert not connection.execute(
            "SELECT name FROM sqlite_master WHERE name = 'mirrored_images'",
        ).fetchall()
    database.migrate()
    database.migrate()
    assert database.check_ready()
    assert store.mirrored("synthetic-owner", [job_id]) == {job_id: []}
    with database.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 22
        assert [tuple(row) for row in connection.execute(
            "SELECT rowid,* FROM generation_jobs",
        )] == before
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
