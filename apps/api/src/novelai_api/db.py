"""Explicit, versioned migrations and short-lived SQLite connections."""

import os
import sqlite3
import stat
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

SCHEMA_VERSION = 34
_MAX_TRACKED_PATHS = 256
_WRITE_GEN_LOCK = threading.Lock()
_WRITE_GENERATION: dict[Path, int] = {}
_GLOBAL_WRITE_SEQ = 0


def _bump_write_generation(path: Path) -> None:
    global _GLOBAL_WRITE_SEQ
    with _WRITE_GEN_LOCK:
        _GLOBAL_WRITE_SEQ += 1
        _WRITE_GENERATION.pop(path, None)
        _WRITE_GENERATION[path] = _GLOBAL_WRITE_SEQ
        if len(_WRITE_GENERATION) > _MAX_TRACKED_PATHS:
            _WRITE_GENERATION.pop(next(iter(_WRITE_GENERATION)))


def _stat_token(path: Path) -> tuple[int, int, int] | None:
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (info.st_ino, info.st_mtime_ns, info.st_size)


def _restrict_existing_file(path: Path, *, missing_ok: bool = False) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        if missing_ok:
            return
        raise
    try:
        file_stat = os.fstat(descriptor)
        if not stat.S_ISREG(file_stat.st_mode):
            raise OSError(f"SQLite path is not a regular file: {path}")
        if os.name == "posix":
            mode = stat.S_IMODE(file_stat.st_mode)
            restricted_mode = mode & 0o600
            if mode != restricted_mode:
                os.fchmod(descriptor, restricted_mode)
    finally:
        os.close(descriptor)


