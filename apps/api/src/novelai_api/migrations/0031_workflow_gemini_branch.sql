BEGIN IMMEDIATE;
ALTER TABLE character_workflow_launches ADD COLUMN gemini_run_id TEXT;
PRAGMA user_version = 31;
COMMIT;
