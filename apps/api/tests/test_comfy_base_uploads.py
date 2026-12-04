"""Owner-uploaded repaint bases: normalisation, store, routes and scene runs (synthetic images)."""

import io
import stat
import uuid
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError
from test_comfy_runs import ORIGIN, make_client, wait_run
from test_comfy_scene_runs import (  # noqa: F401
    IMPACT,
    SceneComfy,
    SceneConnector,
    database,
    duo_scene,
    ready_server,
)
from test_comfy_servers import host_key, private_key  # noqa: F401
from test_generations import login

from novelai_api.comfy.base_uploads import (
    MAX_UPLOAD_BYTES,
    BaseUploadStore,
    normalise_base,
    target_size,
)
from novelai_api.comfy.scene import ComfyScene
from novelai_api.comfy.servers import ComfyFailure
from novelai_api.db import Database


def picture(size, *, mode="RGB", color=(200, 30, 30), fmt="PNG", **save) -> bytes:
    image = Image.new(mode, size, color)
    output = io.BytesIO()
    image.save(output, format=fmt, **save)
    return output.getvalue()


def decode(png: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(png))
    image.load()
    return image


def test_target_size_is_about_one_megapixel_in_multiples_of_eight() -> None:
    assert target_size(3000, 2000) == (1256, 840)
    assert target_size(500, 500) == (1024, 1024)
    assert target_size(1216, 832) == (1216, 832)  # NovelAI sizes stay pixel-identical
    assert target_size(832, 1216) == (832, 1216)
    assert target_size(1215, 832) != (1215, 832)  # not a multiple of 8
    for width, height in ((4000, 1000), (1000, 4000), (777, 1333), (64, 100)):
        w, h = target_size(width, height)
        assert w % 8 == 0 and h % 8 == 0 and 256 <= w <= 4096 and 256 <= h <= 4096
        assert 0.8 < w * h / (1024 * 1024) < 1.2
        assert abs(w / h - width / height) < 0.02 * width / height


def test_normalise_scales_crops_and_drops_metadata() -> None:
    png, width, height, source_w, source_h = normalise_base(
        picture((3000, 2000), fmt="JPEG", quality=80))
    assert (width, height, source_w, source_h) == (1256, 840, 3000, 2000)
    image = decode(png)
    assert image.format == "PNG" and image.mode == "RGB" and image.size == (1256, 840)
    assert not {key for key in image.info if key not in ("dpi",)}
    same = picture((1216, 832))
    png, *size = normalise_base(same)
    assert size == [1216, 832, 1216, 832]
    assert decode(png).getpixel((10, 10)) == (200, 30, 30)


def test_normalise_applies_exif_rotation_and_flattens_transparency() -> None:
    image = Image.new("RGB", (600, 300), (0, 0, 255))
    exif = image.getexif()
    exif[0x0112] = 6  # rotate 90°: the picture is displayed upright as 300×600
    output = io.BytesIO()
    image.save(output, format="JPEG", exif=exif)
    _png, width, height, source_w, source_h = normalise_base(output.getvalue())
    assert (source_w, source_h) == (300, 600) and height > width
    clear = picture((512, 512), mode="RGBA", color=(0, 0, 0, 0))
    png, *_ = normalise_base(clear)
    assert decode(png).getpixel((5, 5)) == (255, 255, 255)
    webp, *_ = normalise_base(picture((800, 800), fmt="WEBP"))
    assert decode(webp).size == (1024, 1024)


def test_normalise_rejects_bad_pictures() -> None:
    cases = [
        (b"", 413, "comfy_base_upload_too_large"),
        (b"x" * (MAX_UPLOAD_BYTES + 1), 413, "comfy_base_upload_too_large"),
        (b"not a picture", 422, "comfy_base_upload_invalid"),
        (picture((64, 64), fmt="GIF"), 422, "comfy_base_upload_invalid"),
        (picture((2050, 500)), 422, "comfy_base_upload_aspect"),
        (picture((9000, 3000)), 422, "comfy_base_upload_invalid"),
    ]
    for data, status, code in cases:
        with pytest.raises(ComfyFailure) as raised:
            normalise_base(data)
        assert (raised.value.status, raised.value.code) == (status, code)
    normalise_base(picture((2000, 500)))  # exactly 4:1 is fine


def owners(database: Database) -> tuple[str, str]:  # noqa: F811
    ids = []
    with database.connect(write=True) as connection:
        for label in ("alice", "bob"):
            user_id = str(uuid.uuid4())
            connection.execute("INSERT INTO users (id, label, created_at) VALUES (?, ?, 0)",
                               (user_id, label))
            ids.append(user_id)
    return ids[0], ids[1]


