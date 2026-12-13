"""Mid-batch status refreshes on a confirmed, synthetic external 2302 bridge."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import test_comfy_colab_reuse as reuse
from test_comfy_colab import BASE, ORIGIN, wait_status
from test_comfy_connect import FakeHostSession, wait_job
from test_comfy_runs import ComfySession, FakeComfy, submit, wait_run
from test_comfy_templates import TXT2IMG

from novelai_api.comfy import colab
from novelai_api.comfy.colab_host import HostError

database = reuse.database
private_key = reuse.private_key
bridge = reuse.bridge


@pytest.fixture
def interrupted_batch(bridge, monkeypatch, request):
    client, host, _, server = bridge
    monkeypatch.setattr(colab, "STATUS_SECONDS", 0)
    reuse.confirm(client, reuse.offer(client))
    result = client.post(reuse.CONNECT, headers=ORIGIN, json=reuse.ANIMA).json()
    assert result["server"]["id"] == server.id
    assert wait_job(client, result["job"]["id"])["status"] == "succeeded"
    wait_status(client, "ready")

    comfy = FakeComfy()
    comfy.hold = True
    monkeypatch.setattr(FakeHostSession, "comfy_http", ComfySession(comfy).comfy_http)
    worker = client.app.state.comfy_runs
    worker._poll = 0.005
    if not getattr(request, "param", False):
        worker._backoff = (0.01, 0.02)
    template = client.post("/api/comfy/templates", headers=ORIGIN,
                           json={"name": "synthetic", "workflow": TXT2IMG}).json()
    run = submit(client, server.id, template["id"], count=2, seed_mode="increment",
                 values={"seed": 42})
    wait_run(client, run["id"], lambda view: view["phase"] == "executing")

    assignment = host.assignment
    failed = False

    async def fail_once():
        nonlocal failed
        if not failed:
            failed = True
            raise HostError()
        return await assignment()

    monkeypatch.setattr(host, "assignment", fail_once)
    client.get(BASE).raise_for_status()
    assert failed and len(comfy.submitted) == 1
    return client, host, comfy, run["id"]


@pytest.mark.parametrize("guard_outage", [False, True], ids=["poll-only", "through-next-guard"])
def test_same_assignment_recovers_without_reposting_first_prompt(interrupted_batch, guard_outage):
    client, host, comfy, run_id = interrupted_batch
    lookups = host.lookups
    if guard_outage:
        host.session_gpu = "error"
    comfy.hold = False
    if guard_outage:
        paused = wait_run(client, run_id, lambda view: view["server_error"] or
                          view["status"] != "running")
        assert paused["status"] == "running", paused["error_code"]
        assert [item["status"] for item in paused["items"]] == ["succeeded"]
        assert len(comfy.submitted) == 1
        host.session_gpu = host.hardware

    run = wait_run(client, run_id)
    assert run["status"] == "completed", run["error_code"]
    assert host.lookups > lookups
    assert [item["status"] for item in run["items"]] == ["succeeded", "succeeded"]
    assert [prompt["3"]["inputs"]["seed"] for _, prompt in comfy.submitted] == [42, 43]
    assert len({prompt_id for prompt_id, _ in comfy.submitted}) == 2


def test_same_model_replacement_blocks_second_claim_and_prompt(interrupted_batch):
    client, host, comfy, run_id = interrupted_batch
    host.identity = "replacement"
    comfy.hold = False
    run = wait_run(client, run_id)
    assert run["status"] == "failed"
    assert run["error_code"] in {"colab_not_ready", "colab_forbidden"}
    assert [item["status"] for item in run["items"]] == ["succeeded"]
    assert len(comfy.submitted) == 1


@pytest.mark.parametrize("interrupted_batch", [True], indirect=True)
def test_production_backoff_rechecks_late_in_window(interrupted_batch, monkeypatch):
    client, host, comfy, run_id = interrupted_batch
    worker = client.app.state.comfy_runs
    sleep = worker._sleep
    start = colab.time.monotonic()
    clock = Mock(return_value=start)
    monkeypatch.setattr(colab, "time", SimpleNamespace(monotonic=clock))

    async def advance(server_id, seconds):
        if seconds == worker._poll:
            return await sleep(server_id, seconds)
        clock.return_value += seconds
        if clock.return_value >= start + 50:
            host.session_gpu = host.hardware

    monkeypatch.setattr(worker, "_sleep", advance)
    host.session_gpu = "error"
    comfy.hold = False
    run = wait_run(client, run_id)
    assert 50 <= clock.return_value - start < colab.RECHECK_SECONDS
    assert run["status"] == "completed"
    assert [prompt["3"]["inputs"]["seed"] for _, prompt in comfy.submitted] == [42, 43]


def test_idle_replacement_cannot_take_over_active_batch(interrupted_batch):
    client, host, comfy, run_id = interrupted_batch
    host.identity = "replacement"
    client.app.state.comfy_runs._colab._refresh_at = 0
    assert host.idle
    response = client.post(reuse.REUSE, headers=ORIGIN, json=reuse.offer(client)).json()
    assert response["reason"] == "gpu_busy"
    comfy.hold = False
    assert wait_run(client, run_id)["status"] == "failed"
    assert len(comfy.submitted) == 1
