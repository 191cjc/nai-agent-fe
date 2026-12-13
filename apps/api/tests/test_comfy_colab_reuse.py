"""HTTP handoff of a previously verified external bridge, with synthetic SSH and CLI."""

import asyncio
import re
import threading
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncssh
import pytest
import test_comfy_connect as connect
from fastapi.testclient import TestClient
from test_comfy_colab import BASE, ORIGIN, Host, wait_status
from test_comfy_templates import TXT2IMG
from test_generations import login

from novelai_api.app import create_app
from novelai_api.auth import create_token, issue_session
from novelai_api.comfy import colab
from novelai_api.comfy.colab_host import HostError
from novelai_api.comfy.keys import KeyStore, key_root
from novelai_api.comfy.runs import ComfyRunCreate
from novelai_api.comfy.servers import ComfyFailure, ComfyServerCreate, ComfyServerProbe, ServerStore
from novelai_api.comfy.ssh import RemoteError, SshTarget
from novelai_api.config import Settings

database = connect.database
private_key = connect.private_key
REUSE = BASE + "/reuse"
CONNECT = "/api/comfy/connect"
ANIMA = {"command": "ssh -p 2302 root@127.0.0.1", "profile": "anima"}
ADDRESS = ("127.0.0.1", 2302)


class ExternalHost(Host):
    def __init__(self):
        super().__init__()
        self.external = self.port = self.idle = self.mounted = self.healthy = True
        self.active = self.enabled = False
        self.session_gpu = self.hardware
        self.pin = connect.host_key()
        self.probe = AsyncMock(wraps=self.probe)
        self.drive_mounted = AsyncMock(wraps=self.drive_mounted)
        self.gpu_idle = AsyncMock(wraps=self.gpu_idle)
        self.only_idle_comfy = AsyncMock(return_value=False)

    async def external_bridge_id(self) -> str:
        if not self.external:
            raise HostError()
        return self.invocation

    async def bridge_host_key(self) -> str:
        return self.pin

    async def gpu_idle(self) -> bool:
        return self.idle


class WebsiteConnector(connect.FakeHostConnector):
    def __init__(self, pin):
        super().__init__(connect.FakeHost())
        self.host.host_keys[ADDRESS] = pin
        self.sessions = []
        self.denied = False
        self.scan_host_key = AsyncMock(wraps=self.scan_host_key)

    @asynccontextmanager
    async def session(self, target):
        self.sessions.append(target)
        if self.denied:
            raise RemoteError("ssh_auth_failed", "synthetic private login detail")
        async with super().session(target) as session:
            yield session


def verified_server(database, owner, key_id, pin, name="nai2"):
    store = ServerStore(database, KeyStore(key_root(database.path)))
    server = store.create(owner, ComfyServerCreate(
        name=name, host=ADDRESS[0], port=ADDRESS[1], username="root", key_id=key_id,
        install_dir="/root/comfyui-nai", comfy_port=8188,
    ))
    pending = store.set_pending_host_key(owner, server.id, ADDRESS, pin)
    store.trust_pending(owner, server.id, pending.pending_host_key_fingerprint)
    probe = ComfyServerProbe(install_dir=server.install_dir, gpu_name="NVIDIA A100",
                             comfyui_installed=True, comfyui_running=True, comfyui_ready=True)
    return store.save_probe(owner, server.id, store.target(owner, server.id), probe)


@pytest.fixture
def bridge(database, private_key, request):
    _, token = create_token(database, "operator")
    _, owner = issue_session(database, token)
    paid_owner = {None: None, "matching": owner["id"], "other": str(uuid4())}
    settings = Settings(database.path, ORIGIN["Origin"],
                        comfy_colab_owner_id=paid_owner[getattr(request, "param", None)])
    host = ExternalHost()
    connector = WebsiteConnector(host.pin)
    key = KeyStore(key_root(database.path)).import_key(private_key)
    server = verified_server(database, owner["id"], key.id, host.pin)
    app = create_app(settings, database, comfy_connector=connector, colab_host=host)
    with TestClient(app, base_url=settings.public_origin) as client:
        client.post("/api/auth/session", headers=ORIGIN, json={"token": token}).raise_for_status()
        yield client, host, connector, server
    assert not host.requests and not host.bridges and not host.mounts
    assert not connector.host.uploads
    connector.scan_host_key.assert_not_awaited()


