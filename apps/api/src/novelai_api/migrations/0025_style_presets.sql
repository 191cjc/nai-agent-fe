-- Owner-scoped style presets, one list per (target, model): the same style needs
-- different words/parameters on NovelAI V4.5 vs V5, or per ComfyUI checkpoint.
BEGIN IMMEDIATE;

CREATE TABLE style_presets (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    target TEXT NOT NULL CHECK (target IN ('novelai', 'comfy')),
    model TEXT NOT NULL,
    name TEXT NOT NULL,
    settings_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(user_id, target, model, name)
);

CREATE INDEX style_presets_owner ON style_presets(user_id, target, model, created_at);

PRAGMA user_version = 25;
COMMIT;
