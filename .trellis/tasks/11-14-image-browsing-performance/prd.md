# Image Browsing Performance at Bulk Scale

## Goal

Make thumbnail review and single-image viewing responsive as retained generation
volume grows, including repeated browsing while bulk runs generate new results.
The operator approved task creation and planning on 2026-11-14, then explicitly
approved implementation of the reviewed plan. The operator will be away and
requested code changes only: do not deploy or touch production state/services.

## Background

- The operator reports a marked slowdown after adding bulk generation.
- The first grid previews wait for every metadata page: 4,000 groups require
  40 sequential page requests (`apps/web/src/ReviewGrid.tsx:288-299`).
- A single experiment detail request computes both summary and page through
  history-wide JSON/Pydantic validation (`generations.py:580`, `:1050`). A
  synthetic 10,000-row owner history reproduces 20,000 validator calls per
  detail request; this is not a production latency measurement.
- Thumbnail rendering has a 32 MiB process-local LRU and two render slots
  (`apps/api/src/novelai_api/thumbnails.py:11-16`). Grid page changes revoke
  preview URLs (`ReviewGrid.tsx:422-457`), so repeat browsing repeats downloads.
- Original-image caching already exists within an open detail viewer. Current
  metadata revalidation and HTTP `no-store` are deliberate privacy contracts.

## Requirements

- **R1 — Efficient metadata:** first-page and one-image browsing must avoid full
  request validation across unrelated history or unreturned experiment members.
  Preserve exact grouping, large decimal ordering, rerun creation order, covers,
  counts, ownership and live discard/purge state.
- **R2 — Early useful display:** start showing first-page thumbnails as soon as
  the first accepted metadata batch arrives; continue bounded background loading
  with truthful completeness/error/count indicators. Preserve whole-set mutation
  scope, accepted local edits, selection, detail and scroll behavior.
- **R3 — Repeat browsing:** reuse available thumbnails across page/filter changes
  within bounded browser memory and across server memory eviction/restart through
  a bounded private derivative cache. Existing retained images fill lazily. Keep
  full original PNG content, normal full-PNG cache lifetime and explicit preload
  behavior intact.
- **R4 — Lifecycle safety:** maintain current session revocation, owner-safe
  responses, original availability gates, metadata-free previews and permanent
  deletion. A purge intent prevents cached serving; completed physical cleanup
  removes derivatives and concurrent rendering cannot resurrect the deleted slot.
  Preserve stable indexes and unaffected sibling originals.
- **R5 — Compatibility and resources:** preserve public API shapes where possible,
  original manifests and retained data. Keep CPU, browser/server cache bytes and
  queues bounded and preserve storage-reserve admission. Plan explicit migration,
  historical backfill validation and forward recovery; no automatic live restore.
- **R6 — Privacy and verification:** inspect no actual database record values,
  generated/reference image bytes, captions, archives or protected logs. Use
  source/schema/permitted metadata and synthetic fixtures only. Disposable
  verification trees belong privately under `/var/tmp` and must be removed.

## Acceptance Criteria

- **AC1 (R1):** Synthetic small/large owner histories with a fixed target set
  return identical summaries/order/pages without read-time full-context validation
  of unreturned rows. A large target set also deserializes only returned page
  models. Generated image-byte routes do not deserialize full generation requests.
- **AC2 (R2):** A 4,000-group source-flow review shows first-page preview fetching
  begins after the first metadata batch, while later pages are pending. Capped/
  failed/partial loading cannot silently narrow global batch actions; empty early
  batches cannot falsely declare the set empty. Detail and accepted edits survive.
- **AC3 (R3):** A→B→A reuses eligible cached thumbnails within browser budgets.
  Synthetic server restart/memory eviction reuses valid private sidecars without
  source PNG decode; corrupt/write-failed caches degrade safely and stay bounded.
- **AC4 (R4):** Synthetic owner/session/missing-original/purge/render-race checks
  preserve current 401/404, deletion gates, stable slots and sibling bytes. Purge
  retries remove derivatives even if the PNG was already missing; obsolete browser
  URLs and late reads cannot refill a closed/purged selection.
- **AC5 (R5):** Synthetic migration preserves all existing rows and legacy valid/
  invalid metadata semantics, exact huge ordinals and reruns; failed migration is
  safely retryable. Fresh API/web contracts and resource bounds pass review.
- **AC6 (R6):** Record frozen Python 3.14 pytest/Ruff/lock verification plus
  frontend lint/TypeScript, independent source review and an env-free staged
  build. No frontend/browser automated tests, live private-image probes or paid
  requests; performance claims distinguish work counts from production latency.

## Out of Scope

- Deployment, real-dataset inspection or eager backfill by the assistant.
- Public/CDN/proxy/HTTP disk image caching or browser storage persistence.
- Original-image recompression, automatic neighbor/whole-set PNG prefetch or
  retaining original-image URLs across detail close.
- Additional Uvicorn workers, external cache services, directory-sweep accounting
  redesign and unrelated generation/training/workflow changes.

## Planning Artifacts

