"""Redeployment checks use synthetic state and mocked host commands exclusively."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))
SPEC = importlib.util.spec_from_file_location("redeploy", DEPLOY / "redeploy.py")
redeploy = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = redeploy
SPEC.loader.exec_module(redeploy)


class SyntheticTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="redeploy-test-", dir="/var/tmp"
        )
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)


class SourceTests(SyntheticTest):
    def setUp(self):
        super().setUp()
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.email", "synthetic@example.invalid")
        self.git("config", "user.name", "Synthetic")
        for app, files in (("api", redeploy.API_FILES), ("web", redeploy.WEB_FILES)):
            directory = self.repo / "apps" / app
            (directory / "src").mkdir(parents=True)
            for name in files:
                (directory / name).write_text("synthetic")
            (directory / "package-lock.json").write_text(
                json.dumps(
                    {
                        "packages": {
                            "node_modules/fake": {
                                "resolved": "https://example.invalid/fake.tgz",
                                "integrity": "sha512-synthetic",
                            }
                        }
                    }
                )
            )
            (directory / "src/main").write_text("synthetic source")
        (self.repo / "apps/api/uv.lock").write_text(
            '[[package]]\nname="synthetic"\nsource={editable="."}\n'
        )
        (self.repo / "apps/api/contracts").mkdir()
        (self.repo / "apps/api/contracts/openapi.json").write_text(
            '{"openapi":"synthetic"}'
        )
        db_dir = self.repo / "apps/api/src/novelai_api"
        db_dir.mkdir(parents=True)
        (db_dir / "db.py").write_text(
            f"SCHEMA_VERSION = {redeploy.repo_schema_version()}\n"
        )
        (self.repo / ".gitignore").write_text(".env*\n")
        self.commit()

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args],
            check=True,
            capture_output=True,
            env=redeploy.clean_env(self.root),
        ).stdout

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "synthetic")

    def test_stages_exact_commit_excluding_env_and_unrelated_workspace_edits(self):
        (self.repo / "apps/web/.env.local").write_text("SYNTHETIC_SECRET=sentinel")
        (self.repo / ".trellis").mkdir()
        (self.repo / ".trellis/unrelated.md").write_text("other task")
        source = redeploy.Source.read(self.repo)
        stage = self.root / "stage"
        source.stage("web", stage)
        self.assertFalse((stage / ".env.local").exists())
        self.assertEqual((stage / "src/main").read_text(), "synthetic source")
        self.assertNotIn(b"sentinel", b"".join(source.blobs.values()))
        self.assertEqual(source.commit, self.git("rev-parse", "HEAD").decode().strip())

    def test_rejects_tracked_and_new_source_changes(self):
        path = self.repo / "apps/web/src/main"
        path.write_text("modified")
        with self.assertRaisesRegex(redeploy.DeployError, "uncommitted"):
            redeploy.Source.read(self.repo)
        path.write_text("synthetic source")
        (self.repo / "apps/web/src/new").write_text("new source")
        with self.assertRaisesRegex(redeploy.DeployError, "uncommitted"):
            redeploy.Source.read(self.repo)

    def test_explicit_ref_remains_one_snapshot_and_rejects_symlink_inputs(self):
        previous = self.git("rev-parse", "HEAD").decode().strip()
        path = self.repo / "apps/web/src/main"
        path.write_text("next source")
        self.commit()
        source = redeploy.Source.read(self.repo, previous)
        self.assertEqual(source.blobs["apps/web/src/main"], b"synthetic source")
        path.unlink()
        path.symlink_to("/etc/passwd")
        self.commit()
        with self.assertRaisesRegex(redeploy.DeployError, "Unsafe"):
            redeploy.Source.read(self.repo)

    def test_rejects_insecure_dependency_archives(self):
        source = redeploy.Source.read(self.repo)
        blobs = source.blobs.copy()
        name = "apps/web/package-lock.json"
        blobs[name] = blobs[name].replace(b"https://", b"http://")
        with self.assertRaisesRegex(redeploy.DeployError, "HTTPS"):
            redeploy.Source(source.commit, blobs).validate_locks()


class PrivacyAndFilesystemTests(SyntheticTest):
    def database(self):
        path = self.root / "synthetic.sqlite3"
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=21")
            for table in redeploy.ACTIVE_QUERIES:
                connection.execute(
                    f"CREATE TABLE {table}(status TEXT, private_payload TEXT)"
                )
            connection.execute(
                "INSERT INTO generation_jobs VALUES ('running', 'synthetic secret')"
            )
            connection.commit()
        return path

    def test_idle_gate_reads_only_status_counts_and_fails_closed(self):
        path = self.database()
        connect = sqlite3.connect
        statements = []

        def traced(*args, **kwargs):
            connection = connect(*args, **kwargs)
            connection.set_trace_callback(statements.append)
            return connection

        with patch.object(redeploy.sqlite3, "connect", side_effect=traced):
            with self.assertRaisesRegex(redeploy.DeployError, '"generation_jobs": 1'):
                redeploy.require_idle(path)
        self.assertFalse(
            any(
                "private_payload" in item or "synthetic secret" in item
                for item in statements
            )
        )
        with contextlib.closing(connect(path)) as connection:
            connection.execute("DROP TABLE character_workflow_advice")
            connection.commit()
        with self.assertRaisesRegex(redeploy.DeployError, "missing"):
            redeploy.active_counts(path)

    def test_status_preflight_accepts_latest_and_refuses_future_schema(self):
        path = self.database()
        self.assertEqual(redeploy.active_counts(path)["generation_jobs"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("INSERT INTO comfy_runs VALUES ('stopping', 'synthetic')")
            connection.execute("INSERT INTO comfy_provision_jobs VALUES ('running', 'x')")
            connection.execute("INSERT INTO comfy_provision_jobs VALUES ('failed', 'x')")
            connection.commit()
        counts = redeploy.active_counts(path)
        self.assertEqual((counts["comfy_runs"], counts["comfy_provision_jobs"]), (1, 1))
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=19")
        self.assertNotIn("comfy_runs", redeploy.active_counts(path))
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=22")
        # Schema 22 only adds dataset collections: no new busy-status table.
        self.assertEqual(redeploy.active_counts(path)["comfy_runs"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=23")
        # Schema 23 only adds scene presets/columns: comfy_runs stays the busy table.
        self.assertEqual(redeploy.active_counts(path)["comfy_runs"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=24")
        # Schema 24 adds trainings; remote "training" survives a restart, local stages block.
        self.assertEqual(redeploy.active_counts(path)["comfy_trainings"], 0)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("DROP TABLE comfy_trainings")
        with self.assertRaisesRegex(redeploy.DeployError, "missing required status"):
            redeploy.active_counts(path)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("CREATE TABLE comfy_trainings (status TEXT, id TEXT)")
            for status in ("training", "uploading", "succeeded", "importing"):
                connection.execute("INSERT INTO comfy_trainings VALUES (?, 'x')", (status,))
            connection.commit()
        self.assertEqual(redeploy.active_counts(path)["comfy_trainings"], 2)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=25")
        # Schema 25 only adds style presets (no status table).
        self.assertEqual(redeploy.active_counts(path)["comfy_trainings"], 2)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=26")
        # Schema 26 only adds uploaded repaint bases (no status table).
        self.assertEqual(redeploy.active_counts(path)["comfy_trainings"], 2)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=27")
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 0)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("DROP TABLE comfy_training_sets")
        with self.assertRaisesRegex(redeploy.DeployError, "missing required status"):
            redeploy.active_counts(path)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("CREATE TABLE comfy_training_sets (status TEXT, id TEXT)")
            for status in ("processing", "ready", "failed"):
                connection.execute("INSERT INTO comfy_training_sets VALUES (?, 'x')", (status,))
            connection.commit()
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=28")
        # Schema 28 only adds dataset review requests & per-image caption tag edits (no busy-status table).
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=29")
        # Schema 29 only adds review tag filters and applied tags (no busy-status table).
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=30")
        # Schema 30 only extends style_experiment_runs lane check (no new busy-status table).
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=31")
        # Schema 31 only adds nullable gemini_run_id on launches (no new busy-status table).
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=32")
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=33")
        # Schema 33 only adds comfy_run_item_plans and comfy_runs.recipe_snapshots_json (no new busy-status table).
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=34")
        # Schema 34 only adds tag_glossary (no new busy-status table).
        self.assertEqual(redeploy.active_counts(path)["comfy_training_sets"], 1)
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=35")
        with self.assertRaisesRegex(redeploy.DeployError, "Unsupported live schema"):
            redeploy.active_counts(path)

    def test_shared_assets_preserve_old_bytes_and_refuse_collision_or_symlink(self):
        web = self.root / "web"
        assets = web / "assets"
        assets.mkdir(parents=True)
        shared = self.root / "shared"
        shared.mkdir()
        (shared / "old-12345678.js").write_text("old")
        (assets / "new-12345678.js").write_text("new")
        redeploy.publish_assets(web, shared)
        self.assertEqual((shared / "old-12345678.js").read_text(), "old")
        (assets / "new-12345678.js").write_text("different")
        with self.assertRaisesRegex(redeploy.DeployError, "overwrite"):
            redeploy.publish_assets(web, shared)
        (assets / "new-12345678.js").unlink()
        (assets / "linked.js").symlink_to(shared / "old-12345678.js")
        with self.assertRaisesRegex(redeploy.DeployError, "non-regular"):
            redeploy.publish_assets(web, shared)

    def test_status_reader_creates_wal_sidecars_only_under_service_identity(self):
        path = self.database()
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
        self.assertFalse(Path(f"{path}-shm").exists())
        owner = SimpleNamespace(pw_uid=os.geteuid(), pw_gid=os.getegid())
        identity = [0, 333]
        connect = sqlite3.connect

        def service_connect(*args, **kwargs):
            self.assertEqual(identity, [owner.pw_uid, owner.pw_gid])
            return connect(*args, **kwargs)

        with (
            patch.object(redeploy.os, "geteuid", side_effect=lambda: identity[0]),
            patch.object(redeploy.os, "getegid", side_effect=lambda: identity[1]),
            patch.object(
                redeploy.os,
                "seteuid",
                side_effect=lambda value: identity.__setitem__(0, value),
            ),
            patch.object(
                redeploy.os,
                "setegid",
                side_effect=lambda value: identity.__setitem__(1, value),
            ),
            patch.object(redeploy.pwd, "getpwnam", return_value=owner),
            patch.object(redeploy.sqlite3, "connect", side_effect=service_connect),
        ):
            self.assertEqual(redeploy.active_counts(path)["generation_jobs"], 1)
        self.assertEqual(identity, [0, 333])
        for suffix in ("-wal", "-shm"):
            self.assertEqual(Path(f"{path}{suffix}").stat().st_uid, owner.pw_uid)

    def test_status_reader_restores_credentials_when_sqlite_fails(self):
        path = self.database()
        identity = [0, 333]
        owner = SimpleNamespace(pw_uid=1234, pw_gid=5678)
        with (
            patch.object(redeploy.os, "geteuid", side_effect=lambda: identity[0]),
            patch.object(redeploy.os, "getegid", side_effect=lambda: identity[1]),
            patch.object(
                redeploy.os,
                "seteuid",
                side_effect=lambda value: identity.__setitem__(0, value),
            ),
            patch.object(
                redeploy.os,
                "setegid",
                side_effect=lambda value: identity.__setitem__(1, value),
            ),
            patch.object(redeploy.pwd, "getpwnam", return_value=owner),
            patch.object(
                redeploy.sqlite3,
                "connect",
                side_effect=sqlite3.OperationalError("synthetic"),
            ),
        ):
            with self.assertRaisesRegex(redeploy.DeployError, "aggregate"):
                redeploy.active_counts(path)
        self.assertEqual(identity, [0, 333])

    def test_clean_environment_does_not_inherit_keys_or_installer_overrides(self):
        with patch.dict(
            os.environ,
            {
                "NAI_CODEX_API_KEY": "sentinel",
                "NODE_OPTIONS": "bad",
                "UV_INSECURE_HOST": "*",
                "npm_config_registry": "http://bad",
            },
        ):
            env = redeploy.clean_env(self.root)
        self.assertNotIn("sentinel", str(env))
        self.assertNotIn("NODE_OPTIONS", env)
        self.assertNotIn("UV_INSECURE_HOST", env)
        self.assertEqual(env["NPM_CONFIG_STRICT_SSL"], "true")

    def test_assets_are_world_readable_even_with_private_operator_umask(self):
        web, shared = self.root / "web", self.root / "shared"
        (web / "assets").mkdir(parents=True)
        shared.mkdir()
        (web / "assets/bundle-12345678.js").write_text("synthetic")
        script = (
            f"import sys; sys.path.insert(0, {str(DEPLOY)!r}); "
            "from pathlib import Path; from redeploy import publish_assets; "
            f"publish_assets(Path({str(web)!r}), Path({str(shared)!r}))"
        )
        subprocess.run(
            [sys.executable, "-B", "-c", script],
            check=True,
            umask=0o077,
            env=redeploy.clean_env(self.root),
        )
        self.assertEqual((shared / "bundle-12345678.js").stat().st_mode & 0o777, 0o644)

    def test_auth_probe_does_not_read_an_unexpected_success_body(self):
        class Response:
            status = 200
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                pass

            def read(self, *_args):
                raise AssertionError("Private body must not be read")

        with patch.object(redeploy.urllib.request, "build_opener") as build:
            build.return_value.open.return_value = Response()
            status, _, body = redeploy.fetch(
                "https://example.invalid/api/generations", limit=0
            )
        self.assertEqual((status, body), (200, b""))


class FakeHost:
    def __init__(self, root, fail=None):
        self.layout = redeploy.Layout(root)
        self.state = root / "var/lib/novelai"
        self.events = []
        self.fail = fail
        for directory in (self.layout.api, self.layout.web, self.layout.assets):
            directory.mkdir(parents=True)
        self.old_api = self.layout.api / "20260101T000000Z-abcdef0"
        self.old_web = self.layout.web / "20260101T000000Z-abcdef0"
        for directory in (self.old_api, self.old_web):
            directory.mkdir()
        (self.layout.api.parent / "current").symlink_to(self.old_api)
        (self.layout.web.parent / "current").symlink_to(self.old_web)

    def record(self, event):
        self.events.append(event)
        if self.fail == event:
            raise redeploy.DeployError(f"synthetic {event} failure")

    def prerequisites(self, **_kwargs):
        self.record("prerequisites")
        return self.old_api, self.old_web

    def build(self, _source, release, scratch, **_kwargs):
        self.scratch = scratch
        self.record("build")
        api = self.layout.api / release
        web = self.layout.web / release
        api.mkdir()
        web.mkdir()
        return api, web

    @contextlib.contextmanager
    def stop_guard(self):
        self.record("guard")
        yield
        self.record("remove-guard")

    def stop(self):
        self.record("stop")

    def backup(self, *_args):
        self.record("backup")
        return self.state / "backups/synthetic.sqlite3"

    def start(self):
        self.record("start")

    def verify_api(self, _source, _release):
        self.record("verify-api")

    def verify_web(self, _release):
        self.record("verify-web")


class FlowTests(SyntheticTest):
    def run_flow(self, fail=None, web_only=False, idle_failure_at=None):
        host = FakeHost(self.root, fail)
        source = redeploy.Source(
            "abcdef0123456789",
            {
                redeploy.DB_SCHEMA_PATH: (
                    f"SCHEMA_VERSION = {redeploy.repo_schema_version()}\n"
                ).encode()
            },
        )
        flow = redeploy.Deployment(
            host, source, "20350101T000000Z-abcdef0", web_only=web_only
        )
        self.idle_calls = 0

        def idle(_database, **_kwargs):
            self.idle_calls += 1
            host.record("idle")
            if self.idle_calls == idle_failure_at:
                raise redeploy.DeployError("synthetic busy")

        self.flow, self.host = flow, host
        with (
            patch.object(redeploy, "LOCK", self.root / "lock"),
            patch.object(redeploy, "require_idle", side_effect=idle),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            if fail or idle_failure_at:
                with self.assertRaises(redeploy.DeployError):
                    flow.run()
            else:
                flow.run()
        return host

    def test_full_success_orders_backup_api_and_web_and_removes_scratch(self):
        host = self.run_flow()
        self.assertLess(host.events.index("backup"), host.events.index("start"))
        self.assertLess(
            host.events.index("verify-api"), host.events.index("verify-web")
        )
        self.assertEqual(
            (host.layout.api.parent / "current").resolve().name,
            "20350101T000000Z-abcdef0",
        )
        self.assertFalse(host.scratch.exists())

    def test_build_failure_and_both_busy_checks_keep_service_and_pointers(self):
        for kwargs in (
            {"fail": "build"},
            {"idle_failure_at": 1},
            {"idle_failure_at": 2},
        ):
            with self.subTest(kwargs=kwargs):
                child = self.root / str(len(list(self.root.iterdir())))
                child.mkdir()
                original = self.root
                self.root = child
                host = self.run_flow(**kwargs)
                self.root = original
                self.assertNotIn("stop", host.events)
                self.assertEqual(
                    (host.layout.api.parent / "current").resolve(), host.old_api
                )
                self.assertEqual(
                    (host.layout.web.parent / "current").resolve(), host.old_web
                )

    def test_backup_failure_recovers_only_old_api_before_new_start(self):
        host = self.run_flow(fail="backup")
        self.assertEqual(host.events.count("start"), 1)
        self.assertFalse(self.flow.new_start_attempted)
        self.assertEqual((host.layout.api.parent / "current").resolve(), host.old_api)

    def test_failed_new_start_or_verification_never_downgrades_or_restarts_api(self):
        for failure in ("start", "verify-api", "verify-web"):
            with self.subTest(failure=failure):
                child = self.root / failure
                child.mkdir()
                original = self.root
                self.root = child
                host = self.run_flow(fail=failure)
                self.root = original
                self.assertEqual(host.events.count("start"), 1)
                self.assertNotEqual(
                    (host.layout.api.parent / "current").resolve(), host.old_api
                )
                self.assertEqual(
                    (host.layout.web.parent / "current").resolve(), host.old_web
                )

    def test_web_only_never_stops_backs_up_or_inspects_sqlite(self):
        host = self.run_flow(web_only=True)
        self.assertEqual(self.idle_calls, 0)
        self.assertNotIn("stop", host.events)
        self.assertNotIn("start", host.events)
        self.assertNotIn("backup", host.events)
        self.assertEqual((host.layout.api.parent / "current").resolve(), host.old_api)

    def test_competing_cleanup_lock_prevents_build_and_stop(self):
        host = FakeHost(self.root)
        flow = redeploy.Deployment(
            host, redeploy.Source("a" * 40, {}), "20350101T000000Z"
        )
        lock = self.root / "lock"
        with redeploy.cleanup_lock(lock), patch.object(redeploy, "LOCK", lock):
            with self.assertRaises(BlockingIOError):
                flow.run()
        self.assertEqual(host.events, [])

    def test_interrupt_after_atomic_web_switch_restores_previous_pointer(self):
        host = FakeHost(self.root)
        release = "20350101T000000Z-abcdef0"
        flow = redeploy.Deployment(
            host, redeploy.Source("a" * 40, {}), release, web_only=True
        )
        original_switch = redeploy.switch

        def interrupted_switch(root, target):
            original_switch(root, target)
            if target == host.layout.web / release:
                raise KeyboardInterrupt

        with (
            patch.object(redeploy, "LOCK", self.root / "lock"),
            patch.object(redeploy, "switch", side_effect=interrupted_switch),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(KeyboardInterrupt):
                flow.run()
        self.assertEqual((host.layout.web.parent / "current").resolve(), host.old_web)
        self.assertNotIn("stop", host.events)
        self.assertNotIn("start", host.events)


class StopGuardTests(SyntheticTest):
    def test_guard_is_removed_after_stop_but_retained_if_process_is_still_stopping(
        self,
    ):
        for pid in ("0", "123"):
            host = redeploy.Host(redeploy.Layout(self.root / pid))

            def systemctl(*args, pid=pid, **_kwargs):
                if "--property=TimeoutStopUSec" in args:
                    return "11min 40s"
                if "--property=SendSIGKILL" in args:
                    return "no"
                if "--property=MainPID" in args:
                    return pid
                return ""

            with (
                patch.object(host, "systemctl", side_effect=systemctl),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                with host.stop_guard():
                    host.stop_requested = True
            self.assertEqual(host.guard.exists(), pid != "0")

    def test_check_does_not_connect_sqlite_create_lock_or_build_scratch(self):
        source = redeploy.Source("a" * 40, {})
        with (
            patch.object(redeploy.Source, "read", return_value=source),
            patch.object(redeploy.Host, "prerequisites"),
            patch.object(
                redeploy.sqlite3, "connect", side_effect=AssertionError("SQLite")
            ),
            patch.object(redeploy, "cleanup_lock", side_effect=AssertionError("lock")),
            patch.object(
                redeploy.tempfile,
                "TemporaryDirectory",
                side_effect=AssertionError("tmp"),
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(redeploy.main(["--check"]), 0)


class BuildTests(SyntheticTest):
    @unittest.skipUnless(
        shutil.which("npm", path=redeploy.SYSTEM_PATH), "npm is not installed"
    )
    def test_clean_npm_install_and_build_use_system_path(self):
        package = {
            "name": "synthetic-redeploy",
            "version": "1.0.0",
            "scripts": {
                "build": (
                    "node -e \"const fs = require('fs'); "
                    "fs.mkdirSync('dist/assets', {recursive: true}); "
                    "fs.writeFileSync('dist/index.html', 'synthetic'); "
                    "fs.writeFileSync('dist/assets/test-12345678.js', 'synthetic');\""
                )
            },
        }
        source = redeploy.Source(
            "a" * 40,
            {
                "apps/web/package.json": json.dumps(package).encode(),
                "apps/web/package-lock.json": json.dumps(
                    {
                        "name": package["name"],
                        "version": "1.0.0",
                        "lockfileVersion": 3,
                        "packages": {
                            "": {"name": package["name"], "version": "1.0.0"}
                        },
                    }
                ).encode(),
            },
        )
        with patch.dict(os.environ, {"PATH": "/nonexistent"}):
            host = redeploy.Host(redeploy.Layout(self.root))
        for directory in (host.layout.api, host.layout.web, host.layout.assets):
            directory.mkdir(parents=True)
        scratch = self.root / "scratch"
        scratch.mkdir()
        # These represent isolated installer configurations, never host configs.
        (scratch / ".npmrc").write_text("registry=http://synthetic.invalid\n")
        run_command = redeploy.command

        def local_command(args, **kwargs):
            # The host build drops root's identity; this fixture runs as the tester.
            kwargs.pop("uid", None)
            kwargs.pop("gid", None)
            kwargs["env"] |= {"NPM_CONFIG_OFFLINE": "true"}
            return run_command(args, **kwargs)

        with (
            patch.object(redeploy.os, "chown"),
            patch.object(redeploy, "own_tree"),
            patch.object(redeploy, "command", side_effect=local_command),
        ):
            _, web = host.build(
                source, "20350101T000000Z-abcdef0", scratch, web_only=True
            )
        self.assertEqual((web / "index.html").read_text(), "synthetic")
        self.assertEqual(
            (host.layout.assets / "test-12345678.js").read_text(), "synthetic"
        )

    def test_repo_schema_version_matches_latest_migration_and_max_version_override(self):
        migrations = sorted(
            (Path(__file__).resolve().parents[2] / "apps/api/src/novelai_api/migrations").glob(
                "*.sql"
            )
        )
        latest = int(migrations[-1].name.split("_", 1)[0])
        self.assertEqual(redeploy.repo_schema_version(), latest)
        path = self.root / "override.sqlite3"
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA user_version=3")
            connection.execute("CREATE TABLE generation_jobs (status TEXT)")
            connection.execute("CREATE TABLE style_experiment_runs (status TEXT)")
        self.assertEqual(
            redeploy.active_counts(path, max_version=3)["generation_jobs"], 0
        )
        with self.assertRaises(redeploy.DeployError):
            redeploy.active_counts(path, max_version=2)

    def test_build_rejects_mismatched_openapi_before_stopping_service(self):
        source = redeploy.Source(
            "b" * 40,
            {
                redeploy.DB_SCHEMA_PATH: b"SCHEMA_VERSION = 33\n",
                redeploy.OPENAPI_PATH: b'{"openapi":"expected"}',
                "apps/api/src/main.py": b"",
            },
        )
        host = redeploy.Host(redeploy.Layout(self.root))
        for directory in (host.layout.api, host.layout.web, host.layout.assets):
            directory.mkdir(parents=True)
        scratch = self.root / "scratch"
        scratch.mkdir()

        def fake_command(args, **_kwargs):
            if any("openapi()" in str(part) for part in args):
                return b'{"openapi":"drifted"}\n'
            return b""

        with (
            patch.object(redeploy.os, "chown"),
            patch.object(redeploy, "own_tree"),
            patch.object(redeploy, "command", side_effect=fake_command),
            self.assertRaisesRegex(redeploy.DeployError, "Staged OpenAPI differs"),
        ):
            host.build(source, "20350101T000000Z-abcdef0", scratch, web_only=False)


if __name__ == "__main__":
    unittest.main()
