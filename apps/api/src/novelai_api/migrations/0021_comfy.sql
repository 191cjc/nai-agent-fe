BEGIN IMMEDIATE;

-- Remote ComfyUI hosts. No secret is stored here: private keys live in the
-- private comfy-keys directory and host keys are public material.
CREATE TABLE comfy_servers (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER NOT NULL CHECK(port BETWEEN 1 AND 65535),
    username TEXT NOT NULL,
    key_id TEXT NOT NULL,
    install_dir TEXT,
    comfy_port INTEGER NOT NULL CHECK(comfy_port BETWEEN 1 AND 65535),
    host_key TEXT,
    pending_host_key TEXT,
    probe_json TEXT,
    probed_at INTEGER,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(user_id, name)
);

CREATE INDEX comfy_servers_owner ON comfy_servers(user_id, created_at);

-- Environment profiles: validated JSON of ComfyUI ref, mirrors, nodes and models.
CREATE TABLE comfy_profiles (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    definition_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(user_id, name)
);

-- Provisioning runs freeze the profile definition and pinned host key they used.
CREATE TABLE comfy_provision_jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    server_id TEXT NOT NULL REFERENCES comfy_servers(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK(mode IN ('full', 'start')),
    profile_name TEXT,
    definition_json TEXT,
    status TEXT NOT NULL CHECK(status IN ('running', 'succeeded', 'failed', 'stopped')),
    step TEXT,
    log_text TEXT NOT NULL DEFAULT '',
    error_code TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    finished_at INTEGER
);

CREATE UNIQUE INDEX comfy_provision_active ON comfy_provision_jobs(server_id)
    WHERE status = 'running';
CREATE INDEX comfy_provision_server ON comfy_provision_jobs(server_id, created_at);

-- API-format workflow templates with immutable revisions (workflow + bindings).
CREATE TABLE comfy_templates (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    current_revision INTEGER NOT NULL CHECK(current_revision >= 1),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(user_id, name)
);

CREATE TABLE comfy_template_revisions (
    template_id TEXT NOT NULL REFERENCES comfy_templates(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL CHECK(revision >= 1),
    workflow_json TEXT NOT NULL,
    bindings_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(template_id, revision)
);

-- Runs freeze the template revision, bindings and values they execute.
CREATE TABLE comfy_runs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    server_id TEXT REFERENCES comfy_servers(id) ON DELETE SET NULL,
    server_name TEXT NOT NULL,
    template_id TEXT NOT NULL,
    template_name TEXT NOT NULL,
    revision INTEGER NOT NULL,
    workflow_json TEXT NOT NULL,
    bindings_json TEXT NOT NULL,
    values_json TEXT NOT NULL,
    definition_json TEXT NOT NULL,
    count INTEGER NOT NULL CHECK(count BETWEEN 1 AND 500),
    seed_mode TEXT NOT NULL CHECK(seed_mode IN ('random', 'increment', 'fixed')),
    base_seed TEXT,
    status TEXT NOT NULL
        CHECK(status IN ('running', 'stopping', 'completed', 'stopped', 'failed')),
    next_ordinal INTEGER NOT NULL DEFAULT 1,
    succeeded_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    image_count INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    error_message TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    finished_at INTEGER
);

CREATE INDEX comfy_runs_owner ON comfy_runs(user_id, created_at);
CREATE INDEX comfy_runs_server_queue ON comfy_runs(server_id, status, created_at);

-- prompt_id is persisted before submission so recovery never resubmits.
CREATE TABLE comfy_run_items (
    run_id TEXT NOT NULL REFERENCES comfy_runs(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL CHECK(ordinal >= 1),
    status TEXT NOT NULL CHECK(status IN
        ('submitting', 'running', 'succeeded', 'failed', 'outcome_unknown', 'stopped')),
    seed TEXT,
    prompt_id TEXT NOT NULL,
    client_id TEXT NOT NULL,
    error_code TEXT,
    error_message TEXT,
    image_count INTEGER NOT NULL DEFAULT 0,
    started_at INTEGER,
    finished_at INTEGER,
    PRIMARY KEY(run_id, ordinal)
);

-- Metadata only; image bytes live in the private comfy-images directory.
CREATE TABLE comfy_images (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    run_id TEXT NOT NULL REFERENCES comfy_runs(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    image_index INTEGER NOT NULL CHECK(image_index BETWEEN 0 AND 63),
    file_name TEXT NOT NULL,
    content_type TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    bytes INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(run_id, ordinal, image_index)
);

PRAGMA user_version = 21;
COMMIT;