`design.md` defines the compatible implementation, migration and rollback;
`implement.md` defines execution/review gates. Research files preserve source
anchors, synthetic evidence and independent review. Curated `implement.jsonl`
and `check.jsonl` carry relevant spec/research context for implementation workers.
The complete scope is approved for implementation. Deployment remains prohibited.

## Follow-up: Future Recipe Snapshot Hit Lookup (Approved)

The operator clarified that existing training sets may be ignored and the data
model may change in the most convenient way. This approves the full-template
alternative in the preceding planning review; proceed with code/local validation
only. No deployment, real-state migration, commit or automatic archive/journal.

### Goal and Evidence

New recipe-generated training sets retain their generation-time template so the
thumbnail review can quickly find every option's image coverage, including zero
hits, and filter corresponding images. Current persistence has draws and recipe
id/name only, and the existing panel lacks catalog search. Counts also include
null-index placeholders and repeated slot values. Source evidence is in
`research/historical-recipe-source.md`, `research/review-draw-statistics.md`,
`research/future-recipe-snapshot-design.md` and
`research/future-recipe-frontend-design.md`.

### Requirements

- **F1 — Frozen source:** capture a full immutable recipe per accepted sampling
  batch/version, keep it once in the durable run definition, and put only its
  snapshot id on each item's recipe reference. Use snapshots without saved-recipe
  lookups. Edited/reappended versions stay distinct; selected entries contribute
  only their referenced snapshots. Full snapshots stay out of job records and
  recurring queue responses. No extra SQL migration is needed.
- **F2 — Durable correctness:** validate unique/resolved snapshot references,
  source recipe identity, and finite per-recipe/aggregate limits. Snapshot content
  participates in idempotent run identity. Continuations copy the exact remaining
  referenced snapshot subset; reruns keep the original reference. Read snapshots
  once on experiment page zero without Python hydrating the run's full item list.
- **F3 — Honest coverage:** report successful retained image hits once per image
  per option/value, including reruns, excluding failed/unfinished placeholders and
  purged slots, and honoring hide-discarded. Inventory includes never-selected
  options from that snapshot. Preserve complete future draw traces so a record
  cap cannot silently undercount. Explain that historical draws do not prove the
  final edited caption still contains the option's tags.
- **F4 — Quick lookup/filter:** show recorded template versions, partitions,
  option labels/tags/ids and slot names/value labels. Search and hit-count ordering
  make options easy to find; zero-hit choices remain visible/filterable. Switching
  template scope clears incompatible conditions; same-partition OR/cross-group
  AND operate within one snapshot. Selected conditions remain removable even when
  hidden by lookup search. Retain normal caption search and multi-selection.
- **F5 — Browsing performance:** preserve progressive metadata publication and
  cache ownership. Statistics remain memoized independently of thumbnail arrivals;
  partial/capped/error states explicitly mark counts incomplete. Bound rendered
  option lists as well as panel scrolling. Existing whole-set-action gates stay.
- **F6 — Privacy and verification:** source/synthetic data only, private disposable
  verification under `/var/tmp`, frozen Python 3.14 offline tests/Ruff/lock, web
  lint/TypeScript, independent source review and env-free locked build. Do not add
  or run frontend/helper/browser automated tests or touch real data/services.

### Acceptance Criteria

- **FAC1 (F1,F2):** synthetic creation/restart/template-change-or-deletion tests
  preserve full snapshot contents; items and jobs carry only compact references.
  Mixed versions sharing option ids stay distinct. Idempotent retry preserves
  identity, changed snapshot conflicts, invalid/oversized references are refused.
- **FAC2 (F2):** synthetic continuation preserves only referenced remaining
  snapshots; reruns retain source identity; foreign owners cannot retrieve them.
  A 4,000-item run's first review page never validates unreturned items, and later
  pages omit snapshot reads/serialization. Ordinary queue responses omit templates.
- **FAC3 (F3):** successful multi-image/rerun coverage, repeated values, hidden
  discarded/purged slots and failure placeholders follow the stated unit. New
  traces beyond the previous 128-record cap remain complete and valid.
- **FAC4 (F4,F5):** source review proves zero-hit inventory, names/tag lookup,
  exact snapshot-aware filtering, incompatible-filter clearing and removable
  selected conditions. Partial counts remain explicit; thumbnail arrival does not
  recompute catalog statistics; large catalogs have bounded mounted options.
- **FAC5 (F6):** relevant synthetic/backend contract tests and final full backend
  suite pass, plus Ruff/lock/web lint-TypeScript and a fresh env-free build.

### Out of Scope and Risk

No retroactive template reconstruction or real-data backfill; older sets may use
existing observed-draw behavior. Counts are historical option image coverage,
not new sampling trial counts or final-caption per-token frequency. No new
provider calls, image processing, original prefetch, HTTP/browser persistence,
external service or deployment. Offset metadata paging retains its existing
concurrent-insert limitation. JSON extraction performs one SQLite field scan on
page zero, not Python whole-run model validation.

Design and execution are appended to `design.md` and `implement.md`. Technical
bounds and the exact API wire shape are fixed there; no product questions remain.