def assert_no_runtime_io(host, connector):
    assert not host.lookups and not connector.sessions and not connector.host.calls
    host.probe.assert_not_awaited()
    host.gpu_idle.assert_not_awaited()
    host.drive_mounted.assert_not_awaited()


def offer(client):
    response = client.get(BASE)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    view = response.json()
    assert view["state"] == "reuse_available" and view["billing"]
    assert re.fullmatch(r"[0-9a-f]{32}", view["request_id"])
    return {"request_id": view["request_id"], "confirm_training_finished": True}


def confirm(client, body):
    response = client.post(REUSE, headers=ORIGIN, json=body)
    assert response.status_code == 200 and response.json()["state"] == "mounted"
    assert response.json()["request_id"] is None and response.json()["billing"]


def test_reuse_is_owner_only_explicit_and_single_use_without_paid_access(bridge, database):
    client, host, connector, server = bridge
    body = offer(client)
    assert offer(client) == body
    other = TestClient(client.app, base_url=ORIGIN["Origin"])
    assert other.post(REUSE, headers=ORIGIN, json=body).status_code == 401
    login(other, database, "other")
    assert other.get(BASE).json()["state"] == "disabled"
    assert other.post(REUSE, headers=ORIGIN, json=body).status_code == 403
    for headers in ({}, {"Origin": "https://foreign.example"}):
        assert client.post(REUSE, headers=headers, json=body).status_code == 403
    for invalid in (
        {"request_id": body["request_id"]}, {"confirm_training_finished": True},
        {**body, "request_id": "invalid"}, {**body, "command": "ssh"},
        *({**body, "confirm_training_finished": value} for value in (False, 1, "true")),
    ):
        assert client.post(REUSE, headers=ORIGIN, json=invalid).status_code == 422
    stale = {**body, "request_id": uuid4().hex}
    assert client.post(REUSE, headers=ORIGIN, json=stale).status_code == 409
    assert client.post(CONNECT, headers=ORIGIN, json=ANIMA).status_code == 403
    assert_no_runtime_io(host, connector)

    confirm(client, body)
    assert connector.sessions == [SshTarget(*ADDRESS, "root", server.key_id, host.pin, 8188)]
    assert host.lookups and host.probe.await_count and host.gpu_idle.await_count
    assert host.drive_mounted.await_count and not connector.host.calls
    assert client.post(REUSE, headers=ORIGIN, json=body).status_code == 409
    assert other.get(BASE).json()["state"] == "disabled"
    assert other.post(CONNECT, headers=ORIGIN, json=ANIMA).status_code == 403
    for path, payload in (("/start", {"gpu": "A100"}), ("/cancel", {}), ("/drive/mount", {})):
        assert client.post(BASE + path, headers=ORIGIN, json=payload).status_code == 403
    assert len(connector.sessions) == 1


@pytest.mark.parametrize("bridge", [None, "matching"], indirect=True)
def test_reuse_requires_current_anima_provision_before_drawing(bridge):
    client, host, connector, server = bridge
    body = offer(client)
    assert_no_runtime_io(host, connector)
    confirm(client, body)
    template = client.post("/api/comfy/templates", headers=ORIGIN,
                           json={"name": "synthetic", "workflow": TXT2IMG}).json()
    check = f"/api/comfy/servers/{server.id}/check"
    payload = {"template_id": template["id"]}
    refused = client.post(check, headers=ORIGIN, json=payload)
    assert refused.status_code == 409 and refused.json()["code"] == "colab_not_ready"
    assert not connector.host.calls
    result = client.post(CONNECT, headers=ORIGIN, json=ANIMA).json()
    assert result["status"] == "provisioning" and result["server"]["id"] == server.id
    assert connect.wait_job(client, result["job"]["id"])["status"] == "succeeded"
    wait_status(client, "ready")
    assert client.post(check, headers=ORIGIN, json=payload).status_code == 200
    assert ("http", ["GET", "/object_info/KSampler"]) in connector.host.calls
    host.invocation = "replacement"
    sessions = len(connector.sessions)
    refused = client.post(check, headers=ORIGIN, json=payload)
    assert refused.status_code == 409 and refused.json()["code"] == "colab_not_ready"
    assert len(connector.sessions) == sessions


