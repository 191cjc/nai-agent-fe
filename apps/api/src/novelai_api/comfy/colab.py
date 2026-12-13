"""Single-worker, owner-only allocation of the fixed nai2 Colab bridge."""

import asyncio
import ipaddress
import socket
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from ..db import Database
from . import colab_host
from .colab_host import ColabHost, Gpu, HostError
from .servers import ComfyFailure
from .ssh import DEFAULT_COMFY_PORT, RemoteConnector, RemoteError, SshTarget

MAX_ATTEMPTS = 12
RETRY_SECONDS = 300
BRIDGE_SECONDS = 240
STATUS_SECONDS = 15
RECHECK_SECONDS = 60
RECHECK_INTERVAL = 5
CONSENT_SECONDS = 300
COLAB_BRIDGE = ("127.0.0.1", 2302, "root")
_LOCAL_NAMES = ("localhost", "localhost.localdomain", "ip6-localhost")


def is_pinned_bridge(target) -> bool:
    return (target.host, target.port, target.username) == COLAB_BRIDGE


def is_colab_target(target) -> bool:
    return target.port == COLAB_BRIDGE[1] and _local_bridge_host(target.host)


def _local_bridge_host(host: str) -> bool:
    if host.lower() in _LOCAL_NAMES:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            address = ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_loopback or address.is_unspecified


class ColabStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gpu: Gpu


class ColabDriveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class ColabReuseRequest(ColabDriveRequest):
    confirm_training_finished: Literal[True]

    @field_validator("confirm_training_finished", mode="before")
    @classmethod
    def require_confirmation(cls, value: object) -> bool:
        if value is not True:
            raise ValueError("Explicit training completion confirmation required")
        return True


class ColabConsent(BaseModel):
    url: str = Field(repr=False)


class ColabStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["disabled", "idle", "requesting", "waiting", "stopping", "cancelled",
                   "exhausted", "external", "reuse_available", "allocated", "bridging",
                   "checking_drive", "drive_required", "mounting", "authorizing",
                   "verifying_drive", "mounted", "provisioning", "ready", "failed", "blocked"]
    gpu: Gpu | None = None
    attempt: int = Field(default=0, ge=0, le=MAX_ATTEMPTS)
    retry_at: datetime | None = None
    reason: Literal["capacity", "timeout", "session_unknown", "conflict",
                    "controller_unavailable", "allocation_failed", "bridge_failed",
                    "gpu_mismatch", "interrupted", "training_active", "runtime_changed",
                    "drive_unavailable", "consent_expired", "mount_failed",
                    "provision_failed", "gpu_busy", "website_login_failed"] | None = None
    request_id: str | None = None

    @computed_field
    @property
    def billing(self) -> bool:
        return self.state not in ("disabled", "idle", "waiting", "cancelled", "exhausted",
                                  "failed", "requesting", "stopping") and (
            self.gpu is not None or self.state == "reuse_available"
            or self.reason in ("session_unknown", "conflict", "training_active",
                               "website_login_failed")
        )


@dataclass(frozen=True, repr=False)
class _SavedBridge:
    owner: str
    server_id: str
    target: SshTarget


@dataclass(frozen=True, repr=False)
class _Offer:
    saved: _SavedBridge
    invocation: str
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    deadline: float = field(default_factory=lambda: time.monotonic() + CONSENT_SECONDS)


@dataclass(frozen=True)
class _Runtime:
    gpu: Gpu
    assignment: str = field(repr=False)
    bridge: str = field(repr=False)
    external: _SavedBridge | None = field(default=None, repr=False)
    resident: bool = False


@dataclass
class _Challenge:
    runtime: _Runtime
    url: str = field(repr=False)
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    deadline: float = field(default_factory=lambda: time.monotonic() + CONSENT_SECONDS)
    confirmed: asyncio.Event = field(default_factory=asyncio.Event)
    opened: bool = False


class _Blocked(Exception):
    def __init__(self, view: ColabStatus):
        self.view = view


