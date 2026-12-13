"""One-line connect: paste an ``ssh`` command, get a provisioned, running ComfyUI.

The command string is never executed. A strict shlex-based parser extracts only
``-p`` and ``user@host`` (``-i``/``-o`` values are ignored); every other token is
rejected. Host and user are then validated like manually entered servers.
"""

from __future__ import annotations

import asyncio
import shlex
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .colab import ColabService, is_colab_target, is_pinned_bridge
from .keys import KeyStore
from .loras import LoraLibrary
from .presets import CharacterPresetStore
from .profiles import ANIMA_CN_IMAGE, ANIMA_IMAGE, CUSTOM_IMAGE, CUSTOM_IMAGE_DIR
from .provision import ComfyProvisionJobView, ProvisionService
from .scene import DEFAULT_STYLE_LORA, _lora_name
from .servers import (
    _USERNAME,
    ComfyFailure,
    ComfyServerCreate,
    ComfyServerView,
    ServerService,
    remote_failure,
    run_probe,
    validate_host,
)
from .ssh import RemoteError, SshTarget, fingerprint_of

MAX_COMMAND = 1000
PROFILE_NAME = "自定义镜像（一键连接）"
HINT = "请粘贴形如 ssh -p 26130 root@i-2.gpushare.com 的命令"


@dataclass(frozen=True)
class SshCommand:
    host: str
    port: int
    username: str


def _invalid(reason: str) -> ComfyFailure:
    return ComfyFailure(422, "comfy_ssh_command_invalid", f"{reason}；{HINT}")


def _port(value: str) -> int:
    if not value.isascii() or not value.isdigit() or len(value) > 5 or not 1 <= int(value) <= 65535:
        raise _invalid("端口必须是 1-65535 的数字")
    return int(value)


def parse_ssh_command(command: str) -> SshCommand:
    """Accept ``ssh [-p N|-pN] [-i path] [-o opt] user@host`` in any option order."""
    command = command.strip()
    if not command or len(command) > MAX_COMMAND:
        raise _invalid("命令为空或过长")
    if any(ord(char) < 32 or ord(char) == 127 for char in command):
        raise _invalid("命令只能有一行")
    try:
        tokens = shlex.split(command, comments=False, posix=True)
    except ValueError:
        raise _invalid("引号不匹配") from None
    if not tokens or tokens[0] != "ssh":
        raise _invalid("命令必须以 ssh 开头")
    port: int | None = None
    destination: str | None = None
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in ("-p", "-i", "-o"):
            if index + 1 >= len(tokens):
                raise _invalid(f"{token} 后缺少参数")
            value = tokens[index + 1]
            if token == "-p":
                if port is not None:
                    raise _invalid("端口重复")
                port = _port(value)
            index += 2
            continue
        if token.startswith("-p") and len(token) > 2:
            if port is not None:
                raise _invalid("端口重复")
            port = _port(token[2:])
        elif token.startswith(("-i", "-o")) and len(token) > 2:
            pass  # identity file / option values are ignored; the imported key is used
        elif token.startswith("-"):
            raise _invalid(f"不支持的选项 {token[:20]}")
        elif destination is None:
            destination = token
        else:
            raise _invalid("不支持在 ssh 命令中附带远程命令")
        index += 1
    if destination is None:
        raise _invalid("缺少 user@host")
    username, separator, host = destination.rpartition("@")
    if not separator or not username or not host:
        raise _invalid("缺少 user@host")
    if not _USERNAME.match(username):
        raise _invalid("用户名无效")
    try:
        host = validate_host(host)
    except ValueError:
        raise _invalid("主机名无效") from None
    return SshCommand(host=host, port=port or 22, username=username)


class ComfyConnectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(max_length=MAX_COMMAND)
    name: str | None = Field(None, max_length=80)
    # Fingerprint shown by an earlier needs_confirmation answer.
    confirm_fingerprint: str | None = Field(None, min_length=8, max_length=100)
    profile: Literal["sdxl", "anima", "anima-mirror"] = "sdxl"
    style_lora: str | None = Field(DEFAULT_STYLE_LORA, max_length=160)
    negative_lora: str | None = Field(None, max_length=160)
    extra_loras: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("style_lora", "negative_lora")
    @classmethod
    def check_style(cls, value: str | None) -> str | None:
        return _lora_name(value)

    @field_validator("extra_loras")
    @classmethod
    def check_extra_loras(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for item in values:
            cleaned = _lora_name(item)
            if cleaned and cleaned not in out:
                out.append(cleaned)
        return out


class ComfyConnectResult(BaseModel):
    status: Literal["needs_confirmation", "provisioning"]
    server: ComfyServerView
    fingerprint: str | None
    auto_trusted: bool
    job: ComfyProvisionJobView | None


class ConnectService:
    def __init__(self, servers: ServerService, keys: KeyStore, provisioning: ProvisionService,
                 characters: CharacterPresetStore, loras: LoraLibrary, *,
                 colab: ColabService | None = None):
        self._colab = colab
        self._servers = servers
        self._store = servers.store
        self._keys = keys
        self._provisioning = provisioning
        self._characters = characters
        self._loras = loras

    def _upsert(self, user_id: str, parsed: SshCommand, name: str | None) -> ComfyServerView:
        existing = self._store.find_by_address(user_id, parsed.host, parsed.port, parsed.username)
        if existing is not None:
            return existing
        keys = self._keys.list()
        if not keys:
            raise ComfyFailure(422, "ssh_key_missing",
                               "No SSH key imported; run novelai-admin comfy-import-key first")
        base = (name or "").strip() or f"{parsed.host}:{parsed.port}"
        payload = ComfyServerCreate(
            name=self._store.unique_name(user_id, base), host=parsed.host, port=parsed.port,
            username=parsed.username, key_id=keys[0].id,
        )
        return self._store.create(user_id, payload)

    @staticmethod
    def _variant_stem(file_name: str) -> str:
        stem = file_name[:-12] if file_name.endswith(".safetensors") else file_name
        for suffix in ("_combobody", "_nostyleleak"):
            if stem.endswith(suffix):
                return stem[:-len(suffix)]
        return stem

    def _plan(self, user_id: str, profile: str, style_lora: str | None,
              negative_lora: str | None = None, extra_loras: list[str] | None = None,
              *, target: SshTarget | None = None):
        """Defer LoRAs to workflow checks on the production Colab Anima bridge."""
        self._characters.list(user_id)  # offers the default presets on first use
        is_anima = profile in ("anima", "anima-mirror")
        if profile == "anima":
            base_def, profile_name = ANIMA_IMAGE, "Anima v1.0（一键连接）"
            if target and is_pinned_bridge(target):
                return base_def, profile_name, ("[lora] Colab：检查场景或出图时按需下载 LoRA",)
            char_loras = self._characters.anima_lora_names(user_id)
        elif profile == "anima-mirror":
            base_def, profile_name = ANIMA_CN_IMAGE, "Anima v1.0 国内镜像（一键连接）"
            char_loras = self._characters.anima_lora_names(user_id)
        else:
            base_def, profile_name = CUSTOM_IMAGE, PROFILE_NAME
            char_loras = self._characters.lora_names(user_id)
        extras = [name for name in (style_lora, negative_lora, *(extra_loras or ())) if name]
        wanted = list(dict.fromkeys([*char_loras, *extras]))
        all_items = self._loras.list()
        library = {item.file_name: item.sha256 for item in all_items}
        # For Anima, also push sibling full/sliced variants present in the local library so the
        # studio can switch between full and _combobody/_nostyleleak without re-provisioning.
        siblings: list[str] = []
        if is_anima:
            stems = {self._variant_stem(name) for name in wanted}
            for item in all_items:
                if item.arch == "anima" and self._variant_stem(item.file_name) in stems:
                    siblings.append(item.file_name)
        to_upload = list(dict.fromkeys([*wanted, *siblings]))
        notes = tuple(f"[lora] {name} 不在本机 LoRA 库中，跳过上传（远端需已有此文件）"
                      for name in wanted if name not in library)
        definition = base_def.model_copy(update={
            "library_loras": [library[name] for name in to_upload if name in library]})
        return definition, profile_name, notes

    async def connect(self, user_id: str, payload: ComfyConnectRequest) -> ComfyConnectResult:
        parsed = parse_ssh_command(payload.command)
        if self._colab and is_colab_target(parsed):
            await self._colab.guard(user_id, parsed)
        server = await asyncio.to_thread(self._upsert, user_id, parsed, payload.name)
        auto_trusted = False
        if server.status != "ready":
            server = await self._servers.scan_host_key(user_id, server.id)
            pending = await asyncio.to_thread(self._store.pending_host_key, user_id, server.id)
            fingerprint = fingerprint_of(pending)
            if await asyncio.to_thread(self._store.trusted_elsewhere, user_id, server.id,
                                       pending):
                auto_trusted = True
            elif (payload.confirm_fingerprint or "").strip() != fingerprint:
                return ComfyConnectResult(status="needs_confirmation", server=server,
                                          fingerprint=fingerprint, auto_trusted=False, job=None)
            server = await asyncio.to_thread(self._store.trust_pending, user_id, server.id,
                                             fingerprint)
        target = await asyncio.to_thread(self._store.target, user_id, server.id)
        if self._colab and is_colab_target(target):
            await self._colab.guard(user_id, target)
        install_dir = server.install_dir
        try:
            async with self._servers.connector.session(target) as session:
                if install_dir is None:
                    probe = await run_probe(session, CUSTOM_IMAGE_DIR)
                    if probe.comfyui_installed:
                        install_dir = CUSTOM_IMAGE_DIR
                    else:
                        probe = await run_probe(session, None)
                else:
                    probe = await run_probe(session, install_dir)
        except RemoteError as exception:
            raise remote_failure(exception) from None
        if install_dir is not None and install_dir != server.install_dir:
            await asyncio.to_thread(self._store.set_install_dir, user_id, server.id, install_dir)
        server = await asyncio.to_thread(self._store.save_probe, user_id, server.id, target,
                                         probe)
        job = await asyncio.to_thread(self._provisioning.running_job, user_id, server.id)
        if job is None:
            definition, profile_name, notes = await asyncio.to_thread(
                self._plan, user_id, payload.profile, payload.style_lora,
                payload.negative_lora, payload.extra_loras, target=target)
            job = await self._provisioning.start_job(
                user_id, server.id, "full", definition, profile_name, install_dir=install_dir,
                target=target, notes=notes)
        return ComfyConnectResult(status="provisioning", server=server, fingerprint=None,
                                  auto_trusted=auto_trusted, job=job)
