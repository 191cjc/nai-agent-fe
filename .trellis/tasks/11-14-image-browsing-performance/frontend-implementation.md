# Frontend Implementation Evidence

- Date: 2026-11-14
- Scope: frontend source only; no deployment, live application request, private
  database/media/log inspection, browser automation or frontend/helper tests.

## Changed Files

- `apps/web/src/ReviewGrid.tsx`: progressive metadata publication, finite initial
  member-row bound, completeness-aware controls, accepted-write replay, bounded
  preview reuse and metadata/preview invalidation around refresh and purge.
- `apps/web/src/review-thumbnail-cache.ts`: selection-owned WebP URL LRU with
  240-entry and 16 MiB compressed-byte limits, current-page pinning, expiry,
  explicit eviction/revocation and page-owned transient admission results.
- `apps/web/src/api.ts`: additive optional `ExperimentSummary.member_count` type.
  The backend emits the all-member count, including reruns. Old response absence
  falls back to the finite 12,000-group cap.

## Source Review

- The metadata loop publishes an immutable group array immediately after each
  accepted response and before its next awaited API request. First-page preview
  scheduling therefore no longer waits for the later metadata pages.
- The first response's `member_count` freezes the pass bound; the traversal also
  retains the 12,000-row cap. Rows are kept in server order with original offsets,
  without timestamp filtering. Offset pagination still does not constitute a
  transactional snapshot if concurrent inserts shift earlier ordinals.
- Loading, complete, capped and partial-error states are explicit. Global quick
  picks/search selection and all/filter caption scopes require completeness.
  Page selection and explicit selected-row actions remain available; refreshed
  selections whose rows have not reloaded cannot silently submit only a subset.
- Empty/hidden early pages retain the continuing-load status; they do not claim
  that the complete filtered set is empty. Permanent purge covers the server's
  whole current set and uses a lower-bound confirmation while incomplete.
- Detail events and grid-owned caption/discard writes share a patch boundary.
  Metadata-pass patches are keyed per job/field/index and replayed on every
  batch. Caption chunks patch groups in one pass instead of mapping the complete
  group list once per edited caption. Selection pruning waits for completeness.
- Page/filter changes cancel only old page scheduling and release page transients.
  Current accepted paths/expiry gate memory-cache hits. A→B→A hits skip thumbnail
  API requests; unchanged paths survive discard-driven page changes. Current
  paths are pinned, and oversize/all-pinned cache admission uses page-owned URLs
  rather than over-budget cache entries or revoked visible URLs.
- Refresh/purge abort metadata and preview controllers and revoke both cache and
  transient URLs before mutation. Purge restarts metadata in `finally`; aborted
  pre-purge responses cannot republish. Selection teardown and 401 paths abort
  pending reads, clear URLs and reject late Blob results before URL creation.
- Whole-set counts/categories, selected visibility membership and visible-tile
  glosses are memoized by metadata/filter inputs, not preview completion state.
- Existing HTTP `no-store`, no persistent browser cache, four preview workers,
  60-tile page size, separate original-image cache and detail-close behavior
  remain intact.

## Checks

1. Workspace `npm run lint` passed (ESLint and TypeScript no-emit), with a private
   `/var/tmp/nai-web-lint-*` `TMPDIR` removed on command completion.
2. An explicit-input staged build under private `/var/tmp/nai-web-build-*` passed
   fresh `npm ci --no-audit --no-fund`, `npm run lint` and `npm run build`.
   The clean process environment included only fixed PATH, private temporary/npm
   cache/config paths, HTTPS registry and `NAI_WEB_BASE_PATH=/novelai/`.
   No `.env` files or provider credentials were inherited. Lockfile resolved URLs
   and integrity fields were checked before install. The staged source-file set
   and SHA-256 input parity were checked against all 53 live build input files;
   the staging tree and caches were removed automatically.
3. `git diff --check -- apps/web` passed. No automated frontend/helper/browser
   tests were added or run under the existing viewer contract.

The final staged build was repeated after the last UI copy clarification. Existing
Vite large-main-chunk advice remains; no warning threshold or dependency policy
was weakened. This is static/source verification, not interactive runtime
acceptance or a claim of measured production latency.
