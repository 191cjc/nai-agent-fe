# Database Guidelines

## Scope / Trigger

This API stores access-token digests, revocable sessions and per-user
generation **inputs** in a local SQLite file. When editing `db.py`, migrations,
the admin CLI or backup behavior, keep the database private and never add
generated image bytes to it.

## Signatures

- `Database(path: Path)` resolves the configured `NAI_SQLITE_PATH` as a local
  file path, never as a database URL.
- `Database.migrate()` creates/upgrades the file to `SCHEMA_VERSION` explicitly;
  API startup does not create a schema.
- `Database.connect(write=False)` opens an existing database (`mode=rw`);
  write contexts use `BEGIN IMMEDIATE`, commit on success and roll back on
  failure. Each connection enforces foreign keys and a five-second busy wait.
- `Database.backup(destination: Path)` produces an exclusive, verified online
  SQLite backup; never copy only the active main DB while WAL is in use.

## Contracts

- On POSIX, newly created data directories use mode `0700`, the SQLite DB
  uses mode `0600`, and backup outputs use exclusive mode `0600` creation.
  The migration removes group/other permissions from existing DB/WAL/SHM
  files while preserving owner bits and data. It does not chmod pre-existing
  directories or change the process-wide umask.
- Admin migrations run before API readiness. DB schema lives in the ordered SQL
  files under `migrations/`, from `0001_auth.sql` through
  `0033_comfy_run_variants.sql`, with `PRAGMA user_version` and transactional scripts.
  Store job parameters, effective
  seed, timestamps and outcome, including optional experiment metadata in
  settings_json. Durable compact run/cursor/seed/Stop state uses the schema3 run table; see
  [Durable Experiments](./durable-experiment-contract.md). Image payloads are stored separately in private
  disk results; see [Image Retention](./image-retention-contract.md).
- Schema4 adds an owner/id-keyed immutable prompt_snapshots library. Readiness
  probes its table; explicit migrations preserve all existing records. Snapshot
  entries stay in private SQLite and online backups, never image/public files;
  see [Prompt Sections](./prompt-sections-contract.md). Section history metadata
  alone uses existing settings_json and needs no additional generation columns.
- Schema5 adds nullable `generation_jobs.provider_request_json TEXT` without
  rewriting existing rows. Old jobs retain NULL. Readiness probes this column;
  online backups preserve it. Owner-scoped write-once capture uses the existing
  private job lifecycle, not a new public table or image expiry. See
  [Browser API](./api-contract.md) for capture and null-snapshot semantics.
- Schema6 adds owner/id-keyed `reference_images` metadata only. Image bytes
  live in private `reference-images/<user>/<id>` files beside SQLite (not in
  online backups; back them up separately like generation images). Readiness
  probes the table. Provider-request snapshots of reference groups store only
  `{sha256, byte_size}`. See [Character Dataset Runs](./character-dataset-contract.md).
- Schema13 adds owner/job/index-keyed permanent-purge intent and file-cleanup
  completion metadata. Persist intent before physical deletion, preserve pending
  failures for retry, and keep image bytes outside SQLite. See
  [Dataset Review and Cleanup](./dataset-review-contract.md).
- Schema14 adds owner/id-keyed `dataset_recipes` (recipe JSON only). Run items freeze
  their draws inside existing run definitions; see
  [Random Dataset Recipes](./dataset-recipe-contract.md).
