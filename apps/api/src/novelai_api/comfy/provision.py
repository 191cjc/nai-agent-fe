"""Background provisioning: detect, install what is missing, start and verify ComfyUI.

Jobs run as asyncio tasks inside the API process. Every remote stage is an
idempotent static script, so an interrupted job (stop, restart, lost SSH) is
simply rerun; partial model downloads resume. Nothing is retried automatically.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections import deque
from contextlib import suppress
from typing import Literal
from weakref import WeakValueDictionary

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..db import Database
from . import scripts
from .colab import ColabService, is_colab_target
from .loras import FILE_NAME, MAX_LORA_BYTES, LoraInfo, LoraLibrary, valid_sha
from .profiles import ANIMA_IMAGE, COMFY_REPO, ComfyProfileDefinition, ProfileStore
from .servers import ComfyFailure, ServerStore, remote_failure, run_probe
from .ssh import RemoteConnector, RemoteError, SshTarget

logger = logging.getLogger(__name__)

MAX_LOG_LINES = 1500
MAX_LOG_BYTES = 128 * 1024
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
STEP_TIMEOUTS = {"base": 3600, "node": 1800, "model": 6 * 3600, "lora": 300, "start": 60,
                 "stop": 60}
LORA_UPLOAD_TIMEOUT = 4 * 3600
# The rented host's own rclone copy (LORA_FETCH_DRIVE) stops itself after this long.
LORA_FETCH_TIMEOUT = 1800
# rclone "remote:path" of the library mirror (<sha256>.safetensors), e.g. gdrive:nai-colab/loras.
LORA_DRIVE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}:[A-Za-z0-9_][A-Za-z0-9_./-]{0,255}")


def validate_lora_drive(value: str | None) -> str | None:
    if value is None:
        return None
    if not LORA_DRIVE.fullmatch(value) or ".." in value.split(":", 1)[1].split("/"):
        raise ValueError("NAI_COMFY_LORA_DRIVE must be an rclone remote:path such as "
                         "gdrive:nai-colab/loras")
    return value.rstrip("/")


class ComfyProvisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["full", "start"] = "full"
    profile_id: str | None = Field(None, max_length=36)

    @field_validator("profile_id")
    @classmethod
    def _profile(cls, value: str | None) -> str | None:
        return None if value is None else str(uuid.UUID(value))


class ComfyProvisionJobView(BaseModel):
    id: str
    server_id: str
    mode: Literal["full", "start"]
    profile_name: str | None
    status: Literal["running", "succeeded", "failed", "stopped"]
    step: str | None
    log: str
    error_code: str | None
    created_at: int
    updated_at: int
    finished_at: int | None


class ComfyLatestProvisionJob(BaseModel):
    job: ComfyProvisionJobView | None


class _ProvisionStopped(Exception):
    pass


class _StepFailed(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class _Job:
    def __init__(self, job_id: str, *, managed: bool = False):
        self.id = job_id
        self.managed = managed
        self.lines: deque[str] = deque(maxlen=MAX_LOG_LINES)
        self.step: str | None = None
        self.dirty = False
        self.task: asyncio.Task | None = None
        self.stop_requested = False

    def log(self, line: str) -> None:
        self.lines.append(_CONTROL.sub("", line)[:2000])
        self.dirty = True

    def text(self) -> str:
        text = "\n".join(self.lines)
        return text[-MAX_LOG_BYTES:]


class ProvisionService:
    def __init__(self, database: Database, servers: ServerStore, profiles: ProfileStore,
                 connector: RemoteConnector, *, loras: LoraLibrary | None = None,
                 lora_drive: str | None = None, colab: ColabService | None = None,
                 verify_timeout: float = 180,
                 verify_interval: float = 3, flush_interval: float = 1):
        self._database = database
        self._servers = servers
        self._profiles = profiles
        self._connector = connector
        self._colab = colab
        self._loras = loras
        # Optional rclone source the rented host copies library LoRAs from before falling
        # back to an SFTP upload from this server (slow uplink).
        self._lora_drive = validate_lora_drive(lora_drive)
        self._verify_timeout = verify_timeout
        self._verify_interval = verify_interval
        self._flush_interval = flush_interval
        self._jobs: dict[str, _Job] = {}
        self._lora_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    # Lifecycle -----------------------------------------------------------------
    def start(self) -> None:
        """Jobs left running by a previous process cannot be resumed; mark them."""
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            connection.execute(
                "UPDATE comfy_provision_jobs SET status = 'failed', error_code = 'interrupted', "
                "updated_at = ?, finished_at = ? WHERE status = 'running'", (now, now),
            )

    async def stop(self) -> None:
        tasks = [job.task for job in self._jobs.values() if job.task and not job.task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # Reads ---------------------------------------------------------------------
    def _view(self, row) -> ComfyProvisionJobView:
        live = self._jobs.get(row["id"]) if row["status"] == "running" else None
        return ComfyProvisionJobView(
            id=row["id"], server_id=row["server_id"], mode=row["mode"],
            profile_name=row["profile_name"], status=row["status"],
            step=live.step if live else row["step"],
            log=live.text() if live else row["log_text"], error_code=row["error_code"],
            created_at=row["created_at"], updated_at=row["updated_at"],
            finished_at=row["finished_at"],
        )

    def get(self, user_id: str, job_id: str) -> ComfyProvisionJobView:
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM comfy_provision_jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_provision_not_found", "Provisioning job not found")
        return self._view(row)

    def latest(self, user_id: str, server_id: str) -> ComfyLatestProvisionJob:
        self._servers.get(user_id, server_id)
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM comfy_provision_jobs WHERE server_id = ? AND user_id = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1", (server_id, user_id),
            ).fetchone()
        return ComfyLatestProvisionJob(job=self._view(row) if row else None)

    def running_job(self, user_id: str, server_id: str) -> ComfyProvisionJobView | None:
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM comfy_provision_jobs WHERE server_id = ? AND user_id = ? "
                "AND status = 'running'", (server_id, user_id),
            ).fetchone()
        return self._view(row) if row else None

    def is_running(self, server_id: str) -> bool:
        with self._database.connect() as connection:
            return connection.execute(
                "SELECT 1 FROM comfy_provision_jobs WHERE server_id = ? AND status = 'running'",
                (server_id,),
            ).fetchone() is not None

    # Writes --------------------------------------------------------------------
    async def create(self, user_id: str, server_id: str,
                     request: ComfyProvisionRequest) -> ComfyProvisionJobView:
        server = await asyncio.to_thread(self._servers.get, user_id, server_id)
        target = await asyncio.to_thread(self._servers.target, user_id, server_id)
        definition = None
        profile_name = None
        if request.mode == "full":
            if request.profile_id is None:
                raise ComfyFailure(422, "comfy_profile_required", "Choose a profile")
            profile = await asyncio.to_thread(self._profiles.get, user_id, request.profile_id)
            definition, profile_name = profile.definition, profile.name
        return await self.start_job(user_id, server_id, request.mode, definition, profile_name,
                                    install_dir=server.install_dir, target=target)

    async def start_job(self, user_id: str, server_id: str, mode: str,
                        definition: ComfyProfileDefinition | None, profile_name: str | None, *,
                        install_dir: str | None, target: SshTarget,
                        notes: tuple[str, ...] = ()) -> ComfyProvisionJobView:
        """Insert and launch a job (one running job per server)."""
        managed = self._colab is not None and is_colab_target(target)
        if managed:
            await self._colab.guard(user_id, target, drawing=False)
            if definition is not None:
                definition = definition.model_copy(update={
                    "library_loras": [],
                    "models": [model for model in definition.models if model.folder != "loras"],
                })
        job_id = str(uuid.uuid4())
        now = int(time.time())

        def insert():
            with self._database.connect(write=True) as connection:
                if connection.execute(
                    "SELECT 1 FROM comfy_provision_jobs WHERE server_id = ? "
                    "AND status = 'running'", (server_id,),
                ).fetchone():
                    raise ComfyFailure(409, "comfy_provision_active",
                                       "Server is already being provisioned")
                connection.execute(
                    "INSERT INTO comfy_provision_jobs (id, user_id, server_id, mode, "
                    "profile_name, definition_json, status, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?)",
                    (job_id, user_id, server_id, mode, profile_name,
                     definition.model_dump_json() if definition else None, now, now),
                )

        await asyncio.to_thread(insert)
        job = _Job(job_id, managed=managed)
        if managed:
            try:
                self._colab.provision_started(user_id, server_id, job.id)
            except ComfyFailure as exception:
                await asyncio.to_thread(self._persist, job, status="failed",
                                        error_code=exception.code)
                raise
        for note in notes:
            job.log(note)
        self._jobs[job_id] = job
        job.task = asyncio.create_task(
            self._run(job, user_id, server_id, install_dir, target, definition),
        )
        return await asyncio.to_thread(self.get, user_id, job_id)

    async def stop_job(self, user_id: str, job_id: str) -> ComfyProvisionJobView:
        view = await asyncio.to_thread(self.get, user_id, job_id)
        job = self._jobs.get(job_id)
        if view.status == "running" and job and job.task and not job.task.done():
            job.stop_requested = True
            job.task.cancel()
            await asyncio.gather(job.task, return_exceptions=True)
        return await asyncio.to_thread(self.get, user_id, job_id)

    async def stop_comfyui(self, user_id: str, server_id: str) -> None:
        server = await asyncio.to_thread(self._servers.get, user_id, server_id)
        target = await asyncio.to_thread(self._servers.target, user_id, server_id)
        if await asyncio.to_thread(self.is_running, server_id):
            raise ComfyFailure(409, "comfy_provision_active", "Server is being provisioned")
        if self._colab is not None and is_colab_target(target):
            await self._colab.guard(user_id, target, drawing=False)
        try:
            async with self._connector.session(target) as session:
                probe = await run_probe(session, server.install_dir)
                await session.run(["bash", "-s", "--", probe.install_dir], stdin=scripts.STOP,
                                  timeout=STEP_TIMEOUTS["stop"])
                probe = await run_probe(session, server.install_dir)
        except RemoteError as exception:
            raise remote_failure(exception) from None
        await asyncio.to_thread(self._servers.save_probe, user_id, server_id, target, probe)

    # Execution -----------------------------------------------------------------
    def _persist(self, job: _Job, *, status: str | None = None,
                 error_code: str | None = None) -> None:
        now = int(time.time())
        with self._database.connect(write=True) as connection:
            if status is None:
                connection.execute(
                    "UPDATE comfy_provision_jobs SET step = ?, log_text = ?, updated_at = ? "
                    "WHERE id = ? AND status = 'running'", (job.step, job.text(), now, job.id),
                )
            else:
                connection.execute(
                    "UPDATE comfy_provision_jobs SET step = ?, log_text = ?, updated_at = ?, "
                    "status = ?, error_code = ?, finished_at = ? "
                    "WHERE id = ? AND status = 'running'",
                    (job.step, job.text(), now, status, error_code, now, job.id),
                )
        job.dirty = False

    async def _flusher(self, job: _Job) -> None:
        while True:
            await asyncio.sleep(self._flush_interval)
            if job.dirty:
                try:
                    await asyncio.to_thread(self._persist, job)
                except Exception:  # noqa: BLE001 - log persistence is best effort
                    logger.warning("Provision log flush failed for job %s", job.id)

    async def _script(self, session, job: _Job, step: str, script: str, args: list[str],
                      code: str) -> None:
        if job.managed:
            await self._colab.guard_job(job.id, check_idle=step == "start")
        job.step = step
        job.dirty = True
        status = await session.stream(
            ["bash", "-s", "--", *args], stdin=script, on_line=job.log,
            timeout=STEP_TIMEOUTS[step.split(":")[0]],
        )
        if status != 0:
            job.log(f"[{step}] failed with exit status {status}")
            raise _StepFailed(code)

    async def _run(self, job: _Job, user_id: str, server_id: str, install_dir: str | None,
                   target: SshTarget, definition: ComfyProfileDefinition | None) -> None:
        flusher = asyncio.create_task(self._flusher(job))
        status, error_code = "failed", None
        try:
            verify_only = job.managed and await self._colab.guard_job(job.id)
            async with self._connector.session(target) as session:
                job.step = "detect"
                probe = await run_probe(session, install_dir)
                directory = probe.install_dir
                job.log(f"[detect] install dir {directory}")
                job.log(f"[detect] GPU {probe.gpu_name or 'not found'}"
                        f" · CUDA {probe.cuda_version or '-'}"
                        f" · Python {probe.python_version or '-'}")
                if probe.disk_free_bytes is not None:
                    job.log(f"[detect] free disk {probe.disk_free_bytes / 1024**3:.1f} GiB")
                if probe.gpu_name is None:
                    job.log("[detect] warning: nvidia-smi not found; ComfyUI may run on CPU")
                if verify_only:
                    if not probe.comfyui_ready or definition not in (None, ANIMA_IMAGE):
                        raise ComfyFailure(409, "colab_not_ready", "Cannot reuse this process")
                    job.log("[detect] verifying the existing ComfyUI process")
                elif definition is not None:
                    needed = sum(model.size or 0 for model in definition.models)
                    if probe.disk_free_bytes is not None and needed > probe.disk_free_bytes:
                        job.log("[detect] note: models may not fit if none are present yet")
                    await self._script(session, job, "base", scripts.BASE, [
                        directory, definition.github(COMFY_REPO), definition.comfyui_ref or "",
                        definition.pip_index_url or "", definition.torch_index_url,
                    ], "provision_base_failed")
                    for node in definition.custom_nodes:
                        await self._script(session, job, f"node:{node.name}", scripts.NODE, [
                            directory, node.name, definition.github(node.git_url),
                            node.ref or "", definition.pip_index_url or "",
                            definition.node_archive(node) or "",
                        ], "provision_node_failed")
                    for model in definition.models:
                        await self._script(session, job, f"model:{model.file_name}",
                                           scripts.MODEL, [
                            directory, model.folder, model.file_name,
                            definition.model_url(model), model.sha256 or "",
                            str(model.size) if model.size else "",
                        ], "provision_model_failed")
                    for sha in definition.library_loras:
                        await self._library_lora(session, job, directory, sha)
                if not verify_only:
                    await self._script(session, job, "start", scripts.START, [
                        directory, str(target.comfy_port),
                    ], "provision_start_failed")
                job.step = "verify"
                if not await self._verify(session, job):
                    if verify_only:
                        raise _StepFailed("comfy_start_timeout")
                    result = await session.run(["bash", "-s", "--", directory],
                                               stdin=scripts.LOG_TAIL, timeout=30)
                    for line in result.stdout.splitlines()[-40:]:
                        job.log(f"[comfyui] {line}")
                    raise _StepFailed("comfy_start_timeout")
                job.log("[verify] ComfyUI is ready")
                probe = await run_probe(session, install_dir)
                if verify_only and not probe.comfyui_ready:
                    raise _StepFailed("comfy_start_timeout")
            if job.managed:
                await self._colab.guard_job(job.id, check_idle=False)
            await asyncio.to_thread(self._servers.save_probe, user_id, server_id, target, probe)
            status = "succeeded"
        except asyncio.CancelledError:
            status = "stopped" if job.stop_requested else "failed"
            error_code = None if job.stop_requested else "interrupted"
            job.log("[provision] stopped" if job.stop_requested else "[provision] interrupted")
        except _StepFailed as exception:
            error_code = exception.code
        except RemoteError as exception:
            error_code = exception.code
            job.log(f"[provision] {exception.message}")
        except ComfyFailure as exception:
            error_code = exception.code
            job.log(f"[provision] {exception.message}")
        except Exception:  # noqa: BLE001 - the job must always settle
            logger.exception("Provision job %s failed unexpectedly", job.id)
            error_code = "provision_internal_error"
        finally:
            flusher.cancel()
            await asyncio.gather(flusher, return_exceptions=True)
            try:
                await asyncio.to_thread(self._persist, job, status=status,
                                        error_code=error_code)
            finally:
                self._jobs.pop(job.id, None)
                if job.managed:
                    self._colab.provision_finished(job.id, status == "succeeded")
            if error_code:
                logger.warning("Provision job %s ended: %s", job.id, error_code)

    async def sync_missing_loras(self, session, user_id: str, server_id: str,
                                 names: set[str], *, target: SshTarget) -> bool:
        if not self._loras or not names:
            return False
        items = [item for item in await asyncio.to_thread(self._loras.list)
                 if item.file_name in names]
        if not items:
            return False
        managed = self._colab is not None and is_colab_target(target)
        server = await asyncio.to_thread(self._servers.get, user_id, server_id)
        directory = server.install_dir or (server.probe and server.probe.install_dir)
        if not directory:
            if managed:
                await self._colab.guard(user_id, target, drawing=True)
            directory = (await run_probe(session, server.install_dir)).install_dir
        job = _Job(server_id)
        for item in items:
            if managed:
                async with self._lora_locks.setdefault(item.sha256, asyncio.Lock()):
                    await self._colab.guard(user_id, target, drawing=True)
                    await self._native_lora(session, user_id, target, directory, item)
                continue
            try:
                await self._library_lora(session, job, directory, item.sha256)
            except _StepFailed:
                continue
        return True

    async def _native_lora(self, session, user_id: str, target: SshTarget, directory: str,
                           item: LoraInfo) -> None:
        if (len(item.sha256) != 64 or not valid_sha(item.sha256)
                or not FILE_NAME.fullmatch(item.file_name) or not 0 < item.bytes <= MAX_LORA_BYTES):
            raise ComfyFailure(409, "colab_lora_invalid", "Invalid LoRA metadata")
        argv = ["bash", "-s", "--", directory, item.file_name, item.sha256, str(item.bytes),
                "native", uuid.uuid4().hex, str(LORA_FETCH_TIMEOUT)]

        async def command(script: str, timeout: float) -> int:
            try:
                status = await session.stream(argv, stdin=script, on_line=lambda _: None,
                                              timeout=timeout)
            except RemoteError as exception:
                status = 124 if exception.code == "remote_timeout" else 1
            except TimeoutError:
                status = 124
            if status == 0 or (script == scripts.LORA_CHECK and status == 10):
                return status
            if status == 31:
                raise ComfyFailure(409, "colab_drive_unmounted", "Google Drive is not mounted")
            if status == 32:
                raise ComfyFailure(409, "colab_lora_missing", "LoRA not found on Google Drive")
            if status == 33:
                raise ComfyFailure(409, "colab_lora_invalid", "LoRA verification failed")
            if status in (124, 137):
                raise ComfyFailure(504, "colab_lora_timeout", "LoRA transfer timed out",
                                   retryable=True)
            raise ComfyFailure(502, "colab_lora_failed", "LoRA transfer failed", retryable=True)

        try:
            if await command(scripts.LORA_CHECK, STEP_TIMEOUTS["lora"]) == 0:
                return
            await self._colab.guard(user_id, target, drawing=True)
            await command(scripts.LORA_FETCH_NATIVE, LORA_FETCH_TIMEOUT + 120)
            await self._colab.guard(user_id, target, drawing=True)
            await command(scripts.LORA_FINALIZE, STEP_TIMEOUTS["lora"])
        except (ComfyFailure, asyncio.CancelledError):
            with suppress(ComfyFailure):
                await command(scripts.LORA_CLEANUP_NATIVE, 15)
            raise

    async def _library_lora(self, session, job: _Job, directory: str, sha: str) -> None:
        lock = self._lora_locks.setdefault(sha, asyncio.Lock())
        async with lock:
            await self._transfer_library_lora(session, job, directory, sha)

    async def _transfer_library_lora(self, session, job: _Job, directory: str, sha: str) -> None:
        item = self._loras.get(sha) if self._loras is not None else None
        if item is None:
            job.log(f"[lora] library entry {sha[:12]} is missing on this server")
            raise _StepFailed("provision_lora_missing")
        args = [directory, item.file_name, item.sha256, str(item.bytes)]
        job.step = f"lora:{item.file_name}"
        job.dirty = True
        status = await session.stream(["bash", "-s", "--", *args], stdin=scripts.LORA_CHECK,
                                      on_line=job.log, timeout=STEP_TIMEOUTS["lora"])
        if status == 0:
            return
        if status != 10:
            raise _StepFailed("provision_lora_failed")
        job.log(f"[lora {item.file_name}] {item.bytes / 1024**2:.0f} MiB")
        if self._lora_drive and await self._fetch_from_drive(session, job, args):
            return
        job.log(f"[lora {item.file_name}] uploading from this server")
        remote = f"{directory}/ComfyUI/models/loras/{item.file_name}.part"
        try:
            await asyncio.wait_for(session.put_file(self._loras.path(sha), remote),
                                   LORA_UPLOAD_TIMEOUT)
        except TimeoutError:
            raise _StepFailed("provision_lora_failed") from None
        await self._script(session, job, f"lora:{item.file_name}", scripts.LORA_FINALIZE, args,
                           "provision_lora_failed")

    async def _fetch_from_drive(self, session, job: _Job, args: list[str]) -> bool:
        """Let the rented host copy the LoRA from the Drive mirror; False = upload instead."""
        try:
            status = await session.stream(
                ["bash", "-s", "--", *args, self._lora_drive], stdin=scripts.LORA_FETCH_DRIVE,
                on_line=job.log, timeout=LORA_FETCH_TIMEOUT + 120)
            if status != 0:
                return False
            status = await session.stream(
                ["bash", "-s", "--", *args, "drive"], stdin=scripts.LORA_FINALIZE, on_line=job.log,
                timeout=STEP_TIMEOUTS["lora"])
        except RemoteError as exception:
            if exception.code != "remote_timeout":
                raise
            job.log(f"[lora {args[1]}] fetch from the mirror timed out")
            return False
        return status == 0

    async def _verify(self, session, job: _Job) -> bool:
        deadline = time.monotonic() + self._verify_timeout
        while True:
            try:
                response = await session.comfy_http("GET", "/system_stats", timeout=10,
                                                    max_bytes=256 * 1024)
                if response.status == 200:
                    return True
            except RemoteError:
                pass
            if time.monotonic() >= deadline:
                job.log("[verify] ComfyUI did not become ready in time")
                return False
            await asyncio.sleep(self._verify_interval)
