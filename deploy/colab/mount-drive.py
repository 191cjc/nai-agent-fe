"""Process-private adapter for the reviewed Colab CLI drivemount implementation."""

import hashlib
import logging
import os
import re
import resource
import sys
import webbrowser
from pathlib import Path

_SOURCES = {
    "commands/automation.py": "90fe4bec1eede94f3c99ecafefa529fe23445f9fe14e1c427d7c347b9d0e7a0c",
    "common.py": "6baa3b80d7399063ce3264232ad4b3d7890f2a072f33a57ec62b89ef4908d475",
    "runtime.py": "33e3daf0e2ccef3cfa94a1283e631f7da45b4310e91dc55de82e4b3cc9f005d0",
    "auth.py": "7311f7756fbc74a638f8e94e1a11f29694c5756683cf2474136d74efcb6b72a7",
    "utils.py": "f3fcd94519410e1112b4053fb62dc5bcd3d52d9d2047bfe43bd44e068f46ab73",
    "history.py": "eeef9c3849dc84fccde3a478457604c1834a2c98aeaf6717a34ed4eb1c86e3b0",
    "state.py": "6b0260c55329dfe43029162e46168d1bf9b78419f0996458a3530e53050e6fd5",
    "client.py": "6324f232ac51976e134c76b6b10d9a72e9de2ef0a96f7ee3923f27098fd15476",
    "commands/session.py": "9e02c94c1681c336d200f509ccdda88740928e2787d9e15f6b7d35866ffe19a2",
}
_CLI = Path("/var/lib/novelai/colab-cli")
_PACKAGE = _CLI / "lib/python3.12/site-packages/colab_cli"
_PROXY = Path("/var/lib/novelai/colab-bridge/api_socks")


def _check():
    if (not sys.flags.isolated or sys.version_info[:2] != (3, 12)
            or Path(sys.prefix) != _CLI):
        raise RuntimeError
    for name, digest in _SOURCES.items():
        source = _PACKAGE / name
        if not source.is_file() or source.is_symlink() or source.stat().st_size > 262144:
            raise RuntimeError
        if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
            raise RuntimeError


def _environment():
    try:
        with _PROXY.open(encoding="ascii") as stream:
            address = stream.read(64).removesuffix("\n")
    except FileNotFoundError:
        address = "127.0.0.1:1081"
    proxy = re.fullmatch(r"127\.0\.0\.1:([1-9]\d{0,4})", address)
    if not proxy or int(proxy[1]) > 65535:
        raise RuntimeError
    for variable in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"):
        os.environ[variable] = os.environ[variable.lower()] = "socks5h://" + address
    os.environ["PYTHON_KEYRING_BACKEND"] = "keyrings.alt.file.PlaintextKeyring"


def _abort(*args, **kwargs):
    os._exit(1)


def _discard(*args, **kwargs):
    pass


class _Events:
    def __init__(self, consent, reply):
        self.consent = consent
        self.reply = reply
        self.challenged = False
        self.propagated = False
        self.failed = False
        self.completed = False

    def show(self, uri):
        if (self.challenged or not isinstance(uri, str) or len(uri) > 4096
                or not re.fullmatch(r"[!-~]+", uri)):
            _abort()
        self.challenged = True
        self.consent.write(b"consent " + uri.encode("ascii") + b"\n")
        if self.reply.read(1) != b"\n":
            _abort()
        return False

    def log_event(self, session, event, data):
        if session != "nai2" or event == "stdin_request":
            _abort()
        if event == "drive_auth_success":
            self.propagated = True
        elif event == "drive_auth_failed":
            self.failed = True
        elif event == "automation_result":
            self.completed = not any(item.get("output_type") == "error" for item in data["outputs"])


def _mount(events):
    from colab_cli import auth, common, utils
    from colab_cli.commands import automation

    for module, name in ((auth, "auth.py"), (common, "common.py"), (utils, "utils.py"),
                         (automation, "commands/automation.py")):
        if Path(module.__file__) != _PACKAGE / name:
            raise RuntimeError
    state = common.state
    if state._history is not None:
        raise RuntimeError
    state._history = events
    if state.history is not events:
        raise RuntimeError
    state.store.add = _discard
    state.store.remove = _discard
    auth._save_token_to_keyring = auth._remove_legacy_token = _discard
    auth._run_remote_flow = _abort
    automation.open_url_in_browser = utils.open_url_in_browser = _abort
    automation.show_drive_auth_url = events.show
    try:
        automation.drivemount(session="nai2", path="/content/drive")
    except Exception:
        return events.propagated and not events.failed
    return not events.failed and (events.propagated or (not events.challenged and events.completed))


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(sys.maxsize)
    webbrowser.open = webbrowser.open_new = webbrowser.open_new_tab = _abort
    with (os.fdopen(os.dup(1), "wb", buffering=0) as output,
          os.fdopen(os.dup(0), "rb", buffering=0) as reply,
          open(os.devnull, "r+b") as silent):
        for descriptor in (0, 1, 2):
            os.dup2(silent.fileno(), descriptor)
        _check()
        _environment()
        if sys.argv[1:] == ["--check"]:
            output.write(b"compatible\n")
        elif len(sys.argv) == 1 and _mount(_Events(output, reply)):
            output.write(b"ok\n")
        else:
            return 1
    return 0


if __name__ == "__main__":
    try:
        result = main()
    except BaseException:
        result = 1
    sys.exit(result)
