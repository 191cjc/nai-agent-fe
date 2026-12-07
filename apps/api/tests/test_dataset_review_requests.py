"""Imported training-set review requests; synthetic records, fake providers and temp DBs only."""

import sqlite3
from importlib.resources import files
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_character_runs import ReferenceProvider, database  # noqa: F401
from test_generations import INPUT, login
from test_reruns import ORIGIN, finished_run, wait

from novelai_api.app import create_app
from novelai_api.config import Settings
from novelai_api.db import SCHEMA_VERSION, Database
from novelai_api.generations import GenerationRequest, JobStore, ResultCache
from novelai_api.security import SESSION_COOKIE

URL = "/api/dataset-review-requests"


def make_app(database: Database):  # noqa: F811
    provider = ReferenceProvider()
    app = create_app(
        Settings(database.path, "https://testserver"), database,
        image_provider=provider, result_cache=ResultCache(),
    )
    app.state.experiments._interval = 0.01
    return app, provider


def request_body(items, **changes) -> dict:
    return {"version": 1, "title": "synthetic rescore", "source": "fixture scorer",
            "thresholds": {"aesthetic_min": 5.0}, "items": items, **changes}


def dataset_jobs(client: TestClient) -> tuple[dict, list[dict]]:
    run = finished_run(client, sample_count=2)
    page = client.get(f"/api/style-experiments/{run['id']}?limit=10").json()
    return run, page["items"]


def create(client: TestClient, items, **changes) -> dict:
    response = client.post(URL, json=request_body(items, **changes), headers=ORIGIN)
    assert response.status_code == 201, response.json()
    return response.json()


def decide(client: TestClient, request_id: str, decision: str, **target) -> dict:
    response = client.post(f"{URL}/{request_id}/decisions",
                           json={"decision": decision, **target}, headers=ORIGIN)
    assert response.status_code == 200, response.json()
    return response.json()


def view(client: TestClient, job_id: str) -> dict:
    return client.get(f"/api/generations/{job_id}").json()


