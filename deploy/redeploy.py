#!/usr/bin/env python3
"""Redeploy the existing NovelAI host from one committed source revision."""

import argparse
import hashlib
import json
import os
import pwd
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

from prune_releases import (
    LOCK,
    Layout,
    cleanup_lock,
    current_release,
    directory,
    running_api_release,
)

SERVICE = "novelai-api.service"
ORIGIN = "https://www.firesoul.cn"
BASE = "/novelai/"
LOCAL = "http://127.0.0.1:18080"
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"
API_FILES = ("pyproject.toml", "uv.lock", "package.json", "package-lock.json")
DB_SCHEMA_PATH = "apps/api/src/novelai_api/db.py"
OPENAPI_PATH = "apps/api/contracts/openapi.json"
SCHEMA_VERSION_RE = re.compile(r"^SCHEMA_VERSION\s*=\s*(\d+)\s*$", re.MULTILINE)
WEB_FILES = (
    "package.json",
    "package-lock.json",
    "index.html",
    "tsconfig.json",
    "vite.config.ts",
)
SOURCE_PATHS = [
    *(f"apps/api/{name}" for name in API_FILES),
    "apps/api/src",
    *(f"apps/web/{name}" for name in WEB_FILES),
    "apps/web/src",
    "apps/api/contracts/openapi.json",
]
ACTIVE_QUERIES = {
    "generation_jobs": "status IN ('queued','running')",
    "style_experiment_runs": "status IN ('running','stopping')",
    "style_experiment_inflight": "1",
    "character_workflow_revisions": "status IN ('queued','claimed')",
    "character_workflow_advice": "status IN ('queued','claimed')",
    "comfy_runs": "status IN ('running','stopping')",
    "comfy_provision_jobs": "status = 'running'",
    # Remote trainers survive a restart and are re-monitored; local stages do not.
    "comfy_trainings": "status IN ('preparing','uploading','importing')",
    "comfy_training_sets": "status = 'processing'",
}


class DeployError(Exception):
    """A safe operator-facing diagnostic; never include captured process output."""


def clean_env(home: Path, tools_path: str = SYSTEM_PATH) -> dict[str, str]:
    return {
        "PATH": tools_path,
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_OPTIONAL_LOCKS": "0",
        "NPM_CONFIG_USERCONFIG": "/dev/null",
        "NPM_CONFIG_GLOBALCONFIG": str(home / "empty-global.npmrc"),
        "NPM_CONFIG_REGISTRY": "https://registry.npmjs.org/",
        "NPM_CONFIG_STRICT_SSL": "true",
        "UV_NO_CONFIG": "1",
        # Same index as apps/api/pyproject.toml; pypi.org is very slow from this host.
        "UV_DEFAULT_INDEX": "https://mirrors.tencentyun.com/pypi/simple",
        "UV_PYTHON_DOWNLOADS": "never",
    }


def command(args, *, cwd=None, env=None, uid=None, gid=None, timeout=30) -> bytes:
    options = {}
    if uid is not None:
        options = {"user": uid, "group": gid, "extra_groups": [], "umask": 0o077}
    try:
        result = subprocess.run(
            [str(part) for part in args],
            cwd=cwd,
            env=env or clean_env(Path("/nonexistent")),
            check=True,
            capture_output=True,
            timeout=timeout,
            **options,
        )
    except (OSError, subprocess.SubprocessError):
        raise DeployError(
            f"{Path(args[0]).name} failed; child output suppressed"
        ) from None
    return result.stdout


def git(repo: Path, *args) -> bytes:
    return command(
        [
            "/usr/bin/git",
            "-c",
            f"safe.directory={repo}",
            "-c",
            "core.fsmonitor=false",
            "-C",
            repo,
            *args,
        ]
    )


def https_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


