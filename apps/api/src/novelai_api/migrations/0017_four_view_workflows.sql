BEGIN IMMEDIATE;
CREATE TABLE character_workflow_revisions_v17 (
 user_id TEXT NOT NULL, workflow_id TEXT NOT NULL, id TEXT NOT NULL,
 operation_id TEXT NOT NULL, request_json TEXT NOT NULL, input_json TEXT NOT NULL,
 view TEXT NOT NULL CHECK(view IN ('front','left','back','right','side')),
 parent_revision_id TEXT, status TEXT NOT NULL CHECK(status IN ('queued','claimed','succeeded','failed')),
 job_id TEXT REFERENCES generation_jobs(id), sha256 TEXT, error_code TEXT,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 PRIMARY KEY(user_id,id),
 FOREIGN KEY(user_id,workflow_id) REFERENCES character_workflows(user_id,id),
 UNIQUE(user_id,workflow_id,operation_id,view)
);
INSERT INTO character_workflow_revisions_v17
 (rowid,user_id,workflow_id,id,operation_id,request_json,input_json,view,parent_revision_id,
  status,job_id,sha256,error_code,created_at,updated_at)
 SELECT rowid,user_id,workflow_id,id,operation_id,request_json,input_json,view,parent_revision_id,
  status,job_id,sha256,error_code,created_at,updated_at
 FROM character_workflow_revisions;
DROP TABLE character_workflow_revisions;
ALTER TABLE character_workflow_revisions_v17 RENAME TO character_workflow_revisions;
CREATE UNIQUE INDEX workflow_active_view ON character_workflow_revisions(user_id,workflow_id,view)
 WHERE status IN ('queued','claimed');
CREATE INDEX workflow_revision_history ON character_workflow_revisions(user_id,workflow_id,created_at,id);
CREATE INDEX workflow_revision_job ON character_workflow_revisions(user_id,job_id);
PRAGMA user_version = 17;
COMMIT;