def test_import_rejects_foreign_unfinished_non_dataset_out_of_range_duplicate_and_oversize(
    database: Database,  # noqa: F811
) -> None:
    app, provider = make_app(database)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.post(URL, json=request_body([]), headers=ORIGIN).status_code == 401
        login(client, database, "bob")
        _bob_run, bob_jobs = dataset_jobs(client)
        _token, _user, session = login(client, database, "alice")
        _run, jobs = dataset_jobs(client)
        ordinary = client.post("/api/generations", json=INPUT, headers=ORIGIN).json()["id"]
        wait(client, f"/api/generations/{ordinary}", lambda job: job["status"] == "succeeded")
        failed = jobs[2]["id"]
        with database.connect(write=True) as connection:
            connection.execute("UPDATE generation_jobs SET status = 'failed' WHERE id = ?",
                               (failed,))
        good = {"job_id": jobs[0]["id"], "image_index": 0, "action": "discard"}
        calls = len(provider.calls)

        assert client.post(URL, json=request_body([good])).status_code == 403  # Origin
        refused = client.post(URL, json=request_body([
            good,
            {"job_id": bob_jobs[0]["id"], "image_index": 0, "action": "discard"},
            {"job_id": ordinary, "image_index": 0, "action": "mirror"},
            {"job_id": jobs[0]["id"], "image_index": 2, "action": "discard"},
            {"job_id": failed, "image_index": 0, "action": "discard"},
            {"job_id": str(uuid4()), "image_index": 0, "action": "discard"},
            {**good, "reason": "duplicate"},
            {"job_id": jobs[0]["id"], "image_index": 0, "action": "add_tags", "tags": ["hat"]},
        ]), headers=ORIGIN)
        assert refused.status_code == 422
        body = refused.json()
        assert body["code"] == "invalid_review_items" and body["invalid_count"] == 6
        assert body["items"] == [
            {"item_no": 2, "reason": "not_found"}, {"item_no": 3, "reason": "not_dataset"},
            {"item_no": 4, "reason": "not_found"}, {"item_no": 5, "reason": "not_found"},
            {"item_no": 6, "reason": "not_found"}, {"item_no": 7, "reason": "duplicate"},
        ]
        # The foreign and missing targets are indistinguishable.
        assert bob_jobs[0]["id"] not in refused.text

        for invalid_items, numbers in (
            ([good, {**good, "action": "add_tags"}], [2]),
            ([{**good, "tags": ["hat"]}], [1]),
            ([good, {**good, "action": "remove_tags", "tags": ["a, b"]}], [2]),
            ([{**good, "image_index": 8}, {**good, "scores": {f"k{n}": 1 for n in range(33)}}],
             [1, 2]),
            ([{**good, "reason": "x" * 65}], [1]),
            ([{**good, "action": "add_tags", "tags": [f"t{n}" for n in range(65)]}], [1]),
            ([{**good, "job_id": "not-a-uuid"}], [1]),
        ):
            response = client.post(URL, json=request_body(invalid_items), headers=ORIGIN)
            assert response.status_code == 422, invalid_items
            assert response.json()["code"] == "review_request_invalid"
            assert [item["item_no"] for item in response.json()["items"]] == numbers
        for body in (request_body([good], version=2), request_body([good], title=" "),
                     request_body([]), request_body([good] * 20_001)):
            response = client.post(URL, json=body, headers=ORIGIN)
            assert response.status_code == 422
            assert response.json()["code"] == "review_request_invalid"
        nan = ('{"version": 1, "title": "t", "items": [{"job_id": "' + jobs[0]["id"]
               + '", "image_index": 0, "action": "discard", "scores": {"a": NaN}}]}')
        response = client.post(URL, content=nan, headers={
            **ORIGIN, "Content-Type": "application/json"})
        assert response.status_code == 422

        assert client.get(URL).json() == {"items": [], "next_offset": None}
        with database.connect() as connection:
            count = connection.execute("SELECT COUNT(*) FROM dataset_review_items").fetchone()[0]
            assert count == 0
        assert len(provider.calls) == calls

        created = create(client, [good, {
            "job_id": jobs[0]["id"], "image_index": 1, "action": "add_tags",
            "tags": [" long   hair ", "hat", "hat"], "scores": {"hat": 0.8}, "reason": "tagger",
        }])
        assert created["item_count"] == 2 and created["pending_count"] == 2
        assert created["action_counts"] == {"discard": 1, "add_tags": 1}
        assert created["score_keys"] == ["hat"]
        assert created["thresholds"] == {"aesthetic_min": 5.0}
        items = client.get(f"{URL}/{created['id']}/items").json()["items"]
        assert items[1]["tags"] == ["long hair", "hat"]

        # Other owners see nothing: list, detail, items, decisions and delete are safe 404s.
        login(client, database, "bob")
        assert client.get(URL).json()["items"] == []
        for response in (
            client.get(f"{URL}/{created['id']}"),
            client.get(f"{URL}/{created['id']}/items"),
            client.post(f"{URL}/{created['id']}/decisions",
                        json={"decision": "accept", "item_nos": [1]}, headers=ORIGIN),
            client.delete(f"{URL}/{created['id']}", headers=ORIGIN),
        ):
            assert (response.status_code, response.json()["code"]) == (404, "not_found")
        client.cookies.clear()
        client.cookies.set(SESSION_COOKIE, session)
        assert view(client, jobs[0]["id"])["discarded_images"] == []


