# Image Browsing Performance Design

## Outcome and Evidence

Make the first useful grid images available after the first metadata batch, make
single-group reads avoid validating unrelated or whole-experiment requests, and
reuse private generated thumbnails without weakening image deletion semantics.

The source establishes three separate costs:

- `ReviewGrid.tsx:288-299` serializes all metadata pages before publishing any
  groups: 4,000 groups require 40 requests before the first preview can start.
- Experiment summary and page queries invoke JSON/Pydantic validation across
  owner history; synthetic research shows two passes through 10,000 owner rows
  for one detail navigation. See `research/api-metadata.md` for query evidence.
- Thumbnail work is process-memory-only, and grid page changes revoke previews.
  Repeat browsing therefore repeats requests, and server eviction/restart also
  repeats PNG reading and rendering. See the frontend and storage research.

These are proven work counts and dependencies. Production CPU, bandwidth and
latency contribution remain unmeasured; no fixed production speedup is promised.

## Boundaries

Keep existing browser URLs, response envelopes, image formats, same-origin
prefixing, authentication and HTTP `no-store`. Add only a scalar summary
`member_count` field to bound progressive traversal including reruns; existing
`group_count` intentionally excludes reruns and cannot serve this purpose.
Keep original PNGs unchanged.
The UI continues to show 60 tiles with four preview workers. Full-image cache
budgets and detail-close teardown stay as documented. No automatic full-PNG
preload, neighbor prefetch, public image route, proxy cache, extra Uvicorn worker
or external cache service is introduced.

The planned changes intentionally revise two existing conventions: all-metadata-
first grid loading and page-local thumbnail URL lifetime. Private on-disk WebP
derivatives also revise the server's memory-only thumbnail contract. Update the
owning specs alongside those changes; browser disk caching remains prohibited.

## 1. Validated, Indexed Experiment Metadata

### Durable projection

Introduce an additive metadata-only projection with one row per generation job
having a valid experiment context. Store job identity, owner, validated experiment
ID, exact decimal ordinal/total strings, original creation rowid, kind, rerun
source and the reference-object presence bit needed for existing summaries; do
not duplicate prompt/settings/provider JSON or image bytes. Link membership
lifetime to the existing job with a foreign key and cascade deletion. Index
owner, experiment, ordinal length, ordinal text and original creation row order.
Current same-ordinal ordering uses rowid rather than UUID; preserve that behavior
for reruns, pages and cover choice, and correct the conflicting older spec prose.

Populate the projection using the same existing `ExperimentContext` validation
and omission semantics, retaining raw SQL-extracted legacy field values after
validation instead of normalizing their stored spellings. Historical malformed JSON or invalid contexts stay
excluded exactly as they are today. Do not trust a partial SQL shape check as a
substitute for that validator. Preserve legacy jobs without experiments.

Existing migrations are SQL-script based. The implementation must introduce a
small explicitly versioned transactional backfill stage (or a migration-scoped
validation function backed by the same shared validator), with no application
lifespan migration. Isolate the canonical validator from circular database/app
imports if needed. Backfill streams rows through SQLite's validator without a
Python history list, and no settings text is logged.
Migration version advances only after schema, validated rows and indexes commit.
The current schema is 17; allocate the next version against the actual tree at
implementation time. Tests must prove old rows, sessions and related tables are
unchanged and rerunning migration is safe. The assistant only runs this against
synthetic databases; real rollout/backfill is a separately authorized operation.

### Runtime reads and writes

Create membership in the same short write transaction as a generation job.
Use it for experiment identity, duplicate ordinal/total checks, detail paging and
list/summary aggregation. Existing immutable settings remain the source of the
full returned `GenerationView`; parse only returned rows. Summary counts and
timestamps aggregate scalar job columns joined to the indexed membership, with
the same current definitions, sorting and historical-image-count behavior.
Preserve grouping by experiment ID and exact total string, original-only group/
completed counts, image counts including reruns, kind/reference-derived dataset
type, current names and the first eligible index-0 cover with live discard/purge
exclusions. See the exact parity checklist in `research/api-metadata.md`.
Avoid a second summary cache and its invalidation lifecycle.

Reads are not constant-time in the number of experiment members: exact counts
can still aggregate those indexed scalar rows. They must perform no full JSON/
Pydantic validation of unreturned rows or scans of unrelated owner history.

For generated PNG/WebP byte routes, use a narrow owner/status/image-count lookup
instead of loading a complete request through `own_job`. Retain existing safe
404, current original availability and purge checks before and after slow reads
or rendering. A lightweight route does not replace those checks with cached job
parameters. Keep the full `own_job` path for consumers that need its parameters.

### Smaller alternative

A partial JSON expression index can reduce validation to the selected experiment
without a Python-aware backfill. Research proves that it still validates all
members of a large experiment for each detail read and leaves experiment lists
expensive. It is not the final implementation because the reported problem
includes large individual sets and repeated single-image navigation.

## 2. Progressive Grid Metadata

