"""Project-managed LoRA library in the API's private state directory.

Files are imported by ``novelai-admin comfy-import-lora`` (including weights
fetched after training) and uploaded to rented hosts during provisioning.
Layout: ``<state>/comfy-loras/<sha256>.safetensors`` plus a ``.json`` sidecar.
Model headers are never read; identity is the SHA-256 of the bytes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ..image_results import FREE_DISK_RESERVE_BYTES

LORA_DIRECTORY = "comfy-loras"
MAX_LORA_BYTES = 4 * 1024**3
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,150}\.safetensors$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


LoraKind = Literal["character", "style", "other"]


class ComfyLoraView(BaseModel):
    sha256: str
    file_name: str
    bytes: int
    created_at: int
    display_name: str = ""
    kind: LoraKind = "other"
    note: str = ""


class ComfyLoraLabels(BaseModel):
    display_name: str = Field("", max_length=80)
    kind: LoraKind = "other"
    note: str = Field("", max_length=500)

    @field_validator("display_name", "note")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class ComfyLoraList(BaseModel):
    items: list[ComfyLoraView]


class LoraImportError(ValueError):
    """Static, content-free failure reason."""


@dataclass(frozen=True)
class LoraInfo:
    sha256: str
    file_name: str
    bytes: int
    created_at: int
    display_name: str = ""
    kind: str = "other"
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

    def import_file(self, source: Path, file_name: str | None = None) -> LoraInfo:
        file_name = (file_name or source.name).strip()
        if not FILE_NAME.match(file_name):
            raise LoraImportError("Name must be a plain *.safetensors file name")
        descriptor = os.open(source, os.O_RDONLY | _NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_LORA_BYTES:
                raise LoraImportError("Source must be a regular file up to 4 GiB")
            taken = next((item for item in self.list() if item.file_name == file_name), None)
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
            finally:
                os.close(output)
        finally:
            os.close(descriptor)
        sha = digest.hexdigest()
        try:
            existing = self.get(sha)
            if existing is not None:
                return existing
            if taken is not None:
                raise LoraImportError("A different LoRA already uses this file name")
            os.replace(temporary, self.root / f"{sha}.safetensors")
        finally:
            temporary.unlink(missing_ok=True)
        record = LoraInfo(sha, file_name, info.st_size, int(time.time()))
        self._write_sidecar(record)
        return record

    def _write_sidecar(self, record: LoraInfo) -> None:
        owner = self._owner()
        sidecar = self.root / f".{record.sha256}.json.tmp"
        sidecar.write_text(json.dumps(record.__dict__))
        os.chmod(sidecar, 0o600)
        if owner is not None:
            os.chown(sidecar, *owner)
        os.replace(sidecar, self.root / f"{record.sha256}.json")

    def label(self, sha: str, labels: ComfyLoraLabels) -> LoraInfo | None:
        """Replace the display name, kind and note; weights and identity are unchanged."""
        item = self.get(sha)
        if item is None:
            return None
        record = LoraInfo(item.sha256, item.file_name, item.bytes, item.created_at,
                          labels.display_name, labels.kind, labels.note)
        self._write_sidecar(record)
        return record

    def get(self, sha: str) -> LoraInfo | None:
        if not valid_sha(sha):
            return None
        try:
            raw = json.loads((self.root / f"{sha}.json").read_text())
            weights = self.root / f"{sha}.safetensors"
            if weights.is_symlink() or not weights.is_file():
                return None
            kind = raw.get("kind", "other")
            item = LoraInfo(sha, str(raw["file_name"]), int(raw["bytes"]), int(raw["created_at"]),
                            str(raw.get("display_name", ""))[:80],
                            kind if kind in ("character", "style") else "other",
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