@dataclass(frozen=True)
class Source:
    commit: str
    blobs: dict[str, bytes]

    @classmethod
    def read(cls, repo: Path, ref: str = "HEAD"):
        commit = git(
            repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"
        )
        commit = commit.decode().strip()
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise DeployError("Expected a SHA-1 Git commit")
        if git(
            repo,
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--",
            *SOURCE_PATHS,
        ):
            raise DeployError(
                "Application inputs have uncommitted changes; commit them first"
            )
        blobs = {}
        entries = git(repo, "ls-tree", "-r", "-z", commit, "--", *SOURCE_PATHS)
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            metadata, raw_name = entry.split(b"\t", 1)
            mode, kind, oid = metadata.decode().split()
            name = raw_name.decode()
            path = PurePosixPath(name)
            if (
                mode not in {"100644", "100755"}
                or kind != "blob"
                or path.is_absolute()
                or ".." in path.parts
                or any(part.startswith(".env") for part in path.parts)
                or any(ord(char) < 32 for char in name)
            ):
                raise DeployError("Unsafe committed build input")
            blobs[name] = git(repo, "cat-file", "blob", oid)
        required = [
            *(f"apps/api/{name}" for name in API_FILES),
            *(f"apps/web/{name}" for name in WEB_FILES),
            OPENAPI_PATH,
            DB_SCHEMA_PATH,
        ]
        if any(name not in blobs for name in required):
            raise DeployError("Selected revision is missing required build inputs")
        if not all(
            any(name.startswith(f"apps/{app}/src/") for name in blobs)
            for app in ("api", "web")
        ):
            raise DeployError("Selected revision is missing application source")
        source = cls(commit, blobs)
        source.validate_locks()
        source.schema_version()
        return source

    def schema_version(self) -> int:
        data = self.blobs.get(DB_SCHEMA_PATH)
        if data is None:
            raise DeployError("Selected revision is missing database schema module")
        return parse_schema_version(data)

    def validate_locks(self):
        for app in ("api", "web"):
            lock = json.loads(self.blobs[f"apps/{app}/package-lock.json"])
            for entry in lock["packages"].values():
                if "resolved" in entry and (
                    not https_url(entry["resolved"])
                    or not isinstance(entry.get("integrity"), str)
                    or not entry["integrity"]
                ):
                    raise DeployError(
                        "npm lock requires HTTPS archives and integrity hashes"
                    )
        lock = tomllib.loads(self.blobs["apps/api/uv.lock"].decode())
        for package in lock["package"]:
            source = package.get("source", {})
            if "registry" in source and not https_url(source["registry"]):
                raise DeployError("uv registry must use HTTPS")
            if not ("registry" in source or source == {"editable": "."}):
                raise DeployError("uv lock contains an unsupported package source")
            archives = package.get("wheels", []) + (
                [package["sdist"]] if "sdist" in package else []
            )
            if any(
                not https_url(item["url"]) or not item.get("hash") for item in archives
            ):
                raise DeployError("uv lock requires HTTPS archives and hashes")

    def stage(self, app: str, destination: Path):
        prefix = f"apps/{app}/"
        for name, data in self.blobs.items():
            if not name.startswith(prefix) or name == "apps/api/contracts/openapi.json":
                continue
            target = destination / name.removeprefix(prefix)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        expected = {
            name.removeprefix(prefix)
            for name in self.blobs
            if name.startswith(prefix) and name != "apps/api/contracts/openapi.json"
        }
        actual = {
            path.relative_to(destination).as_posix()
            for path in destination.rglob("*")
            if path.is_file()
        }
        if actual != expected:
            raise DeployError(
                "Staged input inventory differs from the committed source"
            )

    def manifest(self):
        return {
            "commit": self.commit,
            "inputs": {
                name: hashlib.sha256(value).hexdigest()
                for name, value in self.blobs.items()
            },
        }