def test_store_dedupes_isolates_owners_and_deletes_files(database: Database) -> None:  # noqa: F811
    root = database.path.parent / "comfy-base-uploads"
    store = BaseUploadStore(database, root)
    alice, bob = owners(database)
    first = store.add(alice, picture((3000, 2000)))
    assert store.add(alice, picture((3000, 2000))).id == first.id  # same picture
    other = store.add(alice, picture((800, 1200), color=(1, 2, 3)))
    assert [item.id for item in store.list(alice)] == [other.id, first.id]  # newest first
    assert store.list(bob) == []
    assert store.read(bob, first.id) is None
    with pytest.raises(ComfyFailure) as raised:
        store.delete(bob, first.id)
    assert raised.value.status == 404
    directory = root / first.id
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / "base.png").stat().st_mode) == 0o600
    assert decode(store.read(alice, first.id)).size == (first.width, first.height)
    assert store.thumbnail(alice, first.id)[:4] == b"RIFF"
    (directory / ".base.png.thumb.webp").unlink()
    assert store.thumbnail(alice, first.id)[:4] == b"RIFF"  # rendered again on demand
    store.delete(alice, first.id)
    assert not directory.exists() and store.read(alice, first.id) is None
    with database.connect() as connection:
        rows = connection.execute("SELECT id, width, source_width FROM comfy_base_uploads"
                                  ).fetchall()
    assert [tuple(row) for row in rows] == [(other.id, other.width, 800)]


def test_store_refuses_without_disk_reserve(database: Database) -> None:  # noqa: F811
    store = BaseUploadStore(database, database.path.parent / "uploads", free_reserve_bytes=10,
                            disk_free=lambda _path: 0)
    alice, _bob = owners(database)
    with pytest.raises(ComfyFailure) as raised:
        store.add(alice, picture((512, 512)))
    assert raised.value.code == "result_storage_unavailable"
    assert store.list(alice) == []


def test_scene_base_needs_exactly_one_source() -> None:
    upload = str(uuid.uuid4())
    scene = ComfyScene.model_validate({"base": {"upload_id": upload}})
    assert str(scene.base.upload_id) == upload and scene.base.generation_id is None
    old = ComfyScene.model_validate({"base": {"generation_id": upload, "image_index": 2}})
    assert old.base.upload_id is None and old.base.image_index == 2
    for base in ({}, {"generation_id": upload, "upload_id": upload}):
        with pytest.raises(ValidationError):
            ComfyScene.model_validate({"base": base})


def test_upload_routes_and_a_scene_run_on_an_uploaded_base(
    database: Database, private_key: Path,  # noqa: F811
) -> None:
    comfy = SceneComfy()
    comfy.classes |= IMPACT
    connector = SceneConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        assert client.post("/api/comfy/base-uploads", content=b"x", headers={
            **ORIGIN, "content-type": "image/gif"}).status_code == 415
        too_narrow = client.post("/api/comfy/base-uploads", content=picture((2050, 500)),
                                 headers={**ORIGIN, "content-type": "image/png"})
        assert too_narrow.status_code == 422
        assert too_narrow.json()["code"] == "comfy_base_upload_aspect"
        no_origin = client.post("/api/comfy/base-uploads", content=picture((600, 900)),
                                headers={"content-type": "image/png"})
        assert no_origin.status_code == 403
        created = client.post("/api/comfy/base-uploads", content=picture((600, 900)),
                              headers={**ORIGIN, "content-type": "image/png"})
        assert created.status_code == 201, created.text
        upload = created.json()
        assert (upload["source_width"], upload["source_height"]) == (600, 900)
        assert upload["width"] % 8 == 0 and upload["height"] % 8 == 0
        assert [item["id"] for item in client.get("/api/comfy/base-uploads").json()["items"]] \
            == [upload["id"]]
        image = client.get(f"/api/comfy/base-uploads/{upload['id']}/image")
        assert image.status_code == 200 and image.headers["content-type"] == "image/png"
        assert client.get(f"/api/comfy/base-uploads/{upload['id']}/thumbnail"
                          ).headers["content-type"] == "image/webp"

        server_id = ready_server(client, database, connector, private_key)
        presets = {p["name"]: p for p in client.get("/api/comfy/character-presets").json()[
            "items"]}
        scene = duo_scene(presets, canvas={"w": upload["width"], "h": upload["height"]},
                          base={"upload_id": upload["id"], "upscale": 1},
                          seeds={"mode": "fixed", "value": 7})
        for figure in scene["figures"]:
            figure["region"] = None
        payload = {"id": str(uuid.uuid4()), "server_id": server_id, "name": "upload",
                   "scene": scene}
        preview = client.post("/api/comfy/scenes/compile", headers=ORIGIN, json={"scene": scene})
        assert preview.status_code == 200, preview.text
        run = client.post("/api/comfy/scene-runs", headers=ORIGIN, json=payload)
        assert run.status_code == 202, run.text
        run = wait_run(client, run.json()["id"])
        assert run["status"] == "completed", run
        assert comfy.uploads[0][1] == image.content  # the stored PNG goes to the GPU host

        # Other owners cannot see it; deleting keeps the run and blocks new runs.
        deleted = client.delete(f"/api/comfy/base-uploads/{upload['id']}", headers=ORIGIN)
        assert deleted.status_code == 204
        assert client.get(f"/api/comfy/base-uploads/{upload['id']}/image").status_code == 404
        assert client.get(f"/api/comfy/runs/{run['id']}").json()["status"] == "completed"
        again = client.post("/api/comfy/scene-runs", headers=ORIGIN,
                            json={**payload, "id": str(uuid.uuid4())})
        assert again.status_code == 404
        assert again.json()["code"] == "comfy_scene_base_unavailable"
