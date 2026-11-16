"""Private on-disk store for images collected from remote ComfyUI hosts.

Layout: <state>/comfy-images/<run_id>/<ordinal>-<index>.<ext> plus a
``.thumb.webp`` sidecar. Directories 0700, files 0600, atomic publication,
no symlink following. SQLite stores only metadata.
"""

from __future__ import annotations

import io
import os
import shutil
import stat
import threading
import uuid
from pathlib import Path

from PIL import Image

from ..image_results import FREE_DISK_RESERVE_BYTES

IMAGE_DIRECTORY = "comfy-images"
MAX_IMAGE_BYTES = 64 * 1024 * 1024
MAX_EDGE = 16384
FORMATS = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"),
           "WEBP": ("webp", "image/webp")}
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class StorageUnavailable(Exception):
    pass


class InvalidImage(ValueError):
    pass


def inspect_image(data: bytes) -> tuple[str, int, int]:
    """Return (format, width, height) for a bounded PNG/JPEG/WebP without decoding pixels."""
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise InvalidImage("Image is empty or too large")
    try:
        with Image.open(io.BytesIO(data), formats=tuple(FORMATS)) as image:
            width, height, kind = image.width, image.height, image.format
            image.verify()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise InvalidImage("Unsupported image") from None
    if kind not in FORMATS or not (1 <= width <= MAX_EDGE and 1 <= height <= MAX_EDGE):
        raise InvalidImage("Unsupported image")
    return kind, width, height


class ComfyImageStore:
    def __init__(self, root: Path, *, free_reserve_bytes: int = FREE_DISK_RESERVE_BYTES,
                 disk_free=lambda path: shutil.disk_usage(path).free):
        self.root = root
        self._free_reserve = free_reserve_bytes
        self._disk_free = disk_free
        self._lock = threading.Lock()

    def _directory(self, run_id: str, *, create: bool) -> Path:
        uuid.UUID(run_id)
        directory = self.root / run_id
        if create:
            self.root.mkdir(mode=0o700, exist_ok=True)
            directory.mkdir(mode=0o700, exist_ok=True)
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode):
            raise StorageUnavailable("Unsafe image directory")
        return directory

    @staticmethod
    def file_name(ordinal: int, index: int, extension: str) -> str:
        if extension not in {value[0] for value in FORMATS.values()}:
            raise ValueError("Unsupported extension")
        return f"{int(ordinal)}-{int(index)}.{extension}"

    def put(self, run_id: str, name: str, data: bytes) -> None:
        with self._lock:
            try:
                directory = self._directory(run_id, create=True)
                if self._disk_free(directory) - len(data) < self._free_reserve:
                    raise StorageUnavailable("Not enough free disk space")
            except OSError:
                raise StorageUnavailable("Image storage unavailable") from None
            temporary = directory / f".tmp-{uuid.uuid4()}"
            try:
                descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW,
                                     0o600)
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(descriptor, view):]
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                os.replace(temporary, directory / name)
            except OSError:
                temporary.unlink(missing_ok=True)
                raise StorageUnavailable("Image storage unavailable") from None

    def read(self, run_id: str, name: str) -> bytes | None:
        try:
            path = self._directory(run_id, create=False) / name
            descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW)
        except (OSError, ValueError):
            return None
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                return None
            chunks = []
            while chunk := os.read(descriptor, 1024 * 1024):
                chunks.append(chunk)
            return b"".join(chunks)
        finally:
            os.close(descriptor)

    def thumbnail(self, run_id: str, name: str) -> bytes | None:
        return self.read(run_id, f".{name}.thumb.webp")

    def put_thumbnail(self, run_id: str, name: str, data: bytes) -> None:
        try:
            self.put(run_id, f".{name}.thumb.webp", data)
        except StorageUnavailable:
            pass  # Optional derivative; the preview is still served from memory.

    def delete_file(self, run_id: str, name: str) -> None:
        try:
            directory = self._directory(run_id, create=False)
        except (OSError, ValueError):
            return
        for candidate in (name, f".{name}.thumb.webp"):
            (directory / candidate).unlink(missing_ok=True)

    def delete_run(self, run_id: str) -> None:
        try:
            directory = self._directory(run_id, create=False)
        except (OSError, ValueError):
            return
        with self._lock:
            for entry in os.scandir(directory):
                if entry.is_file(follow_symlinks=False) or entry.is_symlink():
                    os.unlink(entry.path)
            try:
                directory.rmdir()
            except OSError:
                pass