@pytest.fixture
def resident(bridge):
    client, host, connector, server = bridge
    confirm(client, offer(client))
    result = client.post(CONNECT, headers=ORIGIN, json=ANIMA).json()
    assert connect.wait_job(client, result["job"]["id"])["status"] == "succeeded"
    wait_status(client, "ready")
    assert connector.host.running
    host.idle = host.mounted = False
    assert client.post(CONNECT, headers=ORIGIN, json=ANIMA).status_code == 409
    host.mounted = host.only_idle_comfy.return_value = True
    connector.host.calls.clear()
    return client, host, connector, server


def test_explicit_resident_handoff_only_verifies_without_reinstall_or_start(resident):
    client, host, connector, server = resident
    confirm(client, offer(client))
    host.only_idle_comfy.assert_awaited_once_with(server.install_dir)
    assert not connector.host.calls
    result = client.post(CONNECT, headers=ORIGIN, json=ANIMA).json()
    job = connect.wait_job(client, result["job"]["id"])
    assert job["status"] == "succeeded" and job["step"] == "verify"
    wait_status(client, "ready")
    assert {name for name, _ in connector.host.calls} == {"probe", "http"}
    assert host.only_idle_comfy.await_count >= 3


def test_resident_process_needs_a_previous_successful_website_verification(bridge):
    client, host, connector, _ = bridge
    host.idle = False
    host.only_idle_comfy.return_value = True
    response = client.post(REUSE, headers=ORIGIN, json=offer(client)).json()
    assert response["reason"] == "gpu_busy"
    host.only_idle_comfy.assert_not_awaited()
    assert not connector.host.calls


@pytest.mark.parametrize("busy", ["process", "run", "provision"])
def test_resident_handoff_refuses_active_work(resident, database, busy):
    client, host, connector, server = resident
    owner = client.get("/api/auth/session").json()["id"]
    if busy == "run":
        template = client.post("/api/comfy/templates", headers=ORIGIN,
                               json={"name": "synthetic", "workflow": TXT2IMG}).json()
        client.app.state.comfy_runs.store.create(owner, ComfyRunCreate(
            id=uuid4(), server_id=server.id, template_id=template["id"]))
    elif busy == "provision":
        with database.connect(write=True) as connection:
            connection.execute(
                "INSERT INTO comfy_provision_jobs (id, user_id, server_id, mode, status, "
                "created_at, updated_at) VALUES (?, ?, ?, 'start', 'running', 0, 0)",
                (str(uuid4()), owner, server.id),
            )
    else:
        host.only_idle_comfy.return_value = False
    response = client.post(REUSE, headers=ORIGIN, json=offer(client)).json()
    assert response["state"] == "reuse_available" and response["reason"] == "gpu_busy"
    if busy != "process":
        host.only_idle_comfy.assert_not_awaited()
    assert not connector.host.calls


@pytest.mark.parametrize("failure", ["busy", "timeout"])
def test_resident_verification_failure_cannot_mark_ready_or_mutate(resident, monkeypatch, failure):
    client, host, connector, _ = resident
    confirm(client, offer(client))

    async def verify(session, job):
        host.only_idle_comfy.return_value = False
        return failure == "busy"

    with monkeypatch.context() as patch:
        patch.setattr(client.app.state.comfy_provisioning, "_verify", verify)
        result = client.post(CONNECT, headers=ORIGIN, json=ANIMA).json()
        job = connect.wait_job(client, result["job"]["id"])
        assert job["status"] == "failed"
        assert job["error_code"] == ("colab_not_ready" if failure == "busy"
                                     else "comfy_start_timeout")
    assert {name for name, _ in connector.host.calls} == {"probe", "http"}
    if failure == "busy":
        host.only_idle_comfy.return_value = True
        confirm(client, offer(client))
    else:
        assert client.get(BASE).json()["state"] == "mounted"
        host.only_idle_comfy.return_value = True
    retry = client.post(CONNECT, headers=ORIGIN, json=ANIMA).json()
    assert connect.wait_job(client, retry["job"]["id"])["status"] == "succeeded"
    wait_status(client, "ready")
    assert {name for name, _ in connector.host.calls} == {"probe", "http"}


