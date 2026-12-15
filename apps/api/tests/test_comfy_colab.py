"""Offline checks for the owner-only Colab acquisition flow."""

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_generations import login

from novelai_api.app import create_app
from novelai_api.auth import create_token, issue_session
from novelai_api.comfy import colab
from novelai_api.comfy.colab import ColabService
from novelai_api.comfy.colab_host import HostError
from novelai_api.comfy.servers import ComfyFailure
from novelai_api.config import Settings
from novelai_api.db import Database

ORIGIN = {"Origin": "https://testserver"}
BASE = "/api/comfy/colab"
OWNER = str(uuid4())


class Host:
    def __init__(self):
        self.external = self.active = self.port = False
        self.enabled = True
        self.session_gpu = "empty"
        self.assigned = "empty"
        self.hardware = "A100"
        self.identity = "assignment-one"
        self.invocation = "invocation-one"
        self.mounted = False
        self.healthy = False
        self.mounts = 0
        self.result = "capacity"
        self.requests = []
        self.bridges = self.lookups = 0
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()

    async def external_grab(self):
        return self.external

    async def controller_ready(self):
        return self.enabled

    async def session(self):
        self.lookups += 1
        if self.session_gpu == "error":
            raise HostError() from OSError("private backend detail")
        return self.session_gpu

    async def assignment(self):
        model = await self.session()
        return (model, self.identity) if model in ("L4", "A100", "H100") else model

    async def bridge_id(self):
        return self.invocation

    async def drive_mounted(self):
        return self.mounted

    async def comfy_ready(self):
        return self.healthy

    async def mount_drive(self, consent):
        self.mounts += 1
        if self.mounts == 1:
            await consent("https://accounts.google.com/synthetic-private")
        else:
            self.mounted = True
        return True

    async def bridge_active(self, *, stable=False):
        return self.active

    async def port_open(self):
        return self.port

    async def probe(self):
        return self.hardware

    async def allocate(self, gpu):
        self.requests.append(gpu)
        self.entered.set()
        await self.resume.wait()
        self.session_gpu = self.assigned
        return self.result

    async def request_bridge(self):
        self.bridges += 1
        self.active = self.port = True


def wait_status(client, state):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        response = client.get(BASE)
        if response.json()["state"] == state:
            return response
        time.sleep(0.005)
    pytest.fail(f"Did not reach {state}")


def test_api_access_and_exact_gpu_contract(tmp_path: Path):
    database = Database(tmp_path / "synthetic.sqlite3")
    database.migrate()
    _, token = create_token(database, "operator")
    _, owner = issue_session(database, token)
    settings = Settings(database.path, "https://testserver", comfy_colab_owner_id=owner["id"])
    host = Host()
    with TestClient(create_app(settings, database, colab_host=host),
                    base_url="https://testserver") as client:
        assert client.get(BASE).status_code == 401
        login(client, database, "other")
        assert client.get(BASE).json()["state"] == "disabled"
        start = BASE + "/start"
        cancel = BASE + "/cancel"
        valid = {"gpu": "A100"}
        assert client.post(start, headers=ORIGIN, json=valid).status_code == 403
        assert client.post(cancel, headers=ORIGIN).status_code == 403
        assert not host.lookups
        client.post("/api/auth/session", headers=ORIGIN, json={"token": token}).raise_for_status()
        assert client.post(start, json=valid).status_code == 403
        for invalid in ({}, {"gpu": "T4"}, {"gpu": "G4"},
                        {"gpu": "A100", "port": 22}, {"gpu": "H100", "command": "id"}):
            assert client.post(start, headers=ORIGIN, json=invalid).status_code == 422
        assert not host.requests
        assert client.get(BASE).json()["state"] == "idle"
        response = client.post(start, headers=ORIGIN, json=valid)
        assert response.status_code == 202 and response.json()["state"] == "requesting"
        waiting = wait_status(client, "waiting")
        assert waiting.headers["cache-control"] == "no-store"
        assert waiting.json()["state"] == "waiting" and waiting.json()["retry_at"]
        assert client.post(start, headers=ORIGIN, json=valid).status_code == 409
        assert client.post(cancel).status_code == 403
        assert client.post(cancel, headers=ORIGIN).json()["state"] == "stopping"
        wait_status(client, "cancelled")
        assert host.requests == ["A100"]


