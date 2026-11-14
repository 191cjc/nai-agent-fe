"""Private bounded image files, retained until explicitly deleted."""

import hashlib
import json
import os
import shutil
import stat
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from .generations import (
    MAX_IMAGE_BYTES,
    MAX_RESULT_BYTES,
    CachedResult,
    GeneratedImage,
    ResultInfo,
    ResultStorageUnavailable,
    valid_images,
)
from .thumbnails import MAX_THUMBNAIL_BYTES, THUMBNAIL_RENDER_VERSION, valid_thumbnail

# Validate existing manifests without applying their former expiry policy.
LEGACY_IMAGE_RETENTION_SECONDS = 7 * 24 * 60 * 60
# No fixed store budget by default: admission stops only when free disk would drop
# below the reserve. Tests may still pass an explicit budget.
IMAGE_BUDGET_BYTES: int | None = None
FREE_DISK_RESERVE_BYTES = 3 * 1024 * 1024 * 1024
MAX_MANIFEST_BYTES = 8192
DIRECTORY_OVERHEAD_BYTES = 64 * 1024
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
THUMBNAIL_DISK_BYTES = 256 * 1024 * 1024
THUMBNAIL_DISK_ENTRIES = 8192


def _thumbnail_name(index: int) -> str:
    return f"thumbnail-v{THUMBNAIL_RENDER_VERSION}-{index}.webp"


def _thumbnail_index(name: str) -> int | None:
    for index in range(8):
        if name == _thumbnail_name(index):
            return index
    return None


def _thumbnail_temporary(name: str, index: int) -> bool:
    prefix = f".thumbnail-v{THUMBNAIL_RENDER_VERSION}-{index}-"
    return name.endswith(".tmp") and _artifact(name[:-4], prefix)


def _uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def _disk_free(path: Path) -> int:
    return shutil.disk_usage(path).free


def _artifact(name: str, prefix: str) -> bool:
    return name.startswith(prefix) and _uuid(name[len(prefix):])


