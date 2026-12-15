# Research: Backend metadata scalability in image browsing

- Query: Why do thumbnail review and single-image viewing slow down with bulk retained generation, and what is the smallest safe metadata/database optimization?
- Scope: Internal source, migrations, contracts, and synthetic in-memory SQLite only.
- Date: 2026-11-14

## Findings

### 1. Experiment detail pages validate the owner's whole experiment history twice

`apps/api/src/novelai_api/generations.py:580` defines `EXPERIMENT_ROWS` with
`json_extract` fields and `valid_experiment(settings_json) = 1`. The registered
deterministic Python callback performs `json.loads` plus
`ExperimentContext.model_validate` (`generations.py:619`). Existing migrations
index jobs by primary-key ID and `(user_id, created_at DESC, id DESC)` only
(`migrations/0002_generations.sql:17`); none indexes experiment identity or
ordinal.

`JobStore.experiment` (`generations.py:1050`) runs two independent queries for
every request: a complete experiment summary, then the requested page. The
summary is recomputed even for `limit=1`. Both traverse the CTE; a returned-page
limit does not bound JSON validation, grouping, or sorting work.
`GET /api/style-experiments/{id}` then constructs views for the selected jobs
(`app.py:872`). Consequently a one-image detail read through this endpoint can
cost two history-wide validation passes before image bytes are requested.

`JobStore.experiments` (`generations.py:1037`) similarly groups the owner's
whole experiment history before its list-page limit applies. This is a
source-confirmed scaling cost, not a measurement of the live service.

### 2. Reproducible synthetic evidence

Ran the installed Python interpreter with
`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=apps/api/src apps/api/.venv/bin/python`.
The probe opened only SQLite `:memory:` connections, set
`PRAGMA temp_store=MEMORY`, and executed these source migration scripts:
`0001_auth`, `0002_generations`, `0005_provider_requests`,
`0007_discarded_images`, `0008_experiment_names`, `0013_purged_images`.
No filesystem verification directory was needed and no private state was
opened. No timing claims are made.

Reproduction outline:

1. Import `EXPERIMENT_ROWS`, `EXPERIMENT_SUMMARY`, and `_valid_experiment`
   directly from `novelai_api.generations`; do not import `app` or load settings.
2. Insert 1,000, then 10,000 synthetic `generation_jobs` rows under one
   synthetic owner. Give exactly 20 rows one target experiment UUID and all
   remaining rows a different experiment UUID. Use ordinary validated synthetic
   dataset contexts:
   `{"experiment":{"id":UUID,"ordinal":DECIMAL_STRING,"total":COUNT_STRING,"kind":"dataset","item":{"id":"synthetic","prompt":"synthetic fixture"}}}`.
   Use synthetic strings for the SQL prompt fields and status `succeeded`.
3. Register `valid_experiment` as a deterministic SQLite function wrapping the
   actual `_valid_experiment` and increment a counter once per invocation.
4. Execute the exact queries below, fully consume results without printing row
   values, and print only callback counts and `EXPLAIN QUERY PLAN` descriptions.

| Query | 1,000 owner jobs, 20 target jobs | 10,000 owner jobs, 20 target jobs |
| --- | ---: | ---: |
| Detail summary | 1,000 validations | 10,000 validations |
| Detail page, `limit=1` / SQL `LIMIT 2` | 1,000 | 10,000 |
| Saved experiment list, `limit=20` / SQL `LIMIT 21` | 1,000 | 10,000 |
| Claim a not-yet-created target ordinal | 1,000 | 10,000 |
| Image ownership `SELECT * WHERE id=? AND user_id=?` | 0 | 0 |

Exact query suffixes appended to `EXPERIMENT_ROWS`:

```sql
-- Summary, parameters (owner, target)
<EXPERIMENT_SUMMARY> WHERE experiment_id = ? GROUP BY experiment_id, total

-- Detail page, parameters (owner, target, 2, 0)
SELECT * FROM experiment_rows WHERE experiment_id = ?
ORDER BY length(ordinal), ordinal, row_order LIMIT ? OFFSET ?

-- List, parameters (owner, 21, 0)
<EXPERIMENT_SUMMARY>
GROUP BY experiment_id, total ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?

-- Claim, parameters (owner, target, '21')
SELECT id FROM experiment_rows WHERE experiment_id = ? AND ordinal = ?
AND rerun_of IS NULL LIMIT 1
```

