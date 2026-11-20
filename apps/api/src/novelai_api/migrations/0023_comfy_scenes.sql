BEGIN IMMEDIATE;

-- Named character presets for the ComfyUI scene builder. A LoRA is referenced by
-- its plain file name (unique within the project LoRA library and on the host).
CREATE TABLE comfy_character_presets (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    lora_name TEXT,
    trigger TEXT NOT NULL DEFAULT '',
    strength REAL NOT NULL DEFAULT 0.7,
    positive TEXT NOT NULL DEFAULT '',
    negative TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(user_id, name)
);

-- Owners whose default character presets were offered once; deleting them all
-- must not bring the defaults back.
CREATE TABLE comfy_character_seeds (
    user_id TEXT PRIMARY KEY REFERENCES users(id),
    seeded_at INTEGER NOT NULL
);

-- Owner pose presets: normalized (0..1) COCO-18 joints per figure, null for hidden
-- joints, optional region boxes. Built-in poses are served from code, not stored.
CREATE TABLE comfy_pose_presets (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    aspect_w INTEGER NOT NULL CHECK(aspect_w BETWEEN 1 AND 16384),
    aspect_h INTEGER NOT NULL CHECK(aspect_h BETWEEN 1 AND 16384),
    line_width REAL,
    base_prompt TEXT NOT NULL DEFAULT '',
    figures_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(user_id, name)
);

-- One in-progress scene-builder draft per owner (validated ComfyScene JSON plus the
-- editor's per-figure action texts), so the builder continues on any device. revision
-- increments on every save (optimistic concurrency for concurrent tabs/devices).
CREATE TABLE comfy_scene_drafts (
    user_id TEXT PRIMARY KEY REFERENCES users(id),
    scene_json TEXT NOT NULL,
    actions_json TEXT NOT NULL DEFAULT '[]',
    revision INTEGER NOT NULL CHECK(revision >= 1),
    updated_at INTEGER NOT NULL
);

-- Scene runs store the compiled graph in workflow_json (with a synthetic seed
-- binding) plus the frozen scene and compile metadata. Existing rows are templates.
ALTER TABLE comfy_runs ADD COLUMN source_kind TEXT NOT NULL DEFAULT 'template'
    CHECK(source_kind IN ('template', 'scene'));
ALTER TABLE comfy_runs ADD COLUMN scene_json TEXT;
ALTER TABLE comfy_runs ADD COLUMN compiled_json TEXT;
ALTER TABLE comfy_runs ADD COLUMN pose_png_sha256 TEXT;

-- Which output an image came from: the final image or the kept first pass.
ALTER TABLE comfy_images ADD COLUMN role TEXT NOT NULL DEFAULT 'final'
    CHECK(role IN ('final', 'first_pass'));

PRAGMA user_version = 23;
COMMIT;
