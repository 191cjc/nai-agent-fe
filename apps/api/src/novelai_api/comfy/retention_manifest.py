"""Private run ownership, recovery rotation and crash-safe retirement."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import os
import re
import shutil
import stat
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..image_results import FREE_DISK_RESERVE_BYTES
from .retention_drive import DRIVE, RetentionError, Weight

Fetch = Callable[[Weight, Path], Awaitable[None]]


class Run(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    source: Literal["website", "external"]
    run_id: str = Field(pattern=r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")
    output_name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,60}$")
    kind: Literal["character", "style"]
    arch: Literal["sdxl", "anima"]
    authority: str = Field(pattern="^[0-9a-f]{64}$")
    training_root: str | None = Field(None, pattern=r"^train[A-Za-z0-9_-]{0,60}$")

    @property
    def scope(self) -> str:
        return f"{self.source}-{self.run_id}"

    @property
    def final_name(self) -> str:
        return f"{self.output_name}.safetensors"

    def epoch(self, name: str) -> int:
        match = re.fullmatch(rf"{re.escape(self.output_name)}-([0-9]{{6}})\.safetensors", name)
        if not match or not int(match[1]):
            raise RetentionError()
        return int(match[1])

    def cloud(self, weight: Weight) -> str | None:
        if self.training_root is None:
            if self.source != "website":
                raise RetentionError()
            return None
        return f"{DRIVE}/{self.training_root}/{self.run_id}/out/{weight.file_name}"


class Artifact(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    weight: Weight
    role: Literal["recovery", "final"]
    token: str = Field(pattern=r"^[0-9a-f]{32}$")
    device: int
    inode: int
    changed_ns: int | None = None
    status: Literal["staging", "verified", "deleting", "retired"] = "staging"

    @property
    def name(self) -> str:
        return f"{self.role}-{self.token}.part"


class Manifest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    version: Literal[1] = 1
    run: Run
    target: str | None = Field(None, pattern="^[0-9a-f]{64}$")
    outcome: Literal["running", "failed", "succeeded"] = "running"
    final: Weight | None = None
    controller_verified: bool = False
    released: bool = False
    recovery: str | None = None
    artifacts: dict[str, Artifact] = Field(default_factory=dict)
    pinned: list[str] = Field(default_factory=list)
    library_name: str | None = None
    preset_id: str | None = None
    mirrored: bool = False
    preview: list[str] = Field(default_factory=list)
    cleaned: bool = False


def _regular(path: Path) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RetentionError()
    return info


def verify_file(path: Path, weight: Weight, artifact: Artifact | None = None) -> int:
    info = _regular(path)
    if info.st_size != weight.size or (artifact and (
            (info.st_dev, info.st_ino) != (artifact.device, artifact.inode)
            or artifact.changed_ns not in (None, info.st_ctime_ns))):
        raise RetentionError()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        if not os.path.samestat(info, os.fstat(handle.fileno())):
            raise RetentionError()
        digest = hashlib.sha256()
        remaining = weight.size
        while chunk := handle.read(min(remaining + 1, 1 << 20)):
            remaining -= len(chunk)
            if remaining < 0:
                raise RetentionError()
            digest.update(chunk)
        if remaining or digest.hexdigest() != weight.sha256:
            raise RetentionError()
        if artifact is not None and artifact.changed_ns is None:
            os.fsync(handle.fileno())
    after = _regular(path)
    if not os.path.samestat(info, after) or after.st_ctime_ns != info.st_ctime_ns:
        raise RetentionError()
    return info.st_ctime_ns


def _directory(path: Path) -> int:
    if path.resolve(strict=True) != path:
        raise RetentionError()
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)


@asynccontextmanager
async def locked(path: Path) -> AsyncIterator[int]:
    descriptor = _directory(path)
    try:
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                await asyncio.sleep(0.05)
        yield descriptor
    finally:
        os.close(descriptor)


class Journal:
    def __init__(self, directory: Path, descriptor: int, run: Run, *, new: bool = False):
        self.directory = directory
        self._descriptor = descriptor
        self._path = directory / "manifest.json"
        self._revision = None
        if new:
            self.state = Manifest(run=run)
            self.save()
        else:
            self.reload(run)

    def reload(self, run: Run) -> None:
        self._revision = self._read()
        self.state = Manifest.model_validate_json(self._revision)
        if self.state.run != run:
            raise RetentionError()

    def _read(self) -> bytes:
        if _regular(self._path).st_size > 2**20:
            raise RetentionError()
        with os.fdopen(os.open(self._path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as handle:
            data, _, checksum = handle.read(2**20 + 1).rpartition(b"\n")
        if hashlib.sha256(data).hexdigest().encode() != checksum:
            raise RetentionError()
        return data

    def _current(self) -> None:
        if (self.directory.resolve(strict=True) != self.directory
                or not os.path.samestat(self.directory.lstat(), os.fstat(self._descriptor))
                or self._revision is not None and self._read() != self._revision):
            raise RetentionError()

    def save(self) -> None:
        self._current()
        data = self.state.model_dump_json().encode()
        temp = self.directory / f".{uuid.uuid4().hex}.tmp"
        with os.fdopen(os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
            file.write(data + b"\n" + hashlib.sha256(data).hexdigest().encode())
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, self._path)
        os.fsync(self._descriptor)
        self._revision = data

    def pin(self, name: str) -> None:
        self.state.run.epoch(name)
        item = self.state.artifacts.get(name)
        if item and item.status == "deleting":
            raise RetentionError()
        if name not in self.state.pinned:
            self.state.pinned.append(name)
            self.save()

    async def stage(self, weight: Weight, fetch: Fetch) -> Path:
        state = self.state
        name = weight.file_name
        final = name == state.run.final_name
        if final:
            if state.outcome != "succeeded" or state.final != weight:
                raise RetentionError()
        elif (state.outcome != "running" or state.recovery is not None
              and state.run.epoch(name) <= state.run.epoch(state.recovery)):
            raise RetentionError()
        else:
            state.run.epoch(name)
        if name in state.artifacts:
            raise RetentionError()
        if shutil.disk_usage(self.directory).free - weight.size < FREE_DISK_RESERVE_BYTES:
            raise RetentionError()
        self._current()
        role = "final" if final else "recovery"
        token = uuid.uuid4().hex
        path = self.directory / f"{role}-{token}.part"
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            info = os.fstat(descriptor)
        finally:
            os.close(descriptor)
        item = Artifact(weight=weight, role=role, token=token, device=info.st_dev,
                        inode=info.st_ino)
        state.artifacts[name] = item
        self.save()
        await fetch(weight, path)
        item.changed_ns = await asyncio.to_thread(verify_file, path, weight, item)
        item.status = "verified"
        if not final:
            state.recovery = name
        self.save()
        if not final:
            await self.reconcile()
        return path

    def _unlink(self, item: Artifact) -> None:
        self._current()
        try:
            info = _regular(self.directory / item.name)
        except FileNotFoundError:
            return
        if ((info.st_dev, info.st_ino) != (item.device, item.inode)
                or item.changed_ns not in (None, info.st_ctime_ns)):
            raise RetentionError()
        os.unlink(item.name, dir_fd=self._descriptor)
        os.fsync(self._descriptor)

    async def retire(self, name: str, *, rotation: bool = False) -> None:
        state = self.state
        item = state.artifacts[name]
        if (name != item.weight.file_name or name in state.pinned
                or item.status not in ("verified", "deleting") or item.changed_ns is None):
            raise RetentionError()
        if rotation:
            current = state.artifacts[state.recovery]
            if (item.role != "recovery" or current.status != "verified"
                    or state.run.epoch(name) >= state.run.epoch(state.recovery)):
                raise RetentionError()
            await asyncio.to_thread(verify_file, self.directory / current.name,
                                    current.weight, current)
        elif (name not in state.preview or not state.released or not state.controller_verified
              or not state.library_name or not state.mirrored or state.outcome != "succeeded"):
            raise RetentionError()
        try:
            await asyncio.to_thread(verify_file, self.directory / item.name, item.weight, item)
        except FileNotFoundError:
            if item.status != "deleting":
                raise RetentionError() from None
        item.status = "deleting"
        self.save()
        self._unlink(item)
        item.status = "retired"
        if state.recovery == name:
            state.recovery = None
        self.save()

    async def reconcile(self) -> None:
        state = self.state
        for name, item in list(state.artifacts.items()):
            if item.status == "staging":
                if item.changed_ns is not None or name == state.recovery:
                    raise RetentionError()
                self._unlink(item)
                del state.artifacts[name]
                self.save()
            elif (item.role == "recovery" and state.recovery and name != state.recovery
                  and name not in state.pinned and item.status != "retired"):
                await self.retire(name, rotation=True)