Plans used `generation_jobs_owner_order (user_id=?)`; detail pages used
`USE TEMP B-TREE FOR ORDER BY`; summaries used temporary grouping. The direct
image query used the job-ID primary-key index. The existing discard/purge
lookups already used their covering owner/job/index primary-key indexes.

### 3. A partial expression index gives a small, SQL-only improvement

Tested this prototype on the same 10,000 synthetic rows plus one deliberately
malformed JSON row (excluded by the partial predicate):

```sql
CREATE INDEX synthetic_experiment_order ON generation_jobs (
    user_id,
    json_extract(settings_json, '$.experiment.id'),
    length(json_extract(settings_json, '$.experiment.ordinal')),
    json_extract(settings_json, '$.experiment.ordinal')
) WHERE json_valid(settings_json);
```

The unchanged detail-summary, detail-page, and claim queries then validated
only the 20 target rows. Their plans used
`synthetic_experiment_order (user_id=? AND <expr>=?)`. The list still validated
all 10,000 valid experiment rows; the unchanged detail page still used a
temporary ORDER BY B-tree. This is a useful tactical fix, but not a complete
solution for a large individual set or saved-list aggregation.

This partial index retains the existing semantic `valid_experiment` gate.
Do not put that Python UDF in an expression index: every connection that writes
the table would then need identical registration/semantics, coupling ordinary
writes, migrations, and tooling to a Python validation implementation.
Never use an unguarded JSON-expression index: historical malformed JSON can
otherwise break index creation and future writes.

### 4. A validated membership projection is the more scalable read design

For the fuller optimization, derive an additive metadata table from accepted
experiment contexts, keyed by job ID and foreign-key cascading with
`generation_jobs`. It should contain only scalar membership metadata needed
by queries: owner, experiment ID, exact ordinal/total strings, original row
order, kind, rerun source, and the reference-presence bit used for dataset
type. Keep settings JSON as the immutable authoritative request; do not copy
prompts, captions, references, provider request snapshots, or image bytes.

Validate membership once with the existing `ExperimentContext` logic during
job creation and one-time legacy backfill. Invalid historical contexts should
stay outside the projection, preserving existing visibility semantics.
Index `(owner, experiment_id, length(ordinal), ordinal, row_order)`; preserve
length/text ordering for up-to-1,000-digit decimal ordinals and rerun creation
order. Never cast ordinals to REAL or INTEGER.

Compute summaries from scalar projection membership joined to current job
status/count/timestamps and current name/discard/purge metadata. This avoids
Python JSON/Pydantic work on every read without introducing a process-local
summary cache and its completion/rename/delete/purge invalidation problems.
All-owner summary aggregation is still proportional to scalar membership;
measure that before adding durable summary counters. Per-job detail should
use the existing job-ID endpoint where appropriate rather than repeatedly
requesting collection summaries.

The projection must participate in the same transaction as job creation.
Completion/failure updates remain on `generation_jobs` and become visible via
the join; terminal deletion cascades membership. Names and discard/purge state
remain live joins. Existing conflict/claim queries can then use indexed
membership while retaining their ownership and exact total/ordinal rules.

For the approved full scope, prefer this projection to the expression-index
interim. The read-work acceptance target is zero history-wide
`ExperimentContext` UDF validation passes; full `GenerationRequest`
deserialization must be limited to returned detail/page rows. One-time
backfill and new writes retain the existing semantic validation.

#### Exact parity checklist

The replacement must preserve `EXPERIMENT_SUMMARY` (`generations.py:592`):

- Group by experiment ID **and exact total string**, matching the legacy query;
  do not silently merge distinct historical totals or change conflict handling.
- Kind is `COALESCE(MAX(experiment.kind), 'style')`. Original group count excludes
  reruns; completed count includes original groups in succeeded/failed status
  only. Image count sums all jobs, including reruns; it is historical generated
  output, not available-image count after discard/purge.
- Creation timestamp is the minimum job creation time; update timestamp is the
  maximum job update time; name comes from current owner/run name metadata.
- Dataset type is null for style experiments; a dataset is character type when
  any included job has a JSON-object reference field, otherwise style type.
- Cover is the lowest ordinal succeeded job with image_count > 0 whose original
  index 0 is neither discarded nor permanently purged. It is selected by exact
  `(length(ordinal), ordinal, original rowid)` creation ordering. A missing or
  formerly expired physical cover can still yield a URL whose preview is safely
  unavailable; the summary does not decode image files to choose another.
