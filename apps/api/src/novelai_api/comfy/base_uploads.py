"""Owner-uploaded pictures used as ComfyUI repaint bases.

An upload is normalised once (EXIF orientation, transparency on white, about one
megapixel with sides that are multiples of 8, no metadata) and stored as
``<root>/<id>/base.png`` plus a WebP thumbnail; SQLite keeps only metadata. Runs copy
the PNG into their own directory, so deleting an upload never affects a started run.
"""

from __future__ import annotations

import hashlib
import io
import math
import sqlite3
import time
import uuid
from pathlib import Path

from PIL import Image, ImageOps
from pydantic import BaseModel

from ..db import Database
from ..thumbnails import render_thumbnail
from .images import ComfyImageStore, InvalidImage, StorageUnavailable, inspect_image
from .servers import ComfyFailure

UPLOAD_DIRECTORY = "comfy-base-uploads"
FILE_NAME = "base.png"
TARGET_PIXELS = 1024 * 1024
KEEP_RANGE = (0.85, 1.15)  # share of TARGET_PIXELS kept as is (sides multiple of 8)
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_SOURCE_EDGE = 8192
MAX_ASPECT = 4.0
MAX_UPLOADS = 1000
LIST_LIMIT = 100
MIN_SIDE, MAX_SIDE = 256, 4096


class ComfyBaseUpload(BaseModel):
    id: str
    width: int
    height: int
    source_width: int
    source_height: int
    byte_size: int
    created_at: int


class ComfyBaseUploadList(BaseModel):
    items: list[ComfyBaseUpload]


def _invalid(message: str = "Upload a PNG, JPEG or WebP picture") -> ComfyFailure:
    return ComfyFailure(422, "comfy_base_upload_invalid", message)


def target_size(width: int, height: int) -> tuple[int, int]:
    """About TARGET_PIXELS, same aspect, both sides multiples of 8 (256..4096)."""
    share = width * height / TARGET_PIXELS
    if KEEP_RANGE[0] <= share <= KEEP_RANGE[1] and width % 8 == 0 and height % 8 == 0:
        return width, height
    scale = math.sqrt(1 / share)

    def side(value: int) -> int:
        return min(MAX_SIDE, max(MIN_SIDE, round(value * scale / 8) * 8))

    return side(width), side(height)


def normalise_base(data: bytes) -> tuple[bytes, int, int, int, int]:
    """Uploaded bytes -> (png, width, height, source_width, source_height)."""
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ComfyFailure(413, "comfy_base_upload_too_large", "The picture exceeds 20 MiB")
    try:
        _kind, width, height = inspect_image(data)
    except InvalidImage:
        raise _invalid() from None
    if max(width, height) > MAX_SOURCE_EDGE:
        raise _invalid("The picture is larger than 8192 pixels on a side")
    try:
        with Image.open(io.BytesIO(data)) as source:
            source.load()
            image = ImageOps.exif_transpose(source)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise _invalid() from None
    width, height = image.size
    if max(width, height) > MAX_ASPECT * min(width, height):
        raise ComfyFailure(422, "comfy_base_upload_aspect",
                           "The picture is too narrow (more than 4:1)")
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        image = Image.new("RGB", rgba.size, (255, 255, 255))
        image.paste(rgba, mask=rgba.getchannel("A"))
    else:
        image = image.convert("RGB")
    size = target_size(width, height)
    if size != (width, height):
        # Cover the target keeping the aspect, then centre-crop the few extra pixels.
        scale = max(size[0] / width, size[1] / height)
        cover = (max(size[0], math.ceil(width * scale)), max(size[1], math.ceil(height * scale)))
        image = image.resize(cover, Image.Resampling.LANCZOS)
        left, top = (cover[0] - size[0]) // 2, (cover[1] - size[1]) // 2
        image = image.crop((left, top, left + size[0], top + size[1]))
    clean = Image.new("RGB", image.size)  # a fresh image carries no info/ICC/EXIF
    clean.paste(image)
    output = io.BytesIO()
    clean.save(output, format="PNG")
    return output.getvalue(), size[0], size[1], width, height


