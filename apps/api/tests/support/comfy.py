"""Shared synthetic SSH/ComfyUI server helpers."""

from contextlib import asynccontextmanager

import asyncssh

from novelai_api.comfy.ssh import CommandResult, HttpResult, RemoteError, ScannedHostKey

PROBE_OUTPUT = "\n".join([
    "install_dir=/hy-tmp/comfyui-nai",
    "os=Linux 6.8.0 x86_64",
    "gpu=NVIDIA GeForce RTX 5090, 32607, 575.51",
    "cuda=12.9",
    "python=3.12.3",
    "git=git version 2.43.0",
    "disk_free_kib=104857600",
    "comfyui_installed=1",
    "comfyui_running=1",
    "unexpected line without equals",
])


def host_key() -> str:
    key = asyncssh.generate_private_key("ssh-ed25519")
    return key.export_public_key("openssh").decode().strip()


class FakeSession:
    def __init__(self, connector: "FakeConnector"):
        self.connector = connector

    async def run(self, argv, *, timeout, stdin=None):
        self.connector.commands.append((list(argv), stdin))
        return CommandResult(0, self.connector.probe_output, "")

    async def comfy_http(self, method, path, **_kwargs):
        self.connector.http.append((method, path))
        return HttpResult(200, "application/json", b"{}")


class FakeConnector:
    def __init__(self):
        self.host_keys = {}
        self.sessions = []
        self.commands = []
        self.http = []
        self.probe_output = PROBE_OUTPUT
        self.session_error: RemoteError | None = None

    async def scan_host_key(self, host, port):
        if (host, port) not in self.host_keys:
            raise RemoteError("ssh_unreachable", "SSH host is not reachable", retryable=True)
        public = self.host_keys[(host, port)]
        return ScannedHostKey(public, asyncssh.import_public_key(public).get_fingerprint())

    @asynccontextmanager
    async def session(self, target):
        self.sessions.append(target)
        if self.session_error is not None:
            raise self.session_error
        if self.host_keys.get((target.host, target.port)) != target.host_key:
            raise RemoteError("ssh_host_key_mismatch", "Server host key changed")
        yield FakeSession(self)