- Schema15 adds `provider_image_links(job_id → generation_jobs ON DELETE CASCADE,
  links_json, recorded_at)`: upstream signed download links, index-aligned with the
  job's images, written in the same transaction that marks the job succeeded. See
  [Browser API](./api-contract.md#upstream-image-links).
- Schema16 adds owner-scoped saved character workflows, immutable view revisions,
  advice operations, launch snapshots and media dependencies. Preparation images
  remain existing private generation files. Link/claim/delete and paired-run
  creation checks share write transactions; see
  [Saved Character LoRA Workflow](./character-workflow-contract.md).
- Deploy the API on a trusted, private data volume. Existing parent directory
  modes and Windows ACLs require operator review; these POSIX modes do not
  protect against an attacker who can replace paths inside the directory.
- Schema18 adds `experiment_membership`, a job-keyed derived scalar projection
  with owner, raw validated experiment ID/ordinal/total, original job rowid,
  kind, rerun source and reference-object presence. It contains no prompt,
  caption, provider request or image bytes. Creation is atomic with job insertion;
  job deletion cascades. Index owner/experiment/ordinal length/ordinal/row order.
  Full experiment validation happens once on write and once for legacy backfill,
  not across history on every list/detail/claim. Preserve raw legacy JSON-field
  spellings and exact total grouping even where model validation normalizes them.
- Migration18 SQL intentionally leaves its transaction open. Explicit
  `Database.migrate()` invokes `_backfill_experiment_membership` using the shared
  `ExperimentContext` validator, then publishes version18 and commits. SQLite
  streams the insert/validation; do not materialize full history in Python or
  commit the version before validated backfill succeeds. Failure rolls back both
  table/index creation and projection rows; retry starts from the prior schema.
  Readiness requires the membership columns. API construction/lifespan never
  migrates or backfills; verification uses synthetic databases only.
- Schema19 rebuilds only `character_workflow_launches`, making `gpt_run_id` and
  `novelai_run_id` nullable with at least one nonnull. Copy explicit rowids and
  every existing column unchanged, including canonical request/snapshot text;
  preserve `(user_id, workflow_id, id)` primary key and owner/workflow foreign
  key. Publish version19 in the same transaction. Null means unrequested, not a
  sentinel/dummy run; deleted requested runs retain their ids. No job/run JSON
  or image bytes are rewritten. Keep the compatible API after this migration.
  Corrected provider-choice behavior always creates both original content slots;
  nullable ids remain for previously accepted single launches. Never recreate a
  historical missing slot on replay, tighten away valid history or add schema20
  merely to route both source pools through a selected provider.

Schema20 adds reversible owner/job/index mirror marks, registered with the
explicit migration sequence and readiness probes. Original images and frozen
generation inputs are unchanged. See [Dataset Image Editing](./dataset-image-edit-contract.md)
for transaction/purge ordering and synthetic migration/backup assertions.

Schema22 adds owner-named `dataset_collections` and ordered
`dataset_collection_members(collection_id, user_id, experiment_id, position)`.
They hold identifiers, a name and order only; set deletion removes the set's
member rows in the same transaction. Tests that simulate an older schema must
drop both tables before lowering `user_version`. See
[Training-set collections](./dataset-review-contract.md#training-set-collections-schema22).

Schema23 adds owner-scoped `comfy_character_presets`, the `comfy_character_seeds`
default-offer marker, `comfy_pose_presets` (normalized joints JSON) and the per-owner
`comfy_scene_drafts` (validated scene JSON, action texts, revision), plus defaulted
`comfy_runs.source_kind/scene_json/compiled_json/pose_png_sha256` and
`comfy_images.role` columns; existing rows read as template runs with final images.
Tests that simulate an older schema must drop the four new tables before lowering
`user_version`. See [Remote ComfyUI](./remote-comfyui-contract.md#scene-builder-schema-23-2026-11-20).

Schema24 adds owner-scoped `comfy_trainings` (status, remote dir, numeric progress,
artifact list JSON, imported LoRA/preset ids). It never stores captions or images.
Tests that simulate an older schema must drop `comfy_trainings` too. See
[Remote ComfyUI](./remote-comfyui-contract.md#lora-training-schema-24-2026-11-27).

Schema25 adds owner-scoped `style_presets(target novelai|comfy, model, name,
settings_json)`, unique per (owner, target, model, name). Every migration file opens
`BEGIN IMMEDIATE` and ends with `PRAGMA user_version = N; COMMIT;` (the runner does not
set the version). Readiness checks `comfy_trainings` and `style_presets`; tests that
simulate an older schema drop `style_presets` too. See
[Remote ComfyUI](./remote-comfyui-contract.md#style-presets-schema-25-2026-11-29).

Schema28 adds owner-scoped `dataset_review_requests`, their `dataset_review_items`
(cascading with the request and the generation job) and per-image `image_caption_tags`.
They hold identifiers, short codes, tags and numbers only. Readiness probes all three;
tests that simulate an older schema drop them too. See
[Training-set Change Requests](./dataset-review-request-contract.md).

Schema29 adds the per-owner `review_tag_filters(user_id PK, patterns_json, updated_at)`,
`dataset_review_requests.tag_filter_json` (default `'[]'`) and nullable
`dataset_review_items.applied_tags_json`, backfilled from `tags_json` for already accepted
tag items. Readiness probes the table and both columns; tests that simulate an older
schema drop `review_tag_filters` too. See
[Training-set Change Requests](./dataset-review-request-contract.md#schema-29-0029_review_tag_filterssql).

## Validation & Error Matrix

| Input / condition | Expected behavior |
| --- | --- |
| New path under an absent directory | Create private parent/data and DB before migrations |
| Existing v1 DB with permissive modes | Restrict DB/WAL/SHM, migrate through v5, preserve records |
| Existing schema4 job/run/snapshot/session data | Migration5 preserves all values; new request column is NULL |
| Backup path exists or is a symlink | Reject exclusive creation without overwrite |
| Backup fails after creating destination | Close connections and remove only that destination |
| Missing/unsupported schema | Readiness false / reject future schema version |
| Valid/invalid schema17 experiment contexts | Backfill valid membership only; preserve all frozen jobs |
| Migration18 backfill fails | Roll back projection and version together; retry safely |
| Schema18 launch upgrade / failed schema19 rebuild | Preserve every launch value/rowid; rollback version/table/data together on failure |
| New launch with both branch ids NULL | SQLite CHECK rejects it |

## Good / Base / Bad Cases

- Good: after migrating a v1 database, the same issued token and session
  continue working, and owner-only parameter history remains intact.
- Base: running `migrate` twice changes neither version nor auth records;
  a backup contains saved parameters and captured provider arguments but no PNG bytes.
- Bad: relying on the host's default umask creates a world-readable new DB;
  blindly copying the main WAL database file can lose transactions.

## Tests Required

- Use disposable SQLite paths and no paid/network providers. See
  `apps/api/tests/test_auth.py` for POSIX-permission, upgrade, symlink and
  backup failure tests; see `apps/api/tests/test_generations.py` for online
  backup/restore without images.
- `test_provider_requests.py` verifies schema4-to5 preservation of sessions,
  jobs, runs and prompt snapshots; repeated migration/readiness; legacy NULL
  values; and captured arguments surviving online backup and restart.
- Verify a permissive umask in a subprocess rather than changing pytest's
  global process umask; check WAL/SHM, existing v1 data and mode `0600`
  backups. POSIX-specific assertions should skip on non-POSIX systems.
- Exercise schema17→18 valid/invalid/malformed context parity, raw legacy field
  semantics, immutable rowids and huge decimal ordering, failure/retry, atomic
  creation/cascade and read-time validation counts with synthetic fixtures.
  A detail page may deserialize returned request models; summary/claim queries
  must not validate unreturned request/context JSON. Exact scalar aggregates may
  still scan indexed members; do not claim constant-time totals.
- Exercise synthetic schema18→19 launch preservation, rowids/order, owner PK/FK,
  single/null constraints, repeated migration, failure/retry and online backup.
  Historical migration18 rollback assertions still target their historical version.

## Wrong vs Correct

- Wrong: `sqlite3.connect(new_path)` as the first creation step, relying on
  the ambient umask, or `shutil.copyfile(active_db, backup)` under WAL.
- Correct: create the DB with exclusive restrictive mode, tighten existing
  DB/WAL/SHM before migration, and use SQLite's online backup API into an
  exclusively created file.
- Wrong: index a Python validation UDF or use SQL shape checks to approximate
  valid legacy contexts, then validate all history again on each read.
- Correct: validate once into the derived projection, use scalar indexed reads,
  and retain compatible API code after schema18 migration; old writers do not
  maintain the projection and cannot be a blind rollback target.

## Four-view workflow preservation (schema17)

Migration17 rebuilds only the workflow revision view constraint to accept
`front,left,back,right` plus legacy `side`. Preserve explicit rowids, every
existing column value, foreign keys, unique indexes and history/queue ordering.
Existing workflow/job JSON is not rewritten: absent view mode remains legacy
three mode, and newly optional empty fields stay omitted in canonical payloads
so old operation identities can still reconcile after upgrade. Verify with
synthetic schema16 rows, dependency records and retry operations, including
repeated migration and foreign-key checks. No real records are read for format
discovery or testing. Once schema17 has committed, keep its compatible API.

## Durable 3D Pose Sidecar JSON

`comfy-character-bodies/` (`presets.py`), `comfy-pose3d-presets/` (`pose3d_presets.py`), and `user-preferences/` (`preferences.py`, opaque UI selection IDs only) store durable owner-scoped metadata beside SQLite to avoid unnecessary schema bumps. Because `novelai-admin backup` snapshots only SQLite (excluding image bytes and sidecars), run `novelai-admin backup-sidecars <dest.tar.gz>` (exclusive `0600` archive, skipping symlinks and ephemeral `comfy-pose-renders/`) alongside SQLite backups.

## Assistant Read-Only Inspection (2026-12-15)

Production SQLite is not off-limits as a whole for read-only inspection: follow the tiered privacy matrix in `AGENTS.md` and [Testing, Privacy & GPU Experiment Guidelines](../guides/testing-and-experiment-guidelines.md). Always check `migrations/*.sql` first, open read-only (`mode=ro` or `PRAGMA query_only = ON`), and `SELECT` only explicitly allowed columns. Never run `SELECT *`, `sqlite3 .dump`, or scan raw `.db`/`-wal`/`-shm`/backup files, and never write production SQLite without explicit operator authorization. Automated tests still use disposable synthetic SQLite only. Ephemeral `comfy-pose-renders/` mannequin images fall under the YELLOW ask-before-viewing tier.