- Detail order is `(length(ordinal), ordinal, original rowid)`, not ID order,
  despite older prose mentioning job IDs. Reruns follow the original ordinal
  group in creation order. List order is `created_at DESC, id DESC`.
- Page responses return at most requested limit plus a look-ahead to determine
  `next_offset`; do not deserialize/materialize every experiment job first.

Write/read touchpoints to convert to membership consistently include
`JobStore.create_in_transaction` (`generations.py:645`), especially rerun source
membership checks and original ordinal/total conflicts;
`RunStore.claim` (`style_experiments.py:510`); run-ID collision checking
(`style_experiments.py:325`); all `EXPERIMENT_ROWS` users for listing, detail,
rename/delete, and discarded-set purge. Keep any operations requiring frozen
request content owner-scoped and bounded; the projection is not a substitute
for fetching selected full job parameters when a user explicitly needs them.

### 5. Projection backfill requires a deliberate migration extension

`Database.migrate` (`db.py:59`) currently executes versioned SQL scripts and
commits each script's own version update. A faithful Pydantic-validated legacy
backfill cannot be expressed by a simple SQL-only `json_extract` INSERT without
changing invalid-history semantics. The current Python UDF is not registered
by generic `Database.connect` or migration connections.

If selecting the projection, add a narrow, documented migration mechanism
that runs its SQL creation and Python-validated bounded backfill atomically
before publishing the new schema version, or uses a durable completeness
marker and refuses readiness until backfill has finished. Do not commit a
new version then silently skip a failed/incomplete backfill on the next run.
This must remain an explicit administrative migration; API startup must not
create/upgrade the database or scan private records for format discovery.
The assistant must verify this only against synthetic databases; real migration
execution and any private data checks belong to the operator.

An additive schema allows the former API to ignore the table, but old code
would not maintain it. A rollback/forward cycle therefore needs an explicit
reconciliation step before the new code trusts the projection. Merely retaining
the table or schema marker is insufficient if the rolled-back API accepted
new jobs.

### 6. Image-byte routes need narrow metadata checks, not full request models

`get_image` (`app.py:1022`) and `get_thumbnail` (`app.py:1059`) both call
`own_job` (`app.py:397`), which calls `JobStore.get`
(`generations.py:1010`). That primary-key query is indexed, but selects `*`
and `_item` then parses/validates the entire stored GenerationRequest
(`generations.py:1102`), including large item/style structures. The selected
row also includes the raw provider-request snapshot even though image serving
needs only ownership, success status, image index range, and purge state.

Each ordinary image request currently opens separate DB connections for
session authentication, full-job ownership/status, an initial purge lookup,
and a final purge lookup. These are bounded indexed queries, not history
scans, but are repeated for every thumbnail. Replace the full-job request-model
load with a narrow owner/status/image-count query, optionally combining the
initial purge lookup via indexed EXISTS. Preserve the final purge check after
an original read or thumbnail hit/render completion; combining checks must not
reintroduce stale preview serving after permanent purge.

`GenerationManager.views` already batches discard/caption/purge lookups
(`generations.py:1373`), so those are not an N+1 database problem. However,
`view` calls retained-file `describe` per successful job and parses provider
request JSON for every returned full view (`generations.py:1387`). A grid
metadata projection can avoid provider snapshots and other detail-only payloads;
detail endpoints must keep the established browser contract.

### 7. Bulk generation adds the same scans to a write transaction

`RunStore.claim` (`style_experiments.py:510`) begins a write transaction and
uses `EXPERIMENT_ROWS` to check an ordinal before creating the next job.
`JobStore.create_in_transaction` (`generations.py:645`) then performs another
experiment conflict query for ordinary claimed jobs. Thus existing bulk
admission can repeatedly pay history-validation costs while holding SQLite's
single-writer transaction, in addition to browser reads paying them.

SQLite WAL is already enabled by explicit migration (`db.py:105`), and reads
normally do not acquire the application's write transaction. This is not
evidence of a global Python DB lock on image reads. WAL prevents many
reader/writer blocking cases; it does not remove repeated CPU/JSON work or
single-writer serialization. Do not recommend merely enabling WAL as the fix.

### 8. Contention and HTTP-cache cautions

API image endpoints and `require_user` are synchronous FastAPI functions.
Cold thumbnail rendering waits on a two-slot semaphore for up to 20 seconds
(`thumbnails.py:15`, `thumbnails.py:66`). Those waiting requests can occupy
request-worker capacity alongside metadata and full-image requests; production
latency, queue depth, CPU saturation and exact threadpool behavior need
measurement rather than assertion. The deployment intentionally uses one
Uvicorn process (`deploy/novelai-api.service:19`); adding processes blindly
would also duplicate in-process schedulers/caches.

