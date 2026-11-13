BEGIN IMMEDIATE;
CREATE TABLE character_workflows (
 user_id TEXT NOT NULL REFERENCES users(id), id TEXT NOT NULL,
 name TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
 draft_json TEXT NOT NULL, create_json TEXT NOT NULL,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 PRIMARY KEY (user_id,id)
);
CREATE TABLE character_workflow_revisions (
 user_id TEXT NOT NULL, workflow_id TEXT NOT NULL, id TEXT NOT NULL,
 operation_id TEXT NOT NULL, request_json TEXT NOT NULL, input_json TEXT NOT NULL,
 view TEXT NOT NULL CHECK(view IN ('front','side','back')),
 parent_revision_id TEXT, status TEXT NOT NULL CHECK(status IN ('queued','claimed','succeeded','failed')),
 job_id TEXT REFERENCES generation_jobs(id), sha256 TEXT, error_code TEXT,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 PRIMARY KEY(user_id,id),
 FOREIGN KEY(user_id,workflow_id) REFERENCES character_workflows(user_id,id),
 UNIQUE(user_id,workflow_id,operation_id,view)
);
CREATE UNIQUE INDEX workflow_active_view ON character_workflow_revisions(user_id,workflow_id,view)
 WHERE status IN ('queued','claimed');
CREATE INDEX workflow_revision_history ON character_workflow_revisions(user_id,workflow_id,created_at,id);
CREATE INDEX workflow_revision_job ON character_workflow_revisions(user_id,job_id);
CREATE TABLE character_workflow_advice (
 user_id TEXT NOT NULL, workflow_id TEXT NOT NULL, id TEXT NOT NULL,
 request_json TEXT NOT NULL, input_json TEXT NOT NULL, fingerprint TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('queued','claimed','succeeded','failed')),
 result_json TEXT, error_code TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 PRIMARY KEY(user_id,workflow_id,id),
 FOREIGN KEY(user_id,workflow_id) REFERENCES character_workflows(user_id,id)
);
CREATE UNIQUE INDEX workflow_active_advice ON character_workflow_advice(user_id,workflow_id)
 WHERE status IN ('queued','claimed');
CREATE TABLE character_workflow_launches (
 user_id TEXT NOT NULL, workflow_id TEXT NOT NULL, id TEXT NOT NULL,
 request_json TEXT NOT NULL, snapshot_json TEXT NOT NULL, draft_version INTEGER NOT NULL,
 gpt_run_id TEXT NOT NULL, novelai_run_id TEXT NOT NULL, created_at INTEGER NOT NULL,
 PRIMARY KEY(user_id,workflow_id,id),
 FOREIGN KEY(user_id,workflow_id) REFERENCES character_workflows(user_id,id)
);
CREATE TABLE character_workflow_dependencies (
 user_id TEXT NOT NULL, workflow_id TEXT NOT NULL, reference_id TEXT NOT NULL,
 origin TEXT NOT NULL CHECK(origin IN ('library','workflow')), sha256 TEXT NOT NULL,
 PRIMARY KEY(user_id,workflow_id,origin,reference_id),
 FOREIGN KEY(user_id,workflow_id) REFERENCES character_workflows(user_id,id)
);
CREATE INDEX workflow_dependency_reference ON character_workflow_dependencies(user_id,origin,reference_id);
PRAGMA user_version = 16;
COMMIT;