def test_stopped_anima_initialization_can_retry_on_same_handoff(bridge, monkeypatch):
    client, _, connector, server = bridge
    confirm(client, offer(client))
    entered = threading.Event()
    stream = connect.FakeHostSession.stream

    async def block_once(session, argv, **kwargs):
        if not entered.is_set():
            entered.set()
            await asyncio.wait_for(asyncio.Event().wait(), timeout=5)
        return await stream(session, argv, **kwargs)

    monkeypatch.setattr(connect.FakeHostSession, "stream", block_once)
    first = client.post(CONNECT, headers=ORIGIN, json=ANIMA).json()
    assert first["status"] == "provisioning" and entered.wait(timeout=5)
    assert client.get(BASE).json()["state"] == "provisioning"
    job_id = first["job"]["id"]
    stopped = client.post(f"/api/comfy/provision-jobs/{job_id}/stop", headers=ORIGIN)
    assert stopped.status_code == 200 and stopped.json()["status"] == "stopped"
    view = client.get(BASE).json()
    assert view["state"] == "mounted" and view["request_id"] is None and view["billing"]
    assert not connector.host.running

    retry = client.post(CONNECT, headers=ORIGIN, json=ANIMA).json()
    assert retry["status"] == "provisioning" and retry["job"]["id"] != job_id
    assert first["server"]["id"] == retry["server"]["id"] == server.id
    assert connect.wait_job(client, retry["job"]["id"])["status"] == "succeeded"
    assert wait_status(client, "ready").json()["request_id"] is None


@pytest.mark.parametrize("resumed_before_start", [True, False])
def test_launch_checks_for_resumed_compute_but_accepts_own_process(
    bridge, monkeypatch, resumed_before_start,
):
    client, host, connector, _ = bridge
    confirm(client, offer(client))
    stream = connect.FakeHostSession.stream

    async def occupy_gpu(session, argv, **kwargs):
        result = await stream(session, argv, **kwargs)
        if resumed_before_start or session.host.running:
            host.idle = False
        return result

    monkeypatch.setattr(connect.FakeHostSession, "stream", occupy_gpu)
    result = client.post(CONNECT, headers=ORIGIN, json=ANIMA).json()
    job = connect.wait_job(client, result["job"]["id"])
    assert not host.idle
    if resumed_before_start:
        assert job["status"] == "failed" and job["error_code"] == "colab_not_ready"
        assert not connector.host.running
        assert client.get(BASE).json()["reason"] == "gpu_busy"
    else:
        assert job["status"] == "succeeded" and connector.host.running
        wait_status(client, "ready")


@pytest.mark.parametrize("field", ["username", "key_id", "comfy_port"])
def test_changed_login_cannot_inherit_or_restore_old_probe(bridge, database, tmp_path, field):
    client, host, connector, server = bridge
    owner = client.get("/api/auth/session").json()["id"]
    keys = KeyStore(key_root(database.path))
    store = ServerStore(database, keys)
    target = store.target(owner, server.id)
    body = offer(client)
    values = {"username": "guest", "comfy_port": 8189}
    if field == "key_id":
        path = tmp_path / "replacement"
        path.write_bytes(asyncssh.generate_private_key("ssh-ed25519").export_private_key())
        path.chmod(0o600)
        values[field] = keys.import_key(path).id
    url = f"/api/comfy/servers/{server.id}"
    original = server.model_dump(include=set(ComfyServerCreate.model_fields))
    changed = client.put(url, headers=ORIGIN, json={**original, field: values[field]})
    assert changed.status_code == 200 and changed.json()["probe"] is None
    with pytest.raises(ComfyFailure) as stale:
        store.save_probe(owner, server.id, target, server.probe)
    assert stale.value.code == "comfy_server_changed"
    restored = client.put(url, headers=ORIGIN, json=original)
    assert restored.status_code == 200 and restored.json()["probed_at"] is None
    assert client.post(REUSE, headers=ORIGIN, json=body).json()["state"] == "disabled"
    assert client.get(BASE).json()["state"] == "disabled"
    assert_no_runtime_io(host, connector)


@pytest.mark.parametrize("bridge", ["other"], indirect=True)
def test_configured_paid_owner_cannot_differ_from_verified_owner(bridge):
    client, host, connector, _ = bridge
    assert client.get(BASE).json()["state"] == "disabled"
    body = {"request_id": uuid4().hex, "confirm_training_finished": True}
    assert client.post(REUSE, headers=ORIGIN, json=body).status_code == 403
    assert_no_runtime_io(host, connector)


@pytest.mark.parametrize(("field", "value"), [
    ("host", "localhost"), ("port", 2301), ("username", "ubuntu"), ("comfy_port", 8189),
    ("host_key", None), ("probed_at", None), ("pending_host_key", "pending"),
])
def test_inexact_or_unverified_saved_target_never_offered(bridge, database, field, value):
    client, host, connector, server = bridge
    with database.connect(write=True) as connection:
        connection.execute(f"UPDATE comfy_servers SET {field} = ? WHERE id = ?",
                           (value, server.id))
    view = client.get(BASE).json()
    assert view["state"] == "disabled" and view["request_id"] is None
    assert_no_runtime_io(host, connector)


