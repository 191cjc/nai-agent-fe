"""Bounded WebP previews with lazy, coalesced source loading."""

import io
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field

from PIL import Image, ImageOps

THUMBNAIL_EDGE = 384
THUMBNAIL_QUALITY = 80
THUMBNAIL_CACHE_BYTES = 32 * 1024 * 1024
THUMBNAIL_RENDER_VERSION = 1
MAX_THUMBNAIL_BYTES = 1024 * 1024
MAX_PENDING_RENDERS = 64
# Generation requests are at most 2048 px per side; refuse anything larger before decoding.
MAX_SOURCE_PIXELS = 2048 * 2048
# Decoding a 2048 px PNG takes ~16 MiB; two at a time keeps the small host responsive.
MAX_CONCURRENT_RENDERS = 2
RENDER_WAIT_SECONDS = 20


class ThumbnailBusy(Exception):
    """Every render slot stayed busy; the client may simply request again later."""


def render_thumbnail(png: bytes, *, formats: tuple[str, ...] = ("PNG",)) -> bytes:
    """Downscale to THUMBNAIL_EDGE on the long side. The output carries no source metadata."""
    try:
        source = Image.open(io.BytesIO(png))
    except Image.DecompressionBombError as exception:
        raise ValueError("Unsupported thumbnail source") from exception
    with source:
        if source.format not in formats or source.width * source.height > MAX_SOURCE_PIXELS:
            raise ValueError("Unsupported thumbnail source")
        alpha = source.mode in ("RGBA", "LA", "PA") or "transparency" in source.info
        mode = "RGBA" if alpha else "RGB"
        # JPEG uploads may rely on EXIF orientation; browsers apply it to the full image.
        pixels = ImageOps.exif_transpose(source).convert(mode)
    pixels.thumbnail((THUMBNAIL_EDGE, THUMBNAIL_EDGE), Image.Resampling.LANCZOS)
    # A fresh image drops every info/text/ICC/EXIF entry the source PNG carried.
    clean = Image.new(mode, pixels.size)
    clean.paste(pixels)
    output = io.BytesIO()
    clean.save(output, format="WEBP", quality=THUMBNAIL_QUALITY, method=4)
    return output.getvalue()


def valid_thumbnail(data: bytes) -> bool:
    """Reject truncated/foreign derivatives without reading or decoding an original."""
    if not (
        isinstance(data, bytes) and 20 <= len(data) <= MAX_THUMBNAIL_BYTES
        and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
        and int.from_bytes(data[4:8], "little") == len(data) - 8
    ):
        return False
    try:
        with Image.open(io.BytesIO(data), formats=("WEBP",)) as preview:
            if (
                max(preview.size) > THUMBNAIL_EDGE or min(preview.size) < 1
                or preview.info.get("exif") or preview.info.get("icc_profile")
                or preview.info.get("xmp")
            ):
                return False
            preview.load()
        return True
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


@dataclass
class _Flight:
    done: threading.Event = field(default_factory=threading.Event)
    data: bytes | None = None
    error: BaseException | None = None
    invalidated: bool = False


class ThumbnailCache:
    """LRU of rendered previews keyed by (job, image). Results never change in place, so a
    key stays valid until the job expires or is deleted; callers re-check availability."""

    def __init__(self, *, max_bytes: int = THUMBNAIL_CACHE_BYTES,
                 concurrency: int = MAX_CONCURRENT_RENDERS, wait: float = RENDER_WAIT_SECONDS):
        self._max_bytes = max_bytes
        self._wait = wait
        self._entries: OrderedDict[tuple[str, int], tuple[str, bytes]] = OrderedDict()
        self._size = 0
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(concurrency)
        self._flights: dict[tuple[str, str, int], _Flight] = {}

    def get(self, job_id: str, user_id: str, index: int) -> bytes | None:
        with self._lock:
            entry = self._entries.get((job_id, index))
            if entry is None or entry[0] != user_id:
                return None
            self._entries.move_to_end((job_id, index))
            return entry[1]

    def render(
        self, job_id: str, user_id: str, index: int, png: bytes,
        *, formats: tuple[str, ...] = ("PNG",),
    ) -> bytes:
        data = self.get_or_render(job_id, user_id, index, lambda: png, formats=formats)
        if data is None:
            raise ValueError("Missing thumbnail source")
        return data

    def get_or_render(
        self, job_id: str, user_id: str, index: int,
        source: Callable[[], bytes | None], *,
        read: Callable[[], bytes | None] | None = None,
        write: Callable[[bytes], object] | None = None,
        formats: tuple[str, ...] = ("PNG",),
    ) -> bytes | None:
        """Read optional private derivatives before loading the source, once per key.

        Callers still authorize every hit and recheck purge state before serving.
        Only active misses own flight records; completed and failed work releases them.
        """
        cached = self.get(job_id, user_id, index)
        if cached is not None:
            return cached
        key = (job_id, user_id, index)
        with self._lock:
            # A renderer may have filled memory between get() and this lock.
            entry = self._entries.get((job_id, index))
            if entry is not None and entry[0] == user_id:
                self._entries.move_to_end((job_id, index))
                return entry[1]
            flight = self._flights.get(key)
            leader = flight is None
            if flight is None:
                if len(self._flights) >= MAX_PENDING_RENDERS:
                    raise ThumbnailBusy
                flight = self._flights[key] = _Flight()
        if not leader:
            if not flight.done.wait(timeout=self._wait):
                raise ThumbnailBusy
            if flight.error is not None:
                raise flight.error
            return flight.data
        try:
            data = None
            if read is not None:
                try:
                    data = read()
                except (OSError, ValueError):
                    pass  # Optional disk cache failures never hide a valid source.
            if data is None:
                if not self._slots.acquire(timeout=self._wait):
                    raise ThumbnailBusy
                try:
                    png = source()
                    if png is None:
                        return None
                    data = (
                        render_thumbnail(png) if formats == ("PNG",)
                        else render_thumbnail(png, formats=formats)
                    )
                finally:
                    self._slots.release()
                if write is not None and not flight.invalidated:
                    try:
                        write(data)
                    except (OSError, ValueError):
                        pass
            with self._lock:
                if not flight.invalidated:
                    self._remember(job_id, user_id, index, data)
                flight.data = data
            return data
        except BaseException as exception:
            flight.error = exception
            raise
        finally:
            with self._lock:
                self._flights.pop(key, None)
                flight.done.set()

    def _remember(self, job_id: str, user_id: str, index: int, data: bytes) -> None:
        key = (job_id, index)
        previous = self._entries.pop(key, None)
        if previous is not None:
            self._size -= len(previous[1])
        if len(data) <= self._max_bytes:
            self._entries[key] = (user_id, data)
            self._size += len(data)
        while self._size > self._max_bytes:
            _key, (_owner, evicted) = self._entries.popitem(last=False)
            self._size -= len(evicted)

    def discard(self, job_id: str) -> None:
        with self._lock:
            for key in [key for key in self._entries if key[0] == job_id]:
                self._size -= len(self._entries.pop(key)[1])
            for key, flight in self._flights.items():
                if key[0] == job_id:
                    flight.invalidated = True

    def discard_prefix(self, prefix: str) -> None:
        with self._lock:
            for key in [key for key in self._entries if key[0].startswith(prefix)]:
                self._size -= len(self._entries.pop(key)[1])
            for key, flight in self._flights.items():
                if key[0].startswith(prefix):
                    flight.invalidated = True

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._size = 0
            for flight in self._flights.values():
                flight.invalidated = True
