"""LoRA training on a rented GPU server (sd-scripts), started from saved training sets.

The browser sends only references (generation id + image index) and the caption it
built with the same rules as the zip export. This process reads the owner's stored
PNGs, drops discarded/purged images, applies mirror marks, strips metadata, packs a
private tar, uploads it and starts a detached trainer. A monitor polls numbers only
(steps, epoch, loss, output files); trainer logs never leave the host. On success
the final weights are imported into the LoRA library (labelled) and, for character
LoRAs, a character preset is created. Intermediate epochs are imported on request.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import shutil
import sqlite3
import tarfile
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..db import Database
from ..image_results import FREE_DISK_RESERVE_BYTES
from . import scripts
from .colab import is_colab_target
from .loras import FILE_NAME, ComfyLoraLabels, LoraImportError, LoraLibrary
from .presets import CharacterPresetStore, ComfyCharacterPresetCreate
from .provision import ProvisionService
from .retention import RETENTION_DIRECTORY, LoraRetention
from .retention_drive import RetentionError, Weight
from .retention_manifest import Journal
from .retention_website import WebsiteSource, proof, target_digest, website_run
from .servers import ComfyFailure, ServerStore, remote_failure, run_probe
from .ssh import RemoteConnector, RemoteError, SshTarget
from .training_sets import TrainingSetStore

logger = logging.getLogger(__name__)

STAGING_DIRECTORY = "training-staging"
MAX_ITEMS = 5000
ACTIVE = ("preparing", "uploading", "training", "importing")
UPLOAD_TIMEOUT = 6 * 3600
DOWNLOAD_TIMEOUT = 2 * 3600
TRIGGER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]{1,39}$")
OUTPUT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,60}$")
_EPOCH_FILE = re.compile(r"^(?P<base>.+)-(?P<epoch>\d{6})\.safetensors$")


class ComfyTrainingParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epochs: int = Field(12, ge=1, le=60)
    network_dim: int = Field(48, ge=4, le=128)
    network_alpha: int = Field(24, ge=1, le=128)
    unet_lr: float = Field(1e-4, gt=0, le=1e-2)
    text_encoder_lr: float = Field(5e-5, ge=0, le=1e-2)
    batch_size: int = Field(4, ge=1, le=8)
    resolution: int = Field(1024, ge=512, le=1536, multiple_of=64)
    save_every: int = Field(2, ge=1, le=60)
    repeats: int = Field(1, ge=1, le=50)
    seed: int = Field(42, ge=0, le=2**31 - 1)


class ComfyTrainingItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation_id: str = Field(max_length=36)
    image_index: int = Field(ge=0, le=7)
    caption: str = Field(min_length=1, max_length=4000)

    @field_validator("generation_id")
    @classmethod
    def _uuid(cls, value: str) -> str:
        return str(uuid.UUID(value))

    @field_validator("caption")
    @classmethod
    def _one_line(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Caption is empty")
        return value


TrainingArch = Literal["sdxl", "anima"]


class ComfyTrainingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    server_id: str = Field(max_length=36)
    arch: TrainingArch = "sdxl"
    kind: Literal["character", "style"]
    trigger: str
    output_name: str
    display_name: str = Field("", max_length=80)
    stop_comfyui: bool = True
    params: ComfyTrainingParams = Field(default_factory=ComfyTrainingParams)
    # Exactly one source: site dataset items or an uploaded training set.
    items: list[ComfyTrainingItem] = Field(default_factory=list, max_length=MAX_ITEMS)
    training_set_id: str | None = Field(None, max_length=36)

    @field_validator("server_id")
    @classmethod
    def _server(cls, value: str) -> str:
        return str(uuid.UUID(value))

    @field_validator("trigger")
    @classmethod
    def _trigger(cls, value: str) -> str:
        value = value.strip()
        if not TRIGGER.match(value):
            raise ValueError("Trigger must be 2-40 letters, digits or underscores")
        return value

    @field_validator("output_name")
    @classmethod
    def _output(cls, value: str) -> str:
        value = value.strip().removesuffix(".safetensors")
        if not OUTPUT_NAME.match(value):
            raise ValueError("Output name must be a plain file name")
        return value

    @field_validator("display_name")
    @classmethod
    def _display(cls, value: str) -> str:
        return value.strip()

    @field_validator("training_set_id")
    @classmethod
    def _set(cls, value: str | None) -> str | None:
        return None if value is None else str(uuid.UUID(value))

    @model_validator(mode="after")
    def _one_source(self) -> ComfyTrainingCreate:
        if bool(self.items) == (self.training_set_id is not None):
            raise ValueError("Send either items or a training set")
        return self


class ComfyTrainingArtifact(BaseModel):
    file_name: str
    bytes: int
    epoch: int | None
    final: bool
    lora_sha256: str | None = None


class ComfyTrainingView(BaseModel):
    id: str
    server_id: str
    arch: TrainingArch = "sdxl"
    kind: Literal["character", "style"]
    trigger: str
    output_name: str
    display_name: str
    params: ComfyTrainingParams
    image_count: int
    status: Literal["preparing", "uploading", "training", "importing", "succeeded", "failed",
                    "stopped"]
    step: int | None
    total_steps: int | None
    epoch: int | None
    loss: float | None
    artifacts: list[ComfyTrainingArtifact]
    lora_sha256: str | None
    preset_id: str | None
    error_code: str | None
    created_at: int
    updated_at: int
    finished_at: int | None
    training_set_id: str | None = None  # uploaded training set used as the source


class ComfyTrainingList(BaseModel):
    items: list[ComfyTrainingView]


class ComfyTrainingImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_name: str = Field(max_length=160)


class _Failed(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


ImageReader = Callable[[str, str, int], bytes | None]  # (user_id, job_id, index)


def clean_png(data: bytes, mirrored: bool) -> bytes:
    """Re-encode without metadata (text chunks, EXIF, stealth alpha); optional mirror."""
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    if mirrored:
        image = ImageOps.mirror(image)
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def _parse(stdout: str) -> dict[str, list[str]]:
    values: dict[str, list[str]] = {}
    for line in stdout.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.isidentifier():
            values.setdefault(key, []).append(value.strip())
    return values


def _first(values: dict[str, list[str]], key: str) -> str | None:
    return values.get(key, [None])[0]


class TrainingService:
    def __init__(self, database: Database, servers: ServerStore, connector: RemoteConnector,
                 loras: LoraLibrary, characters: CharacterPresetStore,
                 provisioning: ProvisionService, read_image: ImageReader, *,
                 poll_interval: float = 30,
                 free_reserve_bytes: int = FREE_DISK_RESERVE_BYTES,
                 training_sets: TrainingSetStore | None = None,
                 retention: LoraRetention | None = None):
        self._database = database
        self._servers = servers
        self._connector = connector
        self._loras = loras
        self._characters = characters
        self._provisioning = provisioning
        self._read_image = read_image
        self._training_sets = training_sets
        self._retention = retention
        self._poll_interval = poll_interval
        self._free_reserve = free_reserve_bytes
        self._staging = database.path.expanduser().resolve().parent / STAGING_DIRECTORY
        self._tasks: dict[str, asyncio.Task] = {}
        self._stop_requested: set[str] = set()
        self._managed: set[str] = set()

    # Lifecycle -----------------------------------------------------------------
    def start(self) -> None:
        """Local stages cannot resume; remote training keeps running and is re-monitored."""
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            connection.execute(
                "UPDATE comfy_trainings SET status = 'failed', error_code = 'interrupted', "
                "updated_at = ?, finished_at = ? "
                "WHERE status IN ('preparing', 'uploading', 'importing')", (now, now),
            )
            rows = connection.execute(
                "SELECT id, user_id FROM comfy_trainings WHERE status = 'training'",
            ).fetchall()
        shutil.rmtree(self._staging, ignore_errors=True)
        for row in rows:
            if self._enrolled(row["id"]):
                self._managed.add(row["id"])
                if self._retention is None:
                    continue
            self._spawn(row["id"], self._monitor(row["id"], row["user_id"]))

    async def stop(self) -> None:
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _spawn(self, training_id: str, coroutine) -> None:
        task = asyncio.get_running_loop().create_task(coroutine) if self._loop_running() \
            else None
        if task is None:
            coroutine.close()
            return
        self._tasks[training_id] = task
        task.add_done_callback(lambda _task: self._tasks.pop(training_id, None))

    @staticmethod
    def _loop_running() -> bool:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return False
        return True

    # Reads ---------------------------------------------------------------------
    def _view(self, row: sqlite3.Row) -> ComfyTrainingView:
        arch = row["arch"] if "arch" in row.keys() and row["arch"] in ("sdxl", "anima") else "sdxl"
        artifacts = [ComfyTrainingArtifact(**item) for item in json.loads(row["artifacts_json"])]
        error = row["error_code"]
        if (self._retention and row["status"] == "failed" and error == "interrupted"
                and any(item.final for item in artifacts) and self._enrolled(row["id"])):
            error = "comfy_training_retention_pending"
        return ComfyTrainingView(
            id=row["id"], server_id=row["server_id"], arch=arch, kind=row["kind"],
            trigger=row["trigger"],
            output_name=row["output_name"], display_name=row["display_name"],
            params=ComfyTrainingParams.model_validate_json(row["params_json"]),
            image_count=row["image_count"], status=row["status"], step=row["step"],
            total_steps=row["total_steps"], epoch=row["epoch"], loss=row["loss"],
            artifacts=artifacts,
            lora_sha256=row["lora_sha256"], preset_id=row["preset_id"],
            error_code=error, created_at=row["created_at"],
            updated_at=row["updated_at"], finished_at=row["finished_at"],
            training_set_id=row["training_set_id"],
        )

    def _row(self, user_id: str, training_id: str) -> sqlite3.Row:
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM comfy_trainings WHERE id = ? AND user_id = ?",
                (training_id, user_id),
            ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_training_not_found", "Training not found")
        return row

    def get(self, user_id: str, training_id: str) -> ComfyTrainingView:
        return self._view(self._row(user_id, training_id))

    def list(self, user_id: str) -> ComfyTrainingList:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM comfy_trainings WHERE user_id = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 100", (user_id,),
            ).fetchall()
        return ComfyTrainingList(items=[self._view(row) for row in rows])

    # Writes --------------------------------------------------------------------
    def _update(self, training_id: str, **fields) -> None:
        fields["updated_at"] = int(time.time())
        if fields.get("status") in ("succeeded", "failed", "stopped"):
            fields["finished_at"] = fields["updated_at"]
        columns = ", ".join(f"{name} = ?" for name in fields)
        with self._database.connect(write=True) as connection:
            connection.execute(f"UPDATE comfy_trainings SET {columns} WHERE id = ?",
                               (*fields.values(), training_id))

    async def create(self, user_id: str, request: ComfyTrainingCreate) -> ComfyTrainingView:
        target = await asyncio.to_thread(self._servers.target, user_id, request.server_id)
        if is_colab_target(target):
            raise ComfyFailure(409, "colab_training_unavailable",
                               "This bridge is reserved for managed Colab operations")
        server = await asyncio.to_thread(self._servers.get, user_id, request.server_id)
        final = f"{request.output_name}.safetensors"
        if not FILE_NAME.match(final):
            raise ComfyFailure(422, "comfy_training_name_invalid", "Invalid output name")
        if any(item.file_name == final or item.file_name.startswith(f"{request.output_name}-")
               for item in self._loras.list()):
            raise ComfyFailure(409, "comfy_training_name_taken",
                               "A library LoRA already uses this output name")
        if request.training_set_id is not None:
            if self._training_sets is None:
                raise ComfyFailure(404, "comfy_training_set_not_found", "Training set not found")
            image_count = await asyncio.to_thread(self._training_sets.ready_count, user_id,
                                                  request.training_set_id)
        else:
            image_count = len(request.items)
            if len({(item.generation_id, item.image_index) for item in request.items}) \
                    != len(request.items):
                raise ComfyFailure(422, "comfy_training_duplicate_image", "Duplicate image")
        training_id = str(uuid.uuid4())
        now = int(time.time())

        def insert():
            with self._database.connect(write=True) as connection:
                if connection.execute(
                    "SELECT 1 FROM comfy_trainings WHERE server_id = ? AND status IN "
                    "('preparing', 'uploading', 'training', 'importing')",
                    (request.server_id,),
                ).fetchone():
                    raise ComfyFailure(409, "comfy_training_active",
                                       "A training is already running on this server")
                if connection.execute(
                    "SELECT 1 FROM comfy_trainings WHERE user_id = ? AND output_name = ? "
                    "AND status != 'failed' AND status != 'stopped'",
                    (user_id, request.output_name),
                ).fetchone():
                    raise ComfyFailure(409, "comfy_training_name_taken",
                                       "Another training uses this output name")
                connection.execute(
                    "INSERT INTO comfy_trainings (id, user_id, server_id, arch, kind, trigger, "
                    "output_name, display_name, params_json, image_count, status, created_at, "
                    "updated_at, training_set_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'preparing', ?, ?, ?)",
                    (training_id, user_id, request.server_id, request.arch, request.kind,
                     request.trigger, request.output_name, request.display_name,
                     request.params.model_dump_json(), image_count, now, now,
                     request.training_set_id),
                )

        await asyncio.to_thread(insert)
        self._spawn(training_id, self._run(training_id, user_id, request, target,
                                           server.install_dir))
        return await asyncio.to_thread(self.get, user_id, training_id)

    async def stop_training(self, user_id: str, training_id: str) -> ComfyTrainingView:
        row = await asyncio.to_thread(self._row, user_id, training_id)
        if row["status"] not in ACTIVE:
            return self._view(row)
        task = self._tasks.get(training_id)
        if row["status"] in ("preparing", "uploading") and task and not task.done():
            self._stop_requested.add(training_id)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        elif row["status"] == "training" and row["remote_dir"]:
            target = await asyncio.to_thread(self._servers.target, user_id, row["server_id"])
            try:
                async with self._journal(row) as journal:
                    if journal and journal.state.target != target_digest(target):
                        raise RetentionError()
                    row = await asyncio.to_thread(self._row, user_id, training_id)
                    if row["status"] != "training":
                        return self._view(row)
                    async with self._connector.session(target) as session:
                        await session.run(["bash", "-s", "--", row["remote_dir"]],
                                          stdin=scripts.TRAIN_STOP, timeout=60)
                    self._stop_requested.add(training_id)
            except RetentionError:
                raise ComfyFailure(409, "comfy_training_retention_pending",
                                   "Stop blocked") from None
            except RemoteError as exception:
                raise remote_failure(exception) from None
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await asyncio.to_thread(self._update, training_id, status="stopped")
        return await asyncio.to_thread(self.get, user_id, training_id)

    async def import_artifact(self, user_id: str, training_id: str,
                              file_name: str) -> ComfyTrainingView:
        row = await asyncio.to_thread(self._row, user_id, training_id)
        try:
            async with self._journal(row) as journal:
                return await self._import_artifact(user_id, training_id, file_name, journal)
        except RetentionError:
            raise ComfyFailure(409, "comfy_training_retention_pending", "Import blocked") from None

    def _enrolled(self, training_id: str) -> bool:
        if training_id in self._managed:
            return True
        root = self._loras.root.parent / RETENTION_DIRECTORY
        try:
            (root / f"website-{training_id}").lstat()
        except FileNotFoundError:
            return False
        return True

    @asynccontextmanager
    async def _journal(self, row: sqlite3.Row) -> AsyncIterator[Journal | None]:
        if not self._enrolled(row["id"]):
            yield None
            return
        if self._retention is None:
            raise RetentionError()
        async with self._retention.manage(website_run(row)) as journal:
            yield journal

    async def _import_artifact(self, user_id: str, training_id: str, file_name: str,
                               journal: Journal | None) -> ComfyTrainingView:
        row = await asyncio.to_thread(self._row, user_id, training_id)
        artifacts = [ComfyTrainingArtifact(**item) for item in json.loads(row["artifacts_json"])]
        artifact = next((item for item in artifacts if item.file_name == file_name), None)
        if artifact is None or not row["remote_dir"]:
            raise ComfyFailure(404, "comfy_training_artifact_not_found", "Output not found")
        if journal and not artifact.final:
            journal.pin(file_name)
        if artifact.lora_sha256 and self._loras.get(artifact.lora_sha256):
            return self._view(row)
        target = await asyncio.to_thread(self._servers.target, user_id, row["server_id"])
        try:
            expected = None
            if journal:
                source = WebsiteSource(journal, row["remote_dir"], self._connector, target)
                expected = await source.inspect(file_name, artifact.bytes)
                if artifact.final:
                    if journal.state.final != expected or not journal.state.controller_verified:
                        raise RetentionError()
                elif saved := journal.state.artifacts.get(file_name):
                    if saved.weight != expected:
                        raise RetentionError()
                elif row["status"] == "training" and (row["epoch"] or 0) <= artifact.epoch:
                    raise RetentionError()
            async with self._connector.session(target) as session:
                sha = await self._download(session, row, artifact, expected)
        except RemoteError as exception:
            raise remote_failure(exception) from None
        except _Failed as exception:
            raise ComfyFailure(409, exception.code, "Import failed") from None
        artifact.lora_sha256 = sha
        await asyncio.to_thread(self._update, training_id, artifacts_json=json.dumps(
            [item.model_dump() for item in artifacts]))
        return await asyncio.to_thread(self.get, user_id, training_id)

    # Execution -----------------------------------------------------------------
    def _active_runs(self, server_id: str) -> bool:
        with self._database.connect() as connection:
            return connection.execute(
                "SELECT 1 FROM comfy_runs WHERE server_id = ? "
                "AND status IN ('running', 'stopping')", (server_id,),
            ).fetchone() is not None

    def _pack(self, training_id: str, user_id: str, request: ComfyTrainingCreate
              ) -> tuple[Path, int]:
        """Write NNNNN.png/NNNNN.txt pairs into a private tar; returns (path, image count)."""
        if request.training_set_id is not None:
            assert self._training_sets is not None
            try:
                pairs = list(self._training_sets.pairs(user_id, request.training_set_id))
            except (OSError, ValueError, ComfyFailure):
                raise _Failed("comfy_training_source_not_found") from None
            return self._write_tar(training_id, pairs, request.trigger)
        items, trigger = request.items, request.trigger
        ids = sorted({item.generation_id for item in items})
        with self._database.connect() as connection:
            owned = {row["id"] for row in connection.execute(
                f"SELECT id FROM generation_jobs WHERE user_id = ? AND id IN "
                f"({', '.join('?' * len(ids))})", (user_id, *ids))} if ids else set()
            discarded = {(row["job_id"], row["image_index"]) for row in connection.execute(
                "SELECT job_id, image_index FROM discarded_images WHERE user_id = ?",
                (user_id,))}
            mirrored = {(row["job_id"], row["image_index"]) for row in connection.execute(
                "SELECT job_id, image_index FROM mirrored_images WHERE user_id = ?",
                (user_id,))}
        if len(owned) != len(ids):
            raise _Failed("comfy_training_source_not_found")

        def pairs():
            for item in items:
                key = (item.generation_id, item.image_index)
                if key in discarded:
                    continue
                data = self._read_image(user_id, item.generation_id, item.image_index)
                if data is not None:
                    yield clean_png(data, key in mirrored), item.caption

        return self._write_tar(training_id, pairs(), trigger)

    def _write_tar(self, training_id: str, pairs, trigger: str) -> tuple[Path, int]:
        directory = self._staging / training_id
        self._staging.mkdir(mode=0o700, exist_ok=True)
        directory.mkdir(mode=0o700)
        path = directory / "dataset.tar"
        written = 0
        with tarfile.open(path, "w") as archive:
            for png, caption in pairs:
                if shutil.disk_usage(directory).free - len(png) < self._free_reserve:
                    raise _Failed("comfy_training_disk_full")
                written += 1
                if caption.split(",", 1)[0].strip() != trigger:  # keep_tokens=1 pins the trigger
                    caption = f"{trigger}, {caption}"
                for suffix, payload in ((".png", png), (".txt", (caption + "\n").encode())):
                    info = tarfile.TarInfo(f"{written:05d}{suffix}")
                    info.size = len(payload)
                    info.mtime = int(time.time())
                    info.mode = 0o600
                    archive.addfile(info, io.BytesIO(payload))
        path.chmod(0o600)
        if written == 0:
            raise _Failed("comfy_training_empty")
        return path, written

    async def _run(self, training_id: str, user_id: str, request: ComfyTrainingCreate,
                   target: SshTarget, install_dir: str | None) -> None:
        status, error_code = "failed", None
        monitor = False
        try:
            path, count = await asyncio.to_thread(self._pack, training_id, user_id, request)
            await asyncio.to_thread(self._update, training_id, status="uploading",
                                    image_count=count)
            if request.stop_comfyui:
                if await asyncio.to_thread(self._active_runs, request.server_id):
                    raise _Failed("comfy_training_runs_active")
                await self._provisioning.stop_comfyui(user_id, request.server_id)
            async with self._connector.session(target) as session:
                probe = await run_probe(session, install_dir)
                prep_script = (scripts.TRAIN_ANIMA_PREPARE if request.arch == "anima"
                               else scripts.TRAIN_PREPARE)
                prepared = await session.run(
                    ["bash", "-s", "--", probe.install_dir, training_id],
                    stdin=prep_script, timeout=120)
                if prepared.exit_status == 20:
                    raise _Failed("comfy_trainer_missing")
                if prepared.exit_status == 21:
                    raise _Failed("comfy_training_checkpoint_missing")
                if prepared.exit_status != 0:
                    raise _Failed("comfy_training_prepare_failed")
                values = _parse(prepared.stdout)
                work = _first(values, "workdir")
                if not work:
                    raise _Failed("comfy_training_prepare_failed")
                free = _first(values, "disk_free_kib")
                if free and free.isdigit() and int(free) * 1024 < path.stat().st_size * 2:
                    raise _Failed("comfy_training_remote_disk_full")
                await asyncio.to_thread(self._update, training_id, remote_dir=work)
                if self._retention:
                    row = await asyncio.to_thread(self._row, user_id, training_id)
                    run = website_run(row)
                    await proof(session, work)
                    await self._retention.enroll(run, target=target_digest(target))
                    self._managed.add(training_id)
                try:
                    await asyncio.wait_for(session.put_file(path, f"{work}/dataset.tar"),
                                           UPLOAD_TIMEOUT)
                except TimeoutError:
                    raise _Failed("comfy_training_upload_failed") from None
                await asyncio.to_thread(shutil.rmtree, path.parent, True)
                params = request.params
                if request.arch == "anima":
                    launch_args = [
                        "bash", "-s", "--", work,
                        _first(values, "trainer") or "", _first(values, "python") or "",
                        _first(values, "unet") or "", _first(values, "qwen3") or "",
                        _first(values, "vae") or "", request.output_name, str(params.epochs),
                        str(params.network_dim), str(params.network_alpha), f"{params.unet_lr:g}",
                        str(params.batch_size), str(params.resolution), str(params.save_every),
                        str(params.repeats), str(params.seed),
                    ]
                    launch_script = scripts.TRAIN_ANIMA_LAUNCH
                else:
                    launch_args = [
                        "bash", "-s", "--", work,
                        _first(values, "trainer") or "", _first(values, "python") or "",
                        _first(values, "checkpoint") or "", request.output_name, str(params.epochs),
                        str(params.network_dim), str(params.network_alpha), f"{params.unet_lr:g}",
                        f"{params.text_encoder_lr:g}", str(params.batch_size),
                        str(params.resolution), str(params.save_every), str(params.repeats),
                        str(params.seed),
                    ]
                    launch_script = scripts.TRAIN_LAUNCH
                launched = await session.run(launch_args, stdin=launch_script, timeout=600)
                if launched.exit_status != 0:
                    raise _Failed("comfy_training_launch_failed")
            await asyncio.to_thread(self._update, training_id, status="training")
            monitor = True
        except asyncio.CancelledError:
            stopped = training_id in self._stop_requested
            status, error_code = ("stopped", None) if stopped else ("failed", "interrupted")
        except _Failed as exception:
            error_code = exception.code
        except RetentionError:
            error_code = "comfy_training_retention_unavailable"
        except RemoteError as exception:
            error_code = exception.code
        except ComfyFailure as exception:
            error_code = exception.code
        except Exception:  # noqa: BLE001 - the job must always settle
            logger.exception("Training %s failed unexpectedly", training_id)
            error_code = "comfy_training_internal_error"
        finally:
            await asyncio.to_thread(shutil.rmtree, self._staging / training_id, True)
            if not monitor:
                self._stop_requested.discard(training_id)
                await asyncio.to_thread(self._update, training_id, status=status,
                                        error_code=error_code)
        if monitor:
            await self._monitor(training_id, user_id)

    async def _poll(self, row: sqlite3.Row, target: SshTarget) -> dict[str, list[str]]:
        async with self._connector.session(target) as session:
            result = await session.run(["bash", "-s", "--", row["remote_dir"]],
                                       stdin=scripts.TRAIN_STATUS, timeout=60)
        if result.exit_status:
            raise RemoteError("comfy_training_poll_failed", "Training status unavailable")
        return _parse(result.stdout)

    @staticmethod
    def _artifacts(values: dict[str, list[str]], output_name: str,
                   known: list[ComfyTrainingArtifact]) -> list[ComfyTrainingArtifact]:
        imported = {item.file_name: item.lora_sha256 for item in known}
        found = []
        for entry in values.get("file", []):
            size, _, name = entry.partition(" ")
            if not size.isdigit() or not FILE_NAME.match(name):
                continue
            match = _EPOCH_FILE.match(name)
            final = name == f"{output_name}.safetensors"
            if not final and not (match and match["base"] == output_name):
                continue
            found.append(ComfyTrainingArtifact(
                file_name=name, bytes=int(size), epoch=None if final else int(match["epoch"]),
                final=final, lora_sha256=imported.get(name)))
        return sorted(found, key=lambda item: (item.final, item.epoch or 0))

    async def _monitor(self, training_id: str, user_id: str) -> None:
        try:
            await self._watch(training_id, user_id)
        finally:
            self._stop_requested.discard(training_id)

    async def _watch(self, training_id: str, user_id: str) -> None:
        while True:
            try:
                row = await asyncio.to_thread(self._row, user_id, training_id)
                if row["status"] != "training":
                    return
                async with self._journal(row) as journal:
                    target = await asyncio.to_thread(self._servers.target, user_id,
                                                     row["server_id"])
                    if journal and journal.state.target != target_digest(target):
                        raise RetentionError()
                    values = await self._poll(row, target)
                    fields: dict = {"error_code": None}
                    steps = _first(values, "steps")
                    if steps and re.fullmatch(r"\d+/\d+", steps):
                        fields["step"], fields["total_steps"] = map(int, steps.split("/"))
                    epoch = _first(values, "epoch")
                    if epoch and epoch.isdigit():
                        fields["epoch"] = int(epoch)
                    loss = _first(values, "loss")
                    try:
                        fields["loss"] = float(loss) if loss else row["loss"]
                    except ValueError:
                        pass
                    state = _first(values, "state")
                    row = await asyncio.to_thread(self._row, user_id, training_id)
                    if row["status"] != "training" or training_id in self._stop_requested:
                        return
                    known = self._view(row).artifacts
                    artifacts = self._artifacts(values, row["output_name"], known)
                    fields["artifacts_json"] = json.dumps([item.model_dump() for item in artifacts])
                    final = next((item for item in artifacts if item.final), None)
                    success = (values.get("state") == ["exited"]
                               and values.get("exit_code") == ["0"] and final is not None
                               and len({item.file_name for item in artifacts}) == len(artifacts))
                    if journal and (state == "running" or success):
                        await self._recover(journal, row, target, artifacts,
                                            None if success else fields.get("epoch", 0))
                    if training_id in self._stop_requested:
                        return
                    if success:
                        if journal:
                            journal.state.outcome = "succeeded"
                            journal.save()
                        await asyncio.to_thread(self._update, training_id, status="importing",
                                                **fields)
                        await self._finish(training_id, user_id, target, artifacts, final, journal)
                        return
                    if state != "running":
                        if journal:
                            journal.state.outcome = "failed"
                            journal.save()
                        code = "comfy_training_lost" if state in ("lost", "missing") \
                            else "comfy_training_failed"
                        fields["error_code"] = code
                        await asyncio.to_thread(self._update, training_id, status="failed",
                                                **fields)
                        return
                    await asyncio.to_thread(self._update, training_id, **fields)
            except RemoteError:
                pass
            except (RetentionError, ComfyFailure) as exception:
                row = await asyncio.to_thread(self._row, user_id, training_id)
                code = (exception.code if isinstance(exception, ComfyFailure)
                        else "comfy_training_retention_pending")
                if row["status"] == "importing":
                    await asyncio.to_thread(self._update, training_id, status="failed",
                                            error_code=code)
                    return
                if row["status"] != "training":
                    return
                if row["error_code"] != code:
                    await asyncio.to_thread(self._update, training_id, error_code=code)
            except Exception:  # noqa: BLE001 - the monitor must settle the job
                logger.exception("Training monitor %s failed unexpectedly", training_id)
                await asyncio.to_thread(self._update, training_id, status="failed",
                                        error_code="comfy_training_internal_error")
                return
            await asyncio.sleep(self._poll_interval)

    async def _recover(self, journal: Journal, row: sqlite3.Row, target: SshTarget,
                       artifacts: list[ComfyTrainingArtifact], epoch: int | None) -> None:
        state = journal.state
        previous = state.run.epoch(state.recovery) if state.recovery else 0
        candidate = next((item for item in reversed(artifacts)
                          if item.epoch and item.epoch > previous
                          and (epoch is None or item.epoch < epoch)), None)
        if candidate is None or state.outcome != "running":
            return
        try:
            source = WebsiteSource(journal, row["remote_dir"], self._connector, target)
            weight = await source.inspect(candidate.file_name, candidate.bytes)
            await journal.stage(weight, source.fetch)
        except (RetentionError, RemoteError, OSError, ValueError):
            logger.warning("Training %s recovery pending", row["id"])
            journal.reload(state.run)
            await journal.reconcile()

    @staticmethod
    def _labels(row: sqlite3.Row, artifact: ComfyTrainingArtifact) -> ComfyLoraLabels:
        arch = row["arch"] if "arch" in row.keys() and row["arch"] in ("sdxl", "anima") else "sdxl"
        name = row["display_name"] or row["output_name"]
        if artifact.epoch is not None:
            name = f"{name} 第{artifact.epoch}轮"[:80]
        return ComfyLoraLabels(
            display_name=name, kind=row["kind"], arch=arch,
            note=f"训练 {time.strftime('%Y-%m-%d', time.localtime(row['created_at']))}"
                 f" · {arch.upper()} · 触发词 {row['trigger']} · {row['image_count']} 张")

    async def _download(self, session, row: sqlite3.Row,
                        artifact: ComfyTrainingArtifact, expected: Weight | None = None) -> str:
        directory = self._staging / f"{row['id']}-{uuid.uuid4().hex[:8]}"
        self._staging.mkdir(mode=0o700, exist_ok=True)
        directory.mkdir(mode=0o700)
        try:
            if shutil.disk_usage(directory).free - 2 * artifact.bytes < self._free_reserve:
                raise _Failed("comfy_training_disk_full")
            local = directory / artifact.file_name
            try:
                await asyncio.wait_for(session.get_file(
                    f"{row['remote_dir']}/out/{artifact.file_name}", local), DOWNLOAD_TIMEOUT)
            except TimeoutError:
                raise _Failed("comfy_training_download_failed") from None
            if local.stat().st_size != artifact.bytes:
                raise _Failed("comfy_training_download_failed")
            if expected and expected.sha256 != await proof(
                    session, row["remote_dir"], artifact.file_name, artifact.bytes, artifact.final):
                raise RetentionError()
            try:
                info = await asyncio.to_thread(
                    self._loras.import_file, local, artifact.file_name,
                    labels=self._labels(row, artifact),
                    expected_sha256=expected.sha256 if expected else None)
            except LoraImportError:
                raise _Failed("comfy_training_import_failed") from None
            return info.sha256
        finally:
            await asyncio.to_thread(shutil.rmtree, directory, True)

    async def _finish(self, training_id: str, user_id: str, target: SshTarget,
                      artifacts: list[ComfyTrainingArtifact],
                      final: ComfyTrainingArtifact, journal: Journal | None = None) -> None:
        row = await asyncio.to_thread(self._row, user_id, training_id)
        if journal is not None:
            await self._publish(row, journal, artifacts, final)
            return
        try:
            async with self._connector.session(target) as session:
                sha = await self._download(session, row, final)
        except (RemoteError, _Failed) as exception:
            await asyncio.to_thread(self._update, training_id, status="failed",
                                    error_code=exception.code)
            return
        final.lora_sha256 = sha
        preset_id = None
        if row["kind"] == "character":
            canonical = self._loras.get(sha)
            if canonical:
                preset_id = await asyncio.to_thread(self._create_preset, user_id, row,
                                                    canonical.file_name)
        await asyncio.to_thread(self._update, training_id, status="succeeded", lora_sha256=sha,
                                preset_id=preset_id, artifacts_json=json.dumps(
                                    [item.model_dump() for item in artifacts]))

    async def retry_retention(self, user_id: str, training_id: str) -> ComfyTrainingView:
        row = await asyncio.to_thread(self._row, user_id, training_id)
        try:
            if self._retention is None or row["status"] not in ("failed", "succeeded"):
                raise RetentionError()
            async with self._journal(row) as journal:
                if not journal or journal.state.outcome != "succeeded":
                    raise RetentionError()
                row = await asyncio.to_thread(self._row, user_id, training_id)
                if row["status"] == "failed" and row["error_code"] not in (
                        "interrupted", "comfy_training_retention_pending"):
                    raise RetentionError()
                artifacts = self._view(row).artifacts
                finals = [item for item in artifacts if item.final]
                if len(finals) != 1 or finals[0].file_name != journal.state.run.final_name:
                    raise RetentionError()
                if row["status"] != "succeeded" or not journal.state.cleaned:
                    await self._publish(row, journal, artifacts, finals[0])
        except RetentionError:
            raise ComfyFailure(409, "comfy_training_retention_unavailable",
                               "Retention retry unavailable") from None
        return await asyncio.to_thread(self.get, user_id, training_id)

    async def _publish(self, row: sqlite3.Row, journal: Journal,
                       artifacts: list[ComfyTrainingArtifact],
                       final: ComfyTrainingArtifact) -> None:
        state = journal.state
        user_id = row["user_id"]

        async def source() -> WebsiteSource:
            target = await asyncio.to_thread(self._servers.target, user_id, row["server_id"])
            return WebsiteSource(journal, row["remote_dir"], self._connector, target)

        async def fetch(weight: Weight, path: Path) -> None:
            await (await source()).fetch(weight, path)

        try:
            if state.final is None:
                state.final = await (await source()).inspect(final.file_name, final.bytes)
                state.controller_verified = True
                state.released = True
                journal.save()
            if state.final.size != final.bytes or not state.released or not self._retention:
                raise RetentionError()
            await self._retention.publish(journal, fetch, self._labels(row, final),
                                          lambda name: self._create_preset(user_id, row, name))
            error = None
        except (RetentionError, ComfyFailure, RemoteError, OSError, ValueError):
            error = "comfy_training_retention_pending"
        if state.library_name:
            final.lora_sha256 = state.final.sha256
        await asyncio.to_thread(
            self._update, row["id"], status="failed" if error else "succeeded", error_code=error,
            lora_sha256=final.lora_sha256, preset_id=state.preset_id,
            artifacts_json=json.dumps([item.model_dump() for item in artifacts]))

    def _create_preset(self, user_id: str, row: sqlite3.Row,
                       file_name: str) -> str | None:
        arch = row["arch"] if "arch" in row.keys() and row["arch"] in ("sdxl", "anima") else "sdxl"
        trigger_key = row["trigger"].strip().lower()
        matching = [item for item in self._characters.list(user_id)
                    if item.trigger.strip().lower() == trigger_key]
        for item in matching:
            if (item.anima_lora_name if arch == "anima" else item.lora_name) == file_name:
                return item.id
        if arch == "anima":
            existing = next(iter(matching), None)
            if existing is not None:
                try:
                    return self._characters.update(user_id, existing.id, ComfyCharacterPresetCreate(
                        name=existing.name, lora_name=existing.lora_name,
                        anima_lora_name=file_name,
                        anima_negative_lora=existing.anima_negative_lora,
                        trigger=existing.trigger, strength=existing.strength, anima_strength=1.0,
                        anima_negative_strength=existing.anima_negative_strength,
                        positive=existing.positive, negative=existing.negative,
                    )).id
                except ComfyFailure as exception:
                    logger.warning("Training %s preset not updated: %s", row["id"], exception.code)
                    return None
        base = (row["display_name"] or row["output_name"])[:190]
        for attempt in range(1, 20):
            name = base if attempt == 1 else f"{base} ({attempt})"
            try:
                payload = (
                    ComfyCharacterPresetCreate(
                        name=name, lora_name=None, anima_lora_name=file_name,
                        trigger=row["trigger"], strength=0.7, anima_strength=1.0)
                    if arch == "anima" else
                    ComfyCharacterPresetCreate(
                        name=name, lora_name=file_name, trigger=row["trigger"],
                        strength=1.0)
                )
                return self._characters.create(user_id, payload).id
            except ComfyFailure as exception:
                if exception.code != "comfy_character_name_taken":
                    logger.warning("Training %s preset not created: %s", row["id"],
                                   exception.code)
                    return None
        return None
