# Execution Plan

## Gate and Scope

- [x] Obtain explicit approval of the latest PRD/design/plan summary; the operator
  requested code only and prohibited deployment. Then run
  `python3 .trellis/scripts/task.py start .trellis/tasks/11-14-image-browsing-performance`.
- [x] Load step 2.1 context and applicable before-development guidelines. Dispatch
  Trellis implement/check sub-agents with the active-task header and curated
  manifests. Assign disjoint ownership; do not overwrite unrelated work.
- [x] Use no real database/image/reference/caption/export content or provider
  calls. Put every disposable verification tree privately under `/var/tmp`, set
  `TMPDIR` and remove the trees on completion.

## 1. Indexed Metadata and Narrow Image Authorization

- [x] Introduce a shared canonical experiment validator only as needed for
  migration/runtime parity; preserve all accepted legacy input semantics.
- [x] Add the next schema migration and validated, indexed membership projection.
  Implement bounded transactional historical backfill, readiness, cascade lifetime
  and synthetic upgrade/idempotence coverage.
- [x] Maintain projection membership atomically with job creation; preserve
  duplicate/total admission rules, exact huge-ordinal ordering and original-rowid
  ordering for reruns and covers. Preserve kind/reference/summary count semantics.
- [x] Rewrite list/detail/summary/admission queries to use validated indexed
  metadata and scalar job fields. Deserialize full requests only on returned rows.
- [x] Add narrow image-byte owner/status/count lookup while retaining all original
  availability and before/after purge checks.
- [x] Prove on synthetic 1,000/10,000-owner-history and large-target-set fixtures
  that unreturned rows trigger zero full request/context validations, unrelated
  owner history is excluded and returned counts/order match existing semantics.

## 2. Progressive Review and Thumbnail URL Ownership

- [x] Publish the first metadata page before fetching remaining pages. Freeze
  initial growth bounds and represent complete/capped/error/partial progress.
- [x] Preserve global offset identity, all-hidden early pages, mutation replay,
  selection/editor/scroll state and late-handler guards.
- [x] Replay grid-owned caption/discard writes as well as detail events over new
  batches. Before permanent cleanup invalidate/abort old metadata and thumbnail
  scheduling/cache; restart a fresh metadata pass in `finally` without allowing
  an old response to republish deleted paths.
- [x] Gate whole-filter/global mutations until metadata is complete (capped and
  partial-error states remain incomplete); preserve
  whole-current-set purge with truthful lower-bound confirmation counts.
- [x] Memoize whole-set summaries and use key-set selection membership.
- [x] Introduce the 240-entry/16 MiB selection-owned WebP LRU, with pinned current
  URLs, transient oversize/all-pinned handling, page cancellation independent of cache
  ownership and explicit refresh/purge/session invalidation.

## 3. Private Generated-Thumbnail Persistence

- [x] Add versioned 0600 WebP sidecars behind retained storage access, bounded
  reads, atomic publication, a 256 MiB derivative budget and startup-only cache
  accounting recovery. Preserve existing capacity/reserve accounting.
- [x] Add bounded same-key singleflight before original reads; retain two render
  slots and current safe retryable busy behavior.
- [x] Make cache hits authorize against current original/purge metadata. Remove
  selected derivatives on purge even when the PNG is already missing, and all
  derivatives on result deletion. Recheck original/deletion metadata under the
  filesystem mutation lock before publication and final DB intent before serving;
  prevent resurrection after completed cleanup. Cache failure falls back safely.
- [x] Cover restart reuse, byte eviction, owner isolation, original absence,
  stable sibling indexes, pending deletion and concurrent render/purge using
  synthetic files and providers only.

## Validation

Backend commands, run on Python 3.14 from `apps/api`, with a private `/var/tmp`
`TMPDIR` and provider credentials removed as in backend quality guidelines:

```sh
uv run --frozen --extra test --extra lint python -m pytest -q
uv run --frozen --extra lint ruff check src tests
uv lock --check --offline
```

Before full suite, use affected migration/generation/experiment/thumbnail/purge/
retention modules for focused feedback. Review the deterministic OpenAPI snapshot
and TypeScript consumer. Do not run increasingly broad repetitions after the
required gate passes without new changes or unresolved failures.

Frontend: run ESLint/TypeScript (`npm run lint`) and an explicit env-free locked
production build staged under `/var/tmp` with `/novelai/` base. No frontend/helper
automated tests or browser automation. Independent full-source review must trace
first-batch display, later-page failure, all-hidden first pages, global actions,
mutation replay, A→B→A reuse, byte/count limits, current URL validity, purge races,
detail transitions, repeated same-set opens and logout/401/late responses.

Synthetic performance acceptance uses request/validation/render counters and
query-plan shape as primary evidence. Record timings as environment-specific,
never as production guarantees. Real interactive acceptance belongs to the
operator and cannot involve assistant viewing private images.

## Integration and Release

- [x] Dispatch full-scope Trellis check after all changes and self-fix findings.
- [x] Update image-retention, viewer-cache, database and relevant review/API specs
  to match only deliberately changed contracts.
- [x] Record actual quality/performance evidence and remaining runtime limits.
- [x] Review final diff and leave changes uncommitted under the operator's code-only
  instruction; keep the unrelated test-suite task untouched. Commit/archive/journal
  automation is deferred because it writes Git commits.
- [x] Do not deploy as part of planning/implementation approval. Prepare any
  later release using the existing explicit API-first/backup/idle/no-kill gates.

Rollback points: before schema migration the prior application remains usable;
after migration keep a compatible API and use forward fixes. Web can fall back
independently while the compatible API remains. Derivative caching can be bypassed
without touching PNGs or private history. Never restore production SQLite to
undo a performance change.

## Future Recipe Hit Extension Execution

- [x] Backend: typed bounded immutable snapshots in run JSON; compact item refs;
  retry/continuation/rerun/lifetime parity; first-page-only owned projection;
  complete bounded draw traces; focused synthetic regressions and OpenAPI sync.
- [x] Frontend: detached sampling snapshot handoff; selected-reference collector;
  frozen request propagation; full zero-hit catalog; precise deduplicated image
  coverage; fast bounded lookup and single-template-safe filtering; lint/TS.
- [x] Independent Trellis check across backend/frontend and prior performance
  contracts; fix local issues and complete full backend pytest/Ruff/lock.
- [x] Fresh private `/var/tmp` env-free web dependency install/build and source
  parity verification; no frontend/browser/helper automated tests.
- [x] Update owning recipe/run/API/review specs and completion records; leave all
  changes uncommitted, no deployment/migration/service/archive/journal operations.

Reference the approved extension in `prd.md` and `design.md`, plus future snapshot
and frontend design research. The operator's latest clarification authorizes
implementation of the full future-template alternative; no new approval gate.
