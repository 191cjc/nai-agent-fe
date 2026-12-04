"""Uploaded LoRA training sets: zip processing, streamed upload, training (synthetic data only)."""

import io
import json
import stat
import tarfile
import uuid
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from test_comfy_provision import ready_server
from test_comfy_servers import private_key  # noqa: F401
from test_comfy_training import (  # noqa: F401
    ORIGIN,
    WORK,
    TrainingConnector,
    client_for,
    database,
    provider,
    wait,
)
from test_generations import login

from novelai_api.comfy import training_sets
from novelai_api.comfy.training_sets import (
    TrainingSetError,
    TrainingSetStore,
    caption_text,
    process_zip,
)
from novelai_api.db import Database
from novelai_api.security import SESSION_COOKIE


def picture(size=(64, 48), *, mode="RGB", color=(200, 30, 30), fmt="PNG", **save) -> bytes:
    output = io.BytesIO()
    Image.new(mode, size, color).save(output, format=fmt, **save)
    return output.getvalue()


def make_zip(entries: dict[str, bytes], *, compression=zipfile.ZIP_DEFLATED) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return output.getvalue()


def process(tmp_path: Path, entries: dict[str, bytes], **options) -> dict:
    zip_path = tmp_path / "upload.zip"
    zip_path.write_bytes(make_zip(entries, **options))
    return process_zip(zip_path, tmp_path / "data")


def error(tmp_path: Path, entries: dict[str, bytes]) -> TrainingSetError:
    with pytest.raises(TrainingSetError) as raised:
        process(tmp_path, entries)
    assert not (tmp_path / "data").exists()
    assert not list(tmp_path.glob(".tmp-*"))
    return raised.value


def test_caption_text_joins_lines_and_strips_bom() -> None:
    assert caption_text("﻿1girl,  smile\r\nwhite hair,\n\n".encode()) == \
        "1girl, smile, white hair"
    assert caption_text(b"  \n ") == ""
    with pytest.raises(UnicodeDecodeError):
        caption_text(b"\xff\xfe\x00bad")


def test_process_zip_converts_pairs_in_path_order(tmp_path: Path) -> None:
    rotated = Image.new("RGB", (60, 30), (0, 0, 255))
    exif = rotated.getexif()
    exif[0x0112] = 6
    jpeg = io.BytesIO()
    rotated.save(jpeg, format="JPEG", exif=exif)
    result = process(tmp_path, {
        "set/b/002.jpg": jpeg.getvalue(), "set/b/002.txt": "﻿blue,\nrotated".encode(),
        "set/a/001.png": picture(mode="RGBA", color=(0, 0, 0, 0)), "set/a/001.txt": b"clear",
        "set/big.webp": picture((5000, 3000), fmt="WEBP"), "set/big.txt": b"big one",
        "set/orphan.txt": b"no picture", "set/readme.md": b"x", "__MACOSX/._001.png": b"x",
        "set/.hidden.png": b"x",
    })
    assert result == {"image_count": 3, "byte_size": result["byte_size"], "ignored_count": 4}
    data = tmp_path / "data"
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    names = sorted(path.name for path in data.iterdir())
    assert names == ["00001.png", "00001.txt", "00002.png", "00002.txt", "00003.png",
                     "00003.txt", "manifest.json"]
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in data.iterdir())
    # Sorted by original path: set/a/001, set/b/002, set/big.
    first = Image.open(data / "00001.png")
    assert first.mode == "RGB" and first.getpixel((0, 0)) == (255, 255, 255)
    assert (data / "00001.txt").read_text() == "clear\n"
    second = Image.open(data / "00002.png")
    assert second.size == (30, 60)  # EXIF rotation applied
    assert not {key for key in second.info if key != "dpi"}
    assert (data / "00002.txt").read_text() == "blue, rotated\n"
    assert Image.open(data / "00003.png").size == (4096, 2458)
    manifest = json.loads((data / "manifest.json").read_text())
    assert [entry["name"] for entry in manifest] == ["00001", "00002", "00003"]
    assert result["byte_size"] == sum(entry["png"][0] + entry["txt"][0] for entry in manifest)


@pytest.mark.parametrize(("entries", "code", "names"), [
    ({"a.png": picture()}, "comfy_training_set_caption_missing", ["a.png"]),
    ({"a.png": picture(), "a.txt": b" \n"}, "comfy_training_set_caption_empty", ["a.txt"]),
    ({"a.png": picture(), "a.txt": b"x" * 4001}, "comfy_training_set_caption_invalid",
     ["a.txt"]),
    ({"a.png": picture(), "a.txt": b"\xff\xfe"}, "comfy_training_set_caption_invalid",
     ["a.txt"]),
    ({"x/a.png": picture(), "y/a.jpg": picture(fmt="JPEG"), "x/a.txt": b"c"},
     "comfy_training_set_duplicate_name", ["x/a.png", "y/a.jpg"]),
    ({"a.png": b"not a picture", "a.txt": b"c", "b.png": picture(), "b.txt": b"c"},
     "comfy_training_set_image_invalid", ["a.png"]),
    ({"readme.md": b"x", "a.txt": b"c"}, "comfy_training_set_empty", []),
])
def test_process_zip_rejects_bad_sets(tmp_path: Path, entries, code, names) -> None:
    raised = error(tmp_path, entries)
    assert (raised.code, raised.names) == (code, names)


