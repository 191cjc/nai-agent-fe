-- Site-wide shared custom tag translation glossary (display-only; overrides built-in prompt-zh).
BEGIN IMMEDIATE;

CREATE TABLE tag_glossary (
    tag TEXT PRIMARY KEY CHECK (length(tag) BETWEEN 1 AND 300),
    zh TEXT NOT NULL CHECK (length(zh) BETWEEN 1 AND 100),
    updated_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    updated_at INTEGER NOT NULL
);

CREATE INDEX tag_glossary_updated_at ON tag_glossary(updated_at DESC, tag ASC);

PRAGMA user_version = 34;
COMMIT;
