"""Resolve pinned private library/workflow references without browser filesystem paths."""

import hashlib

from .db import Database
from .generations import ReferenceImageUse, ResultStore
from .reference_images import ReferenceImageStore


def reference_exists(connection, user_id: str, reference: ReferenceImageUse) -> bool:
    if reference.origin == "library":
        row = connection.execute(
            "SELECT 1 FROM reference_images WHERE user_id = ? AND id = ? AND sha256 = ?",
            (user_id, reference.id, reference.sha256),
        ).fetchone()
    else:
        row = connection.execute(
            "SELECT 1 FROM character_workflow_revisions r JOIN generation_jobs j "
            "ON j.id = r.job_id AND j.user_id = r.user_id "
            "WHERE r.user_id = ? AND r.id = ? AND r.sha256 = ? "
            "AND r.status = 'succeeded' AND j.status = 'succeeded' "
            "AND NOT EXISTS (SELECT 1 FROM purged_images p WHERE p.user_id = r.user_id "
            "AND p.job_id = r.job_id AND p.image_index = 0)",
            (user_id, reference.id, reference.sha256),
        ).fetchone()
    return row is not None


class PinnedReferenceResolver:
    def __init__(self, database: Database, results: ResultStore):
        self.database = database
        self.results = results
        self.library = ReferenceImageStore(database)

    def read(self, user_id: str, reference: ReferenceImageUse) -> bytes | None:
        if reference.origin == "library":
            found = self.library.read(user_id, reference.id)
            return found[1] if found and found[0].sha256 == reference.sha256 else None
        with self.database.connect() as connection:
            if not reference_exists(connection, user_id, reference):
                return None
            row = connection.execute(
                "SELECT job_id FROM character_workflow_revisions WHERE user_id = ? AND id = ?",
                (user_id, reference.id),
            ).fetchone()
        image = self.results.image(row["job_id"], user_id, 0)
        if image is None or hashlib.sha256(image.data).hexdigest() != reference.sha256:
            return None
        return image.data
