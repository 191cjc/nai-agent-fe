"""Read-only, pinned-SSH proof for a website trainer's completed output."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from pathlib import Path, PurePosixPath

from .loras import MAX_LORA_BYTES
from .retention_drive import RetentionError, Weight
from .retention_manifest import Journal, Run
from .ssh import RemoteConnector, RemoteSession, SshTarget

WEIGHT_PROOF = r"""
import hashlib, os, stat, sys
from pathlib import Path
work, name, expected, final = sys.argv[1:]
root = Path(work)
out = root / 'out'
if out.resolve(strict=True) != out or not out.is_dir():
    sys.exit(1)
if not name:
    if any(out.iterdir()) or os.path.lexists(root / 'exit_code'):
        sys.exit(1)
    print('fresh')
    sys.exit(0)
if final == '1':
    result = root / 'exit_code'
    if not stat.S_ISREG(result.lstat().st_mode) or result.lstat().st_size != 2:
        sys.exit(1)
    if result.read_bytes() != b'0\n':
        sys.exit(1)
path = out / name
def identity(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != int(expected):
        sys.exit(1)
    return (info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns)
before = identity(path.lstat())
digest = hashlib.sha256()
with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as handle:
    if identity(os.fstat(handle.fileno())) != before:
        sys.exit(1)
    while chunk := handle.read(1 << 20):
        digest.update(chunk)
    if identity(os.fstat(handle.fileno())) != before or identity(path.lstat()) != before:
        sys.exit(1)
print(digest.hexdigest())
"""


def website_run(row: sqlite3.Row) -> Run:
    work = row["remote_dir"]
    if (not work or not work.startswith("/") or ".." in PurePosixPath(work).parts
            or not work.endswith(f"/nai-train/{row['id']}") or str(PurePosixPath(work)) != work):
        raise RetentionError()
    authority = json.dumps([row["user_id"], row["server_id"], row["created_at"], work])
    return Run(source="website", run_id=row["id"], output_name=row["output_name"],
               arch=row["arch"], kind=row["kind"],
               authority=hashlib.sha256(authority.encode()).hexdigest())


def target_digest(target: SshTarget) -> str:
    identity = json.dumps([target.host, target.port, target.username, target.host_key])
    return hashlib.sha256(identity.encode()).hexdigest()


async def proof(session: RemoteSession, work: str, name: str = "", size: int = 0,
                final: bool = False) -> str:
    if name and not 0 < size <= MAX_LORA_BYTES:
        raise RetentionError()
    result = await session.run(["python3", "-I", "-", work, name, str(size), str(int(final))],
                               stdin=WEIGHT_PROOF, timeout=300)
    if result.exit_status or (not name and result.stdout.strip() != "fresh"):
        raise RetentionError()
    return result.stdout.strip()


class WebsiteSource:
    def __init__(self, journal: Journal, work: str, connector: RemoteConnector, target: SshTarget):
        if journal.state.target != target_digest(target):
            raise RetentionError()
        self.run = journal.state.run
        self.work = work
        self.connector = connector
        self.target = target

    async def inspect(self, name: str, size: int) -> Weight:
        final = name == self.run.final_name
        if not final:
            self.run.epoch(name)
        async with self.connector.session(self.target) as session:
            digest = await proof(session, self.work, name, size, final)
        return Weight(file_name=name, size=size, sha256=digest)

    async def fetch(self, weight: Weight, destination: Path) -> None:
        name = weight.file_name
        async with self.connector.session(self.target) as session:
            await asyncio.wait_for(session.get_file(f"{self.work}/out/{name}", destination), 7200)
            after = await proof(session, self.work, name, weight.size, name == self.run.final_name)
            if after != weight.sha256:
                raise RetentionError()
