BEGIN IMMEDIATE;
CREATE TABLE character_workflow_launches_v19 (
 user_id TEXT NOT NULL, workflow_id TEXT NOT NULL, id TEXT NOT NULL,
 request_json TEXT NOT NULL, snapshot_json TEXT NOT NULL, draft_version INTEGER NOT NULL,
 gpt_run_id TEXT, novelai_run_id TEXT, created_at INTEGER NOT NULL,
 PRIMARY KEY(user_id,workflow_id,id),
 FOREIGN KEY(user_id,workflow_id) REFERENCES character_workflows(user_id,id),
 CHECK(gpt_run_id IS NOT NULL OR novelai_run_id IS NOT NULL)
);
INSERT INTO character_workflow_launches_v19
 (rowid,user_id,workflow_id,id,request_json,snapshot_json,draft_version,
  gpt_run_id,novelai_run_id,created_at)
 SELECT rowid,user_id,workflow_id,id,request_json,snapshot_json,draft_version,
  gpt_run_id,novelai_run_id,created_at
 FROM character_workflow_launches;
DROP TABLE character_workflow_launches;
ALTER TABLE character_workflow_launches_v19 RENAME TO character_workflow_launches;
PRAGMA user_version = 19;
COMMIT;
