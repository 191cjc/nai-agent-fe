"""Project-managed LoRA library in the API's private state directory.

Files are imported by ``novelai-admin comfy-import-lora`` (including weights
fetched after training) and uploaded to rented hosts during provisioning.
Layout: ``<state>/comfy-loras/<sha256>.safetensors`` plus a ``.json`` sidecar.
Model headers are never read; identity is the SHA-256 of the bytes.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ..image_results import FREE_DISK_RESERVE_BYTES
from .lora_slice import LoraSliceError, SliceRecipe, slice_safetensors

LORA_DIRECTORY = "comfy-loras"
MAX_LORA_BYTES = 4 * 1024**3
MAX_WEB_LORA_BYTES = 2 * 1024**3
MAX_SAFETENSORS_HEADER = 100 * 1024**2
_UPLOAD_WRITE_BLOCK = 4 << 20
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,150}\.safetensors$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


LoraKind = Literal["character", "style", "other"]
LoraArch = Literal["sdxl", "anima", "other"]


class ComfyLoraView(BaseModel):
    sha256: str
    file_name: str
    bytes: int
    created_at: int
    display_name: str = ""
    kind: LoraKind = "other"
    arch: LoraArch = "sdxl"
    note: str = ""


class ComfyLoraLabels(BaseModel):
    display_name: str = Field("", max_length=80)
    kind: LoraKind = "other"
    arch: LoraArch = "sdxl"
    note: str = Field("", max_length=500)

    @field_validator("display_name", "note")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class ComfyLoraList(BaseModel):
    items: list[ComfyLoraView]


class ComfyLoraSliceRequest(BaseModel):
    recipe: SliceRecipe = "combobody"
    output_name: str | None = Field(None, max_length=160)

    @field_validator("output_name")
    @classmethod
    def _output_name(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.endswith(".safetensors"):
            value = f"{value}.safetensors"
        if not FILE_NAME.match(value):
            raise ValueError("Output name must be a plain *.safetensors file name")
        return value


class LoraImportError(ValueError):
    """Static, content-free failure reason."""

def _validate_safetensors_file(path: Path, size: int) -> None:
    """Quick structural sanity check: uint64 header length + valid UTF-8 JSON object."""
    if size < 10:
        raise LoraImportError("Uploaded file is not a valid safetensors file")
    with open(path, "rb") as handle:
        header_len = struct.unpack("<Q", handle.read(8))[0]
        if not 2 <= header_len <= MAX_SAFETENSORS_HEADER or 8 + header_len > size:
            raise LoraImportError("Uploaded file has an invalid safetensors header")
        try:
            header = json.loads(handle.read(header_len).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise LoraImportError("Uploaded file header is not valid JSON") from None
        if not isinstance(header, dict):
            raise LoraImportError("Uploaded file header must be a JSON object")


class LoraUploadTooLarge(LoraImportError):
    """Upload exceeded MAX_WEB_LORA_BYTES."""


class LoraStorageFull(LoraImportError):
    """Not enough free disk space above reserve."""



@dataclass(frozen=True)
class LoraInfo:
    sha256: str
    file_name: str
    bytes: int
    created_at: int
    display_name: str = ""
    kind: str = "other"
    arch: str = "sdxl"
    note: str = ""


def lora_root(sqlite_path: Path) -> Path:
    return sqlite_path.expanduser().resolve().parent / LORA_DIRECTORY


def valid_sha(value: str) -> bool:
    return bool(_SHA.match(value))


class LoraLibrary:
    def __init__(self, root: Path, *, free_reserve_bytes: int = FREE_DISK_RESERVE_BYTES):
        self.root = root
        self._free_reserve = free_reserve_bytes

    def _owner(self) -> tuple[int, int] | None:
        if os.geteuid() != 0:
            return None
        state = os.stat(self.root.parent)
        return state.st_uid, state.st_gid

    def import_file(self, source: Path, file_name: str | None = None,
                    arch: LoraArch | None = None, *, labels: ComfyLoraLabels | None = None,
                    expected_sha256: str | None = None) -> LoraInfo:
        file_name = (file_name or source.name).strip()
        if not FILE_NAME.match(file_name):
            raise LoraImportError("Name must be a plain *.safetensors file name")
        descriptor = os.open(source, os.O_RDONLY | _NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_LORA_BYTES:
                raise LoraImportError("Source must be a regular file up to 4 GiB")
            owner = self._owner()
            self.root.mkdir(mode=0o700, exist_ok=True)
            if owner is not None:
                os.chown(self.root, *owner)
            if shutil.disk_usage(self.root).free - info.st_size < self._free_reserve:
                raise LoraImportError("Not enough free disk space")
            temporary = self.root / f".tmp-{uuid.uuid4()}"
            digest = hashlib.sha256()
            output = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
            try:
                while chunk := os.read(descriptor, 1 << 20):
                    digest.update(chunk)
                    view = memoryview(chunk)
                    while view:
                        view = view[os.write(output, view):]
                os.fsync(output)
                if owner is not None:
                    os.fchown(output, *owner)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
            finally:
                os.close(output)
        finally:
            os.close(descriptor)
        sha = digest.hexdigest()
        try:
            if ((expected_sha256 is not None and sha != expected_sha256)
                    or temporary.stat().st_size != info.st_size):
                raise LoraImportError("Source changed during import")
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | _NOFOLLOW)
            try:
                fcntl.flock(directory, fcntl.LOCK_EX)
                existing = self.get(sha)
                if existing is not None:
                    return existing
                if any(item.file_name == file_name for item in self.list()):
                    raise LoraImportError("A different LoRA already uses this file name")
                if os.path.lexists(self.root / f"{sha}.json"):
                    raise LoraImportError("Conflicting library metadata")
                try:
                    os.link(temporary, self.root / f"{sha}.safetensors")
                except FileExistsError:
                    raise LoraImportError("Conflicting library object") from None
                temporary.unlink()
                resolved_arch = arch if arch in ("sdxl", "anima", "other") else (
                    "anima" if "anima" in file_name.lower() else "sdxl"
                )
                labels = labels or ComfyLoraLabels(arch=resolved_arch)
                record = LoraInfo(sha, file_name, info.st_size, int(time.time()),
                                  labels.display_name, labels.kind, labels.arch, labels.note)
                self._write_sidecar(record)
                os.fsync(directory)
                return record
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)

    def _write_sidecar(self, record: LoraInfo) -> None:
        owner = self._owner()
        sidecar = self.root / f".{record.sha256}.{uuid.uuid4().hex}.tmp"
        with os.fdopen(os.open(sidecar, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            json.dump(record.__dict__, file)
            file.flush()
            if owner is not None:
                os.fchown(file.fileno(), *owner)
            os.fsync(file.fileno())
        os.replace(sidecar, self.root / f"{record.sha256}.json")

    def label(self, sha: str, labels: ComfyLoraLabels) -> LoraInfo | None:
        """Replace the display name, kind and note; weights and identity are unchanged."""
        item = self.get(sha)
        if item is None:
            return None
        record = LoraInfo(item.sha256, item.file_name, item.bytes, item.created_at,
                          labels.display_name, labels.kind, labels.arch, labels.note)
        self._write_sidecar(record)
        return record

    def get(self, sha: str) -> LoraInfo | None:
        if not valid_sha(sha):
            return None
        try:
            sidecar = self.root / f"{sha}.json"
            if sidecar.is_symlink():
                return None
            raw = json.loads(sidecar.read_text())
            weights = self.root / f"{sha}.safetensors"
            if weights.is_symlink() or not weights.is_file():
                return None
            kind = raw.get("kind", "other")
            arch = raw.get("arch", "sdxl")
            item = LoraInfo(sha, str(raw["file_name"]), int(raw["bytes"]), int(raw["created_at"]),
                            str(raw.get("display_name", ""))[:80],
                            kind if kind in ("character", "style") else "other",
                            arch if arch in ("sdxl", "anima", "other") else "sdxl",
                            str(raw.get("note", ""))[:500])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not FILE_NAME.match(item.file_name) or weights.stat().st_size != item.bytes:
            return None
        return item

    def list(self) -> list[LoraInfo]:
        try:
            names = sorted(path.stem for path in self.root.glob("*.json"))
        except OSError:
            return []
        items = [item for name in names if (item := self.get(name)) is not None]
        return sorted(items, key=lambda item: (item.file_name, item.sha256))

    def path(self, sha: str) -> Path:
        if self.get(sha) is None:
            raise KeyError(sha)
        return self.root / f"{sha}.safetensors"

    def remove(self, sha: str) -> bool:
        if self.get(sha) is None:
            return False
        for suffix in (".json", ".safetensors"):
            (self.root / f"{sha}{suffix}").unlink(missing_ok=True)
        return True

    def slice_lora(self, sha: str, recipe: SliceRecipe = "combobody",
                   output_name: str | None = None) -> LoraInfo | None:
        """Create an offline block/cross-attn sliced Anima LoRA directly into the library."""
        source = self.get(sha)
        if source is None:
            return None
        if source.arch != "anima":
            raise LoraSliceError("Only Anima LoRAs support block/cross-attn slicing")
        stem = Path(source.file_name).stem
        target_name = output_name or f"{stem}_{recipe}.safetensors"
        if not FILE_NAME.match(target_name):
            raise LoraImportError("Name must be a plain *.safetensors file name")
        if any(item.file_name == target_name for item in self.list()):
            raise LoraImportError("A different LoRA already uses this file name")
        self.root.mkdir(mode=0o700, exist_ok=True)
        if shutil.disk_usage(self.root).free - source.bytes < self._free_reserve:
            raise LoraImportError("Not enough free disk space")
        temporary = self.root / f".slice-{uuid.uuid4()}.safetensors"
        try:
            result = slice_safetensors(self.path(sha), temporary, recipe)
            imported = self.import_file(temporary, target_name, arch="anima")
        finally:
            temporary.unlink(missing_ok=True)
        suffix_label = "组合切片" if recipe == "combobody" else "去画风×0.2"
        base_display = source.display_name or stem
        display_name = f"{base_display}（{suffix_label}）"[:80]
        note = (
            f"由 {source.file_name} 切片（{recipe}：保留 {result.kept} 张量，"
            f"缩放 {result.scaled} 个 cross_attn，丢弃 {result.dropped} 个深层张量）"
        )[:500]
        labels = ComfyLoraLabels(
            display_name=display_name, kind=source.kind, arch="anima", note=note,
        )
        return self.label(imported.sha256, labels) or imported



    def _append_upload(self, descriptor: int, data: bytes) -> None:
        if shutil.disk_usage(self.root).free - len(data) < self._free_reserve:
            raise LoraStorageFull("Not enough free disk space")
        view = memoryview(data)
        while view:
            view = view[os.write(descriptor, view):]

    async def receive_upload(
        self, stream, file_name: str, *, arch: LoraArch | None = None,
        kind: LoraKind = "other", display_name: str = "", note: str = "",
    ) -> LoraInfo:
        """Stream a browser-uploaded ``.safetensors`` body to disk and import into the library."""
        cleaned_name = file_name.strip()
        if not FILE_NAME.match(cleaned_name):
            raise LoraImportError("Name must be a plain *.safetensors file name")
        self.root.mkdir(mode=0o700, exist_ok=True)
        owner = self._owner()
        if owner is not None:
            os.chown(self.root, *owner)
        temporary = self.root / f".upload-{uuid.uuid4()}.safetensors"
        size, buffer = 0, bytearray()
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
            try:
                async for chunk in stream:
                    size += len(chunk)
                    if size > MAX_WEB_LORA_BYTES:
                        raise LoraUploadTooLarge("The LoRA file exceeds 2 GiB")
                    buffer.extend(chunk)
                    if len(buffer) >= _UPLOAD_WRITE_BLOCK:
                        await asyncio.to_thread(self._append_upload, descriptor, bytes(buffer))
                        buffer.clear()
                if buffer:
                    await asyncio.to_thread(self._append_upload, descriptor, bytes(buffer))
                await asyncio.to_thread(os.fsync, descriptor)
            finally:
                os.close(descriptor)
            if size == 0:
                raise LoraImportError("The upload is empty")
            await asyncio.to_thread(_validate_safetensors_file, temporary, size)
            imported = await asyncio.to_thread(self.import_file, temporary, cleaned_name, arch)
        finally:
            temporary.unlink(missing_ok=True)
        labels = ComfyLoraLabels(
            display_name=display_name.strip()[:80] or imported.display_name,
            kind=kind if kind in ("character", "style", "other") else imported.kind,
            arch=arch if arch in ("sdxl", "anima", "other") else imported.arch,
            note=note.strip()[:500] or imported.note,
        )
        return await asyncio.to_thread(self.label, imported.sha256, labels) or imported
