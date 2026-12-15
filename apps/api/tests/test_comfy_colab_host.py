"""Synthetic CLI output and local file fixtures only. No real host operations."""

import asyncio
import base64
import hashlib
import http.client
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, call

import pytest

from novelai_api.comfy import colab_host
from novelai_api.comfy.colab_host import ColabHost, HostError, HostUnavailable

CLI = "/var/lib/novelai/colab-cli/colab.sh"
EMPTY = b"[colab] No active sessions found on server.\n"
SESSION = b"[nai2] endpoint | Hardware: A100 | Shape: Standard | Variant: GPU\n"
PRUNED = b"[colab] Pruned 1 stale local session(s).\n"
STAGED = Path(__file__).resolve().parents[3] / "deploy/colab"
SYNTHETIC_PIN = b"ssh-ed25519 " + base64.b64encode(
    b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes(range(32))
)


@pytest.fixture(autouse=True)
def execute(monkeypatch, tmp_path):
    command = AsyncMock(side_effect=AssertionError("unexpected subprocess"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", command)
    monkeypatch.setattr(asyncio, "open_connection", AsyncMock(side_effect=AssertionError))
    monkeypatch.setattr(colab_host, "_BRIDGE", tmp_path)
    return command


def reply(execute, code, output):
    process = Mock(returncode=code, wait=AsyncMock(return_value=code), communicate=AsyncMock())
    process.stdout.read = AsyncMock(side_effect=[output, b""])
    execute.side_effect = None
    execute.return_value = process
    return process


@pytest.mark.parametrize(("code", "output", "expected"), [
    (0, b"active\n", True), (0, b"activating", True), (0, b"deactivating", True),
    (0, b"failed", False), (0, b"inactive", False), (4, b"inactive", False),
    (1, b"Unit novelai-grab-nai2.service could not be found.", False),
])
def test_external_grab(execute, code, output, expected):
    reply(execute, code, output)
    assert asyncio.run(ColabHost().external_grab()) is expected
    execute.assert_awaited_once()
    assert execute.call_args.args == (
        "/usr/bin/systemctl", "show", "novelai-grab-nai2.service", "--property=ActiveState",
        "--value",
    )


@pytest.mark.parametrize(("code", "output"), [
    (1, b"inactive"), (4, b"access denied"), (0, b"unknown"), (0, b""),
])
def test_bridge_state_fails_closed(execute, code, output):
    reply(execute, code, output)
    with pytest.raises(HostError, match="^Colab host operation failed$"):
        asyncio.run(ColabHost().bridge_active())
    assert execute.call_args.args[2] == "novelai-colab-bridge@nai2.service"


@pytest.mark.parametrize("state", [b"activating", b"deactivating", b"reloading"])
def test_transitional_bridge_is_occupied_but_not_ready(execute, state):
    reply(execute, 0, state)
    assert asyncio.run(ColabHost().bridge_active())
    reply(execute, 0, state)
    assert not asyncio.run(ColabHost().bridge_active(stable=True))


@pytest.mark.parametrize("reverse", [True, False])
def test_bridge_identity_is_one_active_invocation(execute, reverse):
    invocation = b"af12" * 8
    properties = [b"ActiveState=active", b"InvocationID=" + invocation]
    reply(execute, 0, b"\n".join(properties[::-1] if reverse else properties) + b"\n")
    assert asyncio.run(ColabHost().bridge_id()) == invocation.decode()
    assert execute.call_args.args == (
        "/usr/bin/systemctl", "show", "novelai-colab-bridge@nai2.service",
        "--property=ActiveState", "--property=InvocationID",
    )


@pytest.mark.parametrize("output", [
    b"", b"ActiveState=active", b"InvocationID=" + b"a" * 32,
    b"ActiveState=activating\nInvocationID=" + b"a" * 32,
    b"ActiveState=active\nInvocationID=" + b"0" * 32,
    b"ActiveState=active\nInvocationID=" + b"a" * 31,
    b"ActiveState=active\nInvocationID=" + b"a" * 32 + b"\nActiveState=active",
    b"ActiveState=active\nInvocationID=" + b"a" * 32 + b"\nInvocationID=" + b"b" * 32,
])
def test_bridge_identity_rejects_ambiguity(execute, output):
    reply(execute, 0, output)
    with pytest.raises(HostError):
        asyncio.run(ColabHost().bridge_id())


def test_external_bridge_identity_only_observes_the_fixed_running_service(execute):
    invocation = b"af12" * 8
    reply(execute, 0, b"SubState=running\nInvocationID=" + invocation + b"\nActiveState=active\n")
    assert asyncio.run(ColabHost().external_bridge_id()) == invocation.decode()
    execute.assert_awaited_once()
    assert execute.call_args.args == (
        "/usr/bin/systemctl", "show", "novelai-grab-nai2.service",
        "--property=ActiveState", "--property=InvocationID", "--property=SubState",
    )


@pytest.mark.parametrize(("code", "states", "invocation"), [
    (1, b"ActiveState=active\nSubState=running", b"a" * 32),
    (4, b"", b""),
    (0, b"ActiveState=active", b"a" * 32),
    (0, b"ActiveState=inactive\nSubState=dead", b"a" * 32),
    (0, b"ActiveState=activating\nSubState=running", b"a" * 32),
    (0, b"ActiveState=active\nSubState=exited", b"a" * 32),
    (0, b"ActiveState=active\nSubState=running\nSubState=running", b"a" * 32),
    (0, b"ActiveState=active\nSubState=running", b"0" * 32),
    (0, b"ActiveState=active\nSubState=running", b"A" * 32),
    (0, b"ActiveState=active\nSubState=running", b"a" * 31),
    (0, b"ActiveState=active\nSubState=running", b"a" * 32 + b"\nprivate-sentinel"),
])
def test_external_bridge_identity_fails_closed(execute, code, states, invocation):
    reply(execute, code, states + b"\nInvocationID=" + invocation + b"\n")
    with pytest.raises(HostError, match="^Colab host operation failed$"):
        asyncio.run(ColabHost().external_bridge_id())
    execute.assert_awaited_once()


def test_assignment_distinguishes_same_model_replacement_privately(execute, capsys):
    host = ColabHost()

    def assignment(line):
        reply(execute, 0, line)
        return asyncio.run(host.assignment())

    gpu, identity = assignment(SESSION)
    assert gpu == "A100"
    assert re.fullmatch("[0-9a-f]{64}", identity)
    assert identity != hashlib.sha256(b"endpoint").hexdigest()
    assert assignment(PRUNED + SESSION) == (gpu, identity)
    assert assignment(SESSION.replace(b"endpoint", b"replacement"))[1] != identity
    assert assignment(SESSION + SESSION) == "conflict"
    assert assignment(EMPTY) == "empty"
    with pytest.raises(HostError):
        assignment(SESSION.replace(b"endpoint", b"private\x00endpoint"))
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(("output", "expected"), [
    (EMPTY, "empty"), (PRUNED + EMPTY, "empty"), (SESSION, "A100"),
    (PRUNED + SESSION.replace(b"A100", b"H100").replace(b"Standard", b"High-RAM"), "H100"),
    (SESSION.replace(b"A100", b"L4"), "L4"),
    (SESSION.replace(b"nai2", b"?"), "conflict"), (SESSION.replace(b"nai2", b"nai20"), "conflict"),
    (SESSION.replace(b"A100", b"T4"), "conflict"), (SESSION.replace(b"A100", b"A1000"), "conflict"),
    (SESSION + SESSION, "conflict"), (SESSION + SESSION.replace(b"nai2", b"other"), "conflict"),
])
def test_session_recognizes_only_the_pinned_assignment(execute, output, expected):
    reply(execute, 0, output)
    assert asyncio.run(ColabHost().session()) == expected
    assert execute.call_args.args == (CLI, "sessions")


@pytest.mark.parametrize(("code", "output"), [
    (1, EMPTY), (0, b""), (0, PRUNED), (0, b"private auth error\n" + EMPTY), (0, EMPTY + SESSION),
    (0, SESSION.replace(b"GPU", b"TPU")), (0, SESSION + b"unexpected"), (0, b"[nai2] partial"),
])
def test_session_never_infers_empty_from_uncertain_output(execute, code, output, capsys):
    reply(execute, code, output)
    with pytest.raises(HostError, match="^Colab host operation failed$"):
        asyncio.run(ColabHost().session())
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(("code", "output", "expected"), [
    (0, b"[colab] Session READY.", "accepted"),
    (1, b"[colab] Backend returned HTTP 502 while allocating H100.", "capacity"),
    (1, b"[colab] Backend returned HTTP 503 while allocating H100.", "capacity"),
    (1, b"[colab] Backend returned HTTP 504 while allocating H100.", "capacity"),
    (1, b"HTTP 504 Gateway Timeout", "capacity"),
    (1, b"[colab] Allocation request for H100 timed out.", "timeout"),
    (1, b"requests.exceptions.ReadTimeout", "timeout"),
    (1, b"private server error HTTP 403", "allocation_failed"),
    (1, b"private account 503", "allocation_failed"),
])
def test_single_allocation_with_clean_environment(execute, monkeypatch, code, output, expected):
    monkeypatch.setenv("NAI_CODEX_API_KEY", "sentinel")
    monkeypatch.setenv("HTTPS_PROXY", "sentinel")
    monkeypatch.setenv("COLAB_CLI_ASSIGN_RETRIES", "25")
    reply(execute, code, output)
    assert asyncio.run(ColabHost().allocate("H100")) == expected
    execute.assert_awaited_once()
    assert execute.call_args.args == (CLI, "new", "-s", "nai2", "--gpu", "H100")
    assert execute.call_args.kwargs == {
        "env": {
            "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/var/lib/novelai",
            "SHELL": "/bin/sh", "LC_ALL": "C.UTF-8", "COLAB_CLI_ASSIGN_RETRIES": "0",
            "NO_PROXY": ".colab.dev", "no_proxy": ".colab.dev",
        },
        "stdin": asyncio.subprocess.DEVNULL, "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.STDOUT,
    }


@pytest.mark.parametrize("gpu", ["T4", "a100", "A100 --high-mem", "H100\n", None])
def test_reject_unapproved_devices_before_spawning(execute, gpu):
    with pytest.raises(HostError):
        asyncio.run(ColabHost().allocate(gpu))
    execute.assert_not_called()


def test_spawn_error_is_redacted(execute):
    execute.side_effect = PermissionError("private credentials")
    with pytest.raises(HostError, match="^Colab host operation failed$") as failure:
        asyncio.run(ColabHost().session())
    assert failure.value.__suppress_context__


def test_oversize_output_is_not_treated_as_a_complete_response(execute):
    process = reply(execute, None, EMPTY + b" " * 65536)
    with pytest.raises(HostError):
        asyncio.run(ColabHost().session())
    process.kill.assert_called_once()
    process.communicate.assert_awaited_once()


@pytest.mark.parametrize("cancel", [True, False])
def test_kill_and_reap_on_cancellation_or_timeout(execute, monkeypatch, cancel):
    process = reply(execute, None, b"")
    started = asyncio.Event()

    async def block(_size):
        started.set()
        await asyncio.Event().wait()

    async def run():
        task = asyncio.create_task(ColabHost().allocate("A100"))
        await started.wait()
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            assert await task == "timeout"

    process.stdout.read.side_effect = block
    timeout = asyncio.timeout
    monkeypatch.setattr(asyncio, "timeout", lambda seconds: timeout(1 if cancel else 0))
    asyncio.run(run())
    process.kill.assert_called_once()
    process.communicate.assert_awaited_once()


def test_port_only_probes_fixed_loopback_and_closes(monkeypatch):
    writer = Mock(wait_closed=AsyncMock())
    connect = AsyncMock(return_value=(None, writer))
    monkeypatch.setattr(asyncio, "open_connection", connect)
    assert asyncio.run(ColabHost().port_open()) is True
    connect.assert_awaited_once_with("127.0.0.1", 2302)
    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()
    connect.side_effect = ConnectionRefusedError()
    assert asyncio.run(ColabHost().port_open()) is False
    connect.side_effect = PermissionError()
    with pytest.raises(HostError):
        asyncio.run(ColabHost().port_open())


def test_controller_requires_path_unit_port_and_files(monkeypatch, tmp_path, execute):
    cli = tmp_path / "colab.sh"
    identity = tmp_path / "identity"
    bridge = tmp_path / "bridge.sh"
    port = tmp_path / "nai2.port"
    monkeypatch.setattr(colab_host, "_CLI", cli)
    monkeypatch.setattr(colab_host, "_IDENTITY", identity)
    monkeypatch.setattr(colab_host, "optional_consent_policy", lambda: (False, None))
    for path in (identity, cli, tmp_path / "host_ed25519.pub"):
        path.touch(mode=0o700)
    port.write_text("2302\n")

    def ready(code=0, output=b"active\n"):
        active = reply(execute, code, output)
        check = reply(execute, 0, b"compatible\n")
        execute.side_effect = [active, check]
        return asyncio.run(ColabHost().controller_ready())

    bridge.touch(mode=0o700)
    assert not ready()
    for name in ("bridge.sh", "remote-setup.sh", "mount-drive.py"):
        shutil.copyfile(STAGED / name, tmp_path / name)
    bridge.chmod(0o700)
    assert not ready()
    monkeypatch.setattr(colab_host, "optional_consent_policy", lambda: (True, None))
    assert ready()
    monkeypatch.setattr(colab_host, "optional_consent_policy", lambda: (True, {"verified": True}))
    assert ready()
    assert execute.call_args_list[-2].args == (
        "/usr/bin/systemctl", "is-active", "novelai-colab-nai2.path",
    )
    assert execute.call_args.args[-2:] == (str(tmp_path / "mount-drive.py"), "--check")
    for name in ("bridge.sh", "remote-setup.sh", "mount-drive.py"):
        (tmp_path / name).write_text("old or modified host script")
        assert not ready()
        shutil.copyfile(STAGED / name, tmp_path / name)
    execute.side_effect = [reply(execute, 0, b"active\n"), reply(execute, 1, b"incompatible")]
    assert not asyncio.run(ColabHost().controller_ready())
    assert not ready(3, b"inactive")
    port.write_text("2301\n")
    assert not ready()
    port.rename(tmp_path / "other")
    (tmp_path / "other").write_text("2302")
    port.symlink_to(tmp_path / "other")
    assert not ready()
    port.unlink()
    (tmp_path / "other").rename(port)
    assert ready()
    cli.chmod(0o600)
    assert not ready()
    cli.chmod(0o700)
    bridge.unlink()
    assert not ready()


def test_request_only_writes_and_closes_fixed_private_trigger(tmp_path, execute):
    request = tmp_path / "nai2.request"
    for _ in range(2):
        asyncio.run(ColabHost().request_bridge())
        assert request.read_bytes() == b"1\n"
        assert request.stat().st_mode & 0o777 == 0o600
        request.write_bytes(b"xx")
    assert list(tmp_path.iterdir()) == [request]
    execute.assert_not_called()


@pytest.mark.parametrize(("name", "operation"), [
    ("nai2.request", ColabHost.request_bridge), ("host_ed25519.pub", ColabHost.bridge_host_key),
])
@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo"])
def test_bridge_rejects_unsafe_files(name, operation, kind, tmp_path, execute):
    path = tmp_path / name
    other = tmp_path / "other"
    other.write_bytes(SYNTHETIC_PIN)
    if kind == "symlink":
        path.symlink_to(other)
    elif kind == "hardlink":
        path.hardlink_to(other)
    else:
        os.mkfifo(path)
    with pytest.raises(HostError):
        asyncio.run(operation(ColabHost()))
    assert other.read_bytes() == SYNTHETIC_PIN
    execute.assert_not_called()


def test_bridge_host_key_is_canonical_private_and_read_only(tmp_path, execute, capsys, caplog):
    pin_file = tmp_path / "host_ed25519.pub"
    for content in (SYNTHETIC_PIN, SYNTHETIC_PIN.replace(b" ", b"\t") + b" private-sentinel\n"):
        pin_file.write_bytes(content)
        assert asyncio.run(ColabHost().bridge_host_key()) == SYNTHETIC_PIN.decode()
        assert pin_file.read_bytes() == content
    assert list(tmp_path.iterdir()) == [pin_file]
    execute.assert_not_called()
    assert capsys.readouterr() == ("", "")
    assert not caplog.records


@pytest.mark.parametrize("content", [
    None, b"", b"ssh-ed25519 private-sentinel", b"ssh-ed25519 " + b"a" * 68,
    SYNTHETIC_PIN.replace(b"ssh-ed25519", b"ssh-rsa"), SYNTHETIC_PIN + b"!",
    SYNTHETIC_PIN + b"\n" + SYNTHETIC_PIN, SYNTHETIC_PIN + b"\x00private-sentinel",
    SYNTHETIC_PIN + b" " * 4096,
])
def test_bridge_host_key_rejects_missing_invalid_or_ambiguous_files(
    content, tmp_path, execute, capsys, caplog,
):
    if content is not None:
        (tmp_path / "host_ed25519.pub").write_bytes(content)
    with pytest.raises(HostError, match="^Colab host operation failed$"):
        asyncio.run(ColabHost().bridge_host_key())
    execute.assert_not_called()
    assert capsys.readouterr() == ("", "")
    assert not caplog.records


@pytest.mark.parametrize(("code", "output", "expected"), [
    (0, b"NVIDIA A100-SXM4-40GB, 40507 MiB\n", "A100"),
    (0, b"NVIDIA H100 80GB HBM3, 81559 MiB\n", "H100"),
    (0, b"NVIDIA L4, 23034 MiB\n", "L4"),
    (0, b"Tesla T4, 15360 MiB\n", "mismatch"),
    (0, b"NVIDIA A1000, 8192 MiB\n", "mismatch"),
    (0, b"NVIDIA A100, 40507 MiB\nNVIDIA H100, 81559 MiB\n", "mismatch"),
    (0, b"private banner with H100", "mismatch"),
    (127, b"nvidia-smi not found", "mismatch"),
    (255, b"private SSH failure", None),
])
def test_probe_only_uses_pinned_ssh_and_exact_device_query(execute, code, output, expected):
    reply(execute, code, output)
    assert asyncio.run(ColabHost().probe()) == expected
    assert execute.call_args.args == (
        "/usr/bin/ssh", "-F", "/dev/null", "-p", "2302",
        "-i", "/var/lib/novelai/.ssh/colab_ed25519",
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=5",
        "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=/dev/null",
        "-o", "GlobalKnownHostsFile=/dev/null", "-o", "UpdateHostKeys=no", "-o", "LogLevel=ERROR",
        "-o", r"KnownHostsCommand=/usr/bin/awk -v host=%H {print\ host,$1,$2} "
              "/var/lib/novelai/colab-bridge/host_ed25519.pub",
        "root@127.0.0.1", "nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader",
    )


def test_probe_timeout_is_unavailable(execute):
    execute.side_effect = TimeoutError()
    assert asyncio.run(ColabHost().probe()) is None


@pytest.mark.parametrize(("output", "idle"), [(b"", True), (b"1", False), (b"12\n34\n", False)])
def test_gpu_idle_only_checks_compute_pids_over_pinned_ssh(execute, output, idle):
    reply(execute, 0, output)
    assert asyncio.run(ColabHost().gpu_idle()) is idle
    execute.assert_awaited_once()
    assert execute.call_args.args == (
        *colab_host._SSH, "nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits",
    )


@pytest.mark.parametrize(("code", "output"), [
    (255, b""), (1, b"12\n"), (0, b"\n"), (0, b" "), (0, b"0\n"), (0, b"-1\n"),
    (0, b"12\n\n"), (0, b"12,34\n"), (0, b"12\r34"), (0, b"12\nprivate-sentinel"),
    (0, b"No running processes found\n"), (0, b"[N/A]\n"), (0, b"\xff\n"),
])
def test_gpu_idle_rejects_uncertain_results(execute, code, output):
    reply(execute, code, output)
    with pytest.raises(HostError, match="^Colab host operation failed$"):
        asyncio.run(ColabHost().gpu_idle())


@pytest.mark.parametrize("operation", [ColabHost.external_bridge_id, ColabHost.gpu_idle])
def test_external_observation_timeout_is_not_readiness(execute, operation):
    execute.side_effect = TimeoutError()
    with pytest.raises(HostError):
        asyncio.run(operation(ColabHost()))
    execute.assert_awaited_once()


@pytest.mark.parametrize("directory", [
    "", " ", "/", ".", "relative", "/dir/", "/dir/.", "/dir/../root", "/dir//other",
    "/bad\n", "/two words", "/$(false)", "/dir;false", "/" + "a" * 200, 12,
    "/content/drive", "/content/drive/MyDrive", "/proc/self", "/dev/fd", "/sys",
])
def test_only_idle_comfy_rejects_unsafe_saved_paths_before_ssh(execute, directory):
    assert not asyncio.run(ColabHost().only_idle_comfy(directory))
    execute.assert_not_called()


@pytest.mark.parametrize(("directory", "code", "output", "expected"), [
    (None, 0, b"", True), ("/custom/dir", 0, b"", True), (None, 1, b"", False),
    (None, 255, b"private-sentinel", False), (None, 0, b"unexpected", False),
    (None, None, b"", False),
])
def test_only_idle_comfy_uses_pinned_ssh(execute, directory, code, output, expected, capsys):
    if code is None:
        execute.side_effect = TimeoutError()
    else:
        reply(execute, code, output)
    assert asyncio.run(ColabHost().only_idle_comfy(directory)) is expected
    execute.assert_awaited_once()
    *transport, command = execute.call_args.args
    assert tuple(transport) == colab_host._SSH
    assert shlex.split(command) == [
        "/usr/bin/python3", "-IBS", "-c", colab_host._IDLE_COMFY_CHECK, directory or "",
    ]
    assert capsys.readouterr() == ("", "")


@pytest.fixture
def idle_comfy(tmp_path, monkeypatch, capsys, caplog):
    directory = tmp_path / "comfyui-nai"
    (directory / "ComfyUI").mkdir(parents=True)
    marker = directory / "comfyui.pid"
    marker.write_bytes(b"4321\n")
    python = directory / "venv/bin/python"
    python.parent.mkdir(parents=True)
    interpreter = tmp_path / "python3"
    interpreter.touch()
    python.symlink_to(interpreter)
    proc = tmp_path / "proc"
    process = proc / "4321"
    (process / "fd").mkdir(parents=True)
    (process / "cwd").symlink_to(directory / "ComfyUI")
    (process / "exe").symlink_to(interpreter)
    (process / "fd/5").symlink_to("socket:[456]")
    command = process / "cmdline"
    args = [str(python), "main.py", "--listen", "127.0.0.1", "--port", "8188",
            "--disable-auto-launch", ""]
    command.write_bytes("\0".join(args).encode())
    tcp = proc / "net/tcp"
    tcp.parent.mkdir()
    tcp.write_bytes(
        b"  sl  local_address rem_address   st tx_queue rx_queue tr tm->when "
        b"retrnsmt uid timeout inode\n"
        b"  0: 0100007F:1FFC 00000000:0000 0A 00000000:00000000 00:00000000 00000000 0 0 456\n"
    )
    gpu = Mock(return_value=Mock(stdout=b"4321\n", stderr=b""))
    monkeypatch.setattr(subprocess, "run", gpu)
    client = MagicMock()
    monkeypatch.setattr(http.client, "HTTPConnection", client)
    response = client.return_value.getresponse.return_value.__enter__.return_value
    response.status = 200
    response.read.return_value = b'{"exec_info":{"queue_remaining":0}}'
    response.length = len(response.read.return_value)
    monkeypatch.setenv("HOME", str(tmp_path))

    def check(saved=str(directory), hy_tmp=None):
        roots = {"/proc": proc, "/hy-tmp": hy_tmp or tmp_path / "absent"}
        paths = SimpleNamespace(Path=lambda name: roots.get(name, Path(name)))
        with monkeypatch.context() as patch:
            patch.setitem(sys.modules, "pathlib", paths)
            patch.setattr(sys, "argv", ["-c", saved])
            try:
                exec(colab_host._IDLE_COMFY_CHECK, {})
            except SystemExit as error:
                assert error.code == 1
                return False
        return True

    yield SimpleNamespace(check=check, directory=directory, marker=marker, command=command,
                          process=process, tcp=tcp, gpu=gpu, client=client, response=response)
    assert capsys.readouterr() == ("", "")
    assert not caplog.records


@pytest.mark.parametrize("dynamic", [True, False])
def test_idle_comfy_verifies_both_start_variants_and_reads_only_count(idle_comfy, dynamic):
    probe = idle_comfy
    if dynamic:
        probe.command.write_bytes(probe.command.read_bytes() + b"--disable-dynamic-vram\0")
    assert probe.check()
    assert probe.gpu.call_args_list == [call(
        ["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits"],
        capture_output=True, timeout=3, check=True,
    )] * 2
    probe.client.assert_called_once_with("127.0.0.1", 8188, timeout=2)
    probe.client.return_value.request.assert_called_once_with("GET", "/prompt")
    probe.response.read.assert_called_once_with(1025)
    probe.client.return_value.close.assert_called_once_with()


def test_idle_comfy_default_matches_probe_without_searching_other_directories(idle_comfy, tmp_path):
    assert idle_comfy.check(saved="")
    assert not idle_comfy.check(saved="", hy_tmp=idle_comfy.directory)
    assert idle_comfy.check(saved="", hy_tmp=tmp_path)
    assert not idle_comfy.check(saved=str(tmp_path / "another"))


@pytest.mark.parametrize("output", [b"", b"888\n", b"4321\n888\n", b"4321\n4321\n",
                                    b"4321\n\n", b"4321\r\n", b"private-sentinel"])
def test_idle_comfy_requires_one_exact_compute_pid(idle_comfy, output):
    idle_comfy.gpu.return_value.stdout = output
    assert not idle_comfy.check()
    idle_comfy.client.assert_not_called()


@pytest.mark.parametrize("problem", [
    "missing", "symlink", "hardlink", "fifo", "two-pids", "cwd", "exe", "fd", "directory-link",
])
def test_idle_comfy_requires_own_marker_process_and_socket(idle_comfy, tmp_path, problem):
    probe = idle_comfy
    directory = probe.directory
    if problem == "missing":
        probe.marker.unlink()
    elif problem == "symlink":
        target = probe.marker.rename(tmp_path / "other")
        probe.marker.symlink_to(target)
    elif problem == "hardlink":
        (tmp_path / "other").hardlink_to(probe.marker)
    elif problem == "fifo":
        probe.marker.unlink()
        os.mkfifo(probe.marker)
    elif problem == "two-pids":
        probe.marker.write_bytes(b"4321\n4321\n")
    elif problem == "directory-link":
        directory = tmp_path / "link"
        directory.symlink_to(probe.directory)
    else:
        link = probe.process / ("fd/5" if problem == "fd" else problem)
        link.unlink()
        link.symlink_to("socket:[789]" if problem == "fd" else tmp_path)
    assert not probe.check(saved=str(directory))
    probe.client.assert_not_called()


@pytest.mark.parametrize(("field", "old", "new"), [
    ("command", b"venv", b"other"), ("command", b"main.py", b"other/main.py"),
    ("command", b"127.0.0.1", b"0.0.0.0"), ("command", b"8188", b"8189"),
    ("command", b"--disable-auto-launch", b"--disable-auto-launch\0--extra"),
    ("tcp", b"0100007F", b"00000000"), ("tcp", b"1FFC", b"1FFD"),
    ("tcp", b"0A", b"01"), ("tcp", b"456", b"0"), ("tcp", b"456", b"private-sentinel"),
])
def test_idle_comfy_rejects_foreign_process_or_listener(idle_comfy, field, old, new):
    path = getattr(idle_comfy, field)
    path.write_bytes(path.read_bytes().replace(old, new))
    assert not idle_comfy.check()
    idle_comfy.client.assert_not_called()


def test_idle_comfy_rejects_ambiguous_listener(idle_comfy):
    table = idle_comfy.tcp.read_bytes()
    idle_comfy.tcp.write_bytes(table + table.splitlines(keepends=True)[1])
    assert not idle_comfy.check()
    idle_comfy.client.assert_not_called()


@pytest.mark.parametrize("body", [
    b"", b"private-sentinel", b"{}", b'{"exec_info":{}}', b'{"exec_info":{"queue_remaining":1}}',
    b'{"exec_info":{"queue_remaining":false}}', b'{"exec_info":{"queue_remaining":"0"}}',
    b'{"exec_info":{"queue_remaining":0.0}}', b'{"exec_info":{"queue_remaining":-1}}',
    b'{"exec_info":{"queue_remaining":1,"queue_remaining":0}}',
    b'{"exec_info":{"queue_remaining":0}}' + b" " * 1024,
])
def test_idle_comfy_rejects_busy_and_invalid_queue_counts(idle_comfy, body):
    idle_comfy.response.read.return_value = body
    idle_comfy.response.length = len(body)
    assert not idle_comfy.check()


@pytest.mark.parametrize("problem", ["redirect", "timeout", "truncated", "gpu-changed"])
def test_idle_comfy_fails_closed_on_http_error_or_resumed_compute(idle_comfy, problem):
    if problem == "redirect":
        idle_comfy.response.status = 302
    elif problem == "timeout":
        idle_comfy.response.read.side_effect = TimeoutError("private-sentinel")
    elif problem == "truncated":
        idle_comfy.response.length += 1
    else:
        resumed = Mock(stdout=b"4321\n789\n", stderr=b"")
        idle_comfy.gpu.side_effect = [idle_comfy.gpu.return_value, resumed]
    assert not idle_comfy.check()
    idle_comfy.client.return_value.request.assert_called_once_with("GET", "/prompt")


@pytest.mark.parametrize(("code", "mounted"), [(0, True), (10, False)])
def test_drive_probe_checks_only_fixed_mount_and_directory(execute, code, mounted):
    reply(execute, code, b"")
    assert asyncio.run(ColabHost().drive_mounted()) is mounted
    *transport, command = execute.call_args.args
    assert tuple(transport) == colab_host._SSH
    assert "mountpoint -q /content/drive" in command
    assert "/content/drive/MyDrive/nai-colab/loras" in command
    assert "listdir" not in command and "scandir" not in command


@pytest.mark.parametrize("timeout", [True, False])
def test_drive_probe_distinguishes_inconclusive_ssh_transport(execute, timeout, capsys):
    if timeout:
        execute.side_effect = TimeoutError()
    else:
        reply(execute, 255, b"private ssh error")
    with pytest.raises(HostUnavailable, match="^Colab host operation failed$"):
        asyncio.run(ColabHost().drive_mounted())
    execute.assert_awaited_once()
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(("code", "output"), [
    (1, b""), (127, b""), (0, b"unexpected"), (10, b"private"),
])
def test_drive_probe_never_turns_errors_into_mount_attempts(execute, code, output):
    reply(execute, code, output)
    with pytest.raises(HostError, match="^Colab host operation failed$") as failure:
        asyncio.run(ColabHost().drive_mounted())
    assert failure.type is HostError


@pytest.mark.parametrize(("mountpoint", "readable", "expected"), [
    (0, True, 0), (0, False, 1), (1, True, 1), (32, True, 10), (127, True, 1),
])
def test_drive_probe_exit_contract(monkeypatch, tmp_path, mountpoint, readable, expected):
    program = shlex.split(colab_host._DRIVE_CHECK)[-1]
    directory = tmp_path.stat()
    check = Mock(return_value=Mock(returncode=mountpoint))
    access = Mock(return_value=readable)
    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", Mock(return_value=directory))
        patch.setattr(os, "access", access)
        patch.setattr(subprocess, "run", check)
        try:
            exec(program, {})
            result = 0
        except SystemExit as error:
            result = error.code
    assert result == expected
    check.assert_called_once_with(["/usr/bin/mountpoint", "-q", "/content/drive"], timeout=4)
    if mountpoint == 0:
        access.assert_called_once_with("/content/drive/MyDrive/nai-colab/loras", os.R_OK | os.X_OK)
    else:
        access.assert_not_called()


@pytest.mark.parametrize(("sessions", "accepted"), [
    (SESSION, True), (PRUNED + SESSION.replace(b"A100", b"H100"), True),
    (SESSION.replace(b"A100", b"L4"), True), (EMPTY, False),
    (SESSION + SESSION, False), (SESSION.replace(b"nai2", b"other"), False),
    (SESSION.replace(b"A100", b"T4"), False), (b"private-sentinel", False),
])
@pytest.mark.allow_subprocess
def test_ssh_only_staging_accepts_only_one_supported_session(tmp_path, sessions, accepted):
    bridge = (STAGED / "bridge.sh").read_text()
    remote = (STAGED / "remote-setup.sh").read_text()
    for forbidden in ("rclone", "manifest", "prefetch", "git clone", "safetensors"):
        assert forbidden not in (bridge + remote).lower()
    assert "127.0.0.1:2302:127.0.0.1:2223" in bridge
    assert "ListenAddress 127.0.0.1" in remote
    assert "HostKey /root/.nai-bridge/host_ed25519" in remote
    validation = bridge[bridge.index("if [[ $sessions"):bridge.index("unset sessions")]
    result = subprocess.run(
        ["/bin/bash", "--noprofile", "--norc", "-c", validation + "printf accepted"],
        env={"sessions": sessions.decode().rstrip("\n"), "PATH": str(tmp_path)},
        cwd=tmp_path, capture_output=True, timeout=2, check=True,
    )
    assert result.stdout == (b"accepted" if accepted else b"")
    assert result.stderr == b""


@pytest.mark.parametrize(("code", "output", "expected"), [
    (0, b"200", True), (0, b"302", False), (0, b"200\nprivate", False), (255, b"200", False),
    (7, b"000", False), (0, b"500", False),
])
def test_comfy_health_is_pinned_status_only(execute, code, output, expected):
    reply(execute, code, output)
    assert asyncio.run(ColabHost().comfy_ready()) is expected
    *transport, command = execute.call_args.args
    assert tuple(transport) == colab_host._SSH
    assert "http://127.0.0.1:8188/system_stats" in command
    assert "--output /dev/null" in command and "--max-time" in command
    assert "--noproxy" in command and "--location" not in command


def test_allocate_supports_l4(execute):
    execute.return_value = reply(execute, 0, b"[colab] Session nai2 created.\n")
    assert asyncio.run(ColabHost().allocate("L4")) == "accepted"
    assert execute.call_args.args == (CLI, "new", "-s", "nai2", "--gpu", "L4")


@pytest.mark.allow_subprocess
def test_bridge_script_accepts_every_approved_gpu_and_matches_pin(tmp_path):
    bridge_bytes = (STAGED / "bridge.sh").read_bytes()
    assert hashlib.sha256(bridge_bytes).hexdigest() == colab_host._STAGED["bridge.sh"]
    bridge = bridge_bytes.decode("utf-8")
    validation = bridge[bridge.index("if [[ $sessions"):bridge.index("unset sessions")]
    for gpu in colab_host._GPU_BYTES:
        line = SESSION.replace(b"A100", gpu).decode().rstrip("\n")
        result = subprocess.run(
            ["/bin/bash", "--noprofile", "--norc", "-c", validation + "printf accepted"],
            env={"sessions": line, "PATH": str(tmp_path)},
            cwd=tmp_path, capture_output=True, timeout=2, check=True,
        )
        assert result.stdout == b"accepted", f"bridge.sh rejected approved GPU {gpu!r}"
