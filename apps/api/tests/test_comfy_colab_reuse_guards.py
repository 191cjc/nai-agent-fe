"""Synthetic races between the external handoff, provisioning and observation."""

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import test_comfy_colab_reuse as reuse
from test_comfy_colab import OWNER

from novelai_api.comfy import colab
from novelai_api.comfy.servers import ComfyFailure
from novelai_api.comfy.ssh import SshTarget

database = reuse.database
private_key = reuse.private_key
bridge = reuse.bridge


def test_timestamp_without_probe_is_not_a_verified_bridge(bridge, database):
    client, host, connector, server = bridge
    with database.connect(write=True) as connection:
        connection.execute("UPDATE comfy_servers SET probe_json = NULL WHERE id = ?", (server.id,))
    assert client.get(reuse.BASE).json()["state"] == "disabled"
    reuse.assert_no_runtime_io(host, connector)


@pytest.fixture
def handoff(monkeypatch):
    host = reuse.ExternalHost()
    target = SshTarget(*colab.COLAB_BRIDGE, "key", host.pin)
    saved = colab._SavedBridge(OWNER, "server", target)
    service = colab.ColabService(None, host, connector=reuse.WebsiteConnector(host.pin))
    monkeypatch.setattr(service, "_saved_bridge", lambda user: saved if user == OWNER else None)
    yield service, host, target
    assert not host.requests and not host.mounts and not host.bridges


async def accept(service):
    offer = await service.status(OWNER)
    assert offer.state == "reuse_available"
    assert (await service.reuse(OWNER, offer.request_id)).state == "mounted"
    return offer.request_id


async def ready(service, target):
    await accept(service)
    service.provision_started(OWNER, "server", "job")
    service.provision_finished("job", True)
    await service.guard(OWNER, target, drawing=True)


@pytest.mark.parametrize("fault", ["assignment", "transport", "health"])
def test_inconclusive_read_pauses_only_verified_owner_until_fresh_checks(handoff, fault):
    service, host, target = handoff

    async def scenario():
        await ready(service, target)
        if fault == "assignment":
            host.session_gpu = "error"
        elif fault == "transport":
            host.drive_mounted.side_effect = colab.colab_host.HostUnavailable()
        else:
            host.healthy = False
        with pytest.raises(ComfyFailure) as paused:
            await service.guard(OWNER, target, drawing=True)
        assert paused.value.code == "colab_not_ready" and paused.value.retryable
        view = await service.status(OWNER)
        assert view.state == "blocked" and view.billing and not view.request_id
        assert (await service.status("other")).state == "disabled"
        with pytest.raises(ComfyFailure) as forbidden:
            await service.guard("other", target, drawing=True)
        assert forbidden.value.status == 403
        host.session_gpu, host.healthy = host.hardware, True
        host.drive_mounted.side_effect = None
        lookups = host.lookups
        checks = host.drive_mounted.await_count
        await service.guard(OWNER, target, drawing=True)
        assert host.lookups == lookups + 2 and host.drive_mounted.await_count == checks + 1
        assert (await service.status(OWNER)).state == "ready"

    asyncio.run(scenario())


@pytest.mark.parametrize("slow_recovery", [False, True])
def test_rechecks_never_extend_deadline_or_accept_late_success(handoff, monkeypatch, slow_recovery):
    service, host, target = handoff
    clock = Mock(return_value=0)
    monkeypatch.setattr(colab, "time", SimpleNamespace(monotonic=clock))

    async def slow_check():
        clock.return_value = colab.RECHECK_SECONDS
        return True

    async def scenario():
        await ready(service, target)
        host.session_gpu = "error"
        for elapsed in (0, colab.RECHECK_SECONDS - 1):
            clock.return_value = elapsed
            with pytest.raises(ComfyFailure) as paused:
                await service.guard(OWNER, target, drawing=True)
            assert paused.value.retryable
        host.session_gpu = host.hardware
        if slow_recovery:
            host.drive_mounted.side_effect = slow_check
        else:
            clock.return_value = colab.RECHECK_SECONDS
        with pytest.raises(ComfyFailure) as expired:
            await service.guard(OWNER, target, drawing=True)
        assert not expired.value.retryable
        assert (await service.status(OWNER)).state == "reuse_available"

    asyncio.run(scenario())


@pytest.mark.parametrize("fault", ["empty", "changed", "mount", "training", "service", "pin"])
def test_confirmed_loss_during_recheck_revokes_without_waiting(handoff, monkeypatch, fault):
    service, host, target = handoff

    async def scenario():
        await ready(service, target)
        host.healthy = False
        with pytest.raises(ComfyFailure) as paused:
            await service.guard(OWNER, target, drawing=True)
        assert paused.value.retryable
        host.healthy = True
        if fault == "empty":
            host.session_gpu = "empty"
        elif fault == "changed":
            host.identity = "replacement"
        elif fault == "mount":
            host.mounted = False
        elif fault == "training":
            monkeypatch.setattr(service, "_training_active", lambda: True)
        elif fault == "service":
            host.external = False
        else:
            host.pin = "replacement"
        with pytest.raises(ComfyFailure) as revoked:
            await service.guard(OWNER, target, drawing=True)
        assert not revoked.value.retryable
        with pytest.raises(ComfyFailure) as forbidden:
            await service.guard(OWNER, target, drawing=True)
        assert forbidden.value.status == 403

    asyncio.run(scenario())


