"""Training-set collections (合集); synthetic images and disposable SQLite only."""

import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from support.db import clone_migrated_db
from test_generations import ORIGIN, login
from test_purged_images import SyntheticProvider, finished_dataset

from novelai_api.app import create_app
from novelai_api.config import Settings
from novelai_api.db import SCHEMA_VERSION, Database
from novelai_api.generations import ResultCache
from novelai_api.security import SESSION_COOKIE

URL = "/api/dataset-collections"


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "collections.sqlite3")


def make_app(database: Database):
    app = create_app(
        Settings(database.path, "https://testserver"), database,
        image_provider=SyntheticProvider(), result_cache=ResultCache(),
    )
    app.state.experiments._interval = 0.01
    return app


def rename(client: TestClient, run_id: str, name: str) -> None:
    assert client.put(f"/api/style-experiments/{run_id}/name", json={"name": name},
                      headers=ORIGIN).status_code == 204


def test_migration_and_readiness(database: Database) -> None:
    assert SCHEMA_VERSION == 33
    with sqlite3.connect(database.path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 33
        columns = {row[1] for row in connection.execute(
            "PRAGMA table_info(dataset_collection_members)")}
        assert columns == {"collection_id", "user_id", "experiment_id", "position"}
    assert database.check_ready()


def test_collection_pages_members_in_order_and_shares_review_marks(database: Database) -> None:
    app = make_app(database)
    with TestClient(app, base_url="https://testserver") as client:
        _token, alice, session = login(client, database, "alice")
        first_run, first_items = finished_dataset(client, items=2, samples=1)
        second_run, second_items = finished_dataset(client, items=3, samples=1)
        rename(client, first_run, "focusgood")
        rename(client, second_run, "100good")

        assert client.post(URL, json={"name": "good", "experiment_ids": [second_run]}
                           ).status_code == 403  # Origin required
        created = client.post(URL, json={"name": "  good  ", "experiment_ids": [
            second_run, first_run]}, headers=ORIGIN)
        assert created.status_code == 201
        summary = created.json()
        collection_id = summary["id"]
        assert summary["name"] == "good" and summary["kind"] == "dataset"
        assert [member["id"] for member in summary["members"]] == [second_run, first_run]
        assert [member["name"] for member in summary["members"]] == ["100good", "focusgood"]
        assert summary["group_count"] == 5 and summary["member_count"] == 5
        assert summary["image_count"] == 5 and summary["total"] == "5"
        assert summary["cover_job_id"] == second_items[0]["id"]

        # Member order first, then each set's own ordinal order; pages are contiguous.
        seen = []
        offset = 0
        while offset is not None:
            page = client.get(f"{URL}/{collection_id}", params={"offset": offset, "limit": 2})
            assert page.status_code == 200
            body = page.json()
            assert body["summary"]["id"] == collection_id
            seen += [item["id"] for item in body["items"]]
            offset = body["next_offset"]
        assert seen == [item["id"] for item in [*second_items, *first_items]]

        # A discard written through the shared per-image route shows in both views.
        target = first_items[1]["id"]
        assert client.put(f"/api/generations/{target}/images/0/discard",
                          headers=ORIGIN).status_code == 204
        page = client.get(f"{URL}/{collection_id}", params={"limit": 10}).json()
        assert [item["discarded_images"] for item in page["items"]] == [[], [], [], [], [0]]
        own = client.get(f"/api/style-experiments/{first_run}", params={"limit": 10}).json()
        assert own["items"][1]["discarded_images"] == [0]

        # Rename and full ordered member replacement.
        updated = client.patch(f"{URL}/{collection_id}", json={
            "name": "good v2", "experiment_ids": [first_run]}, headers=ORIGIN)
        assert updated.status_code == 200
        assert updated.json()["name"] == "good v2"
        assert [member["id"] for member in updated.json()["members"]] == [first_run]
        assert updated.json()["group_count"] == 2
        listed = client.get(URL).json()["items"]
        assert [item["id"] for item in listed] == [collection_id]

        # Owner isolation.
        login(client, database, "bob")
        assert client.get(URL).json() == {"items": []}
        assert client.get(f"{URL}/{collection_id}").status_code == 404
        assert client.patch(f"{URL}/{collection_id}", json={"name": "x"},
                            headers=ORIGIN).status_code == 404
        assert client.delete(f"{URL}/{collection_id}", headers=ORIGIN).status_code == 404
        refused = client.post(URL, json={"name": "steal", "experiment_ids": [first_run]},
                              headers=ORIGIN)
        assert refused.status_code == 422 and refused.json()["code"] == "invalid_members"

        client.cookies.clear()
        client.cookies.set(SESSION_COOKIE, session)
        # Deleting the collection keeps the sets and their images.
        assert client.delete(f"{URL}/{collection_id}", headers=ORIGIN).status_code == 204
        assert client.get(f"{URL}/{collection_id}").status_code == 404
        assert client.get(f"/api/style-experiments/{first_run}").status_code == 200
        assert client.get(first_items[0]["image_urls"][0]).status_code == 200
        assert alice


def test_member_validation(database: Database) -> None:
    app = make_app(database)
    with TestClient(app, base_url="https://testserver") as client:
        _token, alice, _session = login(client, database, "alice")
        run_id, _items = finished_dataset(client, items=1, samples=1)
        from test_style_runs import request as style_request
        style_run = app.state.experiments.store.create(alice, style_request())
        cases = [
            ([run_id, run_id], "duplicate"),
            ([str(uuid4())], "unknown"),
            ([style_run.id], "not_dataset"),
        ]
        for ids, reason in cases:
            response = client.post(URL, json={"name": "x", "experiment_ids": ids},
                                   headers=ORIGIN)
            assert response.status_code == 422
            assert reason in response.json()["message"]
        for body in ({"name": "", "experiment_ids": [run_id]},
                     {"name": "x", "experiment_ids": []},
                     {"name": "x" * 81, "experiment_ids": [run_id]},
                     {"name": "x", "experiment_ids": [str(uuid4()) for _ in range(101)]}):
            assert client.post(URL, json=body, headers=ORIGIN).status_code == 422
        assert client.get(URL).json() == {"items": []}


def test_cleanup_covers_every_member_and_set_delete_leaves_collections(
    database: Database,
) -> None:
    app = make_app(database)
    with TestClient(app, base_url="https://testserver") as client:
        login(client, database, "alice")
        first_run, first_items = finished_dataset(client, items=2, samples=2)
        second_run, second_items = finished_dataset(client, items=1, samples=2)
        other_run, other_items = finished_dataset(client, items=1, samples=1)
        collection_id = client.post(URL, json={"name": "good", "experiment_ids": [
            first_run, second_run]}, headers=ORIGIN).json()["id"]
        targets = [(first_items[0]["id"], 1), (second_items[0]["id"], 0)]
        for job_id, index in [*targets, (other_items[0]["id"], 0)]:
            assert client.put(f"/api/generations/{job_id}/images/{index}/discard",
                              headers=ORIGIN).status_code == 204
        url = f"{URL}/{collection_id}/discarded-images"
        assert client.delete(url).status_code == 403
        result = client.delete(url, headers=ORIGIN)
        assert result.status_code == 200 and result.json() == {
            "deleted_images": 2, "missing_images": 0, "failed_images": 0,
        }
        for job_id, index in targets:
            assert client.get(f"/api/generation-results/{job_id}/images/{index}").status_code == 404
        # Non-member sets are untouched.
        assert client.get(other_items[0]["image_urls"][0]).status_code == 200
        assert client.delete(url, headers=ORIGIN).json() == {
            "deleted_images": 0, "missing_images": 0, "failed_images": 0,
        }

        assert client.delete(f"/api/style-experiments/{second_run}",
                             headers=ORIGIN).status_code == 200
        summary = client.get(f"{URL}/{collection_id}").json()["summary"]
        assert [member["id"] for member in summary["members"]] == [first_run]
        assert summary["group_count"] == 2
        with sqlite3.connect(database.path) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM dataset_collection_members WHERE experiment_id = ?",
                (second_run,),
            ).fetchone()[0] == 0