@contextmanager
def status_identity():
    """SQLite's read-only WAL reader can create sidecars; keep them service-owned."""
    original_uid, original_gid = os.geteuid(), os.getegid()
    if original_uid != 0:
        yield
        return
    owner = pwd.getpwnam("novelai")
    try:
        os.setegid(owner.pw_gid)
        os.seteuid(owner.pw_uid)
        yield
    finally:
        # Restore privilege before the group, including when connect/query fails.
        os.seteuid(original_uid)
        os.setegid(original_gid)


def parse_schema_version(data: bytes) -> int:
    try:
        match = SCHEMA_VERSION_RE.search(data.decode("utf-8"))
    except UnicodeDecodeError:
        raise DeployError("Invalid database schema module encoding") from None
    if match is None:
        raise DeployError("Cannot determine SCHEMA_VERSION from database module")
    return int(match.group(1))


def repo_schema_version() -> int:
    path = Path(__file__).resolve().parents[1] / DB_SCHEMA_PATH
    try:
        return parse_schema_version(path.read_bytes())
    except OSError:
        raise DeployError("Cannot read repository database schema version") from None


def active_counts(
    database: Path, *, max_version: int | None = None
) -> dict[str, int]:
    """Read aggregate statuses only; never load application record contents."""
    limit = repo_schema_version() if max_version is None else max_version
    details = database.lstat()
    if not stat.S_ISREG(details.st_mode):
        raise DeployError("Expected a regular SQLite database")
    uri = f"file:{quote(str(database), safe='/')}?mode=ro"
    try:
        with (
            status_identity(),
            closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection,
        ):
            connection.execute("PRAGMA query_only = ON")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if not 3 <= version <= limit:
                raise DeployError(
                    "Unsupported live schema; use a reviewed manual upgrade"
                )
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'table'"
                )
            }
            required = {"generation_jobs", "style_experiment_runs"}
            if version >= 10:
                required.add("style_experiment_inflight")
            if version >= 16:
                required.update(
                    {"character_workflow_revisions", "character_workflow_advice"}
                )
            if version >= 21:
                required.update({"comfy_runs", "comfy_provision_jobs"})
            if version >= 24:
                required.add("comfy_trainings")
            if version >= 27:
                required.add("comfy_training_sets")
            # Register newer migrations here only when they add an active-job table;
            # routine schema bumps inherit their upper bound from db.SCHEMA_VERSION.
            if not required <= tables:
                raise DeployError("Live schema is missing required status tables")
            return {
                table: connection.execute(
                    f"SELECT count(*) FROM {table} WHERE {ACTIVE_QUERIES[table]}"
                ).fetchone()[0]
                for table in sorted(required)
            }
    except sqlite3.Error:
        raise DeployError("Cannot inspect aggregate deployment status") from None


def require_idle(database: Path, *, max_version: int | None = None):
    counts = active_counts(database, max_version=max_version)
    if any(counts.values()):
        raise DeployError(
            f"API is busy; retry when idle. Active counts: {json.dumps(counts)}"
        )


def switch(root: Path, target: Path):
    directory(target)
    if target.parent != root:
        raise DeployError("Release target is outside its expected root")
    link = root.parent / f".current-{uuid.uuid4().hex}"
    try:
        link.symlink_to(target)
        os.replace(link, root.parent / "current")
    finally:
        link.unlink(missing_ok=True)


def regular_tree(root: Path):
    directory(root)
    for parent, dirs, files in os.walk(root, followlinks=False):
        for name in dirs:
            directory(Path(parent) / name)
        for name in files:
            path = Path(parent) / name
            if not stat.S_ISREG(path.lstat().st_mode):
                raise DeployError("Public build output contains a non-regular file")
            yield path


def own_tree(root: Path, uid: int, gid: int, *, public: bool):
    for parent, dirs, files in os.walk(root, followlinks=False):
        for path in [Path(parent), *(Path(parent) / name for name in dirs + files)]:
            details = path.lstat()
            os.chown(path, uid, gid, follow_symlinks=False)
            if public and not stat.S_ISLNK(details.st_mode):
                mode = (
                    0o755
                    if stat.S_ISDIR(details.st_mode) or details.st_mode & 0o111
                    else 0o644
                )
                os.chmod(path, mode)