class BaseUploadStore:
    def __init__(self, database: Database, root: Path, **image_options):
        self._database = database
        self.images = ComfyImageStore(root, **image_options)

    @staticmethod
    def _view(row: sqlite3.Row) -> ComfyBaseUpload:
        return ComfyBaseUpload(id=row["id"], width=row["width"], height=row["height"],
                               source_width=row["source_width"],
                               source_height=row["source_height"],
                               byte_size=row["byte_size"], created_at=row["created_at"])

    def _row(self, connection, user_id: str, upload_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM comfy_base_uploads WHERE id = ? AND user_id = ?",
            (upload_id, user_id)).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_base_upload_not_found", "Uploaded picture not found")
        return row

    def get(self, user_id: str, upload_id: str) -> ComfyBaseUpload:
        with self._database.connect() as connection:
            return self._view(self._row(connection, user_id, upload_id))

    def list(self, user_id: str) -> list[ComfyBaseUpload]:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM comfy_base_uploads WHERE user_id = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?", (user_id, LIST_LIMIT)).fetchall()
        return [self._view(row) for row in rows]

    def add(self, user_id: str, data: bytes) -> ComfyBaseUpload:
        png, width, height, source_width, source_height = normalise_base(data)
        digest = hashlib.sha256(png).hexdigest()
        with self._database.connect() as connection:
            existing = connection.execute(
                "SELECT * FROM comfy_base_uploads WHERE user_id = ? AND sha256 = ?",
                (user_id, digest)).fetchone()
            if existing is not None:
                return self._view(existing)
            if connection.execute("SELECT COUNT(*) FROM comfy_base_uploads WHERE user_id = ?",
                                  (user_id,)).fetchone()[0] >= MAX_UPLOADS:
                raise ComfyFailure(409, "comfy_base_upload_limit",
                                   "Too many uploaded pictures; delete some first")
        upload_id = str(uuid.uuid4())
        try:
            self.images.put(upload_id, FILE_NAME, png)
        except StorageUnavailable:
            self.images.delete_run(upload_id)
            raise ComfyFailure(503, "result_storage_unavailable",
                               "Not enough storage for the picture", retryable=True) from None
        try:
            self.images.put_thumbnail(upload_id, FILE_NAME, render_thumbnail(png))
        except (OSError, ValueError):
            pass  # optional derivative; rendered again on demand
        try:
            with self._database.connect(write=True) as connection:
                connection.execute(
                    "INSERT INTO comfy_base_uploads (id, user_id, sha256, width, height, "
                    "source_width, source_height, byte_size, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (upload_id, user_id, digest, width, height, source_width, source_height,
                     len(png), int(time.time())))
                return self._view(self._row(connection, user_id, upload_id))
        except sqlite3.IntegrityError:
            # The same picture was uploaded concurrently: keep the first one.
            self.images.delete_run(upload_id)
            with self._database.connect() as connection:
                row = connection.execute(
                    "SELECT * FROM comfy_base_uploads WHERE user_id = ? AND sha256 = ?",
                    (user_id, digest)).fetchone()
            if row is None:
                raise
            return self._view(row)
        except BaseException:
            self.images.delete_run(upload_id)
            raise

    def read(self, user_id: str, upload_id: str) -> bytes | None:
        """The stored PNG of the owner's upload, or None when it is gone."""
        try:
            uuid.UUID(upload_id)
            with self._database.connect() as connection:
                self._row(connection, user_id, upload_id)
        except (ValueError, ComfyFailure):
            return None
        return self.images.read(upload_id, FILE_NAME)

    def thumbnail(self, user_id: str, upload_id: str) -> bytes | None:
        self.get(user_id, upload_id)
        data = self.images.thumbnail(upload_id, FILE_NAME)
        if data is not None:
            return data
        png = self.images.read(upload_id, FILE_NAME)
        if png is None:
            return None
        try:
            data = render_thumbnail(png)
        except (OSError, ValueError):
            return None
        self.images.put_thumbnail(upload_id, FILE_NAME, data)
        return data

    def delete(self, user_id: str, upload_id: str) -> None:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, upload_id)
            connection.execute("DELETE FROM comfy_base_uploads WHERE id = ? AND user_id = ?",
                               (upload_id, user_id))
        self.images.delete_run(upload_id)
