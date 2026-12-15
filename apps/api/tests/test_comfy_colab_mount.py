"""Exercise the isolated mount protocol using only synthetic CLI modules and processes."""

import asyncio
import json
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from urllib.parse import urlencode

import pytest

from novelai_api.comfy import colab_host, colab_mount
from novelai_api.comfy.colab_host import ColabHost, HostError, valid_consent_url

STAGED = Path(__file__).resolve().parents[3] / "deploy/colab"
POLICY = {
    "auth_path": "/o/oauth2/v2/auth",
    "client_id": "123-synthetic.apps.googleusercontent.com",
    "scope": "https://www.googleapis.com/auth/drive",
    "redirect_uri": "https://colab.research.google.com/synthetic/callback",
}


def challenge(**fields):
    query = {"response_type": "code", "state": "private-sentinel", **POLICY, **fields}
    return "https://accounts.google.com" + query.pop("auth_path") + "?" + urlencode(query)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps(POLICY))
    policy.chmod(0o640)
    monkeypatch.setattr(colab_mount, "_POLICY", policy)
    monkeypatch.setattr(colab_mount, "_POLICY_OWNER", os.getuid())
    monkeypatch.setattr(colab_host, "_BRIDGE", tmp_path)
    monkeypatch.setattr(colab_host, "_ENV", {**colab_host._ENV, "HOME": str(tmp_path)})
    monkeypatch.setattr(colab_host, "_CLI", tmp_path / "no-cli")
    return policy


def test_consent_policy_is_optional_but_strict_when_present(isolated, monkeypatch):
    assert colab_mount.optional_consent_policy() == (True, POLICY)
    assert valid_consent_url(challenge())
    isolated.chmod(0o666)
    assert colab_mount.optional_consent_policy() == (False, None)
    assert not valid_consent_url(challenge())
    isolated.chmod(0o600)
    other = isolated.rename(isolated.with_suffix(".other"))
    assert colab_mount.optional_consent_policy() == (True, None)
    assert valid_consent_url(challenge())
    isolated.symlink_to(other)
    assert colab_mount.optional_consent_policy() == (False, None)
    assert not valid_consent_url(challenge())
    monkeypatch.setattr(colab_mount, "_POLICY", other)
    monkeypatch.setattr(colab_mount, "_POLICY_OWNER", os.getuid() + 1)
    assert colab_mount.optional_consent_policy() == (False, None)
    assert not valid_consent_url(challenge())


@pytest.mark.parametrize("policy", [
    "[]", "{}", "not-json", "0" * 2100, '{"scope":"duplicate",' + json.dumps(POLICY)[1:],
    json.dumps({**POLICY, "client_id": "*"}), json.dumps({**POLICY, "state": "sentinel"}),
    json.dumps({**POLICY, "auth_path": "/redirect"}),
    json.dumps({**POLICY, "scope": "https://example.invalid"}),
    json.dumps({**POLICY, "redirect_uri": "https://colab.research.google.com/../next"}),
    json.dumps({**POLICY, "redirect_uri": "https://colab.research.google.com:443/test"}),
    json.dumps({**POLICY, "redirect_uri": "https://colab.research.google.com.evil.invalid/path"}),
    json.dumps({**POLICY, "redirect_uri": "https://colab.research.google.com/x?url=evil"}),
])
def test_invalid_operator_policy_cannot_enable_controller(isolated, policy):
    isolated.write_text(policy)
    assert colab_mount.optional_consent_policy() == (False, None)
    assert colab_mount.consent_policy() is None


@pytest.mark.parametrize("url", [
    None, "", challenge().replace("https://", "http://"), " " + challenge(), challenge() + "#",
    challenge().replace("google.com/", "google.com.evil.invalid/"),
    challenge().replace("google.com/", "google.com:443/"),
    challenge().replace("accounts", "user:pass@accounts"),
    challenge().replace("accounts", "example.invalid\\@accounts"),
    challenge().replace("accounts", "acc\nounts"),
    challenge(auth_path="/o/oauth2/auth"),
    challenge(client_id="123-evil.apps.googleusercontent.com"),
    challenge(scope="https://www.googleapis.com/auth/drive.file"),
    challenge(redirect_uri="https://colab.research.google.com/wrong"),
    challenge(redirect_uri=POLICY["redirect_uri"] + "?continue=https://evil.invalid"),
    challenge(redirect_uri="https://colab.research.google.com@evil.invalid/"),
    challenge(response_type="token"), challenge(state=""), challenge(state="123\n"),
    challenge(state="https://evil.invalid"), challenge(state="%2F%2Fevil.invalid"),
    challenge(state="a" * 4096), challenge() + "&state=duplicate", challenge() + "&%73tate=x",
    challenge() + "&continue=https://evil.invalid", challenge() + "&", challenge() + "%ZZ",
])
def test_consent_rejects_unapproved_challenges(url):
    assert not valid_consent_url(url)


