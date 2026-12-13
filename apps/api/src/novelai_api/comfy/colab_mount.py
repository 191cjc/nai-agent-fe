"""Bounded, single-challenge protocol for the isolated nai2 mount process."""

import asyncio
import json
import os
import re
import stat
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from urllib.parse import parse_qsl

_POLICY = Path("/etc/novelai-colab/drive-consent.json")
_POLICY_OWNER = 0
_MAX_URL = 4096
_DEADLINE = 600


def _unique(pairs: list[tuple[str, str]]) -> dict[str, str]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    return fields


def consent_policy() -> dict[str, str] | None:
    try:
        descriptor = os.open(_POLICY, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != _POLICY_OWNER
                    or info.st_nlink != 1 or info.st_mode & 0o022 or info.st_size > 2048):
                return None
            raw = os.read(descriptor, 2049).decode("ascii")
            policy = json.loads(raw, object_pairs_hook=_unique)
        finally:
            os.close(descriptor)
    except (OSError, ValueError, RecursionError):
        return None
    if (not isinstance(policy, dict)
            or policy.keys() != {"auth_path", "client_id", "redirect_uri", "scope"}
            or not all(isinstance(value, str) for value in policy.values())
            or policy["auth_path"] not in ("/o/oauth2/v2/auth", "/o/oauth2/auth")
            or not re.fullmatch(r"[0-9]+-[A-Za-z0-9-]+\.apps\.googleusercontent\.com",
                                policy["client_id"])
            or not re.fullmatch(r"https://colab\.research\.google\.com(?:/[A-Za-z0-9_-]+)+/?",
                                policy["redirect_uri"])
            or policy["scope"] not in ("https://www.googleapis.com/auth/drive",
                                       "https://www.googleapis.com/auth/drive.file")):
        return None
    return policy


def valid_consent_url(value: str) -> bool:
    policy = consent_policy()
    if not policy or not isinstance(value, str) or len(value) > _MAX_URL:
        return False
    prefix = "https://accounts.google.com" + policy["auth_path"] + "?"
    if not value.startswith(prefix):
        return False
    query = value[len(prefix):]
    if not re.fullmatch(r"[A-Za-z0-9._~%:/=&-]+", query):
        return False
    try:
        fields = _unique(parse_qsl(query, strict_parsing=True, errors="strict", max_num_fields=5,
                                   keep_blank_values=True))
    except ValueError:
        return False
    return (
        fields.keys() == {"response_type", "client_id", "scope", "redirect_uri", "state"}
        and fields["response_type"] == "code"
        and all(fields[key] == policy[key] for key in ("client_id", "redirect_uri", "scope"))
        and re.fullmatch(r"[A-Za-z0-9_~-]{1,2048}", fields["state"]) is not None
    )


async def _exchange(
    process: asyncio.subprocess.Process, on_consent: Callable[[str], Awaitable[None]],
) -> bool:
    line = await process.stdout.readline()
    if line.startswith(b"consent ") and line.endswith(b"\n"):
        url = line[8:-1].decode("ascii")
        if not valid_consent_url(url):
            raise ValueError
        await on_consent(url)
        del url, line
        process.stdin.write(b"\n")
        await process.stdin.drain()
        line = await process.stdout.readline()
    if line == b"":
        return False
    if line != b"ok\n" or await process.stdout.read(1):
        raise ValueError
    return await process.wait() == 0


async def _reap(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
    process.stdin.close()
    while await process.stdout.read(8192):
        pass
    await process.wait()


async def run_mount(
    command: tuple[str, ...], env: dict[str, str], on_consent: Callable[[str], Awaitable[None]],
) -> bool:
    async with asyncio.timeout(_DEADLINE):
        process = await asyncio.create_subprocess_exec(
            *command, env=env, cwd=env["HOME"], start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=_MAX_URL + 16,
        )
        try:
            return await _exchange(process, on_consent)
        finally:
            await asyncio.shield(_reap(process))
