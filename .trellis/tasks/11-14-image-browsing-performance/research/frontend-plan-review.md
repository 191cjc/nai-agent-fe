# Research: Frontend plan review

- Query: Review progressive metadata, bounded thumbnail URL reuse, bulk scopes
  and protected lifecycle in the proposed design and implementation plan.
- Scope: Internal planning artifacts and affected frontend source only.
- Date: 2026-11-14

## Findings

The plan is technically reviewable. It addresses the confirmed all-metadata-first
dependency, retained-grid behavior, selection safety, complete bulk scopes,
mutation replay, bounded Blob URL ownership and protected session teardown.
There is no newly unresolved operator-owned decision beyond approval of the
complete plan. Original PNG cache retention across detail close is explicitly
deferred, and HTTP no-store/persistent-browser-cache restrictions are preserved.

The following implementation clarifications should be carried into dispatch and
independent review; they do not add feature scope.

### 1. Invalidate the progressive metadata pass before purge begins

`apps/web/src/ReviewGrid.tsx:594–616` currently removes groups before invoking
purge and reloads in finally, but it does not abort the metadata controller.
Previously purge controls were not available until the all-pages pass finished.
The new design permits whole-current-set purge during partial loading.

Invalidate/abort the metadata pass and preview work, clear affected cached URLs
before mutation, and start a fresh metadata epoch after the purge settles,
including failure/uncertain-result paths. Otherwise a page requested before
tombstoning can republish old image availability and refill preview work during
cleanup. This is a new race created by progressive first-page interactivity;
page-worker aborts alone are insufficient.

### 2. Replay grid-owned writes as well as detail events

`ReviewGrid.tsx:261` currently buffers `subscribeReviewChanges` while metadata is
pending. Grid-owned discard toggles (`:459–473`) and accepted caption chunks
(`:569–582`) patch React state directly; they do not enter that detail-event
buffer. With incremental publication, a later raw accumulated page snapshot can
erase these accepted writes unless both mutation sources share the replay/merge
boundary. Publish immutable accumulated snapshots and preserve already accepted
caption/discard/rerun changes until the metadata epoch completes.

### 3. Define capped and partial-error global-action behavior explicitly

The design has loading/complete/capped/partial-error states and gates global
actions on completeness. Make clear that capped and partial-error states are
still incomplete for global search-result selection, all-failed/discarded quick
picks and whole-filter/all-scope caption operations. Page-local or explicitly
selected-item actions can remain usable. Permanent purge still targets the
entire server set and uses a lower-bound count, as already specified. Do not
silently reinterpret a 12000-group prefix as the full current set.

### 4. Handle cache admission when every eligible entry is pinned

The 240-entry/16 MiB cache must not revoke currently displayed URLs or exceed its
budgets if the current page's aggregate compressed previews fill the byte cap.
Treat inability to evict an unpinned entry as non-cache admission and use bounded
page-owned transient URLs, just as for a single oversized preview. Release those
URLs on page change, refresh, purge and selection/session teardown. A finite
60-tile page bounds this transient ownership; it must not leak across pages.

## Related specifications

- `.trellis/spec/frontend/viewer-cache-contract.md`: current metadata gates,
  no-store/no persistence, retained keyed grid, accepted-write replay, detail
  cleanup and operator-only UI interaction verification.
- `.trellis/spec/backend/dataset-review-contract.md`: current-set purge across
  all pages, truthful lower-bound counts, immediate invalidation and late-result
  rejection for purged slots.

## Verification

Trace partial metadata plus purge start/finish/failure, grid-owned discard and
caption writes before later page arrival, capped/partial-error global controls,
all-pinned byte exhaustion, and late responses after refresh/logout/401.
Retain planned ESLint/TypeScript, independent source review and a fresh staged
env-free build; do not add frontend/helper/browser automated tests under the
existing viewer contract.

## Caveats / Not Found

No product-code edits, tests, live requests or private data inspection occurred.
This review is limited to frontend plan completeness; it does not independently
validate the backend schema/backfill or private sidecar storage design.
