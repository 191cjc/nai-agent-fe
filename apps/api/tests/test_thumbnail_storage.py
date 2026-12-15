"""Private thumbnail persistence and concurrency; synthetic bytes and paths only."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PIL import Image
from test_thumbnails import png

from novelai_api import thumbnails as thumbnail_module
from novelai_api.generations import GeneratedImage, ResultStorageUnavailable
from novelai_api.image_results import (
    FREE_DISK_RESERVE_BYTES,
    DiskResultStore,
    _thumbnail_name,
)
from novelai_api.thumbnails import ThumbnailBusy, ThumbnailCache, render_thumbnail

pytestmark = pytest.mark.unit


def result(store, *, count=1):
    job, owner = str(uuid4()), str(uuid4())
    images = [GeneratedImage(png(64, 64, text=f"synthetic-{index}"), "image/png")
              for index in range(count)]
    assert store.put(job, owner, images)
    return job, owner, images


def preview(cache, store, job, owner, source):
    return cache.get_or_render(
        job, owner, 0, source,
        read=lambda: store.thumbnail(job, owner, 0),
        write=lambda data: store.put_thumbnail(job, owner, 0, data),
    )


def test_restart_reuses_private_sidecar_without_reading_original(tmp_path, monkeypatch):
    store = DiskResultStore(tmp_path / "images")
    store.start()
    try:
        job, owner, images = result(store)
        manifest = (store.path / job / "manifest.json").read_bytes()
        source = Mock(return_value=images[0].data)
        expected = preview(ThumbnailCache(), store, job, owner, source)
        assert source.call_count == 1
        sidecar = store.path / job / _thumbnail_name(0)
        assert sidecar.is_file()
        if os.name == "posix":
            assert sidecar.stat().st_mode & 0o777 == 0o600
            assert sidecar.parent.stat().st_mode & 0o777 == 0o700
        assert (store.path / job / "manifest.json").read_bytes() == manifest
    finally:
        store.stop()
    restarted = DiskResultStore(store.path)
    with monkeypatch.context() as patch:
        patch.setattr("novelai_api.image_results.valid_thumbnail", Mock(
            side_effect=AssertionError("startup must not decode images"),
        ))
        restarted.start()
    try:
        read = restarted._read

        def no_original(directory, name, maximum):
            assert not name.endswith(".png"), "cache hit read the full PNG"
            return read(directory, name, maximum)

        monkeypatch.setattr(restarted, "_read", no_original)
        source = Mock(side_effect=AssertionError("cache hit loaded the original"))
        assert preview(ThumbnailCache(), restarted, job, owner, source) == expected
        assert source.call_count == 0
        assert restarted.thumbnail(job, str(uuid4()), 0) is None
        (restarted.path / job / "0.png").unlink()
        assert restarted.thumbnail(job, owner, 0) is None
        assert not restarted.put_thumbnail(job, owner, 0, expected)
    finally:
        restarted.stop()


def test_disk_lru_is_byte_bounded_without_scanning_on_reads_or_publication(tmp_path, monkeypatch):
    data = render_thumbnail(png(64, 64))
    store = DiskResultStore(tmp_path / "images", thumbnail_budget_bytes=len(data) * 2)
    store.start()
    try:
        jobs = [result(store) for _ in range(3)]
        monkeypatch.setattr(store, "_sweep", Mock(side_effect=AssertionError("full-store scan")))
        for job, owner, _images in jobs[:2]:
            assert store.put_thumbnail(job, owner, 0, data)
        assert store.thumbnail(jobs[0][0], jobs[0][1], 0) == data  # refresh recency
        assert store.put_thumbnail(jobs[2][0], jobs[2][1], 0, data)
        assert store._thumbnail_size == len(data) * 2
        assert store.thumbnail(jobs[1][0], jobs[1][1], 0) is None
        assert store.thumbnail(jobs[0][0], jobs[0][1], 0) == data
        assert all(store.image(job, owner, 0) == images[0] for job, owner, images in jobs)
        # Replacing a selected entry need not evict another valid derivative.
        assert store.put_thumbnail(jobs[0][0], jobs[0][1], 0, data)
        assert store.thumbnail(jobs[2][0], jobs[2][1], 0) == data
    finally:
        store.stop()
    restarted = DiskResultStore(store.path, thumbnail_max_entries=1)
    restarted.start()
    try:
        assert len(restarted._thumbnail_entries) == 1
        assert restarted._thumbnail_size == len(data)
        assert sum(1 for path in store.path.glob("*/thumbnail-*.webp")) == 1
    finally:
        restarted.stop()


def test_derivatives_honor_free_reserve_pending_work_and_explicit_total_budget(tmp_path):
    free = [10**12]
    store = DiskResultStore(tmp_path / "images", disk_free=lambda _path: free[0])
    store.start()
    try:
        job, owner, _images = result(store)
        data = render_thumbnail(png(64, 64))
        reservation = store.reserve(1)
        pending = sum(store._reservations.values())
        free[0] = FREE_DISK_RESERVE_BYTES + pending + len(data) - 1
        assert not store.put_thumbnail(job, owner, 0, data)
        store.release(reservation)
        free[0] = FREE_DISK_RESERVE_BYTES + len(data) - 1
        assert not store.put_thumbnail(job, owner, 0, data)
        free[0] += 1
        used = store._used_bytes
        store._budget = used + len(data) - 1
        assert not store.put_thumbnail(job, owner, 0, data)
        store._budget += 1
        assert store.put_thumbnail(job, owner, 0, data)
        assert store._used_bytes == used + len(data)
    finally:
        store.stop()


@pytest.mark.parametrize("failure", ["write", "rename"])
def test_derivative_write_failure_keeps_render_usable_and_removes_temporary(
    tmp_path, monkeypatch, failure,
):
    store = DiskResultStore(tmp_path / "images")
    store.start()
    try:
        job, owner, images = result(store)
        if failure == "write":
            monkeypatch.setattr(store, "_write", Mock(side_effect=OSError("synthetic refusal")))
        else:
            monkeypatch.setattr(os, "replace", Mock(side_effect=OSError("synthetic refusal")))
        data = preview(ThumbnailCache(), store, job, owner, lambda: images[0].data)
        assert data == render_thumbnail(images[0].data)
        assert not list((store.path / job).glob("*thumbnail*"))
        assert not list((store.path / job).glob(".*thumbnail*"))
        assert store.image(job, owner, 0) == images[0]
    finally:
        store.stop()


def test_corrupt_derivative_falls_back_and_symlink_target_is_never_followed(tmp_path):
    store = DiskResultStore(tmp_path / "images")
    store.start()
    try:
        job, owner, images = result(store)
        expected = preview(ThumbnailCache(), store, job, owner, lambda: images[0].data)
        sidecar = store.path / job / _thumbnail_name(0)
        sidecar.write_bytes(b"synthetic invalid webp")
        assert preview(ThumbnailCache(), store, job, owner, lambda: images[0].data) == expected
        sidecar.unlink()
        outside = tmp_path / "synthetic-outside"
        outside.write_bytes(b"do not read or replace this synthetic target")
        sidecar.symlink_to(outside)
        assert store.thumbnail(job, owner, 0) is None
        # Replacing a known cache entry may unlink the link itself; never its target.
        assert preview(ThumbnailCache(), store, job, owner, lambda: images[0].data) == expected
        assert outside.read_bytes() == b"do not read or replace this synthetic target"
        assert store._used_bytes is None or store._used_bytes >= 0
    finally:
        store.stop()


def test_derivative_dimension_bomb_falls_back_to_original(tmp_path, monkeypatch):
    store = DiskResultStore(tmp_path / "images")
    store.start()
    try:
        job, owner, images = result(store)
        expected = render_thumbnail(images[0].data)
        assert store.put_thumbnail(job, owner, 0, expected)
        source = Mock(return_value=images[0].data)
        with monkeypatch.context() as patch:
            # Trigger Pillow's own header guard using a small synthetic WebP.
            patch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
            assert store.thumbnail(job, owner, 0) is None
        assert preview(ThumbnailCache(), store, job, owner, source) == expected
        assert source.call_count == 1
    finally:
        store.stop()


def test_purge_retries_derivative_removal_after_original_already_disappeared(
    tmp_path, monkeypatch,
):
    store = DiskResultStore(tmp_path / "images")
    store.start()
    try:
        job, owner, images = result(store, count=2)
        data = render_thumbnail(images[0].data)
        assert store.put_thumbnail(job, owner, 0, data)
        assert store.put_thumbnail(job, owner, 1, data)
        unlink = os.unlink

        def refuse_selected(name, *args, **kwargs):
            if name == _thumbnail_name(0):
                raise OSError("synthetic derivative unlink failure")
            return unlink(name, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(os, "unlink", refuse_selected)
            with pytest.raises(ResultStorageUnavailable):
                store.purge_image(job, owner, 0)
        assert not (store.path / job / "0.png").exists()
        assert (store.path / job / _thumbnail_name(0)).exists()
        assert store.thumbnail(job, owner, 0) is None
        assert not store.purge_image(job, owner, 0)  # original already missing
        assert not (store.path / job / _thumbnail_name(0)).exists()
        assert store.image(job, owner, 1) == images[1]
        assert store.thumbnail(job, owner, 1) == data
        assert not store.put_thumbnail(job, owner, 0, data)
        store.discard(job)
        assert not (store.path / job).exists()
        assert not store.put_thumbnail(job, owner, 1, data)
        assert store._thumbnail_size == 0
    finally:
        store.stop()


def test_same_key_requests_load_and_render_once_and_release_flight_records(monkeypatch):
    cache = ThumbnailCache()
    entered, release = threading.Event(), threading.Event()
    data = png(64, 64)
    calls = []

    def source():
        calls.append(1)
        entered.set()
        assert release.wait(timeout=3)
        return data

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(cache.get_or_render, "job", "alice", 0, source) for _ in range(4)]
        assert entered.wait(timeout=3)
        # Distinct work is bounded while duplicate followers share the existing key.
        monkeypatch.setattr(thumbnail_module, "MAX_PENDING_RENDERS", 1)
        with pytest.raises(ThumbnailBusy):
            cache.get_or_render("another-job", "alice", 0, lambda: data)
        release.set()
        results = [future.result(timeout=3) for future in futures]
    assert len(calls) == 1 and all(value == results[0] for value in results)
    assert not cache._flights
    with pytest.raises((OSError, ValueError)):
        cache.get_or_render("invalid", "alice", 0, lambda: b"invalid synthetic PNG")
    assert not cache._flights


def test_render_overlapping_purge_cannot_publish_or_refill_memory(tmp_path, monkeypatch):
    store = DiskResultStore(tmp_path / "images")
    store.start()
    cache = ThumbnailCache()
    entered, release = threading.Event(), threading.Event()
    render = thumbnail_module.render_thumbnail

    def paused(data):
        entered.set()
        assert release.wait(timeout=3)
        return render(data)

    monkeypatch.setattr(thumbnail_module, "render_thumbnail", paused)
    try:
        job, owner, images = result(store)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(preview, cache, store, job, owner, lambda: images[0].data)
            assert entered.wait(timeout=3)
            assert store.purge_image(job, owner, 0)
            cache.discard(job)
            release.set()
            assert future.result(timeout=3)
        assert cache.get(job, owner, 0) is None
        assert not cache._flights
        assert not list((store.path / job).glob("*thumbnail*"))
        assert store.thumbnail(job, owner, 0) is None
    finally:
        release.set()
        store.stop()
