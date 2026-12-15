"""Operator import of external ComfyUI images (synthetic PNGs only)."""

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from support.db import clone_migrated_db
from test_generations import login

from novelai_api.app import create_app
from novelai_api.comfy.images import IMAGE_DIRECTORY, ComfyImageStore
from novelai_api.comfy.importer import ImportRefused, import_images, load_manifest, resolve_user
from novelai_api.config import Settings
from novelai_api.db import Database

ORIGIN = {"Origin": "https://testserver"}


def _png(path: Path, size: tuple[int, int]) -> None:
    buffer = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buffer, "PNG")
    path.write_bytes(buffer.getvalue())


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return clone_migrated_db(tmp_path / "state" / "novelai.sqlite3")


def test_import_creates_completed_run_that_can_be_pruned(database: Database,
                                                         tmp_path: Path) -> None:
    app = create_app(Settings(database.path, "https://testserver"), database)
    source = tmp_path / "source"
    source.mkdir()
    for index in range(3):
        _png(source / f"{index}.png", (64 + index, 96))
    manifest = source / "manifest.json"
    manifest.write_text(json.dumps({"name": "候选", "images": [
        {"path": f"{index}.png", "seed": 100 + index} for index in range(3)]}))
    store = ComfyImageStore(database.path.parent / IMAGE_DIRECTORY)
    with TestClient(app, base_url="https://testserver") as client:
        login(client, database, "alice")
        user_id = resolve_user(database, "alice")
        name, workflow, entries = load_manifest(manifest)
        result = import_images(database, store, user_id, name, workflow, entries)
        assert result["images"] == 3
        page = client.get("/api/comfy/runs").json()["items"]
        assert [(r["template_name"], r["status"], r["image_count"]) for r in page] == [
            ("候选", "completed", 3)]
        detail = client.get(f"/api/comfy/runs/{result['run_id']}").json()
        assert [(i["ordinal"], i["seed"], len(i["images"])) for i in detail["items"]] == [
            (1, "100", 1), (2, "101", 1), (3, "102", 1)]
        image = detail["items"][1]["images"][0]
        assert (image["width"], image["height"]) == (65, 96)
        assert client.get(f"/api/comfy/images/{image['id']}").content == \
            (source / "1.png").read_bytes()
        assert client.delete(f"/api/comfy/images/{image['id']}", headers=ORIGIN).status_code == 204
        remaining = client.get(f"/api/comfy/runs/{result['run_id']}").json()["items"]
        assert [len(i["images"]) for i in remaining] == [1, 0, 1]
        bob = TestClient(app, base_url="https://testserver")
        login(bob, database, "bob")
        assert bob.get(f"/api/comfy/runs/{result['run_id']}").status_code == 404


def test_import_refuses_bad_input_without_leaving_files(database: Database,
                                                        tmp_path: Path) -> None:
    store = ComfyImageStore(database.path.parent / IMAGE_DIRECTORY)
    good, bad = tmp_path / "good.png", tmp_path / "bad.png"
    _png(good, (32, 32))
    bad.write_bytes(b"not an image")
    with pytest.raises(ImportRefused):
        import_images(database, store, "missing-user-is-not-checked-here", "x", None, [])
    from novelai_api.comfy.importer import ImportEntry
    with pytest.raises(ImportRefused):
        import_images(database, store, "u", "x", None, [ImportEntry(good), ImportEntry(bad)])
    with pytest.raises(ImportRefused):
        import_images(database, store, "u", "x", {"1": {"inputs": {}}}, [ImportEntry(good)])
    assert not store.root.exists() or not any(store.root.iterdir())
    with pytest.raises(ImportRefused):
        resolve_user(database, "nobody")
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM comfy_runs").fetchone()[0] == 0