class DiskResultStore:
    def __init__(
        self, path: Path, *, clock: Callable[[], float] = time.time,
        disk_free: Callable[[Path], int] = _disk_free,
        budget_bytes: int | None = IMAGE_BUDGET_BYTES,
        free_reserve_bytes: int = FREE_DISK_RESERVE_BYTES,
        sweep_interval: float = 60,
        thumbnail_budget_bytes: int = THUMBNAIL_DISK_BYTES,
        thumbnail_max_entries: int = THUMBNAIL_DISK_ENTRIES,
    ):
        # Do not mkdir/open here: constructing OpenAPI must have no side effects.
        self.path = path
        self._clock = clock
        self._disk_free = disk_free
        self._budget = budget_bytes
        self._free_reserve = free_reserve_bytes
        self._sweep_interval = sweep_interval
        self._lock = threading.Lock()
        self._reservations: dict[str, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._thumbnail_budget = thumbnail_budget_bytes
        self._thumbnail_max_entries = thumbnail_max_entries
        self._thumbnail_entries: OrderedDict[tuple[str, int], int] = OrderedDict()
        self._thumbnail_size = 0
        self._thumbnail_ready = False
        self._used_bytes: int | None = None

    @contextmanager
    def _root(self, *, create: bool = False):
        if create:
            self.path.mkdir(mode=0o700, exist_ok=True)
        descriptor = os.open(self.path, DIRECTORY_FLAGS)
        try:
            if os.name == "posix":
                os.fchmod(descriptor, 0o700)
            yield descriptor
        finally:
            os.close(descriptor)

    def start(self) -> None:
        with self._lock:
            try:
                with self._root(create=True) as root:
                    self._sweep(root, startup=True)
                    self._initialize_thumbnails(root)
            except (OSError, ResultStorageUnavailable):
                # Keep parameter history/readiness available; admission safely refuses.
                pass
            if self._thread is not None:
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._clean_loop, name="nai-image-cleanup", daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=max(1, min(self._sweep_interval, 5)))
        self._thread = None
        with self._lock:
            self._reservations.clear()

    def _clean_loop(self) -> None:
        while not self._stop.wait(self._sweep_interval):
            self.sweep()

    def sweep(self) -> None:
        with self._lock:
            try:
                with self._root() as root:
                    self._sweep(root)
            except (OSError, ResultStorageUnavailable):
                pass

    def reserve(self, sample_count: int) -> str:
        amount = min(sample_count * MAX_IMAGE_BYTES, MAX_RESULT_BYTES) + DIRECTORY_OVERHEAD_BYTES
        with self._lock:
            try:
                with self._root(create=True) as root:
                    used = self._sweep(root)
                    pending = sum(self._reservations.values())
                    if (
                        (self._budget is not None and used + pending + amount > self._budget)
                        or self._disk_free(self.path) - pending - amount < self._free_reserve
                    ):
                        raise ResultStorageUnavailable("Image storage has no capacity")
                    # Exercise exclusive creation, writing and fsync before paid admission.
                    name = f".reserve-{uuid4()}"
                    descriptor = os.open(
                        name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                        0o600, dir_fd=root,
                    )
                    try:
                        self._write(descriptor, b"storage-preflight")
                        os.fsync(descriptor)
                    finally:
                        os.close(descriptor)
                        os.unlink(name, dir_fd=root)
                    reservation = str(uuid4())
                    self._reservations[reservation] = amount
                    return reservation
            except OSError as exception:
                raise ResultStorageUnavailable("Image storage unavailable") from exception

    def release(self, reservation: str) -> None:
        with self._lock:
            self._reservations.pop(reservation, None)

    @staticmethod
    def _write(descriptor: int, data: bytes) -> None:
        remaining = memoryview(data)
        while remaining:
            written = os.write(descriptor, remaining)
            if written <= 0:
                raise OSError("Image write failed")
            remaining = remaining[written:]

    @staticmethod
    def _read(directory: int, name: str, maximum: int) -> bytes:
        descriptor = os.open(name, FILE_FLAGS, dir_fd=directory)
        try:
            details = os.fstat(descriptor)
            if not stat.S_ISREG(details.st_mode) or not 0 < details.st_size <= maximum:
                raise ValueError("Invalid image file")
            chunks = bytearray()
            while len(chunks) <= maximum:
                chunk = os.read(descriptor, min(65536, maximum + 1 - len(chunks)))
                if not chunk:
                    break
                chunks.extend(chunk)
            if len(chunks) != details.st_size or len(chunks) > maximum:
                raise ValueError("Invalid image size")
            return bytes(chunks)
        finally:
            os.close(descriptor)

    def put(self, job_id: str, user_id: str, images: Sequence[GeneratedImage]) -> bool:
        if not _uuid(job_id) or not _uuid(user_id) or not valid_images(images):
            return False
        saved_at = int(self._clock())
        manifest = {
            "version": 1, "job_id": job_id, "user_id": user_id, "saved_at": saved_at,
            "expires_at": None,
            "images": [{"size": len(image.data), "sha256": hashlib.sha256(image.data).hexdigest()}
                       for image in images],
        }
        serialized = json.dumps(manifest, separators=(",", ":")).encode("utf-8")
        with self._lock:
            try:
                with self._root(create=True) as root:
                    size = sum(len(image.data) for image in images) + DIRECTORY_OVERHEAD_BYTES
                    if (
                        (self._budget is not None and self._sweep(root) + size > self._budget)
                        or self._disk_free(self.path) - size < self._free_reserve
                    ):
                        raise OSError("Image storage has no capacity")
                    temporary = f".tmp-{uuid4()}"
                    os.mkdir(temporary, mode=0o700, dir_fd=root)
                    directory = os.open(temporary, DIRECTORY_FLAGS, dir_fd=root)
                    try:
                        contents = [image.data for image in images] + [serialized]
                        for index, data in enumerate(contents):
                            name = f"{index}.png" if index < len(images) else "manifest.json"
                            descriptor = os.open(
                                name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                0o600, dir_fd=directory,
                            )
                            try:
                                self._write(descriptor, data)
                                os.fsync(descriptor)
                            finally:
                                os.close(descriptor)
                        os.fsync(directory)
                    finally:
                        os.close(directory)
                    try:
                        os.stat(job_id, dir_fd=root, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        raise OSError("Image result already exists")
                    os.rename(temporary, job_id, src_dir_fd=root, dst_dir_fd=root)
                    if self._used_bytes is not None:
                        self._used_bytes += size + len(serialized)
                    os.fsync(root)
                return True
            except OSError as exception:
                try:
                    with self._root() as root:
                        if "temporary" in locals():
                            self._remove_directory(root, temporary)
                except OSError:
                    pass
                raise ResultStorageUnavailable("Image result could not be saved") from exception

    def _manifest(self, directory: int, job_id: str) -> dict:
        manifest = json.loads(self._read(directory, "manifest.json", MAX_MANIFEST_BYTES))
        if (
            not isinstance(manifest, dict) or manifest.get("version") != 1
            or manifest.get("job_id") != job_id or not _uuid(manifest.get("user_id"))
            or type(manifest.get("saved_at")) is not int or manifest["saved_at"] < 0
            or "expires_at" not in manifest
            or (manifest["expires_at"] is not None and (
                type(manifest["expires_at"]) is not int
                or manifest["expires_at"] != manifest["saved_at"] + LEGACY_IMAGE_RETENTION_SECONDS
            ))
            or not isinstance(manifest.get("images"), list)
            or not 1 <= len(manifest["images"]) <= 8
        ):
            raise ValueError("Invalid image manifest")
        total = 0
        for image in manifest["images"]:
            if (
                not isinstance(image, dict) or type(image.get("size")) is not int
                or not 45 <= image["size"] <= MAX_IMAGE_BYTES
                or not isinstance(image.get("sha256"), str) or len(image["sha256"]) != 64
                or any(character not in "0123456789abcdef" for character in image["sha256"])
            ):
                raise ValueError("Invalid image manifest")
            total += image["size"]
        if total > MAX_RESULT_BYTES:
            raise ValueError("Invalid image result size")
        deleted = manifest.get("deleted_images", [])
        if (
            not isinstance(deleted, list)
            or any(type(index) is not int or not 0 <= index < len(manifest["images"])
                   for index in deleted)
            or len(set(deleted)) != len(deleted)
        ):
            raise ValueError("Invalid deleted image indexes")
        return manifest

    @contextmanager
    def _result(self, job_id: str, user_id: str):
        if not _uuid(job_id) or not _uuid(user_id):
            raise ValueError("Invalid image identity")
        with self._root() as root:
            directory = os.open(job_id, DIRECTORY_FLAGS, dir_fd=root)
            try:
                manifest = self._manifest(directory, job_id)
                if manifest["user_id"] != user_id:
                    raise ValueError("Image unavailable")
                # A missing/symlink/short/oversized member invalidates the entire set.
                for index, image in enumerate(manifest["images"]):
                    if index in manifest.get("deleted_images", []):
                        continue
                    details = os.stat(f"{index}.png", dir_fd=directory, follow_symlinks=False)
                    if not stat.S_ISREG(details.st_mode) or details.st_size != image["size"]:
                        raise ValueError("Image unavailable")
                yield directory, manifest
            finally:
                os.close(directory)

    # Reads take no lock: publication and deletion markers use atomic rename. A
    # concurrent member deletion/sweep can only make a read fail closed (None).
    def describe(self, job_id: str, user_id: str) -> ResultInfo | None:
        try:
            with self._result(job_id, user_id) as (_directory, manifest):
                return ResultInfo(len(manifest["images"]), None)
        except (OSError, ValueError, TypeError):
            return None

    def image(self, job_id: str, user_id: str, index: int) -> GeneratedImage | None:
        try:
            with self._result(job_id, user_id) as (directory, manifest):
                if not 0 <= index < len(manifest["images"]):
                    return None
                if index in manifest.get("deleted_images", []):
                    return None
                data = self._read(directory, f"{index}.png", MAX_IMAGE_BYTES)
                image = GeneratedImage(data, "image/png")
                if (
                    hashlib.sha256(data).hexdigest() != manifest["images"][index]["sha256"]
                    or not valid_images([image])
                ):
                    return None
                return image
        except (OSError, ValueError, TypeError):
            return None

    def get(self, job_id: str, user_id: str) -> CachedResult | None:
        """Compatibility helper; routes use metadata and one selected image instead."""
        info = self.describe(job_id, user_id)
        if info is None:
            return None
        images = tuple(self.image(job_id, user_id, index) for index in range(info.image_count))
        if any(image is None for image in images):
            return None
        return CachedResult(
            user_id, images, info.expires_at, float("inf"),
            sum(len(image.data) for image in images),
        )

    def thumbnail(self, job_id: str, user_id: str, index: int) -> bytes | None:
        """Read a private derivative only while its original slot remains available."""
        if type(index) is not int or not 0 <= index < 8:
            return None
        with self._lock:
            try:
                with self._result(job_id, user_id) as (directory, manifest):
                    if index >= len(manifest["images"]) or index in manifest.get(
                        "deleted_images", [],
                    ):
                        return None
                    data = self._read(directory, _thumbnail_name(index), MAX_THUMBNAIL_BYTES)
                    if not valid_thumbnail(data):
                        with self._root() as root:
                            self._remove_thumbnail(root, (job_id, index))
                        return None
                    key = (job_id, index)
                    if key in self._thumbnail_entries:
                        self._thumbnail_entries.move_to_end(key)
                    return data
            except (OSError, ValueError, TypeError):
                return None

    def put_thumbnail(self, job_id: str, user_id: str, index: int, data: bytes) -> bool:
        """Optional persistence, serialized with deletion but never with rendering.

        Capacity and cache accounting are initialized by storage startup, without
        decoding originals. Any cache failure leaves the caller's rendered bytes usable.
        """
        if type(index) is not int or not 0 <= index < 8 or not valid_thumbnail(data):
            return False
        with self._lock:
            if not self._thumbnail_ready or self._used_bytes is None:
                return False
            try:
                with self._root() as root, self._result(job_id, user_id) as (
                    directory, manifest,
                ):
                    if index >= len(manifest["images"]) or index in manifest.get(
                        "deleted_images", [],
                    ):
                        return False
                    key = (job_id, index)
                    if key in self._thumbnail_entries and not self._remove_thumbnail(root, key):
                        return False
                    if not self._trim_thumbnails(root, len(data), 1):
                        return False
                    pending = sum(self._reservations.values())
                    if (
                        (self._budget is not None and (
                            self._used_bytes + pending + len(data) > self._budget
                        ))
                        or self._disk_free(self.path) - pending - len(data) < self._free_reserve
                    ):
                        return False
                    name = _thumbnail_name(index)
                    try:
                        previous = os.stat(name, dir_fd=directory, follow_symlinks=False)
                        if not stat.S_ISREG(previous.st_mode):
                            return False
                        previous_size = previous.st_size
                    except FileNotFoundError:
                        previous_size = 0
                    self._publish_thumbnail(directory, index, data)
                    self._used_bytes += len(data) - previous_size
                    old_size = self._thumbnail_entries.pop(key, 0)
                    self._thumbnail_size += len(data) - old_size
                    self._thumbnail_entries[key] = len(data)
                    os.fsync(directory)
                    return True
            except (OSError, ValueError, TypeError):
                return False

    def _publish_thumbnail(self, directory: int, index: int, data: bytes) -> None:
        temporary = f".thumbnail-v{THUMBNAIL_RENDER_VERSION}-{index}-{uuid4()}.tmp"
        descriptor = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600, dir_fd=directory,
        )
        try:
            try:
                self._write(descriptor, data)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            os.replace(
                temporary, _thumbnail_name(index), src_dir_fd=directory, dst_dir_fd=directory,
            )
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass

    def _initialize_thumbnails(self, root: int) -> None:
        """Recover only bounded filename/size metadata once, never image content."""
        self._thumbnail_ready = False
        self._thumbnail_entries.clear()
        self._thumbnail_size = 0
        with os.scandir(root) as results:
            for result in results:
                if not _uuid(result.name) or not result.is_dir(follow_symlinks=False):
                    continue
                directory = os.open(result.name, DIRECTORY_FLAGS, dir_fd=root)
                try:
                    with os.scandir(directory) as members:
                        for member in members:
                            index = _thumbnail_index(member.name)
                            if index is None:
                                if any(
                                    _thumbnail_temporary(member.name, slot) for slot in range(8)
                                ):
                                    details = member.stat(follow_symlinks=False)
                                    os.unlink(member.name, dir_fd=directory)
                                    self._used_bytes -= details.st_size
                                continue
                            details = member.stat(follow_symlinks=False)
                            self._thumbnail_entries[(result.name, index)] = details.st_size
                            self._thumbnail_size += details.st_size
                            if (
                                not stat.S_ISREG(details.st_mode)
                                or not 0 < details.st_size <= MAX_THUMBNAIL_BYTES
                            ):
                                if not self._remove_thumbnail(root, (result.name, index)):
                                    raise OSError("Thumbnail cache cleanup unavailable")
                            if not self._trim_thumbnails(root):
                                raise OSError("Thumbnail cache capacity unavailable")
                finally:
                    os.close(directory)
        self._thumbnail_ready = True

    def _trim_thumbnails(self, root: int, extra_bytes: int = 0, extra_entries: int = 0) -> bool:
        if extra_bytes > self._thumbnail_budget or extra_entries > self._thumbnail_max_entries:
            return False
        while (
            self._thumbnail_size + extra_bytes > self._thumbnail_budget
            or len(self._thumbnail_entries) + extra_entries > self._thumbnail_max_entries
        ):
            if not self._remove_thumbnail(root, next(iter(self._thumbnail_entries))):
                return False
        return True

    def _remove_thumbnail(self, root: int, key: tuple[str, int]) -> bool:
        accounted = self._thumbnail_entries.get(key)
        try:
            directory = os.open(key[0], DIRECTORY_FLAGS, dir_fd=root)
            try:
                name = _thumbnail_name(key[1])
                try:
                    os.unlink(name, dir_fd=directory)
                    if self._used_bytes is not None:
                        if accounted is None:
                            # An externally added derivative was absent from the
                            # startup inventory. Reconcile at the next regular sweep.
                            self._used_bytes = None
                        else:
                            self._used_bytes -= accounted
                except FileNotFoundError:
                    pass
            finally:
                os.close(directory)
        except FileNotFoundError:
            pass
        except OSError:
            return False
        self._thumbnail_size -= self._thumbnail_entries.pop(key, 0)
        return True

    def _forget_job_thumbnails(self, job_id: str) -> None:
        for key in [key for key in self._thumbnail_entries if key[0] == job_id]:
            self._thumbnail_size -= self._thumbnail_entries.pop(key)

    def discard(self, job_id: str) -> None:
        if not _uuid(job_id):
            return
        with self._lock:
            try:
                with self._root() as root:
                    directory = os.open(job_id, DIRECTORY_FLAGS, dir_fd=root)
                    try:
                        with os.scandir(directory) as members:
                            size = DIRECTORY_OVERHEAD_BYTES + sum(
                                member.stat(follow_symlinks=False).st_size for member in members
                            )
                    finally:
                        os.close(directory)
                    self._remove_directory(root, job_id)
                    if self._used_bytes is not None:
                        self._used_bytes -= size
                    self._forget_job_thumbnails(job_id)
            except OSError:
                pass

    def purge_image(self, job_id: str, user_id: str, index: int) -> bool:
        """Unlink exactly one original member, retaining siblings and saved metadata.

        The durable marker is published before unlink. Retrying a previously marked
        member still attempts unlink, so a filesystem error never becomes false success.
        Only manifest metadata is read; no remaining image is decoded or rewritten.
        """
        if not _uuid(job_id) or not _uuid(user_id):
            raise ResultStorageUnavailable("Image cleanup unavailable")
        with self._lock:
            directory_opened = False
            try:
                with self._root() as root:
                    directory = os.open(job_id, DIRECTORY_FLAGS, dir_fd=root)
                    directory_opened = True
                    try:
                        manifest = self._manifest(directory, job_id)
                        if manifest["user_id"] != user_id or not (
                            type(index) is int and 0 <= index < len(manifest["images"])
                        ):
                            raise ValueError("Image cleanup unavailable")
                        deleted = set(manifest.get("deleted_images", []))
                        if index not in deleted:
                            manifest["deleted_images"] = sorted(deleted | {index})
                            self._replace_manifest(directory, manifest)
                        removed = False
                        try:
                            details = os.stat(
                                f"{index}.png", dir_fd=directory, follow_symlinks=False,
                            )
                        except FileNotFoundError:
                            pass
                        else:
                            if not stat.S_ISREG(details.st_mode):
                                raise ValueError("Image cleanup unavailable")
                            os.unlink(f"{index}.png", dir_fd=directory)
                            if self._used_bytes is not None:
                                self._used_bytes -= details.st_size
                            removed = True
                        if not self._remove_thumbnail(root, (job_id, index)):
                            raise OSError("Thumbnail cleanup unavailable")
                        with os.scandir(directory) as members:
                            for member in members:
                                if _thumbnail_temporary(member.name, index):
                                    details = member.stat(follow_symlinks=False)
                                    os.unlink(member.name, dir_fd=directory)
                                    if self._used_bytes is not None:
                                        self._used_bytes -= details.st_size
                        os.fsync(directory)
                        return removed
                    finally:
                        os.close(directory)
            except FileNotFoundError as exception:
                # A missing result directory/root already contains no image bytes.
                if not directory_opened:
                    return False
                raise ResultStorageUnavailable("Image cleanup unavailable") from exception
            except (OSError, ValueError, TypeError) as exception:
                raise ResultStorageUnavailable("Image cleanup unavailable") from exception

    def _replace_manifest(self, directory: int, manifest: dict) -> None:
        serialized = json.dumps(manifest, separators=(",", ":")).encode("utf-8")
        if len(serialized) > MAX_MANIFEST_BYTES:
            raise ValueError("Invalid image manifest size")
        previous_size = os.stat(
            "manifest.json", dir_fd=directory, follow_symlinks=False,
        ).st_size
        temporary = f".manifest-{uuid4()}"
        descriptor = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600, dir_fd=directory,
        )
        try:
            try:
                self._write(descriptor, serialized)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            os.replace(temporary, "manifest.json", src_dir_fd=directory, dst_dir_fd=directory)
            if self._used_bytes is not None:
                self._used_bytes += len(serialized) - previous_size
            os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass

    @staticmethod
    def _remove_directory(root: int, name: str) -> None:
        # Never recurse through a link or an unexpected nested directory.
        directory = os.open(name, DIRECTORY_FLAGS, dir_fd=root)
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if not entry.is_dir(follow_symlinks=False):
                        os.unlink(entry.name, dir_fd=directory)
        finally:
            os.close(directory)
        os.rmdir(name, dir_fd=root)

    def _sweep(self, root: int, *, startup: bool = False) -> int:
        size = 0
        with os.scandir(root) as entries:
            for entry in entries:
                try:
                    details = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(details.st_mode):
                        directory = os.open(entry.name, DIRECTORY_FLAGS, dir_fd=root)
                        try:
                            temporary = _artifact(entry.name, ".tmp-")
                            if (
                                temporary
                                and (startup or self._clock() >= details.st_mtime + 60 * 60)
                            ):
                                os.close(directory)
                                directory = None
                                self._remove_directory(root, entry.name)
                                continue
                            size += DIRECTORY_OVERHEAD_BYTES
                            with os.scandir(directory) as members:
                                for member in members:
                                    info = member.stat(follow_symlinks=False)
                                    if stat.S_ISDIR(info.st_mode):
                                        # Unknown nested trees cannot be safely budgeted.
                                        raise ResultStorageUnavailable("Invalid image storage")
                                    size += info.st_size
                        finally:
                            if directory is not None:
                                os.close(directory)
                    elif _artifact(entry.name, ".reserve-") and (
                        startup or self._clock() >= details.st_mtime + 60 * 60
                    ):
                        os.unlink(entry.name, dir_fd=root)
                    else:
                        size += details.st_size + DIRECTORY_OVERHEAD_BYTES
                except FileNotFoundError:
                    continue
        self._used_bytes = size
        return size
