"""Owner-uploaded LoRA training sets (zip of pictures + same-name .txt captions).

The zip is streamed to ``<root>/<id>/upload.zip``, then processed in a worker thread into
``data/00001.png`` + ``data/00001.txt`` pairs (pictures upright, transparency on white,
RGB PNG without metadata, longest side at most 4096; captions one line) and a
``manifest.json`` of sizes and hashes. Directories 0700, files 0600, no symlink following,
the disk reserve is kept. SQLite stores metadata only. A ready set is reused by any number
of trainings; trainings copy the pairs into their own private tar.

Uploaded sets are operator training-set content: nothing here exposes pictures or caption
text, and error details only name the offending files.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import threading
import time
import uuid
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path, PurePosixPath
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..db import Database
from ..image_results import FREE_DISK_RESERVE_BYTES
from .servers import ComfyFailure

SET_DIRECTORY = "comfy-training-sets"
UPLOAD_NAME = "upload.zip"
DATA_NAME = "data"
MANIFEST_NAME = "manifest.json"
MAX_ZIP_BYTES = 4 * 1024 ** 3
MAX_ENTRIES = 20_000
MAX_IMAGE_MEMBER = 64 * 1024 ** 2
MAX_TEXT_MEMBER = 64 * 1024
MAX_TOTAL_UNCOMPRESSED = 8 * 1024 ** 3
MAX_RATIO = 200  # uncompressed : compressed of one member (bigger members only)
MAX_IMAGES = 5000  # = training.MAX_ITEMS
MAX_EDGE = 4096
MAX_SOURCE_PIXELS = 16384 * 16384
MAX_CAPTION = 4000
MAX_SETS = 100
MAX_ERROR_NAMES = 20
WRITE_BLOCK = 8 * 1024 ** 2
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
_NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)

SetStatus = Literal["processing", "ready", "failed"]


class ComfyTrainingSetView(BaseModel):
    id: str
    name: str
    status: SetStatus
    upload_size: int
    image_count: int
    byte_size: int
    ignored_count: int
    error_code: str | None
    error_detail: list[str]
    created_at: int
    updated_at: int


class ComfyTrainingSetList(BaseModel):
    items: list[ComfyTrainingSetView]


class ComfyTrainingSetRename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=80)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return check_name(value)


def check_name(value: str) -> str:
    value = value.strip()
    if not _NAME.match(value):
        raise ValueError("Name must be 1-80 characters without control characters")
    return value


class TrainingSetError(Exception):
    """Processing failure: an error code and up to MAX_ERROR_NAMES offending file names."""

    def __init__(self, code: str, names: list[str] | None = None):
        super().__init__(code)
        self.code = code
        self.names = (names or [])[:MAX_ERROR_NAMES]


# Processing ------------------------------------------------------------------------------
def _write_private(path: Path, data: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(descriptor, view):]
    finally:
        os.close(descriptor)


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """Member bytes, refusing more than ``limit`` whatever the header claims."""
    with archive.open(info) as member:
        data = member.read(limit + 1)
    if len(data) > limit:
        raise TrainingSetError("comfy_training_set_zip_bomb", [info.filename])
    return data


def caption_text(data: bytes) -> str:
    """One-line caption: UTF-8 (BOM allowed), lines joined with ", ", whitespace collapsed."""
    text = data.decode("utf-8-sig")
    parts = [" ".join(_CONTROL.sub(" ", line).split()) for line in text.splitlines()]
    return ", ".join(part.strip(" ,") for part in parts if part.strip(" ,"))


def clean_picture(data: bytes) -> bytes:
    """Upright RGB PNG without metadata, longest side at most MAX_EDGE."""
    with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as source:
        if source.width * source.height > MAX_SOURCE_PIXELS:
            raise ValueError("Picture too large")
        source.load()
        image = ImageOps.exif_transpose(source)
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        image = Image.new("RGB", rgba.size, (255, 255, 255))
        image.paste(rgba, mask=rgba.getchannel("A"))
    else:
        image = image.convert("RGB")
    if max(image.size) > MAX_EDGE:
        image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    clean = Image.new("RGB", image.size)  # a fresh image carries no info/ICC/EXIF
    clean.paste(image)
    output = io.BytesIO()
    clean.save(output, format="PNG")
    return output.getvalue()


def _classify(archive: zipfile.ZipFile) -> tuple[list[tuple[zipfile.ZipInfo,
                                                              zipfile.ZipInfo]], int]:
    """(image, caption) member pairs in path order and the ignored entry count."""
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES:
        raise TrainingSetError("comfy_training_set_zip_bomb")
    if sum(info.file_size for info in infos) > MAX_TOTAL_UNCOMPRESSED:
        raise TrainingSetError("comfy_training_set_zip_bomb")
    images: dict[str, list[zipfile.ZipInfo]] = {}
    captions: dict[str, list[zipfile.ZipInfo]] = {}
    ignored = 0
    for info in infos:
        if info.is_dir():
            continue
        path = PurePosixPath(info.filename.replace("\\", "/"))
        if any(part.startswith(".") or part == "__MACOSX" for part in path.parts):
            ignored += 1
            continue
        suffix = path.suffix.lower()
        if suffix not in IMAGE_EXTENSIONS and suffix != ".txt":
            ignored += 1
            continue
        if info.flag_bits & 0x1:
            raise TrainingSetError("comfy_training_set_encrypted", [info.filename])
        if info.file_size > 1024 ** 2 and info.file_size > MAX_RATIO * max(1, info.compress_size):
            raise TrainingSetError("comfy_training_set_zip_bomb", [info.filename])
        stem = path.stem.lower()
        (images if suffix in IMAGE_EXTENSIONS else captions).setdefault(stem, []).append(info)
    duplicates = [info.filename for group in (images, captions) for infos_ in group.values()
                  if len(infos_) > 1 for info in infos_]
    if duplicates:
        raise TrainingSetError("comfy_training_set_duplicate_name", sorted(duplicates))
    missing = sorted(infos_[0].filename for stem, infos_ in images.items()
                     if stem not in captions)
    if missing:
        raise TrainingSetError("comfy_training_set_caption_missing", missing)
    ignored += sum(1 for stem in captions if stem not in images)
    if not images:
        raise TrainingSetError("comfy_training_set_empty")
    if len(images) > MAX_IMAGES:
        raise TrainingSetError("comfy_training_set_too_many")
    pairs = sorted(((images[stem][0], captions[stem][0]) for stem in images),
                   key=lambda pair: pair[0].filename)
    return pairs, ignored


def process_zip(zip_path: Path, data_path: Path, *,
                has_room: Callable[[int], bool] = lambda _size: True) -> dict:
    """Validate and convert an uploaded zip; publish ``data_path`` atomically.

    Returns ``{"image_count", "byte_size", "ignored_count"}``; raises TrainingSetError.
    """
    try:
        archive = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError):
        raise TrainingSetError("comfy_training_set_zip_invalid") from None
    temporary = data_path.parent / f".tmp-{uuid.uuid4()}"
    try:
        with archive:
            pairs, ignored = _classify(archive)
            captions: list[str] = []
            problems: dict[str, list[str]] = {}
            for _image, text in pairs:
                if text.file_size > MAX_TEXT_MEMBER:
                    problems.setdefault("comfy_training_set_caption_invalid", []).append(
                        text.filename)
                    continue
                try:
                    caption = caption_text(_read_member(archive, text, MAX_TEXT_MEMBER))
                except UnicodeDecodeError:
                    problems.setdefault("comfy_training_set_caption_invalid", []).append(
                        text.filename)
                    continue
                if not caption:
                    problems.setdefault("comfy_training_set_caption_empty", []).append(
                        text.filename)
                elif len(caption) > MAX_CAPTION:
                    problems.setdefault("comfy_training_set_caption_invalid", []).append(
                        text.filename)
                captions.append(caption)
            for code, names in problems.items():
                raise TrainingSetError(code, names)
            temporary.mkdir(mode=0o700)
            manifest, total, bad = [], 0, []
            for number, ((image, _text), caption) in enumerate(zip(pairs, captions,
                                                                  strict=True), 1):
                if image.file_size > MAX_IMAGE_MEMBER:
                    bad.append(image.filename)
                    continue
                try:
                    png = clean_picture(_read_member(archive, image, MAX_IMAGE_MEMBER))
                except TrainingSetError:
                    raise
                except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                    bad.append(image.filename)
                    continue
                if bad:
                    continue  # keep checking the rest, write nothing more
                text_bytes = (caption + "\n").encode()
                if not has_room(len(png) + len(text_bytes)):
                    raise TrainingSetError("result_storage_unavailable")
                name = f"{number:05d}"
                _write_private(temporary / f"{name}.png", png)
                _write_private(temporary / f"{name}.txt", text_bytes)
                total += len(png) + len(text_bytes)
                manifest.append({"name": name,
                                 "png": [len(png), hashlib.sha256(png).hexdigest()],
                                 "txt": [len(text_bytes), hashlib.sha256(text_bytes).hexdigest()]})
            if bad:
                raise TrainingSetError("comfy_training_set_image_invalid", bad)
            _write_private(temporary / MANIFEST_NAME, json.dumps(manifest).encode())
            os.replace(temporary, data_path)
        return {"image_count": len(manifest), "byte_size": total, "ignored_count": ignored}
    except zipfile.BadZipFile:
        raise TrainingSetError("comfy_training_set_zip_invalid") from None
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


# Store -----------------------------------------------------------------------------------
class TrainingSetStore:
    def __init__(self, database: Database, root: Path, *,
                 free_reserve_bytes: int = FREE_DISK_RESERVE_BYTES,
                 disk_free=lambda path: shutil.disk_usage(path).free):
        self._database = database
        self.root = root
        self._free_reserve = free_reserve_bytes
        self._disk_free = disk_free
        self._process_lock = threading.Lock()  # one CPU-heavy conversion at a time
        self._threads: set[threading.Thread] = set()

    # Paths -------------------------------------------------------------------------------
    def _directory(self, set_id: str, *, create: bool = False) -> Path:
        uuid.UUID(set_id)
        directory = self.root / set_id
        if create:
            self.root.mkdir(mode=0o700, exist_ok=True)
            directory.mkdir(mode=0o700)
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode):
            raise OSError("Unsafe training set directory")
        return directory

    def has_room(self, directory: Path, size: int) -> bool:
        try:
            return self._disk_free(directory) - size >= self._free_reserve
        except OSError:
            return False

    # Rows --------------------------------------------------------------------------------
    @staticmethod
    def _view(row: sqlite3.Row) -> ComfyTrainingSetView:
        return ComfyTrainingSetView(
            id=row["id"], name=row["name"], status=row["status"],
            upload_size=row["upload_size"], image_count=row["image_count"],
            byte_size=row["byte_size"], ignored_count=row["ignored_count"],
            error_code=row["error_code"],
            error_detail=json.loads(row["error_detail"]) if row["error_detail"] else [],
            created_at=row["created_at"], updated_at=row["updated_at"])

    def _row(self, connection, user_id: str, set_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM comfy_training_sets WHERE id = ? AND user_id = ?",
            (set_id, user_id)).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_training_set_not_found", "Training set not found")
        return row

    def get(self, user_id: str, set_id: str) -> ComfyTrainingSetView:
        with self._database.connect() as connection:
            return self._view(self._row(connection, user_id, set_id))

    def list(self, user_id: str) -> list[ComfyTrainingSetView]:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM comfy_training_sets WHERE user_id = ? "
                "ORDER BY created_at DESC, rowid DESC", (user_id,)).fetchall()
        return [self._view(row) for row in rows]

    def rename(self, user_id: str, set_id: str, name: str) -> ComfyTrainingSetView:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, set_id)
            connection.execute(
                "UPDATE comfy_training_sets SET name = ?, updated_at = ? WHERE id = ?",
                (name, int(time.time()), set_id))
            return self._view(self._row(connection, user_id, set_id))

    def delete(self, user_id: str, set_id: str) -> None:
        with self._database.connect(write=True) as connection:
            row = self._row(connection, user_id, set_id)
            if row["status"] == "processing":
                raise ComfyFailure(409, "comfy_training_set_processing",
                                   "The training set is still being processed")
            connection.execute("DELETE FROM comfy_training_sets WHERE id = ?", (set_id,))
        shutil.rmtree(self.root / set_id, ignore_errors=True)

    # Upload ------------------------------------------------------------------------------
    def begin_upload(self, user_id: str, name: str) -> tuple[str, Path]:
        """A private directory for a new upload; the row is added by ``finish_upload``."""
        with self._database.connect() as connection:
            if connection.execute("SELECT COUNT(*) FROM comfy_training_sets WHERE user_id = ?",
                                  (user_id,)).fetchone()[0] >= MAX_SETS:
                raise ComfyFailure(409, "comfy_training_set_limit",
                                   "Too many training sets; delete some first")
        set_id = str(uuid.uuid4())
        try:
            directory = self._directory(set_id, create=True)
        except OSError:
            raise ComfyFailure(503, "result_storage_unavailable",
                               "Training set storage unavailable", retryable=True) from None
        return set_id, directory / UPLOAD_NAME

    async def receive(self, user_id: str, name: str, stream) -> ComfyTrainingSetView:
        """Stream a zip body to disk (size cap, disk reserve), then start the conversion.

        Any failure or a dropped connection removes the partial upload; no row is left.
        """
        set_id, path = await asyncio.to_thread(self.begin_upload, user_id, name)
        size, buffer = 0, bytearray()
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
            try:
                async for chunk in stream:
                    size += len(chunk)
                    if size > MAX_ZIP_BYTES:
                        raise ComfyFailure(413, "comfy_training_set_too_large",
                                           "The zip exceeds 4 GiB")
                    buffer.extend(chunk)
                    if len(buffer) >= WRITE_BLOCK:
                        await asyncio.to_thread(self._append, descriptor, path, bytes(buffer))
                        buffer.clear()
                if buffer:
                    await asyncio.to_thread(self._append, descriptor, path, bytes(buffer))
            finally:
                os.close(descriptor)
            if size == 0:
                raise ComfyFailure(422, "comfy_training_set_zip_invalid", "The upload is empty")
            return await asyncio.to_thread(self.finish_upload, user_id, set_id, name, size)
        except BaseException:
            self.discard_upload(set_id)
            raise

    def _append(self, descriptor: int, path: Path, data: bytes) -> None:
        if not self.has_room(path.parent, len(data)):
            raise ComfyFailure(503, "result_storage_unavailable",
                               "Not enough storage for the training set", retryable=True)
        view = memoryview(data)
        while view:
            view = view[os.write(descriptor, view):]

    def discard_upload(self, set_id: str) -> None:
        shutil.rmtree(self.root / set_id, ignore_errors=True)

    def finish_upload(self, user_id: str, set_id: str, name: str,
                      size: int) -> ComfyTrainingSetView:
        """Record the received zip and convert it in a background thread."""
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            connection.execute(
                "INSERT INTO comfy_training_sets (id, user_id, name, status, upload_size, "
                "created_at, updated_at) VALUES (?, ?, ?, 'processing', ?, ?, ?)",
                (set_id, user_id, name, size, now, now))
            view = self._view(self._row(connection, user_id, set_id))
        thread = threading.Thread(target=self._process, args=(set_id,), daemon=True,
                                  name=f"training-set-{set_id[:8]}")
        self._threads.add(thread)
        thread.start()
        return view

    def _process(self, set_id: str) -> None:
        try:
            with self._process_lock:
                directory = self._directory(set_id)
                try:
                    result = process_zip(directory / UPLOAD_NAME, directory / DATA_NAME,
                                         has_room=lambda size: self.has_room(directory, size))
                except TrainingSetError as error:
                    self._finish(set_id, "failed", error_code=error.code,
                                 error_detail=json.dumps(error.names))
                except Exception:  # noqa: BLE001 - the set must not stay "processing"
                    self._finish(set_id, "failed", error_code="comfy_training_set_failed")
                else:
                    self._finish(set_id, "ready", **result)
                finally:
                    (directory / UPLOAD_NAME).unlink(missing_ok=True)
        except OSError:
            self._finish(set_id, "failed", error_code="comfy_training_set_failed")
        finally:
            self._threads.discard(threading.current_thread())

    def _finish(self, set_id: str, status: str, **fields) -> None:
        fields.update(status=status, updated_at=int(time.time()))
        columns = ", ".join(f"{name} = ?" for name in fields)
        with self._database.connect(write=True) as connection:
            connection.execute(f"UPDATE comfy_training_sets SET {columns} WHERE id = ?",
                               (*fields.values(), set_id))

    def wait_idle(self, timeout: float = 30) -> None:
        """Tests: wait for background conversions."""
        deadline = time.monotonic() + timeout
        for thread in list(self._threads):
            thread.join(max(0.0, deadline - time.monotonic()))

    def sweep(self) -> None:
        """Startup: interrupted conversions fail; orphan directories and temp data go."""
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            connection.execute(
                "UPDATE comfy_training_sets SET status = 'failed', "
                "error_code = 'comfy_training_set_interrupted', updated_at = ? "
                "WHERE status = 'processing'", (now,))
            known = {row["id"] for row in connection.execute(
                "SELECT id FROM comfy_training_sets")}
        if not self.root.is_dir():
            return
        for entry in os.scandir(self.root):
            if not entry.is_dir(follow_symlinks=False) or entry.name not in known:
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path, ignore_errors=True)
                else:
                    os.unlink(entry.path)
                continue
            for item in os.scandir(entry.path):
                if item.name.startswith(".tmp-") or item.name == UPLOAD_NAME:
                    shutil.rmtree(item.path, ignore_errors=True) \
                        if item.is_dir(follow_symlinks=False) else os.unlink(item.path)

    # Training ----------------------------------------------------------------------------
    def ready_count(self, user_id: str, set_id: str) -> int:
        with self._database.connect() as connection:
            row = self._row(connection, user_id, set_id)
        if row["status"] != "ready":
            raise ComfyFailure(409, "comfy_training_set_not_ready",
                               "The training set is not ready")
        return row["image_count"]

    def pairs(self, user_id: str, set_id: str) -> Iterator[tuple[bytes, str]]:
        """(png, caption) pairs of a ready set, verified against the manifest."""
        self.ready_count(user_id, set_id)
        data = self._directory(set_id) / DATA_NAME
        manifest = json.loads(_read_private(data / MANIFEST_NAME))
        for entry in manifest:
            png = _read_private(data / f"{entry['name']}.png")
            text = _read_private(data / f"{entry['name']}.txt")
            for payload, (size, digest) in ((png, entry["png"]), (text, entry["txt"])):
                if len(payload) != size or hashlib.sha256(payload).hexdigest() != digest:
                    raise OSError("Training set file changed")
            yield png, text.decode().strip()


def _read_private(path: Path) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("Not a regular file")
        chunks = []
        while chunk := os.read(descriptor, 1024 * 1024):
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)