Session lookup uses an indexed unique digest and checks expiry plus token/session
revocation on every request (`auth.py:86`, `migrations/0001_auth.sql`). There
is no source evidence that authentication is the history-dependent bottleneck.
Do not weaken revocation/owner checking or add broad auth caching for this task.

All `/api/` responses have `Cache-Control: no-store` overwritten in middleware
(`app.py:267`), in addition to the image-route headers. The viewer contract
deliberately limits reuse to an in-page cache and forbids HTTP disk cache,
Web Storage and IndexedDB. Changing only a route header will not enable
browser caching, and enabling HTTP cache changes established privacy/deletion
behavior. Prefer durable server-private thumbnails plus bounded in-page reuse;
treat HTTP-cache policy as a separate operator product/risk decision.

## Recommended implementation scope and validation

1. Narrow image-byte metadata authorization first; retain live auth and final
   purge checks.
2. Remove the two history-wide validation passes from ordinary detail navigation.
   For a small patch, use the tested partial index plus direct job detail reads.
   For the full bulk-scale plan, use a validated, indexed membership projection,
   bounded legacy backfill, and grid-specific light metadata pages; document the
   necessary migration/rollback shape before coding.
3. Make initial grid display progressive so later metadata pages do not block
   first-page preview scheduling. This also limits how much query work precedes
   useful image display; frontend behavior is researched separately.
4. Use deterministic synthetic validation-call counts/query plans as release
   checks, rather than fragile absolute wall-clock assertions. Demonstrate a
   fixed target set's query work does not grow with unrelated owner jobs. For
   projection pages, prove page-size-bounded materialization and no read-time
   `GenerationRequest`/`ExperimentContext` validation.
5. Test synthetic legacy valid/invalid/malformed JSON, absent optional kind,
   huge exact ordinals, reruns, stable original creation order, duplicate and
   mismatched-total conflict behavior, owner isolation, completion/failure,
   rename/discard/purge/delete parity, migration interruption/retry, and
   rollback/reconciliation. Keep existing API snapshot compatibility or
   deliberately update the deterministic contract and TypeScript consumer.
6. Exercise original/thumbnail requests with synthetic storage and monkeypatch
   full request deserialization to fail, proving narrow image routes do not
   depend on it. Preserve safe 401/404, missing/corrupt original behavior,
   per-image stable indexes, cache invalidation and concurrent purge tests.

## Files and related contracts

- `apps/api/src/novelai_api/app.py`: authentication, saved pages and image routes.
- `apps/api/src/novelai_api/generations.py`: experiment CTEs, JSON validation,
  history models, job reads/writes, metadata view construction.
- `apps/api/src/novelai_api/style_experiments.py`: durable bulk claims and runs.
- `apps/api/src/novelai_api/db.py`: short-lived DB connections, WAL and explicit
  SQL-only versioned migration boundary.
- `apps/api/src/novelai_api/auth.py`: indexed revocable session lookup.
- `apps/api/src/novelai_api/image_results.py:278`: bounded per-result manifest
  and original-file checks; describe/read paths are lock-free.
- `.trellis/spec/backend/database-guidelines.md`: private DB, explicit migrations,
  immutable content and synthetic verification.
- `.trellis/spec/backend/image-retention-contract.md`: lifetime retention,
  authenticated images, exact ordinal ordering and metadata validity.
- `.trellis/spec/backend/dataset-review-contract.md`: permanent purge intent,
  current availability gates and cache invalidation.
- `.trellis/spec/frontend/viewer-cache-contract.md`: current in-page-only reuse,
  live metadata on navigation and no persistent browser cache.

## External references

None needed. Source and installed SQLite/Python behavior were sufficient; no
network requests, paid providers, production APIs or live datasets were used.

## Caveats / Not Found

- No live latency, machine utilization, network throughput or production query
  plans were read. The operator's reported slowdown is not assigned exclusively
  to one cause; the full-history validation cost is independently reproduced.
- The partial-index prototype preserved semantic validation and showed target
  narrowing, but did not remove the existing temporary page sort or list scan.
- A projection is additive in data shape but requires migration/rollback design;
  an incomplete SQL-only backfill would be a correctness regression.
- Browser HTTP caching and multi-process deployment are contract changes, not
  safe default tuning knobs for this optimization.