def test_accept_reject_undo_apply_and_revert_each_action(
    database: Database,  # noqa: F811
) -> None:
    app, provider = make_app(database)
    with TestClient(app, base_url="https://testserver") as client:
        login(client, database, "alice")
        _run, jobs = dataset_jobs(client)
        first, second = jobs[0]["id"], jobs[1]["id"]
        # A manual discard before the request: undoing an accepted duplicate must keep it.
        assert client.put(f"/api/generations/{second}/images/0/discard",
                          headers=ORIGIN).status_code == 204
        before = view(client, first)
        calls = len(provider.calls)
        request = create(client, [
            {"job_id": first, "image_index": 0, "action": "discard", "reason": "low_aesthetic",
             "scores": {"aesthetic": 3.1, "heads": 1}},
            {"job_id": first, "image_index": 1, "action": "mirror", "reason": "strap_side"},
            {"job_id": first, "image_index": 1, "action": "add_tags", "tags": ["hat", "smile"]},
            {"job_id": first, "image_index": 1, "action": "remove_tags", "tags": ["smile", "sky"]},
            {"job_id": second, "image_index": 0, "action": "discard"},
        ])
        request_id = request["id"]

        assert decide(client, request_id, "accept", item_nos=[1, 2]) == {
            "accepted": 2, "rejected": 0, "reset": 0, "unchanged": 0, "failed": 0,
            "failures": [], "items": [
                {"item_no": 1, "status": "accepted", "decided_at": pytest.approx(
                    before["updated_at"], abs=60)},
                {"item_no": 2, "status": "accepted", "decided_at": pytest.approx(
                    before["updated_at"], abs=60)},
            ],
        }
        current = view(client, first)
        assert current["discarded_images"] == [0] and current["mirrored_images"] == [1]
        assert current["parameters"] == before["parameters"]
        assert current["image_urls"] == before["image_urls"]

        # Tag edits: the later acceptance wins for a tag named by both items.
        decide(client, request_id, "accept", item_nos=[3])
        assert view(client, first)["caption_tag_edits"] == {
            "1": {"add": ["hat", "smile"], "remove": []}}
        decide(client, request_id, "accept", item_nos=[4])
        assert view(client, first)["caption_tag_edits"] == {
            "1": {"add": ["hat"], "remove": ["smile", "sky"]}}
        listed = client.get(f"/api/style-experiments/{_run['id']}?limit=10").json()["items"]
        assert listed[0]["caption_tag_edits"] == view(client, first)["caption_tag_edits"]
        assert listed[1]["caption_tag_edits"] == {}
        # Undoing the earlier add replays the remaining accepted edits.
        assert decide(client, request_id, "undo", item_nos=[3])["reset"] == 1
        assert view(client, first)["caption_tag_edits"] == {
            "1": {"add": [], "remove": ["smile", "sky"]}}
        # Rejecting an accepted item reverts it too; rejecting again is unchanged.
        assert decide(client, request_id, "reject", item_nos=[4])["rejected"] == 1
        assert view(client, first)["caption_tag_edits"] == {}
        assert decide(client, request_id, "reject", item_nos=[4])["unchanged"] == 1
        with database.connect() as connection:
            assert connection.execute("SELECT COUNT(*) FROM image_caption_tags").fetchone()[0] == 0

        # Undo discard/mirror removes the marks this request created.
        result = decide(client, request_id, "undo", item_nos=[1, 2, 99])
        assert (result["reset"], result["failed"]) == (2, 1)
        assert result["failures"] == [{"item_no": 99, "code": "not_found"}]
        assert result["items"] == [{"item_no": 1, "status": "pending", "decided_at": None},
                                   {"item_no": 2, "status": "pending", "decided_at": None}]
        current = view(client, first)
        assert current["discarded_images"] == [] and current["mirrored_images"] == []

        # The pre-existing manual discard survives accept + undo of a matching item.
        decide(client, request_id, "accept", item_nos=[5])
        decide(client, request_id, "undo", item_nos=[5])
        assert view(client, second)["discarded_images"] == [0]

        # Two requests proposing the same discard: undoing one keeps the other's mark.
        other = create(client, [{"job_id": first, "image_index": 0, "action": "discard"}])
        decide(client, request_id, "accept", item_nos=[1])
        decide(client, other["id"], "accept", item_nos=[1])
        decide(client, request_id, "undo", item_nos=[1])
        assert view(client, first)["discarded_images"] == [0]
        decide(client, other["id"], "undo", item_nos=[1])
        assert view(client, first)["discarded_images"] == []

        summary = client.get(f"{URL}/{request_id}").json()
        assert (summary["pending_count"], summary["accepted_count"],
                summary["rejected_count"]) == (4, 0, 1)
        assert len(provider.calls) == calls  # decisions never generate