def test_owner_disabled_by_default_and_uuid_validated(monkeypatch):
    monkeypatch.delenv("NAI_COMFY_COLAB_OWNER_ID", raising=False)
    assert Settings.from_env().comfy_colab_owner_id is None
    monkeypatch.setenv("NAI_COMFY_COLAB_OWNER_ID", "*")
    with pytest.raises(ValueError, match="canonical UUID"):
        Settings.from_env()
    monkeypatch.setenv("NAI_COMFY_COLAB_OWNER_ID", OWNER)
    assert Settings.from_env().comfy_colab_owner_id == OWNER
    host = Host()
    service = ColabService(None, host)
    assert asyncio.run(service.status(OWNER)).state == "disabled"
    with pytest.raises(ComfyFailure) as caught:
        asyncio.run(service.start(OWNER, "A100"))
    assert caught.value.status == 403 and not host.lookups


async def run_job(host, gpu="A100"):
    service = ColabService(OWNER, host)
    await service.start(OWNER, gpu)
    await asyncio.wait_for(service._task, 2)
    return await service.status(OWNER)


@pytest.mark.parametrize(("field", "value", "state", "reason"), [
    ("external", True, "external", None),
    ("enabled", False, "blocked", "controller_unavailable"),
    ("session_gpu", "conflict", "blocked", "conflict"),
    ("session_gpu", "error", "blocked", "session_unknown"),
    ("session_gpu", "A100", "blocked", "bridge_failed"),
    ("port", True, "blocked", "conflict"),
    ("active", True, "blocked", "conflict"),
])
def test_unknown_or_occupied_host_never_allocates(field, value, state, reason):
    host = Host()
    setattr(host, field, value)
    view = asyncio.run(run_job(host))
    assert (view.state, view.reason) == (state, reason)
    assert "private" not in view.model_dump_json()
    assert not host.requests and not host.bridges


def test_repeated_start_cannot_bypass_uncertain_assignment():
    async def scenario():
        host = Host()
        host.result = "accepted"
        service = ColabService(OWNER, host)
        await service.start(OWNER, "A100")
        await asyncio.wait_for(service._task, 1)
        assert (await service.status(OWNER)).reason == "session_unknown"
        with pytest.raises(ComfyFailure) as caught:
            await service.start(OWNER, "H100")
        assert caught.value.status == 409
        assert host.requests == ["A100"]
        host.session_gpu = host.hardware = "A100"
        host.active = host.port = True
        service._refresh_at = 0
        assert (await service.status(OWNER)).state == "drive_required"
        with pytest.raises(ComfyFailure) as caught:
            await service.start(OWNER, "H100")
        assert caught.value.status == 409 and not host.bridges

    asyncio.run(scenario())


def test_start_cannot_queue_behind_slow_status_or_survive_cancel():
    async def scenario():
        host = Host()
        service = ColabService(OWNER, host)
        entered = asyncio.Event()
        resume = asyncio.Event()

        async def session():
            entered.set()
            await resume.wait()
            return "empty"

        host.session = session
        reading = asyncio.create_task(service.status(OWNER))
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(ComfyFailure) as caught:
            await asyncio.wait_for(service.start(OWNER, "H100"), 0.5)
        assert caught.value.status == 409
        assert service.cancel(OWNER).state == "idle"
        resume.set()
        assert (await reading).state == "idle" and not host.requests

    asyncio.run(scenario())


def test_external_grab_starting_during_inspection_prevents_allocation():
    host = Host()
    host.external_grab = AsyncMock(side_effect=[False, True])
    host.result = "allocation_failed"
    view = asyncio.run(run_job(host))
    assert view.state == "external" and not host.requests and not host.bridges


def test_unexpected_status_error_is_private_and_blocks_start():
    async def scenario():
        host = Host()
        host.session = AsyncMock(side_effect=RuntimeError("private backend detail"))
        service = ColabService(OWNER, host)
        view = await service.status(OWNER)
        assert view.state == "blocked" and "private" not in view.model_dump_json()
        with pytest.raises(ComfyFailure) as caught:
            await service.start(OWNER, "A100")
        assert caught.value.status == 409 and not host.requests

    asyncio.run(scenario())


