#!/usr/bin/env python3
"""Passive port-lease helper for non-production Colab/GPU SSH bridges (2400-2410).

Enforces the repository's AGENTS.md isolation rules:
- Port 2302 is permanently forbidden (reserved for production online drawing `nai2`).
- Only loopback ports 2400-2410 may be leased.
- Every `pick` requires an explicit `--release-policy release|keep`.
- Active listeners are inspected passively via `/proc/net/tcp{,6}` (zero sockets opened).
- Never invokes `colab`, `ssh`, `systemctl`, or any network/GPU command.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

FORBIDDEN_PORTS = frozenset({2302})
POOL_START = 2400
POOL_END = 2410
DEFAULT_STATE_DIR = Path(
    os.environ.get("NAI_GPU_LEASE_DIR", "~/.local/state/nai-gpu-leases")
)
SESSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
LOOPBACK_OR_ANY_V4 = frozenset({"0100007F", "00000000"})
LOOPBACK_OR_ANY_V6 = frozenset({
    "00000000000000000000000001000000",
    "00000000000000000000000000000000",
})
DEFAULT_PROC_NET = (Path("/proc/net/tcp"), Path("/proc/net/tcp6"))


def passive_listening_ports(
    proc_paths: tuple[Path, ...] = DEFAULT_PROC_NET,
) -> set[int]:
    """Return local TCP listening ports by reading /proc/net/tcp{,6} without opening sockets."""
    ports: set[int] = set()
    for path in proc_paths:
        if not path.is_file():
            continue
        is_v6 = path.name.endswith("6")
        valid_addrs = LOOPBACK_OR_ANY_V6 if is_v6 else LOOPBACK_OR_ANY_V4
        for line in path.read_text(encoding="ascii", errors="ignore").splitlines()[1:]:
            parts = line.split()
            if len(parts) < 4 or parts[3] != "0A":  # 0A == TCP_LISTEN
                continue
            addr_hex, _, port_hex = parts[1].partition(":")
            if addr_hex.upper() in valid_addrs and port_hex:
                try:
                    ports.add(int(port_hex, 16))
                except ValueError:
                    continue
    return ports


def _ensure_private_dir(path: Path) -> Path:
    resolved = path.expanduser()
    if resolved.exists() or resolved.is_symlink():
        st = resolved.lstat()
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise ValueError(f"Lease state dir must be a real directory: {resolved}")
    else:
        resolved.mkdir(parents=True, mode=0o700, exist_ok=True)
        os.chmod(resolved, 0o700)
    return resolved


@contextmanager
def _locked_registry(state_dir: Path) -> Iterator[Path]:
    root = _ensure_private_dir(state_dir)
    lock_path = root / "leases.lock"
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield root / "leases.json"
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _read_leases(path: Path) -> dict[str, dict[str, object]]:
    if not path.exists():
        return {}
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Lease registry must be a regular file: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Corrupt lease registry (expected JSON object)")
    return data


def _write_leases(path: Path, leases: dict[str, dict[str, object]]) -> None:
    tmp = path.with_suffix(".json.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(leases, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _validate_port(port: int) -> None:
    if port in FORBIDDEN_PORTS:
        raise ValueError(
            f"Port {port} is reserved exclusively for production online drawing (nai2)"
        )
    if not POOL_START <= port <= POOL_END:
        raise ValueError(f"Port must be within {POOL_START}-{POOL_END}, got {port}")


def pick(
    *,
    session: str,
    release_policy: str,
    gpu: str | None = None,
    port: int | None = None,
    allow_t4: bool = False,
    note: str = "",
    state_dir: Path = DEFAULT_STATE_DIR,
    proc_paths: tuple[Path, ...] = DEFAULT_PROC_NET,
) -> dict[str, object]:
    if not SESSION_RE.match(session):
        raise ValueError(f"Invalid session name: {session!r}")
    if release_policy not in ("release", "keep"):
        raise ValueError("release_policy must be 'release' or 'keep'")
    if gpu is not None and gpu.strip().upper() == "T4" and not allow_t4:
        raise ValueError("T4 is rejected by default (pass --allow-t4 only after operator approval)")
    if port is not None:
        _validate_port(port)

    with _locked_registry(state_dir) as reg:
        leases = _read_leases(reg)
        for existing_port, record in leases.items():
            if record.get("session") == session:
                raise ValueError(
                    f"Session {session!r} already holds lease on port {existing_port}"
                )
        listening = passive_listening_ports(proc_paths)
        candidates = [port] if port is not None else list(range(POOL_START, POOL_END + 1))
        chosen: int | None = None
        for cand in candidates:
            if str(cand) in leases or cand in listening:
                continue
            chosen = cand
            break
        if chosen is None:
            raise ValueError(f"No free port available in {POOL_START}-{POOL_END}")
        entry: dict[str, object] = {
            "port": chosen,
            "session": session,
            "release_policy": release_policy,
            "gpu": gpu.strip().upper() if gpu else None,
            "note": note[:200],
            "leased_at_utc": datetime.now(UTC).isoformat(),
        }
        leases[str(chosen)] = entry
        _write_leases(reg, leases)
        return entry


def release(
    *,
    session: str | None = None,
    port: int | None = None,
    state_dir: Path = DEFAULT_STATE_DIR,
) -> dict[str, object]:
    if (session is None) == (port is None):
        raise ValueError("Specify exactly one of --session or --port")
    if port is not None:
        _validate_port(port)
    with _locked_registry(state_dir) as reg:
        leases = _read_leases(reg)
        target_key: str | None = None
        if port is not None:
            if str(port) in leases:
                target_key = str(port)
        else:
            for key, record in leases.items():
                if record.get("session") == session:
                    target_key = key
                    break
        if target_key is None:
            raise ValueError("No matching active lease found")
        removed = leases.pop(target_key)
        _write_leases(reg, leases)
        return removed


def status(
    *,
    state_dir: Path = DEFAULT_STATE_DIR,
    proc_paths: tuple[Path, ...] = DEFAULT_PROC_NET,
) -> dict[str, object]:
    with _locked_registry(state_dir) as reg:
        leases = _read_leases(reg)
    listening = passive_listening_ports(proc_paths)
    pool = list(range(POOL_START, POOL_END + 1))
    pool_listening = sorted(p for p in pool if p in listening)
    free = [p for p in pool if str(p) not in leases and p not in listening]
    return {
        "pool": [POOL_START, POOL_END],
        "production_port_2302_listening": 2302 in listening,
        "leases": [leases[k] for k in sorted(leases, key=int)],
        "unleased_listening": [p for p in pool_listening if str(p) not in leases],
        "free_ports": free,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    parser.add_argument("--json", action="store_true", dest="as_json")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pick = sub.add_parser("pick", help="Reserve a free loopback port in 2400-2410")
    p_pick.add_argument("--session", required=True)
    p_pick.add_argument("--release-policy", required=True, choices=("release", "keep"))
    p_pick.add_argument("--gpu", default=None)
    p_pick.add_argument("--port", type=int, default=None)
    p_pick.add_argument("--allow-t4", action="store_true")
    p_pick.add_argument("--note", default="")

    p_rel = sub.add_parser("release", help="Remove a lease entry (does not stop any tunnel/GPU)")
    p_rel.add_argument("--session", default=None)
    p_rel.add_argument("--port", type=int, default=None)

    sub.add_parser("status", help="Show active leases and passively detected listeners")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "pick":
            result = pick(
                session=args.session,
                release_policy=args.release_policy,
                gpu=args.gpu,
                port=args.port,
                allow_t4=args.allow_t4,
                note=args.note,
                state_dir=args.state_dir,
            )
        elif args.cmd == "release":
            result = release(session=args.session, port=args.port, state_dir=args.state_dir)
        else:
            result = status(state_dir=args.state_dir)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result, indent=2, sort_keys=True))
    elif args.cmd == "pick":
        print(
            f"127.0.0.1:{result['port']}  session={result['session']}  "
            f"policy={result['release_policy']}"
        )
    elif args.cmd == "release":
        print(f"released 127.0.0.1:{result['port']}  session={result['session']}")
    else:
        print(
            f"pool={POOL_START}-{POOL_END}  free={len(result['free_ports'])}  "
            f"2302_listening={result['production_port_2302_listening']}"
        )
        for item in result["leases"]:  # type: ignore[attr-defined]
            print(
                f"  127.0.0.1:{item['port']}  session={item['session']}  "
                f"policy={item['release_policy']}  gpu={item['gpu'] or '-'}"
            )
        if result["unleased_listening"]:
            print(f"  unleased_listening={result['unleased_listening']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
