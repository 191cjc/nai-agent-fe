-- Owner-uploaded pictures used as ComfyUI repaint bases (normalised PNG on disk under
-- comfy-base-uploads/<id>/; only metadata here).
BEGIN IMMEDIATE;

CREATE TABLE comfy_base_uploads (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    sha256 TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    source_width INTEGER NOT NULL,
    source_height INTEGER NOT NULL,
    byte_size INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(user_id, sha256)
);

CREATE INDEX comfy_base_uploads_owner ON comfy_base_uploads(user_id, created_at);

PRAGMA user_version = 26;
COMMIT;