def publish_assets(web: Path, shared: Path):
    directory(shared)
    directory(web / "assets")
    for path in regular_tree(web / "assets"):
        relative = path.relative_to(web / "assets")
        if len(relative.parts) != 1:
            raise DeployError("Expected flat Vite hashed assets")
        target = shared / relative
        if target.exists() or target.is_symlink():
            if (
                not stat.S_ISREG(target.lstat().st_mode)
                or target.read_bytes() != path.read_bytes()
            ):
                raise DeployError(
                    "Existing immutable asset differs; refusing overwrite"
                )
            continue
        descriptor = os.open(
            target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o644
        )
        with os.fdopen(descriptor, "wb") as output:
            os.fchmod(output.fileno(), 0o644)
            output.write(path.read_bytes())


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, _request, _file, _code, _message, _headers, _newurl):
        return None


def fetch(url: str, *, limit=2 * 1024 * 1024):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(url, headers={"Accept-Encoding": "identity"})
    try:
        response = opener.open(request, timeout=10)
    except urllib.error.HTTPError as response:
        with response:
            return response.code, response.headers, b""
    except (OSError, urllib.error.URLError):
        raise DeployError("Health/static HTTP request failed") from None
    with response:
        if limit == 0:
            return response.status, response.headers, b""
        body = response.read(limit + 1)
        if len(body) > limit:
            raise DeployError("Verification response exceeded its size bound")
        return response.status, response.headers, body