class Database:
    def __init__(self, path: Path):
        self.path = path.expanduser().resolve()

    def cache_stamp(
        self,
    ) -> tuple[int, tuple[int, int, int] | None, tuple[int, int, int] | None]:
        """Cheap freshness token combining in-process write count and DB/WAL stats."""
        with _WRITE_GEN_LOCK:
            generation = _WRITE_GENERATION.get(self.path, 0)
        return (generation, _stat_token(self.path), _stat_token(Path(f"{self.path}-wal")))

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        uri = f"file:{quote(str(self.path), safe='/')}?mode=rw"
        connection = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.execute("PRAGMA cache_size = -16000")
            connection.execute("PRAGMA temp_store = MEMORY")
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            if write:
                connection.commit()
                _bump_write_generation(self.path)
        except BaseException:
            if write:
                connection.rollback()
            raise
        finally:
            connection.close()

    def migrate(self) -> None:
        for directory in reversed((self.path.parent, *self.path.parent.parents)):
            directory.mkdir(mode=0o700, exist_ok=True)
        try:
            descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            _restrict_existing_file(self.path)
        else:
            os.close(descriptor)
        for suffix in ("-wal", "-shm"):
            _restrict_existing_file(Path(f"{self.path}{suffix}"), missing_ok=True)
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.execute("PRAGMA foreign_keys = ON")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"Unsupported SQLite schema version: {version}")
            for next_version, filename in (
                (1, "0001_auth.sql"),
                (2, "0002_generations.sql"),
                (3, "0003_style_experiments.sql"),
                (4, "0004_prompt_snapshots.sql"),
                (5, "0005_provider_requests.sql"),
                (6, "0006_reference_images.sql"),
                (7, "0007_discarded_images.sql"),
                (8, "0008_experiment_names.sql"),
                (9, "0009_run_queue.sql"),
                (10, "0010_run_inflight.sql"),
                (11, "0011_run_parallelism.sql"),
                (12, "0012_caption_overrides.sql"),
                (13, "0013_purged_images.sql"),
                (14, "0014_dataset_recipes.sql"),
                (15, "0015_provider_image_links.sql"),
                (16, "0016_character_workflows.sql"),
                (17, "0017_four_view_workflows.sql"),
                (18, "0018_experiment_membership.sql"),
                (19, "0019_workflow_dataset_modes.sql"),
                (20, "0020_mirrored_images.sql"),
                (21, "0021_comfy.sql"),
                (22, "0022_dataset_collections.sql"),
                (23, "0023_comfy_scenes.sql"),
                (24, "0024_comfy_trainings.sql"),
                (25, "0025_style_presets.sql"),
                (26, "0026_comfy_base_uploads.sql"),
                (27, "0027_comfy_training_sets.sql"),
                (28, "0028_dataset_review_requests.sql"),
                (29, "0029_review_tag_filters.sql"),
                (30, "0030_gemini_lane.sql"),
                (31, "0031_workflow_gemini_branch.sql"),
                (32, "0032_comfy_anima.sql"),
                (33, "0033_comfy_run_variants.sql"),
                (34, "0034_tag_glossary.sql"),
            ):
                if version >= next_version:
                    continue
                script = files("novelai_api").joinpath("migrations", filename).read_text()
                try:
                    connection.executescript(script)
                    if next_version == 18:
                        # The SQL leaves its transaction open: validation/backfill and
                        # the version marker must commit together, including on retry.
                        self._backfill_experiment_membership(connection)
                        connection.execute("PRAGMA user_version = 18")
                        connection.commit()
                except BaseException:
                    connection.rollback()
                    raise
                version = next_version
            connection.execute("PRAGMA journal_mode = WAL")
            _bump_write_generation(self.path)
        finally:
            connection.close()

    @staticmethod
    def _backfill_experiment_membership(connection: sqlite3.Connection) -> None:
        # Import only during explicit administration, after db.py is initialized.
        # Reuse the existing validator instead of approximating it with SQL shapes.
        from .generations import EXPERIMENT_MEMBERSHIP_SELECT, _valid_experiment

        connection.create_function("valid_experiment", 1, _valid_experiment)
        try:
            # SQLite streams each row through the validator; no Python history list.
            # Keep raw SQL-extracted values just as the former read query did, even
            # for valid legacy UUID spellings that Pydantic would normalize.
            connection.execute(
                "INSERT INTO experiment_membership " + EXPERIMENT_MEMBERSHIP_SELECT
                + " WHERE json_valid(settings_json) "
                "AND json_type(settings_json, '$.experiment') = 'object' "
                "AND valid_experiment(settings_json) = 1",
            )
        finally:
            connection.create_function("valid_experiment", 1, None)

    def check_ready(self) -> bool:
        try:
            # Write transaction verifies SQLite writability per deployment-contract.md.
            with self.connect(write=True) as connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if version != SCHEMA_VERSION:
                    return False
                connection.execute("SELECT 1 FROM access_tokens LIMIT 1")
                connection.execute("SELECT provider_request_json FROM generation_jobs LIMIT 1")
                connection.execute("SELECT 1 FROM style_experiment_runs LIMIT 1")
                connection.execute("SELECT 1 FROM prompt_snapshots LIMIT 1")
                connection.execute("SELECT 1 FROM reference_images LIMIT 1")
                connection.execute("SELECT 1 FROM discarded_images LIMIT 1")
                connection.execute("SELECT 1 FROM mirrored_images LIMIT 1")
                connection.execute(
                    "SELECT score_keys_json, tag_filter_json FROM dataset_review_requests LIMIT 1")
                connection.execute(
                    "SELECT decided_seq, applied, applied_tags_json FROM dataset_review_items "
                    "LIMIT 1")
                connection.execute("SELECT patterns_json FROM review_tag_filters LIMIT 1")
                connection.execute("SELECT add_json, remove_json FROM image_caption_tags LIMIT 1")
                for table in ("comfy_servers", "comfy_profiles", "comfy_provision_jobs",
                              "comfy_templates", "comfy_template_revisions", "comfy_runs",
                              "comfy_run_items", "comfy_images"):
                    connection.execute(f"SELECT 1 FROM {table} LIMIT 1")
                connection.execute("SELECT 1 FROM experiment_names LIMIT 1")
                connection.execute("SELECT position FROM dataset_collection_members LIMIT 1")
                connection.execute("SELECT 1 FROM dataset_collections LIMIT 1")
                for table in ("comfy_character_presets", "comfy_character_seeds",
                              "comfy_pose_presets", "comfy_scene_drafts", "comfy_trainings",
                              "style_presets", "comfy_base_uploads",
                              "comfy_training_sets"):
                    connection.execute(f"SELECT 1 FROM {table} LIMIT 1")
                connection.execute("SELECT 1 FROM comfy_run_item_plans LIMIT 1")
                connection.execute("SELECT tag, zh, updated_at FROM tag_glossary LIMIT 1")
                connection.execute(
                    "SELECT source_kind, scene_json, compiled_json, pose_png_sha256, "
                    "recipe_snapshots_json FROM comfy_runs LIMIT 1")
                connection.execute("SELECT role FROM comfy_images LIMIT 1")
                connection.execute("SELECT training_set_id, arch FROM comfy_trainings LIMIT 1")
                connection.execute(
                    "SELECT anima_lora_name, anima_strength, anima_negative_lora, "
                    "anima_negative_strength FROM comfy_character_presets LIMIT 1")
                connection.execute("SELECT lane FROM style_experiment_runs LIMIT 1")
                connection.execute("SELECT 1 FROM style_experiment_inflight LIMIT 1")
                connection.execute("SELECT parallelism FROM style_experiment_runs LIMIT 1")
                connection.execute("SELECT 1 FROM caption_overrides LIMIT 1")
                connection.execute("SELECT completed_at FROM purged_images LIMIT 1")
                connection.execute("SELECT 1 FROM dataset_recipes LIMIT 1")
                connection.execute("SELECT 1 FROM provider_image_links LIMIT 1")
                connection.execute(
                    "SELECT experiment_id, ordinal, total, row_order, kind, rerun_of, "
                    "has_reference FROM experiment_membership LIMIT 1",
                )
                for table in ("character_workflows", "character_workflow_revisions",
                              "character_workflow_advice", "character_workflow_launches",
                              "character_workflow_dependencies"):
                    connection.execute(f"SELECT 1 FROM {table} LIMIT 1")
            return True
        except (sqlite3.Error, OSError):
            return False

    def backup(self, destination: Path) -> None:
        destination = destination.expanduser().absolute()
        if destination == self.path:
            raise ValueError("Backup destination must differ from the live database")
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(descriptor)
        try:
            with self.connect() as source:
                with closing(sqlite3.connect(destination)) as snapshot:
                    source.backup(snapshot)
                    result = snapshot.execute("PRAGMA integrity_check").fetchone()[0]
                    if result != "ok":
                        raise RuntimeError("SQLite backup integrity check failed")
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
