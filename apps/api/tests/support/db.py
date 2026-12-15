"""Session-scoped pre-migrated SQLite template for fast, isolated test databases.

Explicit migration, upgrade, rollback, umask/permission, symlink, and backup-creation
tests must continue calling ``Database.migrate()`` directly rather than cloning.
"""

import atexit
import os
import shutil
import sqlite3
import tempfile
import threading
from contextlib import closing
from pathlib import Path

from novelai_api.db import Database

_lock = threading.Lock()
_template_dir: str | None = None
_template_path: Path | None = None


def _ensure_template() -> Path:
    global _template_dir, _template_path
    with _lock:
        if _template_path is not None and _template_path.is_file():
            return _template_path
        _template_dir = tempfile.mkdtemp(prefix="nai-db-tpl-")
        os.chmod(_template_dir, 0o700)
        path = Path(_template_dir) / "template.sqlite3"
        Database(path).migrate()
        with closing(sqlite3.connect(path, timeout=5, isolation_level=None)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        _template_path = path
        atexit.register(cleanup_db_template)
        return path


def cleanup_db_template() -> None:
    global _template_dir, _template_path
    with _lock:
        if _template_dir is not None:
            shutil.rmtree(_template_dir, ignore_errors=True)
            _template_dir = None
            _template_path = None


def clone_migrated_db(path: Path) -> Database:
    """Create a fresh, private (0600) copy of the pre-migrated SQLite template."""
    dest = path.expanduser().resolve()
    for directory in reversed((dest.parent, *dest.parent.parents)):
        if not directory.exists():
            directory.mkdir(mode=0o700, exist_ok=True)
    template = _ensure_template()
    descriptor = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with template.open("rb") as source, os.fdopen(descriptor, "wb") as target:
            shutil.copyfileobj(source, target)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return Database(dest)