class Host:
    def __init__(self, layout: Layout | None = None):
        layout = layout or Layout()
        self.layout = layout
        self.state = layout.prefix / "var/lib/novelai"
        self.guard = (
            layout.prefix / "run/systemd/system/novelai-api.service.d/90-redeploy.conf"
        )
        operator_uid = int(os.environ.get("SUDO_UID", os.getuid()))
        self.operator = pwd.getpwuid(operator_uid)
        self.path = f"{self.operator.pw_dir}/.local/bin:{SYSTEM_PATH}"
        self.uv = shutil.which("uv", path=self.path)
        self.npm = shutil.which("npm", path=SYSTEM_PATH)

    def systemctl(self, *args, timeout=30):
        return command(["/usr/bin/systemctl", *args], timeout=timeout).decode().strip()

    def prerequisites(self, *, web_only: bool):
        for root in (self.layout.api, self.layout.web, self.layout.assets):
            directory(root)
        api, web = current_release(self.layout.api), current_release(self.layout.web)
        for tool in (
            "/usr/bin/git",
            "/usr/bin/systemctl",
            "/usr/bin/python3.14",
        ):
            if not os.access(tool, os.X_OK):
                raise DeployError(f"Missing prerequisite: {tool}")
        if not self.npm:
            raise DeployError("Install npm on the system PATH")
        if not web_only and not self.uv:
            raise DeployError("Install uv on the operator PATH or in ~/.local/bin")
        if not web_only:
            envfile = self.layout.prefix / "etc/novelai/api.env"
            details = envfile.lstat()  # Metadata only; never read this file.
            if (
                not stat.S_ISREG(details.st_mode)
                or details.st_uid != 0
                or stat.S_IMODE(details.st_mode) != 0o600
            ):
                raise DeployError("api.env must be a root-owned regular mode-0600 file")
            directory(self.state)
            if not stat.S_ISREG((self.state / "novelai.sqlite3").lstat().st_mode):
                raise DeployError("Missing documented SQLite database")
        expected = {
            "User": "novelai",
            "Group": "novelai",
            "WorkingDirectory": "/srv/novelai/current/apps/api",
            "ActiveState": "active",
        }
        for key, value in expected.items():
            if self.systemctl("show", SERVICE, f"--property={key}", "--value") != value:
                raise DeployError(
                    f"Service {key} does not match the documented initialized host"
                )
        expected_commands = {
            "ExecStart": (
                "path=/srv/novelai/current/apps/api/.venv/bin/uvicorn ;",
                "novelai_api.app:app",
                "--host 127.0.0.1",
                "--port 18080",
                "--workers 1",
            ),
            "ExecStartPre": (
                "path=/srv/novelai/current/apps/api/.venv/bin/novelai-admin ;",
                "argv[]=/srv/novelai/current/apps/api/.venv/bin/novelai-admin migrate ;",
            ),
            "EnvironmentFiles": ("/etc/novelai/api.env (ignore_errors=no)",),
        }
        for key, fragments in expected_commands.items():
            value = self.systemctl("show", SERVICE, f"--property={key}", "--value")
            if any(fragment not in value for fragment in fragments):
                raise DeployError(
                    f"Service {key} does not match the documented initialized host"
                )
        if running_api_release(self.layout) != api:
            raise DeployError(
                "Running API does not match current; finish prior recovery first"
            )
        return api, web

    def build(self, source: Source, release: str, scratch: Path, *, web_only: bool):
        api = self.layout.api / release
        web = self.layout.web / release
        if api.exists() or api.is_symlink() or web.exists() or web.is_symlink():
            raise DeployError("Release ID already exists; retry with a fresh timestamp")
        stage = scratch / "web"
        stage.mkdir()
        source.stage("web", stage)
        os.chown(scratch, self.operator.pw_uid, self.operator.pw_gid)
        own_tree(stage, self.operator.pw_uid, self.operator.pw_gid, public=False)
        env = clean_env(scratch, self.path)
        env.update(
            {
                "TMPDIR": str(scratch),
                "NPM_CONFIG_CACHE": str(scratch / "npm-cache"),
                "UV_CACHE_DIR": str(scratch / "uv-cache"),
            }
        )

        def build_command(args, cwd, extra=None):
            return command(
                args,
                cwd=cwd,
                env=env | (extra or {}),
                uid=self.operator.pw_uid,
                gid=self.operator.pw_gid,
                timeout=1800,
            )

        if not web_only:
            api.mkdir(mode=0o755)
            api_app = api / "apps/api"
            api_app.mkdir(parents=True)
            source.stage("api", api_app)
            own_tree(api, self.operator.pw_uid, self.operator.pw_gid, public=False)
            build_command(
                [
                    self.uv,
                    "sync",
                    "--frozen",
                    "--no-dev",
                    "--python",
                    "/usr/bin/python3.14",
                ],
                api_app,
            )
            build_command(
                [self.npm, "ci", "--omit=dev", "--no-audit", "--no-fund"], api_app
            )
            build_command(
                [
                    api_app / ".venv/bin/python",
                    "-c",
                    "from novelai_api.codex_advice import _cli_path; _cli_path()",
                ],
                api_app,
            )
            if OPENAPI_PATH not in source.blobs:
                raise DeployError("Selected revision is missing OpenAPI contract")
            exported = build_command(
                [
                    api_app / ".venv/bin/python",
                    "-c",
                    (
                        "import json; from pathlib import Path; "
                        "from novelai_api.app import create_app; "
                        "from novelai_api.config import Settings; "
                        "print(json.dumps(create_app("
                        "Settings(Path('/nonexistent/absent.sqlite3'), "
                        "'https://contract.example')).openapi(), sort_keys=True))"
                    ),
                ],
                api_app,
            )
            try:
                actual_schema = json.loads(exported)
                expected_schema = json.loads(source.blobs[OPENAPI_PATH])
            except (UnicodeDecodeError, ValueError):
                raise DeployError("Invalid OpenAPI contract JSON") from None
            if actual_schema != expected_schema:
                raise DeployError(
                    "Staged OpenAPI differs from the selected committed contract"
                )
            (api / "release.json").write_text(
                json.dumps(source.manifest(), indent=2) + "\n"
            )
            own_tree(api, 0, 0, public=True)
        build_command([self.npm, "ci", "--no-audit", "--no-fund"], stage)
        build_command(
            [self.npm, "run", "build"], stage, {"NAI_WEB_BASE_PATH": BASE}
        )
        list(regular_tree(stage / "dist"))
        shutil.copytree(stage / "dist", web)
        (web / "release.json").write_text(
            json.dumps(source.manifest(), indent=2) + "\n"
        )
        own_tree(web, 0, 0, public=True)
        publish_assets(web, self.layout.assets)
        return api, web

    @contextmanager
    def stop_guard(self):
        # This affects systemd's kill deadline; it cannot rewrite a running Uvicorn's HTTP timeout.
        self.guard.parent.mkdir(parents=True, exist_ok=True)
        directory(self.guard.parent)
        descriptor = os.open(
            self.guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o644
        )
        self.stop_requested = False
        try:
            with os.fdopen(descriptor, "w") as output:
                output.write("[Service]\nTimeoutStopSec=700\nSendSIGKILL=no\n")
            self.systemctl("daemon-reload")
            for key, value in (("TimeoutStopUSec", "11min 40s"), ("SendSIGKILL", "no")):
                if (
                    self.systemctl("show", SERVICE, f"--property={key}", "--value")
                    != value
                ):
                    raise DeployError("Cannot establish temporary graceful-stop guard")
            yield
        finally:
            failing = sys.exc_info()[0] is not None
            try:
                if (
                    self.stop_requested
                    and self.systemctl("show", SERVICE, "--property=MainPID", "--value")
                    != "0"
                ):
                    print(
                        "API is still stopping: retained no-kill runtime guard at "
                        f"{self.guard}. Remove it only after the process exits, then run "
                        "systemctl daemon-reload.",
                        file=sys.stderr,
                    )
                else:
                    self.guard.unlink()
                    self.systemctl("daemon-reload")
            except Exception:
                print(
                    f"Runtime guard cleanup needs operator review: {self.guard}",
                    file=sys.stderr,
                )
                if not failing:
                    raise DeployError(
                        "Cannot clean up the temporary stop guard"
                    ) from None

    def stop(self):
        self.stop_requested = True
        self.systemctl("stop", SERVICE, timeout=710)
        if self.systemctl("show", SERVICE, "--property=MainPID", "--value") != "0":
            raise DeployError(
                "API has not stopped; no migration or forced kill was attempted"
            )

    def start(self):
        self.systemctl("start", SERVICE, timeout=120)

    def backup(self, old_api: Path, release: str) -> Path:
        owner = pwd.getpwnam("novelai")
        backups = self.state / "backups"
        backups.mkdir(mode=0o700, exist_ok=True)
        directory(backups)
        details = backups.stat()
        if (
            details.st_uid not in (0, owner.pw_uid)
            or stat.S_IMODE(details.st_mode) != 0o700
        ):
            raise DeployError("Backup directory ownership/mode is unsafe")
        os.chown(backups, owner.pw_uid, owner.pw_gid)
        target = backups / f"{release}.sqlite3"
        env = clean_env(self.state)
        env["NAI_SQLITE_PATH"] = str(self.state / "novelai.sqlite3")
        command(
            [old_api / "apps/api/.venv/bin/novelai-admin", "backup", target],
            env=env,
            uid=owner.pw_uid,
            gid=owner.pw_gid,
            timeout=300,
        )
        details = target.lstat()
        if not stat.S_ISREG(details.st_mode) or stat.S_IMODE(details.st_mode) != 0o600:
            raise DeployError("Backup did not produce a private regular snapshot")
        return target

    def verify_api(self, source: Source, expected_api: Path):
        for attempt in range(30):
            try:
                code, _, body = fetch(f"{LOCAL}/api/health/ready", limit=1024)
                if code == 200 and json.loads(body) == {"status": "ok"}:
                    break
            except (DeployError, ValueError):
                pass
            if attempt == 29:
                raise DeployError(
                    "API did not become ready within the health-check window"
                )
            time.sleep(1)
        if running_api_release(self.layout) != expected_api:
            raise DeployError("Running API release differs from the selected release")
        code, _, body = fetch(f"{LOCAL}/openapi.json")
        expected = json.loads(source.blobs["apps/api/contracts/openapi.json"])
        if code != 200 or json.loads(body) != expected:
            raise DeployError(
                "Running OpenAPI differs from the selected committed contract"
            )
        code, _, body = fetch(f"{ORIGIN}{BASE}api/health/ready", limit=1024)
        if code != 200 or json.loads(body) != {"status": "ok"}:
            raise DeployError("Public API proxy readiness failed")
        for url in (f"{LOCAL}/api/generations", f"{ORIGIN}{BASE}api/generations"):
            code, headers, _ = fetch(url, limit=0)
            if code != 401 or "no-store" not in headers.get("Cache-Control", ""):
                raise DeployError("Unauthenticated API boundary verification failed")

    def verify_web(self, web: Path):
        paths = [web / "index.html", *regular_tree(web / "assets")]
        for path in paths:
            suffix = (
                "" if path.name == "index.html" else path.relative_to(web).as_posix()
            )
            code, _, body = fetch(f"{ORIGIN}{BASE}{suffix}", limit=8 * 1024 * 1024)
            if (
                code != 200
                or hashlib.sha256(body).digest()
                != hashlib.sha256(path.read_bytes()).digest()
            ):
                raise DeployError(
                    "Public Web entry/assets differ from the staged release"
                )
        code, _, body = fetch(f"{ORIGIN}{BASE}api/health/ready", limit=1024)
        if code != 200 or json.loads(body) != {"status": "ok"}:
            raise DeployError("API health failed after Web activation")