@pytest.mark.parametrize(("assigned", "hardware", "result", "state", "reason"), [
    ("A100", "A100", "timeout", "drive_required", None),
    ("A100", "H100", "accepted", "blocked", "gpu_mismatch"),
    ("H100", "H100", "accepted", "blocked", "conflict"),
    ("empty", "A100", "accepted", "blocked", "session_unknown"),
    ("empty", "A100", "allocation_failed", "failed", "allocation_failed"),
])
def test_allocation_always_reconciles_before_bridge(assigned, hardware, result, state, reason):
    host = Host()
    host.assigned, host.hardware, host.result = assigned, hardware, result
    view = asyncio.run(run_job(host))
    assert (view.state, view.reason) == (state, reason)
    assert host.requests == ["A100"] and host.bridges == int(assigned == "A100")


def test_retry_bound_and_explicit_h100_only(monkeypatch):
    assert colab.RETRY_SECONDS == 300
    monkeypatch.setattr(colab, "RETRY_SECONDS", 0)
    host = Host()
    view = asyncio.run(run_job(host, "H100"))
    assert view.state == "exhausted" and view.attempt == 12 and view.retry_at is None
    assert host.requests == ["H100"] * 12 and host.lookups == 24


def test_external_grab_during_cooldown_prevents_next_attempt(monkeypatch):
    async def scenario():
        host = Host()
        service = ColabService(OWNER, host)
        await service.start(OWNER, "A100")
        await asyncio.wait_for(host.entered.wait(), 1)
        assert (await service.status(OWNER)).state == "waiting"
        host.external = True
        await asyncio.wait_for(service._task, 1)
        assert (await service.status(OWNER)).state == "external"
        assert host.requests == ["A100"] and not host.bridges

    monkeypatch.setattr(colab, "RETRY_SECONDS", 0.05)
    asyncio.run(scenario())


def test_bridge_timeout_never_starts_second_rental(monkeypatch):
    monkeypatch.setattr(colab, "BRIDGE_SECONDS", 0)
    host = Host()
    host.assigned = "A100"
    view = asyncio.run(run_job(host))
    assert (view.state, view.reason) == ("blocked", "bridge_failed")
    assert host.requests == ["A100"] and host.bridges == 1


@pytest.mark.parametrize(("session", "reason"), [
    ("empty", "session_unknown"), (HostError(), "session_unknown"),
    ("conflict", "conflict"), ("H100", "conflict"),
])
def test_bridge_probe_cannot_override_lost_or_replaced_session(session, reason):
    host = Host()
    host.assigned = "A100"
    host.result = "accepted"
    host.session = AsyncMock(side_effect=["empty", "A100", session])
    view = asyncio.run(run_job(host))
    assert (view.state, view.reason) == ("blocked", reason)
    assert host.requests == ["A100"] and host.bridges == 1


def test_bridge_lost_during_final_session_check_is_not_ready():
    host = Host()
    host.assigned = "A100"
    host.result = "accepted"

    async def session():
        if host.bridges:
            host.active = host.port = False
        return host.session_gpu

    host.session = session
    view = asyncio.run(run_job(host))
    assert (view.state, view.reason) == ("blocked", "bridge_failed")
    assert host.requests == ["A100"] and host.bridges == 1


def test_controller_lost_during_assignment_never_triggers_bridge():
    host = Host()
    host.assigned = "A100"
    host.result = "accepted"
    host.controller_ready = AsyncMock(side_effect=[True, False])
    view = asyncio.run(run_job(host))
    assert (view.state, view.reason) == ("blocked", "controller_unavailable")
    assert host.requests == ["A100"] and not host.bridges


def test_capacity_with_unexpected_listener_does_not_schedule_retry():
    host = Host()
    host.port_open = AsyncMock(side_effect=[False, True])
    view = asyncio.run(run_job(host))
    assert (view.state, view.reason) == ("blocked", "conflict")
    assert host.requests == ["A100"] and not host.bridges