def test_offer_expiring_during_verification_cannot_authorize_drawing(handoff, monkeypatch):
    service, host, target = handoff
    clock = Mock(return_value=0)
    monkeypatch.setattr(colab, "time", SimpleNamespace(monotonic=clock))

    async def expire():
        clock.return_value = colab.CONSENT_SECONDS
        return True

    async def scenario():
        offer = await service.status(OWNER)
        host.drive_mounted.side_effect = expire
        with pytest.raises(ComfyFailure) as error:
            await service.reuse(OWNER, offer.request_id)
        assert error.value.status == 409
        with pytest.raises(ComfyFailure):
            await service.guard(OWNER, target)
        assert (await service.status(OWNER)).request_id != offer.request_id

    asyncio.run(scenario())


def test_service_lost_after_confirmation_preserves_warning_without_following_replacement(handoff):
    service, host, target = handoff

    async def scenario():
        request_id = await accept(service)
        host.external = False
        with pytest.raises(ComfyFailure):
            await service.guard(OWNER, target)
        view = await service.status(OWNER)
        assert view.state == "blocked" and view.billing and not view.request_id
        host.external = True
        host.invocation = "replacement"
        fresh = await service.status(OWNER)
        assert fresh.state == "reuse_available" and fresh.request_id != request_id
        with pytest.raises(ComfyFailure):
            await service.guard(OWNER, target)

    asyncio.run(scenario())


@pytest.mark.parametrize("phase", ["connect", "job"])
def test_resumed_compute_requires_fresh_confirmation_before_initialization(handoff, phase):
    service, host, target = handoff

    async def scenario():
        request_id = await accept(service)
        if phase == "job":
            await service.guard(OWNER, target)
            service.provision_started(OWNER, "server", "job")
        host.idle = False
        with pytest.raises(ComfyFailure):
            if phase == "job":
                await service.guard_job("job")
            else:
                await service.guard(OWNER, target)
        host.idle = True
        service.provision_finished("job", True)
        fresh = await service.status(OWNER)
        assert fresh.state == "reuse_available" and fresh.request_id != request_id
        assert fresh.reason == "gpu_busy" and fresh.billing

    asyncio.run(scenario())


def test_comfy_compute_after_initialization_does_not_revoke_handoff(handoff):
    service, host, target = handoff

    async def scenario():
        await accept(service)
        await service.guard(OWNER, target)
        service.provision_started(OWNER, "server", "job")
        await service.guard_job("job")
        host.idle = False
        await service.guard_job("job", check_idle=False)
        service.provision_finished("job", True)
        await service.guard(OWNER, target, drawing=True)
        assert (await service.status(OWNER)).state == "ready"

    asyncio.run(scenario())


@pytest.mark.parametrize("phase", ["connect", "job", "ready"])
def test_assignment_replaced_during_remote_check_revokes_handoff(handoff, phase):
    service, host, target = handoff

    async def replace():
        host.identity = "replacement"
        return True

    async def scenario():
        await accept(service)
        if phase != "connect":
            service.provision_started(OWNER, "server", "job")
        if phase == "ready":
            service.provision_finished("job", True)
            host.comfy_ready = replace
        else:
            host.drive_mounted.side_effect = replace
        with pytest.raises(ComfyFailure):
            if phase == "job":
                await service.guard_job("job")
            else:
                await service.guard(OWNER, target, drawing=phase == "ready")
        service.provision_finished("job", True)
        assert (await service.status(OWNER)).state == "reuse_available"

    asyncio.run(scenario())


def test_failed_job_guard_cannot_recover_by_restoring_mount(handoff):
    service, host, _ = handoff

    async def scenario():
        await accept(service)
        service.provision_started(OWNER, "server", "job")
        host.mounted = False
        with pytest.raises(ComfyFailure):
            await service.guard_job("job")
        host.mounted = True
        service.provision_finished("job", False)
        assert (await service.status(OWNER)).state == "reuse_available"

    asyncio.run(scenario())


def test_status_in_flight_cannot_restore_stopped_job(handoff, monkeypatch):
    service, _, _ = handoff

    async def scenario():
        await accept(service)
        service.provision_started(OWNER, "server", "job")
        service._refresh_at = 0
        drive_status = service._drive_status

        async def stop_after_check(*args):
            view = await drive_status(*args)
            service.provision_finished("job", False)
            return view

        monkeypatch.setattr(service, "_drive_status", stop_after_check)
        view = await service.status(OWNER)
        assert view.state == "mounted" and view.reason == "provision_failed"

    asyncio.run(scenario())