def test_process_zip_limits(tmp_path: Path, monkeypatch) -> None:
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(TrainingSetError) as raised:
        process_zip(bad, tmp_path / "data")
    assert raised.value.code == "comfy_training_set_zip_invalid"
    # A highly compressible member is treated as a zip bomb.
    assert error(tmp_path, {"a.png": b"\0" * (3 * 1024 ** 2), "a.txt": b"c"}).code == \
        "comfy_training_set_zip_bomb"
    monkeypatch.setattr(training_sets, "MAX_IMAGES", 2)
    entries = {f"{i}.png": picture() for i in range(3)} | {f"{i}.txt": b"c" for i in range(3)}
    assert error(tmp_path, entries).code == "comfy_training_set_too_many"
    monkeypatch.setattr(training_sets, "MAX_ENTRIES", 3)
    assert error(tmp_path, entries).code == "comfy_training_set_zip_bomb"


def test_process_zip_rejects_encrypted_members(tmp_path: Path) -> None:
    data = bytearray(make_zip({"a.png": picture(), "a.txt": b"c"},
                              compression=zipfile.ZIP_STORED))
    # Set the "encrypted" flag bit in the local and central headers of the first member.
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        index = data.index(signature)
        data[index + offset] |= 0x1
    zip_path = tmp_path / "upload.zip"
    zip_path.write_bytes(bytes(data))
    with pytest.raises(TrainingSetError) as raised:
        process_zip(zip_path, tmp_path / "data")
    assert raised.value.code == "comfy_training_set_encrypted"


def sets_of(client) -> TrainingSetStore:
    return client.app.state.comfy_training._training_sets


def upload(client, data: bytes, name="合成训练集", kind="application/zip"):
    return client.post("/api/comfy/training-sets/upload", params={"name": name}, content=data,
                       headers={**ORIGIN, "content-type": kind})


def test_upload_processes_lists_renames_and_deletes(database: Database) -> None:  # noqa: F811
    with client_for(database, TrainingConnector(), provider()) as client:
        alice = login(client, database, "alice")[2]
        assert upload(client, b"x", kind="image/png").status_code == 415
        assert upload(client, b"x", name="\x01").status_code == 422
        no_origin = client.post("/api/comfy/training-sets/upload", params={"name": "x"},
                                content=b"x", headers={"content-type": "application/zip"})
        assert no_origin.status_code == 403
        created = upload(client, make_zip({"a.png": picture(), "a.txt": b"1girl, smile"}))
        assert created.status_code == 202, created.text
        view = created.json()
        assert view["status"] == "processing" and view["name"] == "合成训练集"
        sets_of(client).wait_idle()
        ready = client.get(f"/api/comfy/training-sets/{view['id']}").json()
        assert (ready["status"], ready["image_count"], ready["ignored_count"]) == ("ready", 1, 0)
        directory = database.path.parent / "comfy-training-sets" / view["id"]
        assert not (directory / "upload.zip").exists() and (directory / "data").is_dir()

        failed = upload(client, make_zip({"a.png": picture(), "b.png": picture(),
                                          "b.txt": b"c"}), name="bad").json()
        sets_of(client).wait_idle()
        failed = client.get(f"/api/comfy/training-sets/{failed['id']}").json()
        assert (failed["status"], failed["error_code"], failed["error_detail"]) == (
            "failed", "comfy_training_set_caption_missing", ["a.png"])
        assert not (database.path.parent / "comfy-training-sets" / failed["id"] / "data").exists()

        assert [item["name"] for item in client.get("/api/comfy/training-sets").json()["items"]] \
            == ["bad", "合成训练集"]
        renamed = client.patch(f"/api/comfy/training-sets/{view['id']}", headers=ORIGIN,
                               json={"name": "改名"})
        assert renamed.status_code == 200 and renamed.json()["name"] == "改名"

        login(client, database, "bob")
        assert client.get("/api/comfy/training-sets").json()["items"] == []
        assert client.get(f"/api/comfy/training-sets/{view['id']}").status_code == 404
        assert client.delete(f"/api/comfy/training-sets/{view['id']}",
                             headers=ORIGIN).status_code == 404
        client.cookies.set(SESSION_COOKIE, alice)
        assert client.delete(f"/api/comfy/training-sets/{view['id']}",
                             headers=ORIGIN).status_code == 204
        assert not directory.exists()


