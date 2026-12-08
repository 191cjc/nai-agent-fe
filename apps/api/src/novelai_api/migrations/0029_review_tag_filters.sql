BEGIN IMMEDIATE;

-- Tag filters for training-set change requests: when the owner accepts an add/remove
-- training-word item, tags matching the owner's global list or the request's own list
-- are dropped. Patterns are short tag texts with an optional `*` wildcard only.
CREATE TABLE review_tag_filters (
    user_id TEXT PRIMARY KEY REFERENCES users(id),
    patterns_json TEXT NOT NULL DEFAULT '[]',
    updated_at INTEGER NOT NULL
);

-- Per-request additions to the owner's global list.
ALTER TABLE dataset_review_requests ADD COLUMN tag_filter_json TEXT NOT NULL DEFAULT '[]';

-- Tags an accepted tag item actually applied (item tags minus filtered ones); NULL unless
-- the item is an accepted add/remove tag item. Caption edits are rebuilt from this list.
ALTER TABLE dataset_review_items ADD COLUMN applied_tags_json TEXT;

-- Items accepted before filters existed applied every tag.
UPDATE dataset_review_items SET applied_tags_json = tags_json
WHERE status = 'accepted' AND action IN ('add_tags', 'remove_tags');

PRAGMA user_version = 29;
COMMIT;
