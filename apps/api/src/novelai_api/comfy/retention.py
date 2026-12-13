"""Opt-in LoRA weight retention for newly enrolled, independently completed runs."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from .loras import ComfyLoraLabels, LoraLibrary
from .retention_drive import RcloneDrive, RetentionError, Weight
from .retention_manifest import Fetch, Journal, Manifest, Run, locked, verify_file

RETENTION_DIRECTORY = "lora-retention"
Preset = Callable[[str], str | None]


class LoraRetention:
    def __init__(self, library: LoraLibrary, *, drive: RcloneDrive | None = None):
        self.root = library.root.absolute().parent / RETENTION_DIRECTORY
        self.library = library
        self.drive = drive or RcloneDrive()

    async def enroll(self, run: Run, *, target: str | None = None) -> None:
        if (run.source == "external") != (run.training_root is not None):
            raise RetentionError()
        try:
            self.root.mkdir(mode=0o700, exist_ok=True)
            async with locked(self.root) as parent:
                directory = self.root / run.scope
                directory.mkdir(mode=0o700)
                async with locked(directory) as descriptor:
                    journal = Journal(directory, descriptor, run, new=True)
                    if target is not None:
                        journal.state.target = target
                        journal.save()
                os.fsync(parent)
        except OSError:
            raise RetentionError() from None

    @asynccontextmanager
    async def manage(self, run: Run) -> AsyncIterator[Journal]:
        directory = self.root / run.scope
        try:
            async with locked(directory) as descriptor:
                journal = Journal(directory, descriptor, run)
                await journal.reconcile()
                yield journal
        except (ValueError, OSError, KeyError):
            raise RetentionError() from None

    def _verified_local(self, state: Manifest) -> str:
        weight = state.final
        info = self.library.get(weight.sha256)
        if (not info or info.bytes != weight.size
                or state.library_name not in (None, info.file_name)
                or self.library.root.is_symlink()):
            raise RetentionError()
        verify_file(self.library.path(weight.sha256), weight)
        return info.file_name

    async def publish(self, journal: Journal, fetch: Fetch, labels: ComfyLoraLabels,
                      preset: Preset | None) -> None:
        state = journal.state
        run, weight = state.run, state.final
        if (state.outcome != "succeeded" or not state.controller_verified or not weight
                or weight.file_name != run.final_name or labels.kind != run.kind
                or labels.arch != run.arch or self.library.root.is_symlink()):
            raise RetentionError()
        lock = self.root / f"sha-{weight.sha256}"
        lock.mkdir(mode=0o700, exist_ok=True)
        async with locked(lock):
            if run.source == "external" and not state.library_name and self.library.get(
                    weight.sha256) is not None:
                await self.drive.verify(run.cloud(weight), weight)
            if not state.library_name and self.library.get(weight.sha256) is None:
                item = state.artifacts.get(weight.file_name)
                if item is None:
                    await journal.stage(weight, fetch)
                    item = state.artifacts[weight.file_name]
                if item.role != "final" or item.status != "verified" or item.weight != weight:
                    raise RetentionError()
                path = journal.directory / item.name
                await asyncio.to_thread(verify_file, path, weight, item)
                await asyncio.to_thread(self.library.import_file, path, weight.file_name,
                                        labels=labels, expected_sha256=weight.sha256)
            state.library_name = await asyncio.to_thread(self._verified_local, state)
            journal.save()
            if run.kind == "character" and not state.preset_id:
                if preset is None or not (preset_id := await asyncio.to_thread(
                        preset, state.library_name)):
                    raise RetentionError()
                state.preset_id = preset_id
                journal.save()
            if not state.mirrored:
                await self.drive.publish(run.scope, weight, self.library.path(weight.sha256),
                                         run.cloud(weight))
                state.mirrored = True
                journal.save()
            if state.released and not state.cleaned:
                await self._cleanup(journal, weight)

    async def _cleanup(self, journal: Journal, weight: Weight) -> None:
        state = journal.state
        candidates = [name for name, item in state.artifacts.items()
                      if name not in state.pinned and item.status != "retired"]
        state.preview = sorted(candidates, key=lambda name: name == state.recovery)
        journal.save()
        for name in state.preview:
            item = state.artifacts[name]
            if item.role == "final":
                if item.weight != weight:
                    raise RetentionError()
            elif name != state.recovery or not state.run.epoch(name):
                raise RetentionError()
            if not await self.drive.verify(weight.mirror, weight):
                raise RetentionError()
            await asyncio.to_thread(self._verified_local, state)
            await journal.retire(name)
        state.cleaned = True
        journal.save()


class ExternalRetention:
    """Explicit events from a future trusted controller, never inferred from website rows.

    A character controller supplies an owner-scoped, idempotent preset upsert keyed by
    the canonical library filename. Call enroll once, before submitting a new job.
    """

    def __init__(self, retention: LoraRetention, *, run_id: str, operation_sha256: str,
                 training_root: str, output_name: str, labels: ComfyLoraLabels,
                 preset: Preset | None = None):
        self.retention = retention
        self.labels = labels.model_copy()
        self.preset = preset
        self.run = Run(source="external", run_id=run_id, authority=operation_sha256,
                       output_name=output_name, kind=labels.kind, arch=labels.arch,
                       training_root=training_root)

    async def enroll(self) -> None:
        await self.retention.enroll(self.run)

    async def _fetch(self, weight: Weight, destination: Path) -> None:
        cloud = self.run.cloud(weight)
        if not cloud or not await self.retention.drive.verify(cloud, weight,
                                                             destination=destination):
            raise RetentionError()

    async def saved(self, weight: Weight, *, complete: bool, retain: bool = False) -> None:
        if complete is not True:
            raise RetentionError()
        self.run.epoch(weight.file_name)
        async with self.retention.manage(self.run) as journal:
            if retain:
                journal.pin(weight.file_name)
            if journal.state.recovery == weight.file_name:
                if journal.state.artifacts[weight.file_name].weight != weight:
                    raise RetentionError()
                return
            await journal.stage(weight, self._fetch)

    async def pin(self, name: str) -> None:
        async with self.retention.manage(self.run) as journal:
            journal.pin(name)

    async def complete(self, *, exit_code: int, final: Weight | None,
                       verified: bool, released: bool) -> None:
        async with self.retention.manage(self.run) as journal:
            state = journal.state
            if type(exit_code) is not int or state.outcome == "failed":
                raise RetentionError()
            if exit_code != 0:
                if state.outcome != "running":
                    raise RetentionError()
                state.outcome = "failed"
                journal.save()
                return
            if (not final or final.file_name != self.run.final_name
                    or state.final not in (None, final) or type(verified) is not bool
                    or type(released) is not bool or state.released and not released
                    or state.controller_verified and not verified):
                raise RetentionError()
            state.outcome = "succeeded"
            state.final = final
            state.controller_verified = verified
            state.released = verified and released
            journal.save()
            if not verified:
                raise RetentionError()
            await self.retention.publish(journal, self._fetch, self.labels, self.preset)

    async def retry(self) -> None:
        async with self.retention.manage(self.run) as journal:
            await self.retention.publish(journal, self._fetch, self.labels, self.preset)
