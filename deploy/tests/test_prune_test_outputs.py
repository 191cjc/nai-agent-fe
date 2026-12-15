"""Offline unit tests for scripts/prune-test-outputs.py using synthetic temp trees."""

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "prune-test-outputs.py"
SPEC = importlib.util.spec_from_file_location("prune_test_outputs", SCRIPT)
mod = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)


class PruneTestOutputsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.comfy = self.root / "comfy"
        self.html = self.root / "html"
        self.comfy.mkdir()
        self.html.mkdir()
        # Use a future reference clock so freshly created files' ctime never masks age.
        self.now = time.time() + 100 * mod.DAY

    def _age(self, path: Path, days_ago: float) -> None:
        ts = self.now - days_ago * mod.DAY
        os.utime(path, (ts, ts))

    def test_defaults_and_dry_run_vs_apply(self) -> None:
        kept = self.comfy / "run-new"
        kept.mkdir()
        (kept / "a.bin").write_bytes(b"1234")
        self._age(kept / "a.bin", 5)
        self._age(kept, 5)

        old = self.comfy / "run-old"
        old.mkdir()
        (old / "b.bin").write_bytes(b"123456")
        self._age(old / "b.bin", 30)
        self._age(old, 30)

        index = self.html / "index.html"
        index.write_text("synthetic")
        self._age(index, 60)
        new_html = self.html / "new.html"
        new_html.write_text("synthetic")
        self._age(new_html, 5)
        old_html = self.html / "old.html"
        old_html.write_text("synthetic")
        self._age(old_html, 60)
        thumb_dir = self.html / "thumb"
        thumb_dir.mkdir()
        self._age(thumb_dir, 60)

        report = mod.run(
            comfy_dir=self.comfy, html_dir=self.html, days=14, keep=1, now=self.now, apply=False
        )
        # Note: newly created files have ctime ~ real now (= self.now - 100d), so effective_mtime
        # equals mtime when mtime > ctime (e.g., 5d and 30d ago).
        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(
            {c["path"] for c in report["candidates"]}, {str(old), str(old_html)}
        )
        self.assertTrue(old.exists() and old_html.exists())

        applied = mod.run(
            comfy_dir=self.comfy, html_dir=self.html, days=14, keep=1, now=self.now, apply=True
        )
        self.assertEqual(set(applied["removed"]), {str(old), str(old_html)})
        self.assertFalse(old.exists() or old_html.exists())
        self.assertTrue(
            kept.exists() and new_html.exists() and index.exists() and thumb_dir.exists()
        )

    def test_keep_count_and_nested_recent_file_protect_dir(self) -> None:
        d1 = self.comfy / "d1"
        d1.mkdir()
        nested = d1 / "sub"
        nested.mkdir()
        f = nested / "fresh.bin"
        f.write_bytes(b"x")
        self._age(f, 1)  # recently written inside old parent dir
        self._age(nested, 40)
        self._age(d1, 40)

        d2 = self.comfy / "d2"
        d2.mkdir()
        self._age(d2, 50)
        d3 = self.comfy / "d3"
        d3.mkdir()
        self._age(d3, 60)

        report = mod.run(
            comfy_dir=self.comfy, html_dir=None, days=14, keep=2, now=self.now, apply=True
        )
        # d1 protected by nested mtime (1d); d2 protected as 2nd newest; d3 pruned.
        self.assertEqual(report["removed"], [str(d3)])
        self.assertTrue(d1.exists() and d2.exists())

    def test_min_age_hours_blocks_even_when_days_zero(self) -> None:
        recent = self.html / "recent.html"
        recent.write_text("x")
        self._age(recent, 0.2)  # 4.8 hours ago
        report = mod.run(
            comfy_dir=None, html_dir=self.html, days=0, keep=0, min_age_hours=24,
            now=self.now, apply=False,
        )
        self.assertEqual(report["candidates"], [])

    def test_symlinks_skipped_and_embedded_symlink_not_followed(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        sentinel = outside / "keep.txt"
        sentinel.write_text("safe")

        top_link = self.comfy / "link-run"
        top_link.symlink_to(outside, target_is_directory=True)

        old = self.comfy / "old-run"
        old.mkdir()
        (old / "escape").symlink_to(outside, target_is_directory=True)
        self._age(old, 40)

        report = mod.run(
            comfy_dir=self.comfy, html_dir=None, days=14, keep=0, now=self.now, apply=True
        )
        self.assertEqual(report["removed"], [str(old)])
        self.assertTrue(top_link.is_symlink())
        self.assertEqual(sentinel.read_text(), "safe")

    def test_symlink_root_rejected(self) -> None:
        link_root = self.root / "link-root"
        link_root.symlink_to(self.comfy, target_is_directory=True)
        with self.assertRaises(ValueError):
            mod.run(comfy_dir=link_root, html_dir=None, now=self.now)

    def test_cli_defaults_to_dry_run(self) -> None:
        old = self.html / "a.html"
        old.write_text("x")
        self._age(old, 40)
        buf = io.StringIO()
        with patch.object(mod.time, "time", return_value=self.now), contextlib.redirect_stdout(buf):
            rc = mod.main(["--no-comfy", "--html-dir", str(self.html), "--keep", "0", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["mode"], "dry-run")
        self.assertTrue(old.exists())


if __name__ == "__main__":
    unittest.main()