def test_purged_images_fail_per_item_and_batches_count_in_one_pass(
    database: Database,  # noqa: F811
) -> None:
    app, _provider = make_app(database)
    with TestClient(app, base_url="https://testserver") as client:
        _token, user, _session = login(client, database, "alice")
        run, jobs = dataset_jobs(client)
        first, second, third = (job["id"] for job in jobs)
        request = create(client, [
            {"job_id": first, "image_index": 1, "action": "discard", "scores": {"aesthetic": 2}},
            {"job_id": first, "image_index": 1, "action": "add_tags", "tags": ["hat"]},
            {"job_id": second, "image_index": 0, "action": "discard", "scores": {"aesthetic": 4}},
            {"job_id": second, "image_index": 1, "action": "mirror", "scores": {"aesthetic": 1}},
            {"job_id": third, "image_index": 0, "action": "add_tags", "tags": ["sky"]},
            {"job_id": third, "image_index": 1, "action": "remove_tags", "tags": ["sky"],
             "scores": {"aesthetic": 9}},
        ])
        request_id = request["id"]
        # Permanent cleanup intent on first/1 (pending physical deletion counts as purged).
        store = JobStore(database)
        assert store.set_discarded(user, first, 1, True)
        assert store.begin_discarded_cleanup(user, run["id"]) == ("ready", [(first, 1)])

        result = decide(client, request_id, "accept", filter={"action": "discard"})
        assert {key: result[key] for key in ("accepted", "failed", "unchanged")} == {
            "accepted": 1, "failed": 1, "unchanged": 0}
        assert result["failures"] == [{"item_no": 1, "code": "image_purged"}]
        assert result["items"] == []
        assert view(client, second)["discarded_images"] == [0]

        result = decide(client, request_id, "accept", filter={"status": "pending"})
        assert {key: result[key] for key in ("accepted", "failed", "unchanged")} == {
            "accepted": 3, "failed": 2, "unchanged": 0}
        assert result["failures"] == [{"item_no": 1, "code": "image_purged"},
                                      {"item_no": 2, "code": "image_purged"}]
        assert view(client, second)["mirrored_images"] == [1]
        assert view(client, first)["caption_tag_edits"] == {}
        assert view(client, third)["caption_tag_edits"] == {
            "0": {"add": ["sky"], "remove": []}, "1": {"add": [], "remove": ["sky"]}}

        result = decide(client, request_id, "accept", filter={})
        assert (result["accepted"], result["unchanged"], result["failed"]) == (0, 4, 2)
        page = client.get(f"{URL}/{request_id}/items", params={"status": "pending"}).json()
        assert [item["item_no"] for item in page["items"]] == [1, 2]
        assert page["items"][0]["purged"] is True and page["items"][0]["discarded"] is True

        # Undo of all accepted items in one transaction restores every mark.
        result = decide(client, request_id, "undo", filter={"status": "accepted"})
        assert result["reset"] == 4
        assert view(client, second)["discarded_images"] == []
        assert view(client, second)["mirrored_images"] == []
        assert view(client, third)["caption_tag_edits"] == {}
        assert client.post(f"{URL}/{request_id}/decisions", json={
            "decision": "accept", "item_nos": [1], "filter": {}}, headers=ORIGIN).status_code == 422
        assert client.post(f"{URL}/{request_id}/decisions", json={
            "decision": "accept"}, headers=ORIGIN).status_code == 422
        assert client.post(f"{URL}/{request_id}/decisions", json={
            "decision": "accept", "item_nos": [1]}).status_code == 403


def test_item_pages_filter_sort_by_score_and_report_current_marks(
    database: Database,  # noqa: F811
) -> None:
    app, _provider = make_app(database)
    with TestClient(app, base_url="https://testserver") as client:
        login(client, database, "alice")
        run, jobs = dataset_jobs(client)
        first, second = jobs[0]["id"], jobs[1]["id"]
        request = create(client, [
            {"job_id": first, "image_index": 0, "action": "discard", "scores": {"aesthetic": 3}},
            {"job_id": first, "image_index": 1, "action": "discard", "scores": {"aesthetic": 1}},
            {"job_id": second, "image_index": 0, "action": "mirror"},
            {"job_id": second, "image_index": 1, "action": "discard",
             "scores": {"aesthetic": 2.5, "head count": 2}},
        ])
        items_url = f"{URL}/{request['id']}/items"
        assert request["score_keys"] == ["aesthetic", "head count"]
        page = client.get(items_url, params={"action": "discard", "sort": "score_asc",
                                             "score_key": "aesthetic", "limit": 2}).json()
        assert [item["item_no"] for item in page["items"]] == [2, 4]
        assert (page["total"], page["next_offset"]) == (3, 2)
        page = client.get(items_url, params={"sort": "score_desc", "score_key": "aesthetic",
                                             "offset": 2}).json()
        # Items without the score always sort last.
        assert [item["item_no"] for item in page["items"]] == [2, 3]
        page = client.get(items_url, params={"sort": "score_desc",
                                             "score_key": "head count"}).json()
        assert [item["item_no"] for item in page["items"]][0] == 4
        item = client.get(items_url).json()["items"][2]
        assert item == {
            "item_no": 3, "job_id": second, "image_index": 0, "action": "mirror", "tags": [],
            "scores": {}, "reason": None, "status": "pending", "decided_at": None,
            "image_url": f"/api/generation-results/{second}/images/0",
            "experiment_id": run["id"], "ordinal": "2",
            "discarded": False, "mirrored": False, "purged": False,
        }
        assert item["image_url"] == jobs[1]["image_urls"][0]
        assert client.put(f"/api/generations/{second}/images/0/mirror",
                          headers=ORIGIN).status_code == 204
        assert client.get(items_url).json()["items"][2]["mirrored"] is True
        assert client.get(items_url, params={"status": "accepted"}).json() == {
            "items": [], "total": 0, "next_offset": None}
        for params in ({"action": "rename"}, {"status": "done"}, {"sort": "random"},
                       {"limit": 0}, {"limit": 201}):
            assert client.get(items_url, params=params).status_code == 422
        assert client.get(f"{URL}/{uuid4()}/items").status_code == 404
        assert client.get(f"{URL}/not-a-uuid").status_code == 422


