-- Database.migrate validates/backfills membership and publishes version 18 before commit.
BEGIN IMMEDIATE;

-- Rebuild this derived projection if an older schema fixture already contains it.
-- Frozen jobs are authoritative; no stored request or related state is rewritten.
DROP TABLE IF EXISTS experiment_membership;
CREATE TABLE experiment_membership (
    job_id TEXT PRIMARY KEY REFERENCES generation_jobs(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id),
    experiment_id TEXT NOT NULL,
    ordinal TEXT NOT NULL,
    total TEXT NOT NULL,
    row_order INTEGER NOT NULL,
    kind TEXT,
    rerun_of TEXT,
    has_reference INTEGER NOT NULL CHECK(has_reference IN (0, 1))
);

CREATE INDEX experiment_membership_owner_order ON experiment_membership (
    user_id, experiment_id, length(ordinal), ordinal, row_order
);