FAKE_CLI = r'''
import importlib.util, logging, os, sys, types
from pathlib import Path

source, case = sys.argv[1:]
spec = importlib.util.spec_from_file_location("adapter", source)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
adapter._check = lambda: None
adapter._PROXY = Path("synthetic-proxy")
adapter._PACKAGE = Path("synthetic-package")
sys.argv = [source]

def leaked(*args, **kwargs):
    Path("leaked").touch()
    raise RuntimeError("private-sentinel")

class State:
    _history = None
    store = types.SimpleNamespace(add=leaked, remove=leaked)

    @property
    def history(self):
        if not self._history:
            leaked()
        return self._history

def module(name, file):
    obj = types.ModuleType(name)
    obj.__file__ = str(adapter._PACKAGE / file)
    sys.modules[name] = obj
    return obj

cli = module("colab_cli", "")
cli.common = module("colab_cli.common", "common.py")
cli.auth = module("colab_cli.auth", "auth.py")
cli.utils = module("colab_cli.utils", "utils.py")
commands = module("colab_cli.commands", "")
automation = commands.automation = module("colab_cli.commands.automation", "commands/automation.py")
cli.common.state = state = State()
automation.show_drive_auth_url = automation.open_url_in_browser = leaked
cli.auth._save_token_to_keyring = cli.auth._remove_legacy_token = leaked
logging.getLogger().addHandler(type("Sink", (logging.Handler,), {"emit": leaked})())
if case == "drift":
    state._history = object()

def mount(session, path):
    assert session == "nai2" and path == "/content/drive"
    assert os.getsid(0) == os.getpid()
    assert not os.isatty(0) and "SECRET_SENTINEL" not in os.environ
    assert os.environ["HTTPS_PROXY"] == "socks5h://127.0.0.1:1081"
    print("private-sentinel", flush=True)
    os.write(2, b"private-sentinel")
    logging.error("private-sentinel")
    state.store.add("private-sentinel")
    cli.auth._save_token_to_keyring("private-sentinel")
    cli.auth._remove_legacy_token()
    if case == "unexpected_input":
        state.history.log_event(session, "stdin_request", {"prompt":"private-sentinel"})
    if case in ("challenge", "twice", "bad", "refused"):
        uri = Path("synthetic-url").read_text()
        automation.show_drive_auth_url(uri)
        state.history.log_event(session, "drive_auth_needed", {"uri":uri})
        Path("confirmed").touch()
        if case == "twice":
            automation.show_drive_auth_url(uri)
    if case == "refused":
        state.history.log_event(session, "drive_auth_failed", {"body":"private-sentinel"})
    elif case in ("challenge", "propagated", "late_error"):
        state.history.log_event(session, "drive_auth_success", {})
    if case in ("late_error", "error"):
        raise RuntimeError("private-sentinel")
    kind = "error" if case in ("propagated", "kernel_error") else "stream"
    outputs = [{"output_type":kind, "text":"private-sentinel"}]
    state.history.log_event(session, "automation_result", {"outputs":outputs})

automation.drivemount = mount
sys.exit(adapter.main())
'''