def test_oversized_or_dropped_uploads_leave_nothing(database: Database,  # noqa: F811
                                                    monkeypatch) -> None:
    with client_for(database, TrainingConnector(), provider()) as client:
        login(client, database, "alice")
        monkeypatch.setattr(training_sets, "MAX_ZIP_BYTES", 10)
        too_big = upload(client, b"x" * 11)
        assert too_big.status_code == 413
        assert too_big.json()["code"] == "comfy_training_set_too_large"
        monkeypatch.setattr(training_sets, "MAX_ZIP_BYTES", 4 * 1024 ** 3)
        store = sets_of(client)
        monkeypatch.setattr(store, "_free_reserve", 1)
        monkeypatch.setattr(store, "_disk_free", lambda _path: 0)
        full = upload(client, make_zip({"a.png": picture(), "a.txt": b"c"}))
        assert full.status_code == 503
        assert client.get("/api/comfy/training-sets").json()["items"] == []
        root = database.path.parent / "comfy-training-sets"
        assert not root.exists() or not list(root.iterdir())


def test_sweep_fails_interrupted_sets_and_removes_orphans(database: Database) -> None:  # noqa: F811
    root = database.path.parent / "sets"
    store = TrainingSetStore(database, root)
    with database.connect(write=True) as connection:
        connection.execute("INSERT INTO users (id, label, created_at) VALUES ('u', 'u', 0)")
        connection.execute(
            "INSERT INTO comfy_training_sets (id, user_id, name, status, upload_size, "
            "created_at, updated_at) VALUES (?, 'u', 'n', 'processing', 1, 0, 0)",
            (known := str(uuid.uuid4()),))
    (root / known / ".tmp-x").mkdir(parents=True)
    (root / known / "upload.zip").write_bytes(b"x")
    (root / str(uuid.uuid4())).mkdir()
    store.sweep()
    assert [path.name for path in root.iterdir()] == [known]
    assert list((root / known).iterdir()) == []
    view = store.get("u", known)
    assert (view.status, view.error_code) == ("failed", "comfy_training_set_interrupted")


def test_training_from_an_uploaded_set(database: Database, private_key) -> None:  # noqa: F811
    connector = TrainingConnector()
    with client_for(database, connector, provider()) as client:
        login(client, database, "alice")
        server_id = ready_server(client, database, connector, private_key)
        entries = {"001.png": picture(color=(1, 2, 3)), "001.txt": b"1girl, smile",
                   "002.png": picture(color=(4, 5, 6)), "002.txt": b"aoqisynth, standing"}
        set_id = upload(client, make_zip(entries)).json()["id"]
        request = {"server_id": server_id, "kind": "style", "trigger": "aoqisynth",
                   "output_name": "synth_style_v1", "params": {"epochs": 2},
                   "stop_comfyui": False}
        busy = client.post("/api/comfy/trainings", headers=ORIGIN,
                           json={**request, "training_set_id": set_id})
        sets_of(client).wait_idle()
        if busy.status_code == 409:  # still processing when the request arrived
            assert busy.json()["code"] == "comfy_training_set_not_ready"
        both = client.post("/api/comfy/trainings", headers=ORIGIN, json={
            **request, "training_set_id": set_id,
            "items": [{"generation_id": str(uuid.uuid4()), "image_index": 0, "caption": "c"}]})
        assert both.status_code == 422
        assert client.post("/api/comfy/trainings", headers=ORIGIN,
                           json=request).status_code == 422
        assert client.post("/api/comfy/trainings", headers=ORIGIN, json={
            **request, "training_set_id": str(uuid.uuid4())}).status_code == 404
        if busy.status_code == 202:
            created = busy
        else:
            created = client.post("/api/comfy/trainings", headers=ORIGIN,
                                  json={**request, "training_set_id": set_id})
        assert created.status_code == 202, created.text
        assert created.json()["training_set_id"] == set_id
        assert created.json()["image_count"] == 2
        training = wait(client, created.json()["id"], lambda view: view["status"] == "training")
        with tarfile.open(fileobj=io.BytesIO(connector.uploads[f"{WORK}/dataset.tar"])) as tar:
            assert tar.getnames() == ["00001.png", "00001.txt", "00002.png", "00002.txt"]
            assert Image.open(io.BytesIO(tar.extractfile("00001.png").read())).getpixel(
                (0, 0)) == (1, 2, 3)
            assert tar.extractfile("00001.txt").read() == b"aoqisynth, 1girl, smile\n"
            assert tar.extractfile("00002.txt").read() == b"aoqisynth, standing\n"
        assert training["training_set_id"] == set_id

        # A changed file on disk is refused for the next training.
        data = database.path.parent / "comfy-training-sets" / set_id / "data"
        (data / "00001.txt").write_bytes(b"tampered\n")
        connector.status = ["state=exited\nexit_code=1\n"]
        wait(client, training["id"], lambda view: view["status"] == "failed")
        again = client.post("/api/comfy/trainings", headers=ORIGIN,
                            json={**request, "output_name": "synth_style_v2",
                                  "training_set_id": set_id})
        failed = wait(client, again.json()["id"], lambda view: view["status"] == "failed")
        assert failed["error_code"] == "comfy_training_source_not_found"
