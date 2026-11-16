"""Operator-imported SSH private keys kept in the API's private state directory.

Keys are imported once by ``novelai-admin comfy-import-key`` (usually through
sudo, because the service account cannot read the operator's home). Only key
ids, names and public fingerprints ever leave this module; private material is
never returned by the API, written to SQLite or logged.
"""

from __future__ import annotations

import json
import os
import re
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import asyncssh

KEY_DIRECTORY = "comfy-keys"
MAX_KEY_BYTES = 64 * 1024
_NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")
_ALLOWED_ALGORITHMS = {"ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256",
                       "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521"}


class KeyImportError(ValueError):
    """The candidate file is not an importable unencrypted private key."""


@dataclass(frozen=True)
class KeyInfo:
    id: str
    name: str
    algorithm: str
    fingerprint: str
    created_at: int


def key_root(sqlite_path: Path) -> Path:
    return sqlite_path.expanduser().resolve().parent / KEY_DIRECTORY


def _read_bounded(path: Path) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise KeyImportError("Key path is not a regular file")
        data = os.read(descriptor, MAX_KEY_BYTES + 1)
    finally:
        os.close(descriptor)
    if len(data) > MAX_KEY_BYTES:
        raise KeyImportError("Key file is too large")
    return data


def _write_private(path: Path, data: bytes, owner: tuple[int, int] | None) -> None:
    temporary = path.with_name(f".tmp-{uuid.uuid4()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, data)
        os.fsync(descriptor)
        if owner is not None:
            os.fchown(descriptor, *owner)
    finally:
        os.close(descriptor)
    try:
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


class KeyStore:
    def __init__(self, root: Path):
        self.root = root

    def _ensure_root(self, owner: tuple[int, int] | None) -> None:
        self.root.mkdir(mode=0o700, exist_ok=True)
        if owner is not None:
            os.chown(self.root, *owner)
        os.chmod(self.root, 0o700)

    def import_key(self, source: Path, name: str | None = None) -> KeyInfo:
        """Copy a private key into the store; files are owned like the state directory."""
        name = (name or source.name).strip()
        if not _NAME.match(name):
            raise KeyImportError("Key name must be 1-80 printable characters")
        data = _read_bounded(source)
        try:
            key = asyncssh.import_private_key(data)
        except asyncssh.KeyImportError as exception:
            message = str(exception).lower()
            if "passphrase" in message or "encrypted" in message:
                raise KeyImportError(
                    "Encrypted keys are not supported; use an unencrypted deployment key",
                ) from None
            raise KeyImportError("File is not a supported OpenSSH private key") from None
        algorithm = key.get_algorithm()
        if algorithm not in _ALLOWED_ALGORITHMS:
            raise KeyImportError(f"Unsupported key algorithm: {algorithm}")
        fingerprint = key.get_fingerprint("sha256")
        for existing in self.list():
            if existing.fingerprint == fingerprint:
                return existing
        state = self.root.parent
        owner = None
        if os.geteuid() == 0:
            state_stat = os.stat(state)
            owner = (state_stat.st_uid, state_stat.st_gid)
        self._ensure_root(owner)
        info = KeyInfo(str(uuid.uuid4()), name, algorithm, fingerprint, int(time.time()))
        _write_private(self.root / f"{info.id}.key", key.export_private_key("openssh"), owner)
        _write_private(
            self.root / f"{info.id}.json",
            json.dumps({"name": info.name, "algorithm": algorithm,
                        "fingerprint": fingerprint, "created_at": info.created_at}).encode(),
            owner,
        )
        return info

    def list(self) -> list[KeyInfo]:
        try:
            entries = sorted(self.root.iterdir())
        except FileNotFoundError:
            return []
        keys = []
        for entry in entries:
            if entry.suffix != ".json" or entry.name.startswith("."):
                continue
            info = self._info(entry.stem)
            if info is not None:
                keys.append(info)
        return sorted(keys, key=lambda item: (item.created_at, item.id))

    def get(self, key_id: str) -> KeyInfo | None:
        return self._info(key_id)

    def _info(self, key_id: str) -> KeyInfo | None:
        try:
            uuid.UUID(key_id)
            raw = json.loads(_read_bounded(self.root / f"{key_id}.json"))
            if not (self.root / f"{key_id}.key").is_file():
                return None
            return KeyInfo(key_id, str(raw["name"]), str(raw["algorithm"]),
                           str(raw["fingerprint"]), int(raw["created_at"]))
        except (ValueError, KeyError, TypeError, OSError):
            return None

    def load(self, key_id: str) -> asyncssh.SSHKey:
        if self._info(key_id) is None:
            raise KeyError(key_id)
        return asyncssh.import_private_key(_read_bounded(self.root / f"{key_id}.key"))

    def remove(self, key_id: str) -> bool:
        if self._info(key_id) is None:
            return False
        for suffix in (".key", ".json"):
            (self.root / f"{key_id}{suffix}").unlink(missing_ok=True)
        return True