@pytest.fixture
def synthetic(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_SENTINEL", "private-sentinel")
    original = asyncio.create_subprocess_exec
    children = []

    async def spawn(*args, **kwargs):
        assert args[0] == sys.executable and args[1] == "-IBSu"
        assert kwargs["start_new_session"] and kwargs["stderr"] == asyncio.subprocess.DEVNULL
        assert kwargs["cwd"] == str(tmp_path) and kwargs["limit"] <= 8192
        child = await original(*args, **kwargs)
        child.stdin.write = Mock(wraps=child.stdin.write)
        children.append(child)
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    def prepare(case, program=FAKE_CLI):
        url = challenge() if case != "bad" else challenge(redirect_uri="https://evil.invalid/")
        (tmp_path / "synthetic-url").write_text(url)
        command = (sys.executable, "-IBSu", "-c", program, str(STAGED / "mount-drive.py"), case)
        monkeypatch.setattr(colab_host, "_mount_command", lambda: command)
        return children

    yield prepare
    assert all(child.returncode is not None for child in children)
    assert not (tmp_path / "leaked").exists()


@pytest.mark.parametrize(("case", "expected"), [
    ("normal", True), ("propagated", True), ("late_error", True), ("challenge", True),
    ("error", False), ("kernel_error", False), ("refused", False), ("twice", False),
    ("drift", False), ("unexpected_input", False),
])
@pytest.mark.allow_subprocess
def test_private_mount_helper(synthetic, case, expected, capsys, caplog):
    children = synthetic(case)
    consent = AsyncMock()
    assert asyncio.run(ColabHost().mount_drive(consent)) is expected
    if case in ("challenge", "refused", "twice"):
        consent.assert_awaited_once_with(challenge())
        children[0].stdin.write.assert_called_once_with(b"\n")
    else:
        consent.assert_not_called()
        children[0].stdin.write.assert_not_called()
    assert capsys.readouterr() == ("", "")
    assert "private-sentinel" not in caplog.text


@pytest.mark.parametrize("action", ["confirm", "cancel", "expire", "replace"])
@pytest.mark.allow_subprocess
def test_only_signal_after_confirmation_and_reap(synthetic, tmp_path, action):
    children = synthetic("challenge")

    async def exercise():
        pending, confirmed = asyncio.Event(), asyncio.Event()

        async def consent(url):
            assert url == challenge()
            pending.set()
            await confirmed.wait()
            if action == "expire":
                raise TimeoutError
            if action == "replace":
                raise HostError()

        task = asyncio.create_task(ColabHost().mount_drive(consent))
        await asyncio.wait_for(pending.wait(), timeout=3)
        children[0].stdin.write.assert_not_called()
        assert not (tmp_path / "confirmed").exists()
        if action == "cancel":
            task.cancel()
        else:
            confirmed.set()
        if action == "confirm":
            assert await task
            assert (tmp_path / "confirmed").exists()
        else:
            with pytest.raises({"cancel": asyncio.CancelledError, "expire": TimeoutError,
                                "replace": HostError}[action]):
                await task
            children[0].stdin.write.assert_not_called()
            assert not (tmp_path / "confirmed").exists()
        assert children[0].returncode is not None

    asyncio.run(exercise())


@pytest.mark.parametrize("program", [
    FAKE_CLI, "print('private-sentinel')", "print('ok\\nprivate-sentinel')",
    "print('consent ' + 'x' * 100000)", "import os; os.write(1, b'consent \\xff\\n')",
])
@pytest.mark.allow_subprocess
def test_invalid_streams_never_reach_callback_or_diagnostics(synthetic, program, capsys, caplog):
    children = synthetic("bad", program)
    consent = AsyncMock()
    with pytest.raises(HostError, match="^Colab host operation failed$"):
        asyncio.run(ColabHost().mount_drive(consent))
    consent.assert_not_called()
    children[0].stdin.write.assert_not_called()
    assert capsys.readouterr() == ("", "")
    assert "private-sentinel" not in caplog.text


@pytest.mark.allow_subprocess
def test_deadline_kills_unresponsive_child(synthetic, monkeypatch):
    children = synthetic("stall", "import time; time.sleep(20)")
    monkeypatch.setattr(colab_mount, "_DEADLINE", 0.2)
    with pytest.raises(TimeoutError):
        asyncio.run(ColabHost().mount_drive(AsyncMock()))
    assert children[0].returncode is not None


def test_default_consent_accepts_google_oauth_without_policy(isolated):
    isolated.unlink()
    assert colab_mount.optional_consent_policy() == (True, None)
    assert valid_consent_url(challenge())
    assert valid_consent_url(challenge(auth_path="/o/oauth2/auth"))
    assert valid_consent_url(
        challenge() + "&access_type=offline&prompt=consent&authuser=0&include_granted_scopes=true"
    )
    assert valid_consent_url(
        "https://accounts.google.com/signin/oauth/consent?client_id=123-abc.apps.googleusercontent.com"
        "&redirect_uri=https%3A%2F%2Fcolab.sandbox.google.com%2Fcallback&state=abc"
    )
    assert valid_consent_url(
        "https://accounts.google.com/AccountChooser?"
        + urlencode({"continue": challenge()})
    )


@pytest.mark.parametrize("url", [
    None, "", challenge().replace("https://", "http://"), " " + challenge(), challenge() + "#",
    challenge().replace("google.com/", "google.com.evil.invalid/"),
    challenge().replace("google.com/", "google.com:443/"),
    challenge().replace("accounts", "user:pass@accounts"),
    challenge().replace("accounts", "example.invalid\\@accounts"),
    challenge().replace("accounts", "acc\nounts"),
    "https://accounts.google.com/o/oauth2/v2/auth",
    "https://accounts.google.com/redirect?url=https://evil.invalid",
    "https://accounts.google.com/o/oauth2/../evil?state=1",
    challenge(redirect_uri="https://evil.invalid/callback"),
    challenge(redirect_uri=POLICY["redirect_uri"] + "?continue=https://evil.invalid"),
    challenge(redirect_uri="https://colab.research.google.com@evil.invalid/"),
    "https://accounts.google.com/AccountChooser?authuser=0",
    "https://accounts.google.com/AccountChooser?continue=https%3A%2F%2Fevil.invalid%2Fphish",
    challenge() + "&", challenge() + "%ZZ",
])
def test_default_consent_rejects_untrusted_urls_without_policy(isolated, url):
    isolated.unlink()
    assert not valid_consent_url(url)


@pytest.mark.allow_subprocess
def test_private_mount_helper_works_without_policy_file(isolated, synthetic):
    isolated.unlink()
    children = synthetic("challenge")
    consent = AsyncMock()
    assert asyncio.run(ColabHost().mount_drive(consent)) is True
    consent.assert_awaited_once_with(challenge())
    children[0].stdin.write.assert_called_once_with(b"\n")
