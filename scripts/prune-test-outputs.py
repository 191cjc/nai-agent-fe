#!/usr/bin/env python3
"""Preview or remove expired local ComfyUI/HTML test outputs (metadata-only).

Never reads file contents, images, HTML or captions, and never follows symlinks.
Default mode is dry-run; pass --apply to delete eligible entries.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

DAY = 24 * 60 * 60
HOUR = 60 * 60
DEFAULT_DAYS = 14
DEFAULT_KEEP = 20
DEFAULT_MIN_AGE_HOURS = 24
PROTECTED_HTML_NAMES = frozenset({"index.html"})


@dataclass(frozen=True)
class Entry:
    path: Path
    kind: str  # "dir" | "file"
    size_bytes: int
    effective_mtime: float


def _dir_stats(root: Path) -> tuple[int, float]:
    root_st = root.lstat()
    total_size = 0
    latest = max(root_st.st_mtime, root_st.st_ctime)
    for parent, dirs, files in os.walk(root, followlinks=False):
        for name in dirs:
            st = os.lstat(os.path.join(parent, name))
            latest = max(latest, st.st_mtime, st.st_ctime)
        for name in files:
            st = os.lstat(os.path.join(parent, name))
            if stat.S_ISREG(st.st_mode):
                total_size += st.st_size
            latest = max(latest, st.st_mtime, st.st_ctime)
    return total_size, latest


def _scan_root(root: Path, *, html_only: bool) -> list[Entry]:
    if not root.exists():
        return []
    root_st = root.lstat()
    if stat.S_ISLNK(root_st.st_mode) or not stat.S_ISDIR(root_st.st_mode):
        raise ValueError(f"Root must be a real directory, not a symlink or file: {root}")
    entries: list[Entry] = []
    for child in sorted(root.iterdir()):
        if child.name.startswith("."):
            continue
        st = child.lstat()
        if stat.S_ISLNK(st.st_mode):
            continue
        if html_only:
            if not stat.S_ISREG(st.st_mode):
                continue
            if child.suffix.lower() != ".html" or child.name in PROTECTED_HTML_NAMES:
                continue
            entries.append(Entry(child, "file", st.st_size, max(st.st_mtime, st.st_ctime)))
        elif stat.S_ISDIR(st.st_mode):
            size, latest = _dir_stats(child)
            entries.append(Entry(child, "dir", size, latest))
        elif stat.S_ISREG(st.st_mode):
            entries.append(Entry(child, "file", st.st_size, max(st.st_mtime, st.st_ctime)))
    return entries


def _select_candidates(
    entries: list[Entry], *, now: float, days: int, keep: int, min_age_hours: int
) -> tuple[list[Entry], list[Entry]]:
    ordered = sorted(entries, key=lambda e: (e.effective_mtime, str(e.path)), reverse=True)
    protected_paths = {e.path for e in ordered[:keep]} if keep > 0 else set()
    cutoff = now - max(days * DAY, min_age_hours * HOUR)
    candidates: list[Entry] = []
    retained: list[Entry] = []
    for entry in entries:
        if entry.path in protected_paths or entry.effective_mtime > cutoff:
            retained.append(entry)
        else:
            candidates.append(entry)
    return sorted(candidates, key=lambda e: e.effective_mtime), retained


def _safe_rmtree_fd(parent_fd: int, name: str) -> None:
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    dir_fd = os.open(name, flags, dir_fd=parent_fd)
    try:
        for child_name in os.listdir(dir_fd):
            st = os.lstat(child_name, dir_fd=dir_fd)
            if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
                _safe_rmtree_fd(dir_fd, child_name)
            else:
                os.unlink(child_name, dir_fd=dir_fd)
    finally:
        os.close(dir_fd)
    os.rmdir(name, dir_fd=parent_fd)


def _remove_entry(entry: Entry) -> None:
    parent_flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    parent_fd = os.open(entry.path.parent, parent_flags)
    try:
        st = os.lstat(entry.path.name, dir_fd=parent_fd)
        if stat.S_ISLNK(st.st_mode):
            raise ValueError(f"Refusing to delete symlinked candidate: {entry.path}")
        if entry.kind == "dir":
            if not stat.S_ISDIR(st.st_mode):
                raise ValueError(f"Candidate changed type from dir: {entry.path}")
            _safe_rmtree_fd(parent_fd, entry.path.name)
        else:
            if not stat.S_ISREG(st.st_mode):
                raise ValueError(f"Candidate changed type from file: {entry.path}")
            os.unlink(entry.path.name, dir_fd=parent_fd)
    finally:
        os.close(parent_fd)


def run(
    *,
    comfy_dir: Path | None,
    html_dir: Path | None,
    days: int = DEFAULT_DAYS,
    keep: int = DEFAULT_KEEP,
    min_age_hours: int = DEFAULT_MIN_AGE_HOURS,
    apply: bool = False,
    now: float | None = None,
) -> dict[str, object]:
    if days < 0 or keep < 0 or min_age_hours < 0:
        raise ValueError("days, keep, and min_age_hours must be non-negative")
    clock = time.time() if now is None else now
    targets: list[tuple[Path, bool]] = []
    if comfy_dir is not None:
        targets.append((comfy_dir.expanduser(), False))
    if html_dir is not None:
        targets.append((html_dir.expanduser(), True))

    all_candidates: list[Entry] = []
    retained_count = 0
    for root, html_only in targets:
        entries = _scan_root(root, html_only=html_only)
        candidates, retained = _select_candidates(
            entries, now=clock, days=days, keep=keep, min_age_hours=min_age_hours
        )
        all_candidates.extend(candidates)
        retained_count += len(retained)

    removed: list[str] = []
    if apply:
        for entry in all_candidates:
            _remove_entry(entry)
            removed.append(str(entry.path))

    return {
        "mode": "apply" if apply else "dry-run",
        "policy": {"days": days, "keep": keep, "min_age_hours": min_age_hours},
        "retained_count": retained_count,
        "candidate_count": len(all_candidates),
        "candidate_bytes": sum(e.size_bytes for e in all_candidates),
        "candidates": [
            {
                "path": str(e.path),
                "kind": e.kind,
                "size_bytes": e.size_bytes,
                "mtime_utc": datetime.fromtimestamp(e.effective_mtime, UTC).isoformat(),
            }
            for e in all_candidates
        ],
        "removed": removed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--comfy-dir", type=Path, default=Path("~/comfy-test-output"),
        help="Directory holding per-run ComfyUI test outputs (default: ~/comfy-test-output)",
    )
    parser.add_argument(
        "--html-dir", type=Path, default=Path("/srv/novelai-test"),
        help="Directory holding generated comparison HTML files (default: /srv/novelai-test)",
    )
    parser.add_argument("--no-comfy", action="store_true", help="Skip --comfy-dir")
    parser.add_argument("--no-html", action="store_true", help="Skip --html-dir")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--keep", type=int, default=DEFAULT_KEEP)
    parser.add_argument("--min-age-hours", type=int, default=DEFAULT_MIN_AGE_HOURS)
    parser.add_argument("--apply", action="store_true", help="Actually remove eligible entries")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON report")
    args = parser.parse_args(argv)
    report = run(
        comfy_dir=None if args.no_comfy else args.comfy_dir,
        html_dir=None if args.no_html else args.html_dir,
        days=args.days,
        keep=args.keep,
        min_age_hours=args.min_age_hours,
        apply=args.apply,
    )
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        mb = report["candidate_bytes"] / (1024 * 1024)  # type: ignore[operator]
        print(
            f"[{report['mode']}] candidates={report['candidate_count']} "
            f"retained={report['retained_count']} reclaimable={mb:.1f} MiB"
        )
        for item in report["candidates"]:  # type: ignore[attr-defined]
            print(
                f"  {item['mtime_utc']}  {item['kind']:4}  "
                f"{item['size_bytes']:>10}  {item['path']}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