def test_delete_request_and_cascade_with_deleted_training_set(
    database: Database,  # noqa: F811
) -> None:
    app, _provider = make_app(database)
    with TestClient(app, base_url="https://testserver") as client:
        login(client, database, "alice")
        run, jobs = dataset_jobs(client)
        first = jobs[0]["id"]
        unused = create(client, [{"job_id": first, "image_index": 0, "action": "discard"}])
        request = create(client, [
            {"job_id": first, "image_index": 0, "action": "add_tags", "tags": ["hat"]},
        ])
        assert client.delete(f"{URL}/{unused['id']}").status_code == 403
        assert client.delete(f"{URL}/{unused['id']}", headers=ORIGIN).status_code == 204
        assert client.delete(f"{URL}/{unused['id']}", headers=ORIGIN).status_code == 404
        decide(client, request["id"], "accept", item_nos=[1])
        refused = client.delete(f"{URL}/{request['id']}", headers=ORIGIN)
        assert (refused.status_code, refused.json()["code"]) == (409, "request_has_accepted")
        listed = client.get(URL).json()["items"]
        assert [item["id"] for item in listed] == [request["id"]]

        assert client.delete(f"/api/style-experiments/{run['id']}",
                             headers=ORIGIN).status_code == 200
        with database.connect() as connection:
            for table in ("dataset_review_items", "image_caption_tags"):
                assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        summary = client.get(f"{URL}/{request['id']}").json()
        assert summary["item_count"] == 0
        assert client.delete(f"{URL}/{request['id']}", headers=ORIGIN).status_code == 204


def test_schema27_upgrade_preserves_rows_and_readiness_probes_new_tables(
    tmp_path: Path,
) -> None:
    upgraded = Database(tmp_path / "synthetic-schema27.sqlite3")
    with sqlite3.connect(upgraded.path) as connection:
        for resource in sorted(files("novelai_api").joinpath("migrations").iterdir(),
                               key=lambda resource: resource.name):
            if resource.name.endswith(".sql") and resource.name <= "0027_comfy_training_sets.sql":
                connection.executescript(resource.read_text())
                if resource.name == "0018_experiment_membership.sql":
                    Database._backfill_experiment_membership(connection)
                    connection.execute("PRAGMA user_version = 18")
                    connection.commit()
        connection.execute("INSERT INTO users VALUES ('synthetic-owner', 'Synthetic', 1)")
    store = JobStore(upgraded)
    job_id = store.create("synthetic-owner", GenerationRequest(**INPUT, seed=5))
    assert store.set_discarded("synthetic-owner", job_id, 0, True)
    with upgraded.connect() as connection:
        before = [tuple(row) for row in connection.execute("SELECT rowid, * FROM generation_jobs")]
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 27
    assert not upgraded.check_ready()

    upgraded.migrate()
    upgraded.migrate()
    assert upgraded.check_ready()
    assert SCHEMA_VERSION == 28
    with upgraded.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 28
        assert [tuple(row) for row in connection.execute(
            "SELECT rowid, * FROM generation_jobs")] == before
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
    assert store.discarded("synthetic-owner", [job_id]) == {job_id: [0]}
    assert store.caption_tag_edits("synthetic-owner", [job_id]) == {job_id: {}}

    # Readiness fails when any review table or probed column is missing.
    for statement in ("DROP TABLE image_caption_tags", "DROP TABLE dataset_review_items"):
        probe = Database(tmp_path / f"probe-{len(statement)}.sqlite3")
        probe.migrate()
        with probe.connect(write=True) as connection:
            connection.execute(statement)
        assert not probe.check_ready()
