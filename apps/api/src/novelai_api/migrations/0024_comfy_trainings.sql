BEGIN IMMEDIATE;

-- LoRA training jobs on a rented GPU server. Captions and images are never stored
-- here: they are staged privately, uploaded, and deleted after the upload.
CREATE TABLE comfy_trainings (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    server_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('character', 'style')),
    trigger TEXT NOT NULL,
    output_name TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    params_json TEXT NOT NULL,
    image_count INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('preparing', 'uploading', 'training', 'importing',
                                          'succeeded', 'failed', 'stopped')),
    remote_dir TEXT,
    step INTEGER,
    total_steps INTEGER,
    epoch INTEGER,
    loss REAL,
    artifacts_json TEXT NOT NULL DEFAULT '[]',
    lora_sha256 TEXT,
    preset_id TEXT,
    error_code TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    finished_at INTEGER
);
CREATE INDEX comfy_trainings_owner ON comfy_trainings(user_id, created_at DESC);

PRAGMA user_version = 24;
COMMIT;
