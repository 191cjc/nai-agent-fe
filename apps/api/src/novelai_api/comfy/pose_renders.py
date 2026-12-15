"""Owner-scoped private on-disk store for browser-rendered / uploaded 3D pose PNGs.

Layout: ``<root>/<user_id>/<render_id>.png`` + ``<render_id>.json`` (dir 0700, files 0600,
atomic writes, no symlink following). Images are normalised onto a solid black background
without metadata, deduplicated by SHA-256 per owner, and pruned past ``MAX_POSE_RENDERS``.
Started scene runs freeze their own ``.pose.png`` copy so pruning never affects runs.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import threading
import time
import uuid
from pathlib import Path

from PIL import Image, ImageOps
from pydantic import BaseModel

from ..image_results import FREE_DISK_RESERVE_BYTES
from .images import InvalidImage, inspect_image
from .servers import ComfyFailure

POSE_RENDER_DIRECTORY = "comfy-pose-renders"
MAX_POSE_RENDER_BYTES = 16 * 1024 * 1024
MAX_POSE_RENDERS = 200
MIN_SIDE, MAX_SIDE = 256, 4096
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class ComfyPoseRender(BaseModel):
    id: str
    sha256: str
    width: int
    height: int
    byte_size: int
    created_at: int


def _invalid(message: str = "Upload a PNG, JPEG or WebP 3D pose image") -> ComfyFailure:
    return ComfyFailure(422, "comfy_pose_render_invalid", message)


def normalise_pose_render(data: bytes) -> tuple[bytes, int, int]:
    """Validate and normalise a 3D pose image onto solid black RGB PNG with no metadata."""
    if not data or len(data) > MAX_POSE_RENDER_BYTES:
        raise ComfyFailure(413, "comfy_pose_render_too_large", "The 3D pose image exceeds 16 MiB")
    try:
        _kind, width, height = inspect_image(data)
    except InvalidImage:
        raise _invalid() from None
    if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
        raise _invalid(f"3D pose image sides must be between {MIN_SIDE} and {MAX_SIDE} pixels")
    if width % 8 != 0 or height % 8 != 0:
        raise _invalid("3D pose image width and height must be multiples of 8")
    try:
        with Image.open(io.BytesIO(data)) as source:
            source.load()
            image = ImageOps.exif_transpose(source)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise _invalid() from None
    width, height = image.size
    if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE) \
            or width % 8 != 0 or height % 8 != 0:
        raise _invalid("3D pose image dimensions must be multiples of 8 between 256 and 4096")
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        black = Image.new("RGB", rgba.size, (0, 0, 0))
        black.paste(rgba, mask=rgba.getchannel("A"))
        clean = black
    else:
        rgb = image.convert("RGB")
        clean = Image.new("RGB", rgb.size)
        clean.paste(rgb)
    output = io.BytesIO()
    clean.save(output, format="PNG")
    return output.getvalue(), width, height


def _write_atomic(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".tmp-{uuid.uuid4()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
    try:
        os.write(descriptor, data)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    try:
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _read_regular(path: Path, limit: int) -> bytes | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return None
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                return None
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)


class PoseRenderStore:
    def __init__(self, root: Path, *, free_reserve_bytes: int = FREE_DISK_RESERVE_BYTES,
                 disk_free=lambda path: shutil.disk_usage(path).free):
        self.root = root
        self._free_reserve = free_reserve_bytes
        self._disk_free = disk_free
        self._lock = threading.Lock()

    def _user_dir(self, user_id: str, *, create: bool) -> Path:
        uuid.UUID(user_id)
        directory = self.root / user_id
        if create:
            self.root.mkdir(mode=0o700, exist_ok=True)
            directory.mkdir(mode=0o700, exist_ok=True)
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode):
            raise ComfyFailure(503, "result_storage_unavailable", "Pose render storage unavailable",
                               retryable=True)
        return directory

    def _entries(self, directory: Path) -> list[ComfyPoseRender]:
        items: list[ComfyPoseRender] = []
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            return items
        for name in names:
            if not name.endswith(".json") or name.startswith("."):
                continue
            raw = _read_regular(directory / name, 16 * 1024)
            if raw is None:
                continue
            try:
                items.append(ComfyPoseRender.model_validate_json(raw))
            except ValueError:
                continue
        items.sort(key=lambda item: (item.created_at, item.id), reverse=True)
        return items

    def add(self, user_id: str, data: bytes) -> ComfyPoseRender:
        png, width, height = normalise_pose_render(data)
        digest = hashlib.sha256(png).hexdigest()
        with self._lock:
            try:
                directory = self._user_dir(user_id, create=True)
            except OSError:
                raise ComfyFailure(503, "result_storage_unavailable",
                                   "Not enough storage for the 3D pose image",
                                   retryable=True) from None
            existing_items = self._entries(directory)
            for item in existing_items:
                if item.sha256 == digest and (directory / f"{item.id}.png").is_file():
                    return item
            try:
                if self._disk_free(directory) - len(png) < self._free_reserve:
                    raise ComfyFailure(503, "result_storage_unavailable",
                                       "Not enough storage for the 3D pose image",
                                       retryable=True)
            except OSError:
                raise ComfyFailure(503, "result_storage_unavailable",
                                   "Pose render storage unavailable", retryable=True) from None
            render_id = str(uuid.uuid4())
            view = ComfyPoseRender(
                id=render_id,
                sha256=digest,
                width=width,
                height=height,
                byte_size=len(png),
                created_at=int(time.time()),
            )
            png_path = directory / f"{render_id}.png"
            meta_path = directory / f"{render_id}.json"
            try:
                _write_atomic(png_path, png)
                _write_atomic(meta_path, json.dumps(view.model_dump(), ensure_ascii=False).encode())
            except OSError:
                png_path.unlink(missing_ok=True)
                meta_path.unlink(missing_ok=True)
                raise ComfyFailure(503, "result_storage_unavailable",
                                   "Not enough storage for the 3D pose image",
                                   retryable=True) from None
            # Auto-prune oldest renders beyond MAX_POSE_RENDERS; started runs keep their own copy.
            for stale in existing_items[MAX_POSE_RENDERS - 1 :]:
                (directory / f"{stale.id}.png").unlink(missing_ok=True)
                (directory / f"{stale.id}.json").unlink(missing_ok=True)
            return view

    def get(self, user_id: str, render_id: str) -> ComfyPoseRender:
        try:
            uuid.UUID(render_id)
            directory = self._user_dir(user_id, create=False)
        except (ValueError, OSError):
            raise ComfyFailure(404, "comfy_pose_render_not_found",
                               "3D pose image not found") from None
        raw = _read_regular(directory / f"{render_id}.json", 16 * 1024)
        if raw is None:
            raise ComfyFailure(404, "comfy_pose_render_not_found", "3D pose image not found")
        try:
            return ComfyPoseRender.model_validate_json(raw)
        except ValueError:
            raise ComfyFailure(404, "comfy_pose_render_not_found",
                               "3D pose image not found") from None

    def read(self, user_id: str, render_id: str) -> bytes | None:
        try:
            uuid.UUID(render_id)
            directory = self._user_dir(user_id, create=False)
        except (ValueError, OSError):
            return None
        return _read_regular(directory / f"{render_id}.png", MAX_POSE_RENDER_BYTES)