@pytest.mark.parametrize("fault", ["duplicate", "foreign", "pin", "no_service", "conflict"])
def test_reuse_needs_unique_owner_matching_pin_and_running_service(bridge, database, fault):
    client, host, connector, server = bridge
    if fault in ("duplicate", "foreign"):
        owner = client.get("/api/auth/session").json()["id"]
        if fault == "foreign":
            _, owner, _ = login(TestClient(client.app, base_url=ORIGIN["Origin"]), database, "bob")
        verified_server(database, owner, server.key_id, host.pin, "second")
    elif fault == "pin":
        host.pin = connect.host_key()
    elif fault == "no_service":
        host.external = False
    else:
        host.active = True
    view = client.get(BASE).json()
    assert view["state"] in ("disabled", "blocked") and view["request_id"] is None
    assert_no_runtime_io(host, connector)


def test_expired_offer_and_replaced_service_require_new_confirmation(bridge, monkeypatch):
    client, host, connector, _ = bridge
    with monkeypatch.context() as clock:
        clock.setattr(colab, "CONSENT_SECONDS", 0)
        expired = offer(client)
    assert client.post(REUSE, headers=ORIGIN, json=expired).status_code == 409
    original = offer(client)
    assert original != expired
    host.invocation = "replacement"
    changed = client.post(REUSE, headers=ORIGIN, json=original).json()
    assert changed["state"] == "reuse_available" and changed["reason"] == "runtime_changed"
    assert changed["request_id"] != original["request_id"]
    assert_no_runtime_io(host, connector)


def test_replaced_listener_cannot_be_trusted_from_the_saved_pin_alone(bridge):
    client, host, connector, server = bridge
    body = offer(client)
    connector.host.host_keys[ADDRESS] = connect.host_key()
    response = client.post(REUSE, headers=ORIGIN, json=body)
    assert response.status_code == 200 and response.json()["reason"] == "website_login_failed"
    assert response.json()["state"] == "reuse_available"
    assert connector.sessions == [SshTarget(*ADDRESS, "root", server.key_id, host.pin, 8188)]
    assert client.post(CONNECT, headers=ORIGIN, json=ANIMA).status_code == 403
    host.probe.assert_not_awaited()
    host.drive_mounted.assert_not_awaited()


@pytest.mark.parametrize("reason", ["gpu_busy", "drive_unavailable", "website_login_failed",
                                    "bridge_failed", "gpu_mismatch"])
def test_failed_handoff_needs_fresh_explicit_retry_and_never_falls_back(bridge, reason):
    client, host, connector, _ = bridge
    body = offer(client)
    host.idle = reason != "gpu_busy"
    host.mounted = reason != "drive_unavailable"
    host.port = reason != "bridge_failed"
    connector.denied = reason == "website_login_failed"
    if reason == "gpu_mismatch":
        host.hardware = "H100"
    response = client.post(REUSE, headers=ORIGIN, json=body)
    assert response.status_code == 200 and "synthetic private" not in response.text
    view = response.json()
    assert view["state"] == "reuse_available" and view["reason"] == reason and view["billing"]
    assert view["request_id"] != body["request_id"]
    assert client.post(REUSE, headers=ORIGIN, json=body).status_code == 409
    assert client.post(CONNECT, headers=ORIGIN, json=ANIMA).status_code == 403
    assert not connector.host.calls
    host.idle = host.mounted = host.port = True
    host.hardware = host.session_gpu
    connector.denied = False
    confirm(client, {**body, "request_id": view["request_id"]})


@pytest.mark.parametrize(("field", "replacement"), [
    ("invocation", "new-service"), ("identity", "same-model-replacement"), ("mounted", False),
])
def test_handoff_does_not_follow_runtime_replacement_or_mount_loss(bridge, field, replacement):
    client, host, connector, server = bridge
    confirm(client, offer(client))
    setattr(host, field, replacement)
    direct = f"/api/comfy/servers/{server.id}/provision"
    assert client.post(direct, headers=ORIGIN, json={"mode": "start"}).status_code == 409
    assert client.post(CONNECT, headers=ORIGIN, json=ANIMA).status_code == 403
    assert len(connector.sessions) == 1 and not connector.host.calls
