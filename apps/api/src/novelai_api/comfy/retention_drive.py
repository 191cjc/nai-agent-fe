"""Backend-only Drive publication. Never pass provider output to callers."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import stat
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .loras import MAX_LORA_BYTES

DRIVE = "gdrive:nai-colab"
_HOME = Path("/var/lib/novelai")
_PROXY = _HOME / "colab-bridge/api_socks"


class RetentionError(Exception):
    def __init__(self) -> None:
        super().__init__("comfy_training_retention_pending")


def _environment() -> dict[str, str]:
    try:
        descriptor = os.open(_PROXY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        address = b"127.0.0.1:1081"
    else:
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise RetentionError()
            address = stream.read(64).removesuffix(b"\n")
    match = re.fullmatch(rb"127\.0\.0\.1:([1-9][0-9]{0,4})", address)
    if not match or int(match[1]) > 65535:
        raise RetentionError()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(_HOME), "LC_ALL": "C.UTF-8"}
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = env[key.lower()] = "socks5h://" + address.decode("ascii")
    return env


class Weight(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    file_name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,70}\.safetensors$")
    size: int = Field(gt=0, le=MAX_LORA_BYTES)
    sha256: str = Field(pattern="^[0-9a-f]{64}$")

    @property
    def mirror(self) -> str:
        return f"{DRIVE}/loras/{self.sha256}.safetensors"


class RcloneDrive:
    async def _run(self, *args: str, limit: int = 0,
                   consume: Callable[[bytes], None] | None = None) -> None:
        process = None
        try:
            async with asyncio.timeout(3600):
                process = await asyncio.create_subprocess_exec(
                    "/usr/local/bin/rclone", *args, "--retries", "1", "--quiet",
                    "--config", str(_HOME / ".config/rclone/rclone.conf"), env=_environment(),
                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                while chunk := await process.stdout.read(1 << 20):
                    limit -= len(chunk)
                    if limit < 0 or consume is None:
                        raise RetentionError()
                    consume(chunk)
                if await process.wait() != 0:
                    raise RetentionError()
        except OSError:
            raise RetentionError() from None
        finally:
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.communicate()

    async def _object(self, remote: str, weight: Weight) -> str | None:
        directory, name = remote.rsplit("/", 1)
        data = bytearray()
        await self._run("lsjson", directory, "--include", f"/{name}", "--files-only",
                        "--no-mimetype",
                        limit=65536, consume=data.extend)
        try:
            entries = json.loads(data)
            if entries == []:
                return None
            if isinstance(entries, list) and len(entries) == 1:
                item = entries[0]
                if (item["Name"] == name and item["IsDir"] is False
                        and type(item["Size"]) is int and item["Size"] == weight.size
                        and isinstance(item["ID"], str) and item["ID"]):
                    return item["ID"]
        except (TypeError, KeyError, ValueError, RecursionError):
            pass
        raise RetentionError()

    async def verify(self, remote: str, weight: Weight, *, optional: bool = False,
                     destination: Path | None = None) -> bool:
        identity = await self._object(remote, weight)
        if identity is None:
            if optional:
                return False
            raise RetentionError()
        digest = hashlib.sha256()
        received = 0
        output = None

        def consume(chunk: bytes) -> None:
            nonlocal received
            received += len(chunk)
            digest.update(chunk)
            if output is not None:
                output.write(chunk)

        try:
            if destination is not None:
                output = os.fdopen(os.open(destination, os.O_WRONLY | os.O_NOFOLLOW), "wb")
            await self._run("cat", remote, "--count", str(weight.size + 1),
                            limit=weight.size, consume=consume)
        finally:
            if output is not None:
                output.close()
        if (received != weight.size or digest.hexdigest() != weight.sha256
                or await self._object(remote, weight) != identity):
            raise RetentionError()
        return True

    async def publish(self, scope: str, weight: Weight, local: Path, cloud: str | None) -> None:
        if await self.verify(weight.mirror, weight, optional=True):
            return
        if cloud is not None:
            await self.verify(cloud, weight)
        stage = f"{DRIVE}/train-retention/{scope}/{weight.sha256}.part"
        await self._run("copyto", cloud or str(local), stage, "--ignore-existing")
        await self.verify(stage, weight)
        await self._run("moveto", stage, weight.mirror, "--ignore-existing")
        await self.verify(weight.mirror, weight)