class _Recheck(_Blocked):
    """A read was inconclusive; never authorize work from the cached result."""


class ColabService:
    def __init__(self, owner_id: str | None, host: ColabHost, database: Database | None = None,
                 *, connector: RemoteConnector | None = None):
        self._owner = owner_id
        self._host = host
        self._database = database
        self._connector = connector
        self._offer: _Offer | None = None
        self._runtime: _Runtime | None = None
        self._challenge: _Challenge | None = None
        self._job: tuple[_Runtime, str, str] | None = None
        self._healthy = False
        self._view = ColabStatus(state="idle")
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()
        self._refresh_at = 0.0
        self._recheck_until = 0.0

    def _require_owner(self, user_id: str) -> None:
        if not self._owner or user_id != self._owner:
            raise ComfyFailure(403, "colab_forbidden", "Colab control unavailable")

    def _require_drawing_owner(self, user_id: str) -> None:
        saved = self._runtime.external if self._runtime else None
        if not saved or saved.owner != user_id:
            self._require_owner(user_id)

    def _saved_bridge(self, user_id: str) -> _SavedBridge | None:
        if (self._owner and user_id != self._owner) or not self._database or not self._connector:
            return None
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT id, user_id, key_id, host_key, pending_host_key, probed_at, comfy_port, "
                "probe_json IS NOT NULL AND probe_json != '' AS has_probe "
                "FROM comfy_servers WHERE host = ? AND port = ? AND username = ? "
                "AND (user_id = ? OR (host_key IS NOT NULL AND probed_at IS NOT NULL)) LIMIT 2",
                (*COLAB_BRIDGE, user_id),
            ).fetchall()
        if len(rows) != 1:
            return None
        row = rows[0]
        if (row["user_id"] != user_id or not row["host_key"] or not row["probed_at"]
                or not row["has_probe"]
                or row["pending_host_key"] or row["comfy_port"] != DEFAULT_COMFY_PORT):
            return None
        target = SshTarget(*COLAB_BRIDGE, row["key_id"], row["host_key"])
        return _SavedBridge(user_id, row["id"], target)

    def _training_active(self) -> bool:
        if self._database is None:
            return False
        with self._database.connect() as connection:
            servers = connection.execute(
                "SELECT server.host FROM comfy_trainings AS training "
                "JOIN comfy_servers AS server ON server.id = training.server_id "
                "WHERE server.port = ? AND training.status IN "
                "('preparing','uploading','training','importing')",
                (COLAB_BRIDGE[1],),
            )
            return any(_local_bridge_host(row["host"]) for row in servers)

    async def _check_ownership(self) -> None:
        if await self._host.external_grab():
            raise _Blocked(ColabStatus(state="external"))
        if self._database and await asyncio.to_thread(self._training_active):
            raise _Blocked(ColabStatus(state="blocked", reason="training_active"))

    def _handoff_candidate(self, saved: _SavedBridge, current_job: str | None):
        if not self._database:
            return None
        with self._database.connect() as connection:
            return connection.execute(
                "SELECT server.install_dir, EXISTS (SELECT 1 FROM comfy_provision_jobs job "
                "WHERE job.server_id = server.id AND job.user_id = server.user_id "
                "AND job.status = 'succeeded' AND job.step = 'verify') AS verified "
                "FROM comfy_servers server WHERE server.id = ? AND server.user_id = ? "
                "AND NOT EXISTS (SELECT 1 FROM comfy_provision_jobs job "
                "WHERE job.server_id = server.id AND job.status = 'running' AND job.id IS NOT ?) "
                "AND NOT EXISTS (SELECT 1 FROM comfy_runs run "
                "WHERE run.server_id = server.id AND run.status IN ('running','stopping'))",
                (saved.server_id, saved.owner, current_job),
            ).fetchone()

    async def _idle_comfy(self, saved: _SavedBridge) -> bool:
        current_job = self._job[2] if self._job else None
        candidate = await asyncio.to_thread(self._handoff_candidate, saved, current_job)
        return bool(candidate and candidate["verified"]
                    and await self._host.only_idle_comfy(candidate["install_dir"])
                    and await self._host.comfy_ready())

    async def _reuse_offer(self, user_id: str, reason: str | None = None) -> ColabStatus:
        saved = await asyncio.to_thread(self._saved_bridge, user_id)
        unavailable = ColabStatus(state="external" if self._owner else "disabled")
        if not saved:
            if self._offer and self._offer.saved.owner == user_id:
                self._offer = None
            return unavailable
        offer, self._offer = self._offer, None
        try:
            invocation = await self._host.external_bridge_id()
            if await self._host.bridge_active():
                return ColabStatus(state="blocked", reason="conflict")
            if await asyncio.to_thread(self._training_active):
                return ColabStatus(state="blocked", reason="training_active")
            if await self._host.bridge_host_key() != saved.target.host_key:
                return ColabStatus(state="blocked", reason="website_login_failed")
        except (HostError, OSError):
            if reason or offer:
                return ColabStatus(state="blocked", reason="session_unknown")
            return unavailable
        if (not offer or offer.saved != saved or offer.invocation != invocation
                or time.monotonic() >= offer.deadline):
            offer = _Offer(saved, invocation)
        self._offer = offer
        return ColabStatus(state="reuse_available", request_id=offer.request_id, reason=reason)

    async def _check_external(self, saved: _SavedBridge, invocation: str) -> None:
        if (await asyncio.to_thread(self._saved_bridge, saved.owner) != saved
                or await self._host.external_bridge_id() != invocation
                or await self._host.bridge_active()
                or await self._host.bridge_host_key() != saved.target.host_key):
            raise _Blocked(ColabStatus(state="external", reason="runtime_changed"))
        if await asyncio.to_thread(self._training_active):
            raise _Blocked(ColabStatus(state="external", reason="training_active"))

    async def _check_reuse(self, runtime: _Runtime) -> None:
        await self._check_external(runtime.external, runtime.bridge)
        try:
            assignment = await self._host.assignment()
        except (HostError, OSError):
            raise _Recheck(ColabStatus(state="blocked", gpu=runtime.gpu,
                                       reason="session_unknown")) from None
        if assignment != (runtime.gpu, runtime.assignment):
            raise _Blocked(ColabStatus(state="external", reason="runtime_changed"))
        await self._check_external(runtime.external, runtime.bridge)

    async def reuse(self, user_id: str, request_id: str) -> ColabStatus:
        async with self._lock:
            offer = self._offer
            if not offer or offer.saved.owner != user_id:
                if not await asyncio.to_thread(self._saved_bridge, user_id):
                    raise ComfyFailure(403, "colab_forbidden", "Bridge reuse unavailable")
                raise ComfyFailure(409, "colab_not_ready", "Refresh the existing bridge")
            if (offer.request_id != request_id or time.monotonic() >= offer.deadline
                    or self._task or self._job or self._challenge):
                raise ComfyFailure(409, "colab_not_ready", "Refresh the existing bridge")
            self._offer = None
            try:
                await self._check_external(offer.saved, offer.invocation)
                session = await self._host.assignment()
                if not isinstance(session, tuple):
                    raise _Blocked(ColabStatus(state="external", reason="session_unknown"))
                runtime = _Runtime(*session, offer.invocation, offer.saved)
                await self._check_external(offer.saved, offer.invocation)
                if not await self._host.port_open():
                    raise _Blocked(ColabStatus(state="external", reason="bridge_failed"))
                await self._check_external(offer.saved, offer.invocation)
                async with self._connector.session(offer.saved.target):
                    pass
                await self._check_external(offer.saved, offer.invocation)
                if await self._host.probe() != runtime.gpu:
                    raise _Blocked(ColabStatus(state="external", reason="gpu_mismatch"))
                if not await self._host.gpu_idle():
                    if not await self._idle_comfy(offer.saved):
                        raise _Blocked(ColabStatus(state="external", reason="gpu_busy"))
                    runtime = replace(runtime, resident=True)
                try:
                    mounted = await self._host.drive_mounted()
                except HostError:
                    mounted = False
                if not mounted:
                    raise _Blocked(ColabStatus(state="external", reason="drive_unavailable"))
                await self._check_reuse(runtime)
                if self._database and not await asyncio.to_thread(
                    self._handoff_candidate, offer.saved, None,
                ):
                    raise _Blocked(ColabStatus(state="external", reason="gpu_busy"))
            except _Blocked as error:
                return await self._reuse_offer(user_id, error.view.reason)
            except RemoteError:
                return await self._reuse_offer(user_id, "website_login_failed")
            except (HostError, OSError):
                return await self._reuse_offer(user_id, "session_unknown")
            if time.monotonic() >= offer.deadline:
                raise ComfyFailure(409, "colab_not_ready", "Refresh the existing bridge")
            self._runtime = runtime
            self._healthy = False
            self._view = ColabStatus(state="mounted", gpu=runtime.gpu)
            self._refresh_at = time.monotonic() + STATUS_SECONDS
            return self._view

    async def _check_runtime(self, runtime: _Runtime) -> None:
        if runtime.external:
            if self._runtime != runtime:
                raise _Blocked(ColabStatus(state="external", reason="runtime_changed"))
            await self._check_reuse(runtime)
            return
        await self._check_ownership()
        if (self._runtime != runtime or not await self._host.controller_ready()
                or await self._host.assignment() != (runtime.gpu, runtime.assignment)
                or not await self._host.bridge_active(stable=True)
                or await self._host.bridge_id() != runtime.bridge):
            raise _Blocked(ColabStatus(state="blocked", gpu=runtime.gpu, reason="runtime_changed"))
        await self._check_ownership()

    async def _refresh(self, *, check_idle: bool = False) -> None:
        previous = self._view
        try:
            if self._recheck_until and time.monotonic() >= self._recheck_until:
                raise _Blocked(previous)
            current = await self._inspect(check_idle=check_idle)
            if self._recheck_until and time.monotonic() >= self._recheck_until:
                raise _Blocked(previous)
        except _Recheck as error:
            now = time.monotonic()
            if (self._runtime and self._runtime.external and self._healthy and not self._job
                    and (not self._recheck_until or now < self._recheck_until)):
                self._recheck_until = self._recheck_until or now + RECHECK_SECONDS
                self._refresh_at = min(now + RECHECK_INTERVAL, self._recheck_until)
                self._view = error.view
                return
            current = error.view
        except _Blocked as error:
            current = error.view
        except Exception:
            current = ColabStatus(state="blocked", reason="session_unknown")
        self._recheck_until = 0.0
        if (self._view is not previous and current is not None
                and current.state in ("mounted", "provisioning", "ready")):
            return
        if current is None:
            self._runtime = None
            if self._view.state not in ("cancelled", "failed", "exhausted"):
                self._view = ColabStatus(state="idle")
        else:
            self._view = current
        if (self._runtime and self._runtime.external
                and self._view.state not in ("mounted", "provisioning", "ready")):
            self._runtime = None
            self._view = ColabStatus(state="external", reason=self._view.reason)
        if self._view.state not in ("ready", "provisioning"):
            self._healthy = False
            self._job = None
        self._refresh_at = time.monotonic() + STATUS_SECONDS

    async def status(self, user_id: str) -> ColabStatus:
        if self._owner and user_id != self._owner:
            return ColabStatus(state="disabled")
        async with self._lock:
            if self._runtime and self._runtime.external:
                if self._runtime.external.owner != user_id:
                    return ColabStatus(state="disabled")
            elif not self._owner:
                return await self._reuse_offer(user_id, self._view.reason)
            if time.monotonic() >= self._refresh_at:
                if self._task is None:
                    await self._refresh()
                elif self._challenge:
                    try:
                        await self._current_challenge(self._challenge.request_id)
                    except ComfyFailure:
                        pass
                    else:
                        self._refresh_at = time.monotonic() + STATUS_SECONDS
            if self._view.state == "external" and self._task is None:
                return await self._reuse_offer(user_id, self._view.reason)
            self._offer = None
            return self._view

    async def _inspect(self, *, check_idle: bool = False) -> ColabStatus | None:
        if self._runtime and self._runtime.external:
            runtime = self._runtime
            await self._check_runtime(runtime)
            view = await self._drive_status(runtime, self._view.attempt)
            if view.state in ("drive_required", "blocked"):
                raise _Blocked(ColabStatus(state="external", reason="drive_unavailable"))
            if check_idle:
                idle = (await self._idle_comfy(runtime.external) if runtime.resident
                        else await self._host.gpu_idle())
                if not idle:
                    raise _Blocked(ColabStatus(state="external", reason="gpu_busy"))
            await self._check_reuse(runtime)
            if self._healthy and view.state == "mounted":
                raise _Recheck(ColabStatus(state="blocked", gpu=runtime.gpu,
                                           reason="provision_failed"))
            return view
        await self._check_ownership()
        if not await self._host.controller_ready():
            return ColabStatus(state="blocked", reason="controller_unavailable",
                               gpu=self._runtime.gpu if self._runtime else None)
        session = await self._host.assignment()
        if session == "conflict":
            return ColabStatus(state="blocked", reason="conflict")
        if session == "empty":
            return await self._check_vacancy()
        gpu, identity = session
        if not await self._host.bridge_active(stable=True) or not await self._host.port_open():
            return ColabStatus(state="blocked", gpu=gpu, reason="bridge_failed")
        runtime = _Runtime(gpu, identity, await self._host.bridge_id())
        if self._runtime and self._runtime != runtime:
            return ColabStatus(state="blocked", gpu=gpu, reason="runtime_changed")
        await self._check_ownership()
        if self._runtime is None:
            actual = await self._host.probe()
            if actual != gpu:
                return ColabStatus(state="blocked", gpu=gpu,
                                   reason="gpu_mismatch" if actual else "bridge_failed")
            await self._confirm_identity(runtime)
        return await self._drive_status(runtime, self._view.attempt)

    async def _drive_status(self, runtime: _Runtime, attempt: int) -> ColabStatus:
        gpu = runtime.gpu
        try:
            mounted = await self._host.drive_mounted()
        except HostError as error:
            if runtime.external and isinstance(error, colab_host.HostUnavailable):
                raise _Recheck(ColabStatus(state="blocked", gpu=gpu,
                                           reason="drive_unavailable")) from None
            return ColabStatus(state="blocked", gpu=gpu, reason="drive_unavailable")
        if not mounted:
            reason = self._view.reason if self._view.state == "drive_required" else None
            return ColabStatus(state="drive_required", gpu=gpu, attempt=attempt, reason=reason)
        if self._job and self._job[0] == runtime:
            return ColabStatus(state="provisioning", gpu=gpu, attempt=attempt)
        if self._healthy and await self._host.comfy_ready():
            return ColabStatus(state="ready", gpu=gpu, attempt=attempt)
        reason = "provision_failed" if self._healthy or self._view.reason == "provision_failed" \
            else None
        return ColabStatus(state="mounted", gpu=gpu, attempt=attempt, reason=reason)

    async def _check_vacancy(self) -> ColabStatus | None:
        occupied = await self._host.bridge_active() or await self._host.port_open()
        await self._check_ownership()
        return ColabStatus(state="blocked", reason="conflict") if occupied else None

    async def guard(self, user_id: str, target, *, drawing: bool = False) -> None:
        if not is_colab_target(target):
            return
        self._require_drawing_owner(user_id)
        if not is_pinned_bridge(target):
            raise ComfyFailure(409, "colab_not_ready", "Use the pinned Colab connection")
        async with self._lock:
            self._require_drawing_owner(user_id)
            saved = self._runtime.external if self._runtime else None
            if saved and ((isinstance(target, SshTarget) and target != saved.target)
                          or getattr(target, "id", saved.server_id) != saved.server_id):
                raise ComfyFailure(409, "colab_not_ready", "The saved bridge has changed")
            if self._task is None:
                await self._refresh(check_idle=not drawing and not self._job and not self._healthy)
                if self._recheck_until:
                    raise ComfyFailure(409, "colab_not_ready", "Rechecking Colab connectivity",
                                       retryable=True)
                if (getattr(target, "comfy_port", DEFAULT_COMFY_PORT) == DEFAULT_COMFY_PORT
                        and (self._view.state == "ready"
                             or not drawing and self._view.state == "mounted")):
                    return
                if self._view.state == "drive_required":
                    raise ComfyFailure(409, "colab_drive_unmounted", "Google Drive is not mounted")
        raise ComfyFailure(409, "colab_not_ready", "Colab is not ready for drawing")

    def provision_started(self, user_id: str, server_id: str, job_id: str) -> None:
        self._require_drawing_owner(user_id)
        if not self._runtime or self._view.state not in ("mounted", "ready"):
            raise ComfyFailure(409, "colab_not_ready", "Colab is not ready for provisioning")
        if self._runtime.external and server_id != self._runtime.external.server_id:
            raise ComfyFailure(409, "colab_not_ready", "The saved bridge has changed")
        self._job = (self._runtime, server_id, job_id)
        self._healthy = False
        self._view = ColabStatus(state="provisioning", gpu=self._runtime.gpu)

    def provision_finished(self, job_id: str, success: bool) -> None:
        if self._job and self._job[0] == self._runtime and self._job[2] == job_id:
            self._job = None
            self._healthy = success
            self._view = ColabStatus(state="checking_drive" if success else "mounted",
                                     gpu=self._runtime.gpu,
                                     reason=None if success else "provision_failed")
            self._refresh_at = 0

    async def guard_job(self, job_id: str, *, check_idle: bool = True) -> bool:
        """Return whether the job may only verify an already running website process."""
        async with self._lock:
            job = self._job
            if job and job[2] == job_id:
                if job[0].external:
                    await self._refresh(check_idle=check_idle or job[0].resident)
                    if self._job is job and self._view.state == "provisioning":
                        return job[0].resident
                else:
                    try:
                        await self._check_runtime(job[0])
                        if await self._host.drive_mounted() and self._job is job:
                            return False
                    except (_Blocked, HostError, OSError):
                        pass
        raise ComfyFailure(409, "colab_not_ready", "Colab provisioning is no longer valid")

    async def mount(self, user_id: str) -> ColabStatus:
        self._require_owner(user_id)
        async with self._lock:
            if (self._task or self._view.state != "drive_required" or not self._runtime
                    or self._runtime.external):
                raise ComfyFailure(409, "colab_not_ready", "No pending Drive mount")
            self._view = ColabStatus(state="checking_drive", gpu=self._runtime.gpu)
            self._task = asyncio.create_task(self._mount(self._runtime))
            return self._view

    async def _current_challenge(self, request_id: str) -> _Challenge:
        challenge = self._challenge
        if challenge and challenge.request_id == request_id:
            try:
                await self._check_runtime(challenge.runtime)
            except (_Blocked, HostError, OSError):
                if self._task and self._challenge is challenge:
                    self._task.cancel()
                    await asyncio.gather(self._task, return_exceptions=True)
                    self._view = ColabStatus(state="blocked", gpu=challenge.runtime.gpu,
                                             reason="runtime_changed")
                    self._refresh_at = 0
            else:
                if self._challenge is challenge and time.monotonic() < challenge.deadline:
                    return challenge
        raise ComfyFailure(409, "colab_consent_expired", "Drive authorization is no longer valid")

    async def consent(self, user_id: str, request_id: str) -> ColabConsent:
        self._require_owner(user_id)
        async with self._lock:
            challenge = await self._current_challenge(request_id)
            challenge.opened = True
            return ColabConsent(url=challenge.url)

    async def confirm(self, user_id: str, request_id: str) -> ColabStatus:
        self._require_owner(user_id)
        async with self._lock:
            challenge = await self._current_challenge(request_id)
            if not challenge.opened:
                raise ComfyFailure(409, "colab_not_ready", "Open Google authorization first")
            self._challenge = None
            self._view = ColabStatus(state="verifying_drive", gpu=challenge.runtime.gpu)
            challenge.confirmed.set()
            return self._view

    async def _mount(self, runtime: _Runtime) -> None:
        async def authorize(url: str) -> None:
            if not colab_host.valid_consent_url(url):
                raise HostError()
            await self._check_runtime(runtime)
            challenge = _Challenge(runtime, url)
            self._challenge = challenge
            self._refresh_at = time.monotonic() + STATUS_SECONDS
            self._view = ColabStatus(state="authorizing", gpu=gpu,
                                     request_id=challenge.request_id)
            async with asyncio.timeout_at(challenge.deadline):
                await challenge.confirmed.wait()
            await self._check_runtime(runtime)

        gpu = runtime.gpu
        try:
            await self._check_runtime(runtime)
            if not await self._host.drive_mounted():
                for _ in range(2):
                    await self._check_runtime(runtime)
                    self._view = ColabStatus(state="mounting", gpu=gpu)
                    propagated = await self._host.mount_drive(authorize)
                    self._view = ColabStatus(state="verifying_drive", gpu=gpu)
                    await self._check_runtime(runtime)
                    if await self._host.drive_mounted():
                        break
                    if not propagated:
                        raise HostError()
                else:
                    raise HostError()
            await self._check_runtime(runtime)
            self._view = ColabStatus(state="mounted", gpu=gpu)
        except _Blocked as error:
            self._view = error.view
        except TimeoutError:
            self._view = ColabStatus(state="drive_required", gpu=gpu, reason="consent_expired")
        except Exception:
            self._view = ColabStatus(state="drive_required", gpu=gpu, reason="mount_failed")
        finally:
            self._challenge = None
            self._task = None
            self._refresh_at = time.monotonic() + STATUS_SECONDS

    async def start(self, user_id: str, gpu: Gpu) -> ColabStatus:
        self._require_owner(user_id)
        if self._lock.locked() or self._task is not None or self._view.state not in (
            "idle", "cancelled", "failed", "exhausted",
        ):
            raise ComfyFailure(409, "colab_busy", "Colab is not available for a new request")
        self._view = ColabStatus(state="requesting", gpu=gpu, attempt=1)
        self._offer = None
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._run(gpu))
        return self._view

    def cancel(self, user_id: str) -> ColabStatus:
        self._require_owner(user_id)
        if self._view.state in ("requesting", "waiting"):
            self._stop.set()
            self._view = ColabStatus(state="stopping", gpu=self._view.gpu,
                                     attempt=self._view.attempt)
        return self._view

    async def close(self) -> None:
        self._offer = None
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _run(self, gpu: Gpu) -> None:
        try:
            self._view = await self._acquire(gpu)
        except _Blocked as error:
            self._view = error.view
        except (HostError, OSError):
            reason = "bridge_failed" if self._view.state == "bridging" else "session_unknown"
            self._view = ColabStatus(state="blocked", gpu=gpu, attempt=self._view.attempt,
                                     reason=reason)
        except Exception:
            self._view = ColabStatus(state="blocked", gpu=gpu, attempt=self._view.attempt,
                                     reason="interrupted")
        finally:
            self._task = None
            self._refresh_at = time.monotonic() + STATUS_SECONDS

    async def _acquire(self, gpu: Gpu) -> ColabStatus:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self._stop.is_set():
                break
            self._view = ColabStatus(state="requesting", gpu=gpu, attempt=attempt)
            occupied = await self._inspect()
            if occupied:
                return occupied
            if self._stop.is_set():
                break
            result = await self._host.allocate(gpu)
            session = await self._host.assignment()
            if isinstance(session, tuple) and session[0] == gpu:
                self._view = ColabStatus(state="allocated", gpu=gpu, attempt=attempt)
                if self._stop.is_set():
                    return self._view
                return await self._bridge(gpu, session[1], attempt)
            if session != "empty" or result == "accepted":
                reason = "conflict" if session != "empty" else "session_unknown"
                return ColabStatus(state="blocked", gpu=gpu, attempt=attempt, reason=reason)
            occupied = await self._check_vacancy()
            if occupied:
                return occupied
            if self._stop.is_set():
                break
            if result == "allocation_failed":
                return ColabStatus(state="failed", gpu=gpu, attempt=attempt, reason=result)
            if attempt == MAX_ATTEMPTS:
                return ColabStatus(state="exhausted", gpu=gpu, attempt=attempt, reason=result)
            retry = datetime.now(UTC) + timedelta(seconds=RETRY_SECONDS)
            self._view = ColabStatus(state="waiting", gpu=gpu, attempt=attempt,
                                     reason=result, retry_at=retry)
            try:
                await asyncio.wait_for(self._stop.wait(), RETRY_SECONDS)
            except TimeoutError:
                continue
            break
        return ColabStatus(state="cancelled", gpu=gpu, attempt=self._view.attempt)

    async def _bridge(self, gpu: Gpu, identity: str, attempt: int) -> ColabStatus:
        await self._check_ownership()
        if not await self._host.controller_ready():
            return ColabStatus(state="blocked", gpu=gpu, attempt=attempt,
                               reason="controller_unavailable")
        self._view = ColabStatus(state="bridging", gpu=gpu, attempt=attempt)
        active = await self._host.bridge_active()
        if not active and await self._host.port_open():
            return ColabStatus(state="blocked", reason="conflict", gpu=gpu, attempt=attempt)
        await self._check_ownership()
        if not active:
            await self._host.request_bridge()
        deadline = time.monotonic() + BRIDGE_SECONDS
        while time.monotonic() < deadline:
            await self._check_ownership()
            if await self._host.port_open() and await self._host.bridge_active(stable=True):
                runtime = _Runtime(gpu, identity, await self._host.bridge_id())
                actual = await self._host.probe()
                if actual == gpu:
                    return await self._confirm_bridge(runtime, attempt)
                if actual:
                    return ColabStatus(state="blocked", reason="gpu_mismatch", gpu=gpu,
                                       attempt=attempt)
            await asyncio.sleep(5)
        return ColabStatus(state="blocked", reason="bridge_failed", gpu=gpu, attempt=attempt)

    async def _confirm_identity(self, runtime: _Runtime, attempt: int = 0) -> None:
        self._runtime = runtime
        gpu = runtime.gpu
        try:
            session = await self._host.assignment()
        except (HostError, OSError):
            raise _Blocked(ColabStatus(state="blocked", reason="session_unknown", gpu=gpu,
                                       attempt=attempt)) from None
        if session != (gpu, runtime.assignment):
            reason = "session_unknown" if session == "empty" else "conflict"
            if isinstance(session, tuple) and session[0] == gpu:
                reason = "runtime_changed"
            raise _Blocked(ColabStatus(state="blocked", reason=reason, gpu=gpu, attempt=attempt))
        await self._check_ownership()
        if not await self._host.bridge_active(stable=True) or not await self._host.port_open():
            raise _Blocked(ColabStatus(state="blocked", reason="bridge_failed", gpu=gpu,
                                       attempt=attempt))
        if await self._host.bridge_id() != runtime.bridge:
            raise _Blocked(ColabStatus(state="blocked", reason="runtime_changed", gpu=gpu,
                                       attempt=attempt))

    async def _confirm_bridge(self, runtime: _Runtime, attempt: int) -> ColabStatus:
        await self._confirm_identity(runtime, attempt)
        self._view = ColabStatus(state="checking_drive", gpu=runtime.gpu, attempt=attempt)
        return await self._drive_status(runtime, attempt)
