BEGIN IMMEDIATE;

-- Gemini image character runs get their own execution lane. SQLite cannot alter the lane
-- CHECK, so the run table is rebuilt with every column, rowid and index preserved.
-- Foreign keys are on and style_experiment_inflight cascades on delete: keep its rows
-- aside and recreate it so dropping the old run table cannot delete in-flight groups.
CREATE TEMP TABLE style_experiment_inflight_v30 AS
SELECT user_id, run_id, job_id, ordinal FROM style_experiment_inflight;
DROP TABLE style_experiment_inflight;

CREATE TABLE style_experiment_runs_v30 (
    user_id TEXT NOT NULL REFERENCES users(id),
    id TEXT NOT NULL,
    definition_json TEXT NOT NULL,
    total TEXT NOT NULL,
    next_ordinal TEXT NOT NULL DEFAULT '1',
    processed_count TEXT NOT NULL DEFAULT '0',
    succeeded_count TEXT NOT NULL DEFAULT '0',
    failed_count TEXT NOT NULL DEFAULT '0',
    current_ordinal TEXT,
    current_job_id TEXT,
    seed INTEGER NOT NULL CHECK(seed BETWEEN 1 AND 4294967295),
    status TEXT NOT NULL CHECK(status IN ('running', 'stopping', 'stopped', 'completed')),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    error_code TEXT,
    lane TEXT NOT NULL DEFAULT 'novelai' CHECK(lane IN ('novelai', 'gpt', 'gemini')),
    parallelism INTEGER CHECK(parallelism IS NULL OR parallelism BETWEEN 1 AND 16),
    PRIMARY KEY(user_id, id),
    CHECK((current_ordinal IS NULL) = (current_job_id IS NULL))
);

INSERT INTO style_experiment_runs_v30
    (rowid, user_id, id, definition_json, total, next_ordinal, processed_count,
     succeeded_count, failed_count, current_ordinal, current_job_id, seed, status,
     created_at, updated_at, error_code, lane, parallelism)
SELECT rowid, user_id, id, definition_json, total, next_ordinal, processed_count,
       succeeded_count, failed_count, current_ordinal, current_job_id, seed, status,
       created_at, updated_at, error_code, lane, parallelism
FROM style_experiment_runs;

DROP TABLE style_experiment_runs;
ALTER TABLE style_experiment_runs_v30 RENAME TO style_experiment_runs;

CREATE INDEX style_experiment_active_queue
ON style_experiment_runs(user_id, lane, created_at) WHERE status IN ('running', 'stopping');

CREATE TABLE style_experiment_inflight (
    user_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    ordinal TEXT NOT NULL,
    PRIMARY KEY(user_id, run_id, job_id),
    FOREIGN KEY(user_id, run_id) REFERENCES style_experiment_runs(user_id, id)
        ON DELETE CASCADE
);

INSERT INTO style_experiment_inflight (user_id, run_id, job_id, ordinal)
SELECT user_id, run_id, job_id, ordinal FROM style_experiment_inflight_v30;
DROP TABLE style_experiment_inflight_v30;

PRAGMA user_version = 30;
COMMIT;