Publish the first accepted bounded metadata page immediately, then continue the
existing sequential page loop in the background. Freeze the first summary's
`member_count` (all valid member rows, including reruns) as the finite pass bound,
also capped at 12,000. Older APIs without this additive field retain a finite
12,000 traversal limit. Preserve original group offsets
as pages append, initial run boundaries, the 12,000-group cap and abort/epoch
guards. Only the visible 60 tiles request previews; background metadata must not
trigger full-PNG reads or thumbnails for hidden pages.
This is a bounded pass, not a transactional snapshot: concurrent insertions at
earlier ordinals retain existing offset-paging limitations. Do not filter rows by
creation timestamp, which would corrupt the grid's server-offset identity.

Represent completeness explicitly: loading, complete, capped or partial error.
Show loaded/expected counts and label filtered/global counts as partial when
appropriate. A fully hidden/purged first batch remains in a loading state while
later batches may supply visible images; do not declare an empty dataset early.

Global search selection, failed/discarded quick picks and whole-filter bulk
caption actions wait for metadata completeness, avoiding silently partial
mutations. Capped and partial-error states remain incomplete for these actions.
Page-local review, explicitly selected-row actions and detail opening stay usable
during loading.
Permanent purge still targets the server's entire current set and uses a lower-
bound displayed count while incomplete, as the existing contract requires.

Replay accepted caption/discard/rerun changes over every published batch. Do not
prune valid selections against a partial refreshed list. Preserve the mounted
keyed grid and existing detail-dialog state, including scroll and editors.
Replay includes both detail-event subscriptions and grid-owned toggle/caption
writes; neither may be undone by a later metadata response. Permanent cleanup
must invalidate/abort the current metadata pass and preview scheduling/cache
before mutation, then start a fresh bounded pass in `finally`. The old pass must
not republish paths or URLs after cleanup starts. Previously metadata loading
finished before purge was available; progressive loading introduces this overlap.
Memoize whole-set counts/category totals; replace repeated selected-versus-visible
array scans with a key set. Preview URL arrivals should update preview rendering
without recomputing unrelated whole-set summaries.

## 3. Bounded Thumbnail Reuse

### Browser memory

Give the open grid a small explicit LRU: at most 240 entries and 16 MiB of WebP
Blob bytes. Reuse validated paths across A→B→A page/filter changes. Pin current
page URLs and keep ownership separate from page request scheduling. An oversized
preview can be displayed transiently and revoked on page leave; it must not
make the cache exceed its budgets. When all cache entries are pinned, decline
new admission and use page-owned transient URLs; never evict a visible URL to
admit another preview. Failed/aborted reads never enter the cache.

Selection replacement, close, explicit refresh, logout/401 and dispose clear
owned URLs. Expiry/purge removes affected entries and rejects late responses;
metadata must still authorize a reused path. Do not put WebP data in Web Storage,
IndexedDB, a service worker or the HTTP cache. Thumbnail URLs never enter the
separate full-PNG LRU. Do not retain PNGs across detail close in this task.

### Private server derivatives

Retain the existing 32 MiB WebP memory LRU as the fastest tier. Add versioned
private WebP sidecars to the retained-result storage boundary, keyed by immutable
job/index and renderer version. A cache hit still validates current owner,
succeeded state, original presence, original index and durable purge state.
Original file identity comes from the validated result manifest; derivatives
cannot outlive or substitute for a missing original.

Use the result store's descriptor-relative no-follow access and bounded reads;
directories stay 0700 and sidecars 0600. Publish via an exclusive temporary write
and atomic rename. Use a separate derivative byte budget, initially 256 MiB,
with bounded in-memory accounting rebuilt once at storage startup; do not scan
the entire store for each thumbnail hit. Cache files count toward existing
explicit storage budgets and free-space reserves. Cache admission near the
reserve declines persistence and may still return the freshly rendered WebP.

Coordinate sidecar publication, eviction and result deletion under storage's
mutation boundary; never hold it while PNG decoding/WebP rendering. Revalidate
original presence and manifest deletion markers under that same lock before
publication, and retain the final durable database purge gate on every response.
Never recreate a missing result directory to publish a derivative. Remove owned
temporary sidecars on failed/aborted publication.
These are separate guarantees: no serving after accepted purge intent, and no
sidecar resurrection after physical cleanup. SQLite intent and filesystem rename
are not one atomic transaction. Per-image purge removes the selected sidecar
even when its original is already missing or the purge is a retry; whole-result
deletion removes all derivatives. Do not return early on an absent PNG and leave
its derivative behind.
Failures remain retryable and truthfully reported; original-deletion counters
retain their current meaning, and leftover selected derivatives keep physical
cleanup pending rather than producing a misleading success. No paid work repeats.
Derivative eviction never deletes original PNGs or parameter history.

Deduplicate same-key misses before reading/rendering the source. Keep two render
slots and bounded waits; do not allocate one lock or queue per historical job
without cleanup. Corrupt/missing/cache-write-failed derivatives fall back to a
fresh render within normal bounds. Existing retained images fill lazily on
authorized requests. No real-dataset eager backfill or startup PNG decode occurs.