@pytest.mark.parametrize(("assigned", "result", "expected"), [
    ("A100", "accepted", "allocated"), ("A100", "timeout", "allocated"),
    ("empty", "capacity", "cancelled"), ("empty", "accepted", "blocked"),
    ("error", "timeout", "blocked"),
])
def test_cancel_during_request_does_not_abandon_or_release_assignment(assigned, result, expected):
    async def scenario():
        host = Host()
        host.resume.clear()
        host.assigned, host.result = assigned, result
        service = ColabService(OWNER, host)
        started, refused = await asyncio.gather(
            service.start(OWNER, "A100"), service.start(OWNER, "H100"), return_exceptions=True,
        )
        assert started.state == "requesting"
        assert isinstance(refused, ComfyFailure) and refused.status == 409
        await asyncio.wait_for(host.entered.wait(), 1)
        assert service.cancel(OWNER).state == "stopping"
        assert service.cancel(OWNER).state == "stopping"
        with pytest.raises(ComfyFailure) as caught:
            await service.start(OWNER, "H100")
        assert caught.value.status == 409
        host.resume.set()
        await asyncio.wait_for(service._task, 1)
        assert (await service.status(OWNER)).state == expected
        assert service.cancel(OWNER).state == expected
        assert host.requests == ["A100"] and host.session_gpu == assigned
        assert not host.bridges
        if assigned == "A100":
            assert (await service.status(OWNER)).billing
            service._refresh_at = 0
            assert (await service.status(OWNER)).reason == "bridge_failed"
            assert not host.bridges and host.requests == ["A100"]

    asyncio.run(scenario())


def test_refresh_coalesces_and_recovers_existing_verified_bridge():
    async def scenario():
        host = Host()
        host.active = host.port = True
        host.session_gpu = "A100"
        service = ColabService(OWNER, host)
        views = await asyncio.gather(service.status(OWNER), service.status(OWNER))
        assert all(view.state == "drive_required" for view in views) and host.lookups == 2
        host.port = host.active = False
        host.session_gpu = "empty"
        service._refresh_at = 0
        assert (await service.status(OWNER)).state == "idle"
        assert not host.requests and not host.bridges

    asyncio.run(scenario())


@pytest.mark.parametrize("field", ["identity", "invocation"])
def test_replacement_during_initial_hardware_check_stays_blocked_until_vacant(field):
    async def scenario():
        host = Host()
        host.assigned = "A100"
        service = ColabService(OWNER, host)

        async def replace_runtime():
            setattr(host, field, "another-runtime")
            return host.hardware

        host.probe = AsyncMock(side_effect=replace_runtime)
        host.drive_mounted = AsyncMock(return_value=True)
        await service.start(OWNER, "A100")
        await asyncio.wait_for(service._task, 1)
        for _ in range(2):
            service._refresh_at = 0
            view = await service.status(OWNER)
            assert view.reason == "runtime_changed" and view.billing
        assert not host.drive_mounted.await_count and host.probe.await_count == 1
        host.session_gpu, host.port, host.active = "empty", False, False
        service._refresh_at = 0
        assert (await service.status(OWNER)).state == "idle" and host.requests == ["A100"]

    asyncio.run(scenario())


@pytest.fixture
def drawing_host(monkeypatch):
    host = Host()
    host.active = host.port = True
    host.session_gpu = "A100"
    monkeypatch.setattr(colab.colab_host, "valid_consent_url",
                        lambda url: url == "https://accounts.google.com/synthetic-private")
    return host


async def challenge_for(service):
    assert (await service.status(OWNER)).state == "drive_required"
    assert (await service.mount(OWNER)).state == "checking_drive"
    with pytest.raises(ComfyFailure):
        await service.mount(OWNER)
    async with asyncio.timeout(1):
        while (view := await service.status(OWNER)).state != "authorizing":
            await asyncio.sleep(0)
    assert view.billing and "synthetic-private" not in view.model_dump_json()
    return view.request_id


