"""Single-worker, owner-only allocation of the fixed nai2 Colab bridge."""

import asyncio
import ipaddress
import socket
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from ..db import Database
from . import colab_host
from .colab_host import ColabHost, Gpu, HostError
from .servers import ComfyFailure
from .ssh import DEFAULT_COMFY_PORT

MAX_ATTEMPTS = 12
RETRY_SECONDS = 300
BRIDGE_SECONDS = 240
STATUS_SECONDS = 15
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


class ColabConsent(BaseModel):
    url: str = Field(repr=False)


class ColabStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["disabled", "idle", "requesting", "waiting", "stopping", "cancelled",
                   "exhausted", "external", "allocated", "bridging", "checking_drive",
                   "drive_required", "mounting", "authorizing", "verifying_drive", "mounted",
                   "provisioning", "ready", "failed", "blocked"]
    gpu: Gpu | None = None
    attempt: int = Field(default=0, ge=0, le=MAX_ATTEMPTS)
    retry_at: datetime | None = None
    reason: Literal["capacity", "timeout", "session_unknown", "conflict",
                    "controller_unavailable", "allocation_failed", "bridge_failed",
                    "gpu_mismatch", "interrupted", "training_active", "runtime_changed",
                    "drive_unavailable", "consent_expired", "mount_failed",
                    "provision_failed"] | None = None
    request_id: str | None = None

    @computed_field
    @property
    def billing(self) -> bool:
        return self.state not in ("disabled", "idle", "waiting", "cancelled", "exhausted",
                                  "failed", "requesting", "stopping") and (
            self.gpu is not None or self.reason in ("session_unknown", "conflict")
        )


@dataclass(frozen=True)
class _Runtime:
    gpu: Gpu
    assignment: str = field(repr=False)
    bridge: str = field(repr=False)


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


class ColabService:
    def __init__(self, owner_id: str | None, host: ColabHost, database: Database | None = None):
        self._owner = owner_id
        self._host = host
        self._database = database
        self._runtime: _Runtime | None = None
        self._challenge: _Challenge | None = None
        self._job: tuple[_Runtime, str, str] | None = None
        self._healthy = False
        self._view = ColabStatus(state="idle")
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()
        self._refresh_at = 0.0

    def _require_owner(self, user_id: str) -> None:
        if not self._owner or user_id != self._owner:
            raise ComfyFailure(403, "colab_forbidden", "Colab control unavailable")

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

    async def _check_runtime(self, runtime: _Runtime) -> None:
        await self._check_ownership()
        if (self._runtime != runtime or not await self._host.controller_ready()
                or await self._host.assignment() != (runtime.gpu, runtime.assignment)
                or not await self._host.bridge_active(stable=True)
                or await self._host.bridge_id() != runtime.bridge):
            raise _Blocked(ColabStatus(state="blocked", gpu=runtime.gpu, reason="runtime_changed"))
        await self._check_ownership()

    async def _refresh(self) -> None:
        try:
            current = await self._inspect()
        except _Blocked as error:
            current = error.view
        except Exception:
            current = ColabStatus(state="blocked", reason="session_unknown")
        if current is None:
            self._runtime = None
            if self._view.state not in ("cancelled", "failed", "exhausted"):
                self._view = ColabStatus(state="idle")
        else:
            self._view = current
        if self._view.state not in ("ready", "provisioning"):
            self._healthy = False
            self._job = None
        self._refresh_at = time.monotonic() + STATUS_SECONDS

    async def status(self, user_id: str) -> ColabStatus:
        if not self._owner or user_id != self._owner:
            return ColabStatus(state="disabled")
        async with self._lock:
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
            return self._view

    async def _inspect(self) -> ColabStatus | None:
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
        except HostError:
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
        self._require_owner(user_id)
        if not is_pinned_bridge(target):
            raise ComfyFailure(409, "colab_not_ready", "Use the pinned Colab connection")
        async with self._lock:
            if self._task is None:
                await self._refresh()
                if (getattr(target, "comfy_port", DEFAULT_COMFY_PORT) == DEFAULT_COMFY_PORT
                        and (self._view.state == "ready"
                             or not drawing and self._view.state == "mounted")):
                    return
                if self._view.state == "drive_required":
                    raise ComfyFailure(409, "colab_drive_unmounted", "Google Drive is not mounted")
        raise ComfyFailure(409, "colab_not_ready", "Colab is not ready for drawing")

    def provision_started(self, user_id: str, server_id: str, job_id: str) -> None:
        self._require_owner(user_id)
        if not self._runtime or self._view.state not in ("mounted", "ready"):
            raise ComfyFailure(409, "colab_not_ready", "Colab is not ready for provisioning")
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

    async def guard_job(self, job_id: str) -> None:
        job = self._job
        if job and job[2] == job_id:
            try:
                await self._check_runtime(job[0])
                if await self._host.drive_mounted() and self._job == job:
                    return
            except (_Blocked, HostError, OSError):
                pass
        raise ComfyFailure(409, "colab_not_ready", "Colab provisioning is no longer valid")

    async def mount(self, user_id: str) -> ColabStatus:
        self._require_owner(user_id)
        async with self._lock:
            if self._task or self._view.state != "drive_required" or not self._runtime:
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