## Compatibility and Release

Keep public response shapes stable; update OpenAPI only for deliberate changes,
never to mask incidental drift. Add schema readiness coverage for the projection.
Verify Python 3.14 frozen tests/Ruff/lock and an env-free staged web build. Release
the compatible API before web under the existing idle/backup/no-kill deployment
rules. New schema state requires retaining its compatible API on web fallback;
do not restore the live database or downgrade automatically. Original and legacy
manifest formats remain readable and no original pixels/manifests are rewritten
to create derivatives.

The operator approved this reviewed plan for implementation in a subsequent
message and explicitly prohibited deployment. Implement and verify source only;
do not run production migrations, change services or publish any release.

## Deferred Work and Risks

- Directory-wide admission sweeps scale with retained files. Rework capacity
  accounting only if later synthetic/runtime metadata measurements justify it;
  never weaken the 3 GiB reserve or use a stale estimate for an explicit budget.
- Cover scheduling, compact metadata responses and large full-PNG transfer time
  may remain secondary costs. Original streaming, resizing and persistent browser
  caching would change other contracts and are outside this scope.
- Backfill and progressive-grid mutation races are the primary implementation
  risks. Preserve invalid-history exclusion, exact ordinals, duplicate admission,
  complete bulk-operation scope, purge races and session teardown with synthetic
  regressions and independent review.

## Approved Extension: Future Recipe Snapshots and Hit Lookup

The operator selected the full future-template alternative and permits convenient
model changes. Store `recipe_snapshots` once inside the existing immutable dataset
run definition; each entry is `{id: lowercase UUID, recipe_id: lowercase UUID,
name: nonblank <=100, recipe: DatasetRecipe}`. `RecipeRef` gains optional
`snapshot_id` (omitted when absent). New request `recipe_snapshots` defaults empty,
maximum 16. Limit each full recipe to the existing 1,048,576 serialized-character
budget and the canonical snapshot list to 4 MiB UTF-8. Reject duplicates,
unresolved/mismatched recipe references and unreferenced snapshots; canonicalize
snapshot order for retry identity. Full templates need no saved-recipe existence
check and no SQL migration. Continue to preserve legacy empty omission.

Only experiment detail offset zero adds optional `recipe_snapshots`; use an
owner/run PK SQL `json_extract` projection, never `RunStore.get/_state` for this
read. No snapshot retrieval on later pages. Queue responses omit full templates.
Keep raw snapshot lists as private run-state metadata for continuation (avoid
revalidating each full template on every scheduler hydration); continuation
validates/copies only remaining references. Rerun jobs inherit the item reference
and original experiment identity. Full snapshot lifecycle equals the durable set.

Preserve all future recipe draw records: replace silent 128 truncation with a
bounded complete trace (shared 1024 limit is above recipe structural maxima),
while keeping display-label length validation. Snapshot-backed normal draw/slot
ids must resolve to the stored version; diagnostic pseudo-draws remain distinct.

Frontend captures a detached snapshot when accepting the exact current sample,
shared in memory across its draft entries. A different acceptance/version gets a
new UUID. The selected-entry collector sends unique referenced snapshots once,
with an explicit size/count preflight; the retained POST definition is detached
for uncertain-outcome reconciliation. No parallel registry or per-item template
serialization is needed.

Grid receives the first-page snapshots under existing pass cancellation guards.
Seed option/value inventories from full snapshots, enrich with per-image counts
from deduplicated frozen draws, and keep diagnostics separate. Count successful
retained images (including reruns), honor hide-discarded, and exclude placeholders.
Catalog counts are before caption/category/draw filters and scoped to each
snapshot; explain that population and partial metadata. The panel has template
scope, names/tags/ids lookup, descending counts and removable selected filters.
When all templates are displayed, clicking an option chooses its template and
clears other-template conditions; an explicit template change also clears draw
conditions. Within a template keep OR within a group and AND across groups.
Clear actions return to the full set. Bound option mounting with pagination/show
more as well as scrolling. Preserve preview scheduler/cache and global mutation
scope guards. Use an owned helper/module only for this catalog/identity contract.

Independent review identified a valid shared-slot Cartesian expansion: eagerly
duplicating all 100 slot values across 20 slots, 40 partitions and 16 snapshots
can create 1.28 million rows despite a small source recipe. Keep template/group
descriptors and slot value arrays compact/shared, retain sparse observed counts,
and materialize only active catalog groups/pages or bounded lookup results.
An explicit catalog template/group chooser is permitted. Never silently truncate
the option inventory or clone the complete expanded catalog on every metadata
batch. This is a local implementation refinement of F5, not a scope expansion.

Expected code boundary: backend snapshot types, dataset request/definition,
compact item ref, complete draw serialization, private continuation metadata and
page-zero detail projection plus API snapshot/tests; frontend recipe handoff,
draft/run creation, wire types and existing review panel/styles. Main session
owns spec/task updates. Existing performance code must remain intact.
