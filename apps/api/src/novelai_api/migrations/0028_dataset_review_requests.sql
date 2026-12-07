BEGIN IMMEDIATE;

-- Imported training-set change requests (from the offline scorer/tagger). Each item
-- proposes one change to one owned dataset image; nothing applies until the owner
-- accepts it. Only identifiers, short codes, tags and numbers are stored here.
CREATE TABLE dataset_review_requests (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    thresholds_json TEXT NOT NULL,
    score_keys_json TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL
);

CREATE INDEX dataset_review_requests_owner ON dataset_review_requests(user_id, created_at, id);

CREATE TABLE dataset_review_items (
    request_id TEXT NOT NULL REFERENCES dataset_review_requests(id) ON DELETE CASCADE,
    item_no INTEGER NOT NULL CHECK(item_no >= 1),
    user_id TEXT NOT NULL REFERENCES users(id),
    job_id TEXT NOT NULL REFERENCES generation_jobs(id) ON DELETE CASCADE,
    image_index INTEGER NOT NULL CHECK(image_index BETWEEN 0 AND 7),
    action TEXT NOT NULL CHECK(action IN ('discard', 'add_tags', 'remove_tags', 'mirror')),
    tags_json TEXT NOT NULL DEFAULT '[]',
    scores_json TEXT NOT NULL DEFAULT '{}',
    reason TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'accepted', 'rejected')),
    decided_at INTEGER,
    -- Per-owner acceptance order: later accepted tag edits win; replay uses this order.
    decided_seq INTEGER,
    -- Discard/mirror acceptance created the mark (undo removes only marks it created).
    applied INTEGER NOT NULL DEFAULT 0 CHECK(applied IN (0, 1)),
    PRIMARY KEY(request_id, item_no)
);

CREATE INDEX dataset_review_items_status ON dataset_review_items(request_id, status, action);
CREATE INDEX dataset_review_items_image ON dataset_review_items(
    user_id, job_id, image_index, status
);
CREATE INDEX dataset_review_items_job ON dataset_review_items(job_id);

-- Per-image training-word edits applied after the group caption on export.
CREATE TABLE image_caption_tags (
    user_id TEXT NOT NULL REFERENCES users(id),
    job_id TEXT NOT NULL REFERENCES generation_jobs(id) ON DELETE CASCADE,
    image_index INTEGER NOT NULL CHECK(image_index BETWEEN 0 AND 7),
    add_json TEXT NOT NULL DEFAULT '[]',
    remove_json TEXT NOT NULL DEFAULT '[]',
    updated_at INTEGER NOT NULL,
    PRIMARY KEY(user_id, job_id, image_index)
);

CREATE INDEX image_caption_tags_job ON image_caption_tags(job_id);

PRAGMA user_version = 28;
COMMIT;
