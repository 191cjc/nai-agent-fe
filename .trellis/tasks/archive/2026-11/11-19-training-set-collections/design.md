# Design: training-set collections

## Why a view works

Every review mark is keyed by `(user_id, job_id, image_index)` (`discarded_images`,
`mirrored_images`, `purged_images`) and captions by `job_id`. Set membership is a
projection of the frozen request (`experiment_membership`, rebuilt from
`settings_json`). So a collection only needs to page jobs from several experiment
IDs; all writes keep using the existing per-job endpoints and naturally show up in
the source sets.

## Schema — `0022_dataset_collections.sql`

```sql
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
    position INTEGER NOT NULL,
    PRIMARY KEY(collection_id, experiment_id),
    UNIQUE(collection_id, position)
);
CREATE INDEX dataset_collection_members_experiment ON dataset_collection_members(user_id, experiment_id);
PRAGMA user_version = 22;
```

No content is stored: only IDs, a name, positions and timestamps.
`JobStore.delete_experiment` also deletes `dataset_collection_members` rows of that
experiment inside its transaction.

## Backend — new module `collections.py` (`CollectionStore(database)`)

Limits: ≤ 100 members per collection; name via existing `ExperimentName` cleaner
(required, non-blank).

| Route | Body / query | Result |
|---|---|---|
| `GET /api/dataset-collections` | — | `{items: CollectionSummary[]}` (owner, newest first) |
| `POST /api/dataset-collections` | `{name, experiment_ids}` | `CollectionSummary` 201 |
| `PATCH /api/dataset-collections/{id}` | `{name?, experiment_ids?}` (full ordered replacement) | `CollectionSummary` |
| `DELETE /api/dataset-collections/{id}` | — | 204 |
| `GET /api/dataset-collections/{id}?offset&limit` | same bounds as set detail | `CollectionDetail` |
| `DELETE /api/dataset-collections/{id}/discarded-images` | — | `DiscardedImagesDeleted` (summed) |

Validation on create/update (one write transaction): IDs unique, 1..100, each
must be an existing owner experiment whose membership rows are all
`kind = 'dataset'` (reuse the check pattern of `begin_discarded_cleanup`).
Errors: 404 `not_found` (collection), 422 `invalid_members` with the offending ID.

`CollectionSummary = ExperimentSummary fields (id = collection id, kind 'dataset',
total = str(sum group_count), dataset_type = common type or null) + experiment_ids:
list[str] + member_names` — aggregated from the existing `EXPERIMENT_ROWS`
projection with `JOIN dataset_collection_members` and grouping by collection.
Cover: minimum key over `(position, length(ordinal), ordinal, row_order)` of
eligible rows, same eligibility as `EXPERIMENT_SUMMARY`. Members whose set no
longer has rows are skipped in counts (they are removed on delete anyway).

`CollectionDetail = {summary, items: GenerationView[], next_offset,
recipe_snapshots}`. Items query:

```sql
EXPERIMENT_ROWS SELECT experiment_rows.* FROM experiment_rows
JOIN dataset_collection_members AS cm
  ON cm.user_id = experiment_rows.user_id AND cm.experiment_id = experiment_rows.experiment_id
WHERE cm.collection_id = ?
ORDER BY cm.position, length(ordinal), ordinal, row_order LIMIT ? OFFSET ?
```

Items go through the same `GenerationManager.views` decoration (discards, mirrors,
purges, caption overrides) used by the set detail route. `recipe_snapshots` on
page 0 = union of members' snapshots, de-duplicated by snapshot `id`.

Cleanup: for each member in order call the existing
`begin_discarded_cleanup` + physical-removal path used by
`DELETE /api/style-experiments/{id}/discarded-images` (factor that route body into a
helper), summing counts. Members are independent; a failure in one is reported via
`failed_images`, never aborting the remaining members.

## Frontend

- `api.ts`: `collections()`, `createCollection`, `updateCollection`,
  `deleteCollection`, `collection(id, offset, limit, signal)` (same checks as
  `experiment()`), `purgeCollectionDiscarded(id)`; types `CollectionSummary`.
- `saved-results.ts`:
  - `SavedSelection.kind` gains `'collection'`. A private `detailPage(selection,…)`
    picks `api.experiment` / `api.collection`. Existing `kind === 'experiment'`
    guards become an `isSetLike` getter (experiment or collection) where they are
    about paging/grid/preload/cleanup.
  - Item validation: for a collection, `job.parameters.experiment.id` must be in
    `summary.experiment_ids`.
  - `canRerun` false for collections. `setCaption` already uses the job's own
    experiment id (correct for collections).
  - `purgeDiscardedImages` calls the collection endpoint; `onDatasetCleanup` is
    invoked for every member id.
  - collection list state: `collections`, `loadCollections()`, CRUD actions.
- `ReviewGrid`: prop `experimentId` → `source: {kind: 'experiment'|'collection', id}`.
  Paging via the matching API; caption apply groups changes by each job's source
  experiment id and calls `setCaptions` per source; batch re-run controls hidden
  with a hint in collection mode; tiles show the source set name (from
  `summary.member_names`).
- `SavedResults.tsx`: merge bar gets `用所选创建合集` and `加入合集…`; a
  "合集" section above the set list with open / rename / remove-member / delete /
  export (opens `DatasetExportPanel` with `{kind:'experiments', ids: experiment_ids}`).

## Compatibility / rollback

Additive schema and routes only. Rolling back the code leaves two unused tables;
schema version 22 must stay (no down-migration), consistent with existing practice.
