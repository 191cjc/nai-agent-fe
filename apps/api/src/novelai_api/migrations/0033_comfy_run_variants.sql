BEGIN IMMEDIATE;

-- Optional recipe snapshots frozen once for a multi-variant random scene run.
ALTER TABLE comfy_runs ADD COLUMN recipe_snapshots_json TEXT;

-- Per-ordinal overrides for random/multi-prompt scene runs. Ordinary single-prompt
-- scene runs have zero rows here and keep their frozen workflow_json behavior.
CREATE TABLE comfy_run_item_plans (
    run_id TEXT NOT NULL REFERENCES comfy_runs(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL CHECK(ordinal >= 1),
    override_json TEXT NOT NULL,
    draws_json TEXT,
    recipe_json TEXT,
    PRIMARY KEY(run_id, ordinal)
);

PRAGMA user_version = 33;
COMMIT;