def test_owner_consent_retries_false_mount_then_requires_healthy_job(drawing_host, caplog):
    async def scenario():
        service = ColabService(OWNER, drawing_host)
        request_id = await challenge_for(service)
        with pytest.raises(ComfyFailure):
            await service.confirm(OWNER, request_id)
        for action in (service.consent, service.confirm):
            with pytest.raises(ComfyFailure) as error:
                await action("other", request_id)
            assert error.value.status == 403
            with pytest.raises(ComfyFailure):
                await action(OWNER, uuid4().hex)
        entry = await service.consent(OWNER, request_id)
        assert "synthetic-private" in entry.url and "synthetic-private" not in repr(entry)
        assert (await service.confirm(OWNER, request_id)).state == "verifying_drive"
        with pytest.raises(ComfyFailure):
            await service.confirm(OWNER, request_id)
        await asyncio.wait_for(service._task, 1)
        assert (await service.status(OWNER)).state == "mounted"
        assert drawing_host.mounts == 2 and not drawing_host.requests
        target = SimpleNamespace(host="127.0.0.1", port=2302, username="root")
        with pytest.raises(ComfyFailure):
            await service.guard(OWNER, target, drawing=True)
        await service.guard(OWNER, target)
        service.provision_started(OWNER, "server", "job")
        await service.guard_job("job")
        service.provision_finished("old-job", True)
        assert (await service.status(OWNER)).state == "provisioning"
        drawing_host.healthy = True
        service.provision_finished("job", True)
        assert (await service.status(OWNER)).state == "ready"
        await service.guard(OWNER, target, drawing=True)
        drawing_host.mounted = False
        with pytest.raises(ComfyFailure) as error:
            await service.guard(OWNER, target, drawing=True)
        assert error.value.code == "colab_drive_unmounted"
        assert "synthetic-private" not in caplog.text

    asyncio.run(scenario())


@pytest.mark.parametrize("field", ["identity", "invocation", "external"])
def test_replacement_invalidates_consent_and_does_not_allocate(drawing_host, field):
    async def scenario():
        service = ColabService(OWNER, drawing_host)
        request_id = await challenge_for(service)
        await service.consent(OWNER, request_id)
        setattr(drawing_host, field, True if field == "external" else "replaced")
        with pytest.raises(ComfyFailure) as error:
            await service.confirm(OWNER, request_id)
        assert error.value.status == 409 and service._challenge is None
        assert (await service.status(OWNER)).state in ("blocked", "external")
        assert drawing_host.mounts == 1 and not drawing_host.requests

    asyncio.run(scenario())


def test_mount_expiry_and_persistent_false_success_do_not_allocate(drawing_host, monkeypatch):
    async def scenario():
        service = ColabService(OWNER, drawing_host)
        request_id = await challenge_for(service)
        await asyncio.wait_for(service._task, 1)
        assert (await service.status(OWNER)).reason == "consent_expired"
        with pytest.raises(ComfyFailure):
            await service.consent(OWNER, request_id)
        drawing_host.mount_drive = AsyncMock(return_value=True)
        await service.mount(OWNER)
        await asyncio.wait_for(service._task, 1)
        assert (await service.status(OWNER)).reason == "mount_failed"
        assert drawing_host.mount_drive.await_count == 2 and not drawing_host.requests

    monkeypatch.setattr(colab, "CONSENT_SECONDS", 0.02)
    asyncio.run(scenario())


def test_poll_invalidates_pending_consent_on_replacement(drawing_host):
    async def scenario():
        service = ColabService(OWNER, drawing_host)
        request_id = await challenge_for(service)
        drawing_host.identity = "replacement"
        service._refresh_at = 0
        view = await service.status(OWNER)
        assert view.reason == "runtime_changed" and view.billing and not view.request_id
        assert service._challenge is None and service._task is None
        with pytest.raises(ComfyFailure):
            await service.consent(OWNER, request_id)
        assert not drawing_host.requests and not drawing_host.bridges

    asyncio.run(scenario())


@pytest.mark.parametrize(("address", "username"), [
    ("localhost", "root"), ("::ffff:7f00:1", "root"), ("0x7f000001", "root"),
    ("127.0.0.1", "other"), ("0.0.0.0", "root"),
])
def test_unpinned_local_bridge_alias_never_uses_generic_host(address, username):
    host = Host()
    service = ColabService(OWNER, host)
    target = SimpleNamespace(host=address, port=2302, username=username)
    with pytest.raises(ComfyFailure) as error:
        asyncio.run(service.guard(OWNER, target))
    assert error.value.code == "colab_not_ready"
    target.host = "gpu.example.org"
    asyncio.run(service.guard(OWNER, target))
    assert not host.lookups and not host.requests