class Deployment:
    def __init__(self, host: Host, source: Source, release: str, *, web_only=False):
        self.host, self.source, self.release = host, source, release
        self.web_only = web_only
        self.phase = "prerequisites"
        self.stopped = False
        self.new_start_attempted = False
        self.web_switch_attempted = False
        self.old_api = self.old_web = None
        self.backup_path = None

    def progress(self, phase):
        self.phase = phase
        print(f"[{phase}]", flush=True)

    def run(self):
        host = self.host
        with cleanup_lock(LOCK):
            self.old_api, self.old_web = host.prerequisites(web_only=self.web_only)
            try:
                max_schema = None if self.web_only else self.source.schema_version()
                if not self.web_only:
                    require_idle(
                        host.state / "novelai.sqlite3", max_version=max_schema
                    )
                self.progress("build")
                with tempfile.TemporaryDirectory(
                    prefix="novelai-redeploy-", dir="/var/tmp"
                ) as tmp:
                    api, web = host.build(
                        self.source, self.release, Path(tmp), web_only=self.web_only
                    )
                if self.web_only:
                    self.progress("verify-compatible-api")
                    host.verify_api(self.source, self.old_api)
                else:
                    self.progress("idle-check-and-stop")
                    require_idle(
                        host.state / "novelai.sqlite3", max_version=max_schema
                    )
                    with host.stop_guard():
                        host.stop()
                        self.stopped = True
                    require_idle(
                        host.state / "novelai.sqlite3", max_version=max_schema
                    )
                    self.progress("backup")
                    self.backup_path = host.backup(self.old_api, self.release)
                    print(
                        f"Verified private SQLite backup: {self.backup_path}",
                        flush=True,
                    )
                    self.progress("start-new-api")
                    switch(host.layout.api, api)
                    self.new_start_attempted = (
                        True  # Startup/migration may run even if start fails.
                    )
                    host.start()
                    self.progress("verify-api")
                    host.verify_api(self.source, api)
                self.progress("activate-web")
                # A signal can arrive after os.replace commits but before switch returns.
                self.web_switch_attempted = True
                switch(host.layout.web, web)
                host.verify_web(web)
                self.progress("complete")
                print(f"Source: {self.source.commit}\nWeb release: {web}")
                print(f"API release: {self.old_api if self.web_only else api}")
            except BaseException:
                self.recover()
                raise

    def recover(self):
        host = self.host
        if self.web_switch_attempted:
            try:
                switch(host.layout.web, self.old_web)
                print(
                    "Restored previous Web pointer; shared assets retained",
                    file=sys.stderr,
                )
            except Exception:
                print(
                    "Web recovery failed; inspect current symlink metadata",
                    file=sys.stderr,
                )
        if self.new_start_attempted:
            print(
                "New API startup was attempted: API pointer/state retained. Use a forward fix; "
                "do not downgrade API or restore SQLite automatically.",
                file=sys.stderr,
            )
        elif self.stopped:
            try:
                require_idle(
                    host.state / "novelai.sqlite3",
                    max_version=self.source.schema_version(),
                )
                switch(host.layout.api, self.old_api)
                host.start()
                print(
                    "Restarted the previous API before any new startup/migration",
                    file=sys.stderr,
                )
            except Exception:
                print(
                    "Previous API recovery requires operator review; no forced kill or data "
                    "restore attempted",
                    file=sys.stderr,
                )
        # Retain staged releases for diagnosis; the separate expiry policy owns their deletion.


