-- Owner-uploaded LoRA training sets (pictures + captions on disk under
-- comfy-training-sets/<id>/data; only metadata here) and the source of a training.
BEGIN IMMEDIATE;

CREATE TABLE comfy_training_sets (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('processing', 'ready', 'failed')),
    upload_size INTEGER NOT NULL,
    image_count INTEGER NOT NULL DEFAULT 0,
    byte_size INTEGER NOT NULL DEFAULT 0,
    ignored_count INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    error_detail TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE INDEX comfy_training_sets_owner ON comfy_training_sets(user_id, created_at);

-- No foreign key: deleting a set keeps the training history.
ALTER TABLE comfy_trainings ADD COLUMN training_set_id TEXT;

PRAGMA user_version = 27;
COMMIT;
