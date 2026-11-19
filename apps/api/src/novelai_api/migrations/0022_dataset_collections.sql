BEGIN IMMEDIATE;

-- Owner-named groupings of saved training sets for one combined review view.
-- Only identifiers, a display name, member order and timestamps: no image, prompt
-- or caption content. Members reference experiments by id; review marks stay keyed
-- by job/image, so a collection never changes its source sets.
CREATE TABLE dataset_collections (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE INDEX dataset_collections_owner ON dataset_collections(user_id, created_at);

CREATE TABLE dataset_collection_members (
    collection_id TEXT NOT NULL REFERENCES dataset_collections(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id),
    experiment_id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK(position >= 0),
    PRIMARY KEY(collection_id, experiment_id),
    UNIQUE(collection_id, position)
);

CREATE INDEX dataset_collection_members_experiment
    ON dataset_collection_members(user_id, experiment_id);

PRAGMA user_version = 22;
COMMIT;