def parser():
    result = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "Run as the normal build operator; full/Web deployment requests sudo. "
            "--check never installs, builds, locks or opens SQLite; "
            "use sudo --check to stat private "
            "configuration metadata. Use an idle maintenance window."
        ),
    )
    result.add_argument(
        "--check", action="store_true", help="Read-only source/host prerequisite check"
    )
    result.add_argument(
        "--web-only",
        action="store_true",
        help="Publish compatible Web without API restart",
    )
    result.add_argument(
        "--ref", default="HEAD", help="Committed Git ref to deploy (default: HEAD)"
    )
    return result


def main(argv=None):
    arguments = parser().parse_args(argv)
    repo = Path(__file__).resolve().parents[1]
    if not arguments.check and os.geteuid() != 0:
        try:
            return subprocess.call(
                [
                    "/usr/bin/sudo",
                    "--",
                    sys.executable,
                    "-B",
                    __file__,
                    *(sys.argv[1:] if argv is None else argv),
                ]
            )
        except OSError:
            print(
                "Cannot invoke sudo; install it or run through sudo as a build operator.",
                file=sys.stderr,
            )
            return 1
    deployment = None
    try:
        source = Source.read(repo, arguments.ref)
        host = Host()
        if arguments.check:
            host.prerequisites(web_only=arguments.web_only)
            print(
                f"Source/host prerequisites passed for {source.commit}. "
                "Idle, backup and HTTP gates run during deployment."
            )
            return 0
        if host.operator.pw_uid == 0:
            raise DeployError(
                "Run from a normal operator account, optionally through sudo"
            )
        release = (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + source.commit[:12]
        )
        deployment = Deployment(host, source, release, web_only=arguments.web_only)

        def interrupted(_number, _frame):
            raise DeployError("Deployment interrupted")

        signal.signal(signal.SIGTERM, interrupted)
        deployment.run()
    except (Exception, KeyboardInterrupt) as error:
        phase = deployment.phase if deployment else "preflight"
        if isinstance(error, PermissionError) and arguments.check:
            message = "Private metadata needs privilege; rerun sudo ./deploy/redeploy.sh --check"
        else:
            message = (
                str(error) if isinstance(error, DeployError) else type(error).__name__
            )
        print(f"Redeployment failed during {phase}: {message}", file=sys.stderr)
        print(
            "Existing private state/configuration was not restored or reset. "
            "Review this phase before retrying; child output and application logs are suppressed.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