def test_reuse_verified_mount_and_reject_active_training(drawing_host, monkeypatch):
    async def scenario():
        drawing_host.mounted = True
        service = ColabService(OWNER, drawing_host, object())
        monkeypatch.setattr(service, "_training_active", lambda: True)
        assert (await service.status(OWNER)).reason == "training_active"
        assert not drawing_host.lookups
        monkeypatch.setattr(service, "_training_active", lambda: False)
        service._refresh_at = 0
        assert (await service.status(OWNER)).state == "mounted"
        with pytest.raises(ComfyFailure):
            await service.mount(OWNER)
        assert not drawing_host.mounts and not drawing_host.requests

    asyncio.run(scenario())


@pytest.mark.parametrize("address", ["127.0.0.1", "localhost", "::ffff:7f00:1"])
def test_other_owners_training_blocks_drawing_before_host_io(tmp_path, drawing_host, address):
    database = Database(tmp_path / "synthetic.sqlite3")
    database.migrate()
    _, token = create_token(database, "trainer")
    _, trainer = issue_session(database, token)
    server_id = str(uuid4())
    with database.connect(write=True) as connection:
        connection.execute(
            "INSERT INTO comfy_servers (id, user_id, name, host, port, username, key_id, "
            "comfy_port, created_at, updated_at) VALUES (?, ?, 'test', ?, 2302, 'root', "
            "?, 8188, 0, 0)", (server_id, trainer["id"], address, str(uuid4())),
        )
        connection.execute(
            "INSERT INTO comfy_trainings (id, user_id, server_id, kind, trigger, output_name, "
            "params_json, image_count, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'character', 'test', 'sample', '{}', 1, 'training', 0, 0)",
            (str(uuid4()), trainer["id"], server_id),
        )
    service = ColabService(OWNER, drawing_host, database)
    assert asyncio.run(service.status(OWNER)).reason == "training_active"
    assert not drawing_host.lookups and not drawing_host.requests and not drawing_host.mounts
    with database.connect(write=True) as connection:
        connection.execute("UPDATE comfy_trainings SET status = 'succeeded'")
    service._refresh_at = 0
    assert asyncio.run(service.status(OWNER)).state == "drive_required"


def test_drive_api_is_owner_only_no_store_and_refresh_safe(tmp_path, drawing_host):
    database = Database(tmp_path / "synthetic.sqlite3")
    database.migrate()
    _, token = create_token(database, "owner")
    _, owner = issue_session(database, token)
    settings = Settings(database.path, "https://testserver", comfy_colab_owner_id=owner["id"])
    mount = BASE + "/drive/mount"
    consent = BASE + "/drive/consent"
    confirm = BASE + "/drive/confirm"
    with TestClient(create_app(settings, database, colab_host=drawing_host),
                    base_url=settings.public_origin) as client:
        assert client.post(mount, headers=ORIGIN).status_code == 401
        client.post("/api/auth/session", headers=ORIGIN, json={"token": token}).raise_for_status()
        wait_status(client, "drive_required")
        assert client.post(mount).status_code == 403
        assert client.post(mount, headers=ORIGIN).status_code == 202
        pending = wait_status(client, "authorizing")
        assert "synthetic-private" not in pending.text
        body = {"request_id": pending.json()["request_id"]}
        assert client.get(BASE).json()["request_id"] == body["request_id"]
        other = TestClient(client.app, base_url=settings.public_origin)
        login(other, database, "other")
        for path in (mount, consent, confirm):
            assert other.post(path, headers=ORIGIN, json=body).status_code == 403
        assert client.post(consent, json=body).status_code == 403
        invalid = client.post(consent, headers=ORIGIN, json={**body, "url": "untrusted"})
        assert invalid.status_code == 422
        response = client.post(consent, headers=ORIGIN, json=body)
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.json() == {"url": "https://accounts.google.com/synthetic-private"}
        assert client.post(confirm, headers=ORIGIN, json=body).status_code == 202
        assert client.post(consent, headers=ORIGIN, json=body).status_code == 409
        wait_status(client, "mounted")
        assert drawing_host.mounts == 2 and not drawing_host.requests


def test_l4_allocation_and_bridge_readiness():
    host = Host()
    host.result = "accepted"
    host.assigned = "L4"
    host.hardware = "L4"
    view = asyncio.run(run_job(host, "L4"))
    assert view.state == "drive_required" and view.gpu == "L4" and host.requests == ["L4"]
