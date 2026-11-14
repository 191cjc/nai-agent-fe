# Research: Frontend image loading at bulk scale

- Query: Identify frontend costs that delay thumbnail first paint, repeated page
  browsing and single-image display, and recommend bounded optimizations.
- Scope: Internal source, contracts and package scripts only.
- Date: 2026-11-14

## Findings

### 1. The grid waits for every metadata page before fetching its first thumbnail

- `apps/web/src/ReviewGrid.tsx:12` uses 60 visible tiles, 100 groups per metadata
  request, a maximum of 12000 loaded groups, and four preview workers.
- `apps/web/src/ReviewGrid.tsx:283` resets groups to null; lines 288–299 serially
  fetch all metadata pages and call `setGroups` only after the loop finishes.
  A 4000-group set therefore adds 40 serial metadata round trips before any
  thumbnail effect can start; a full 12000-group view adds 120. This count is
  source-derived, not a measured latency. Discards do not reduce metadata reads.
- Entry first calls `SavedResultsStore.loadGroup(0, 0, true)` to discover accepted
  dataset metadata (`apps/web/src/saved-results.ts:176`), adding a one-group detail
  request before the grid's separate metadata pass.
- Each metadata request returns full `GenerationView` records including request
  parameters and nullable provider request, rather than a small image manifest
  (`apps/web/src/api.ts:169`, `:180`, `:628`). Actual payload sizes were not read.

This is the strongest frontend scaling issue: the first useful image is coupled
to the size of the entire set. Existing image pagination does not fix it.

### 2. Current image bounds are already useful; `loading=lazy` is not network gating

- The grid renders only 60 tiles and fetches only their thumbnail paths through
  four queue workers, with at most three `thumbnail_busy` retries using 0.8/1.6/2.4
  second waits (`apps/web/src/ReviewGrid.tsx:361`, `:421`). The UI is not mounting
  thousands of original images at once.
- The `<img loading="lazy">` at `apps/web/src/ReviewGrid.tsx:786` receives a Blob
  URL after `api.thumbnail` has already downloaded its bytes. It does not defer
  those 60 API requests to intersection with the viewport.
- Each successful thumbnail causes one React state update (`:436`). Several
  whole-set calculations run again on every render: discarded/cleanup/pending/
  failed counts (`:364`), category counts (`:626`), and selected visibility
  (`:390`). `selectedTiles.filter(tile => visible.includes(tile))` can cost
  O(selected × visible), up to quadratic in a widely selected set.
- Core tile filtering, search text and draw indexes already use `useMemo`
  (`:315–345`), so avoid treating every derived value as unoptimized.

### 3. Revisiting grid pages downloads thumbnails again

- Every change to visible thumbnail keys clears preview state, aborts the old
  workers and revokes all their Blob URLs (`apps/web/src/ReviewGrid.tsx:422–457`).
  Returning from page A to B to A reissues all A thumbnail requests, including
  successful prior requests.
- `WorkspaceApi.thumbnail` uses authenticated `cache: 'no-store'`
  (`apps/web/src/api.ts:924–938`); the HTTP layer cannot mask this behavior.
- A discard with hide-discarded enabled changes visible paths and invalidates
  the whole page effect, causing requests for even unchanged remaining tiles.
- The keyed grid remains mounted while its detail dialog opens and closes
  (`apps/web/src/SavedResults.tsx:462–470`); opening a detail does not itself lose
  grid previews. This recent retained-grid behavior is correct and must survive.

### 4. Single-image cache reuse exists, but metadata is always on the critical path

- Navigation revalidates one group via `api.experiment(id, offset, 1)` before
  checking the full PNG LRU (`apps/web/src/saved-results.ts:504–551`, `:563–584`).
  Even a valid image cache hit waits for that JSON endpoint and any expensive
  server summary/query work behind it. Same-group multi-image steps also reread
  this metadata (`:443–452`). Current metadata revalidation is intentional.
- Default full-image cache: 32 entries AND 64 MiB of compressed Blob bytes;
  explicit preload raises this selection to 256 entries AND 256 MiB
  (`apps/web/src/saved-results.ts:34–38`, `:218–223`). LRU, expiry and oversized
  display ownership are already implemented (`:596–684`).
- `showGrid()` calls `clearViewerImages()` (`:463–466`), which aborts viewer and
  preload work and revokes the entire full-image cache (`:687–706`). Opening A,
  closing its detail to the retained grid and opening A again downloads its PNG
  again. This behavior matches the existing detail cleanup contract; changing it
  is a deliberate lifecycle/spec change, not a simple bug fix.
- Metadata and image requests both use no-store (`apps/web/src/api.ts:557`,
  `:946`). Cached metadata is not a permitted shortcut under the existing spec.
- Original-image `fetch` is followed by `response.blob()` before URL creation
  (`apps/web/src/api.ts:941–954`, `saved-results.ts:578–587`). There is no
  progressive/proxy streaming image display in the current browser path.

### 5. Whole-experiment PNG preload is explicit and bounded

- `preloadImages` is only triggered by the user's button, stays unavailable in
  grid mode, freezes the initial group count, reads 20-group metadata pages,
  then downloads PNGs sequentially (`apps/web/src/saved-results.ts:226–303`).
  It stops at the selection's count/byte capacity without background eviction.
- It does not automatically download an entire training set on entry. Do not
  blame default whole-set original prefetch for this slowdown.
- Foreground and explicit preload may overlap one path's byte request and then
  deduplicate only at cache admission (`:280–284`, `:584`). In-flight request
  coalescing could save this overlap, but requires independently owned abort
  semantics and is secondary to metadata/storage costs.

### 6. Cover and reference thumbnails add independent concurrent work

- Saved lists contain 20 experiments per page (`saved-results.ts:117`). Each
  mounted dataset cover starts its own thumbnail request immediately, without a
  shared concurrency gate or intersection observation
  (`apps/web/src/SavedResults.tsx:83–85`, `:124–157`). A dataset-heavy page can
  launch 20 cover requests, outside the grid's four-worker bound.
- Per-detail reference thumbs independently load on mount and revoke on unmount
  (`apps/web/src/ReferencePreview.tsx:7–34`); up to the accepted reference count
  compete with original loading. Their full originals load only when opened
  (`:52–84`). Reference-thumb reuse is a possible follow-up, not needed to fix
  the grid's first-paint dependency.

## Recommended sequence

1. **Make first paint depend on one metadata page.** Publish the first accepted
   metadata batch so its thumbnails start immediately; continue bounded metadata
   loading in the background. Preserve stable server offsets when filtering
   hides early records, including all-discarded/failed first batches. Freeze an
   initial bound for a growing run. Keep the existing 12000 cap explicit.
   Progressive metadata needs a truthful completeness state: defer global
   search-result selection, all-failed/discarded quick picks and bulk caption
   scope until complete, or explicitly describe partial scope. Keep permanent
   purge server-wide; its confirmation count must be a lower bound while
   incomplete. Do not prune retained selection against a partial refreshed page.
   Replay accepted detail writes over every newly published batch so older
   responses cannot undo accepted captions/discards/reruns.
2. **Remove preview-driven whole-set CPU work.** Memoize counts/category totals
   by groups/tiles; use a memoized visible-key Set for selected visibility;
   compute translated labels on data change rather than each preview arrival.
   Keep individual tile state small. No need to add a virtualized list because
   only 60 tiles are currently rendered.
3. **Retain a bounded selection-owned thumbnail LRU.** For example, cap both
   entries and WebP Blob bytes, pin currently displayed URLs, and reuse unchanged
   paths across page/filter changes. Abort page request scheduling separately
   from cache ownership; selection teardown, refresh, purge, expiry and session
   cleanup invalidate the correct entries. A failed/aborted read is not cached.
   This requires updating the spec's current page-change-revocation rule.
   Keep HTTP no-store and no Web Storage/IndexedDB/service-worker persistence.
4. **Optimize the metadata endpoint before relaxing original-image caching.**
   Current detail navigation already has PNG reuse when its modal remains open.
   Keep fresh metadata checks but make one-group lookup and summary work bounded
   on the server. If API work remains expensive, a compact review metadata
   endpoint and direct job-based revalidation may help, but must preserve global
   search/draw/caption editing and safe owner checks; do not simply discard fields
   needed by these features. The parent session owns backend analysis.
5. **Secondary scheduling work.** Bound/observe cover requests and prioritize
   the explicit original-image action over background thumbnail/preload work.
   Increasing preview worker counts alone risks shifting the bottleneck to the
   server's two thumbnail render slots. Retaining original PNGs across modal
   close or adding foreground/preload request coalescing are optional follow-ups
   with explicit lifecycle acceptance, not necessary prerequisites.

## Related contracts and compatibility

- `.trellis/spec/frontend/viewer-cache-contract.md:14` requires HTTP no-store,
  no persistent browser image cache; `:22–38` requires current metadata, expiry,
  no default neighbor/whole-experiment prefetch and session teardown.
- The same contract `:167–175` documents all-metadata-first and page-local
  thumbnail URLs; `:183–215` requires retained keyed grid, mutation replay and
  separate detail-image cleanup. Revise only the intentional changed clauses.
- `.trellis/spec/backend/dataset-review-contract.md:35` requires dataset entry
  without a full PNG. Lines 43–48 require whole-current-set purge even when
  metadata is limited, with lower-bound count wording. Lines 54–76 govern
  immediate preview/full-image invalidation, deleted slots and affected caches.
- `.trellis/spec/frontend/workspace-contract.md:55` preserves development and
  production same-origin base paths; `:59–66` requires private session cleanup;
  `:120–132` keeps saved-view state independent of paid generation work.

## Verification recommendations

- No frontend/helper/browser automated tests should be added or run: the current
  viewer contract explicitly requires ESLint/TypeScript, independent source
  review, and a fresh env-free locked production build instead
  (`viewer-cache-contract.md:115–123`, `:152–159`, `:235–238`).
- `apps/web/package.json` exposes `npm run lint` (ESLint + TypeScript) and
  `npm run build` (TypeScript + Vite); no frontend tests exist in this package.
  Prepare any disposable locked build tree privately under `/var/tmp`, exclude
  .env files, set `TMPDIR`, use `/novelai/` as the production base and clean up.
- Independent source traces should cover first-page render while later pages
  remain pending/fail, early pages with all hidden/purged records, full-set
  selection and bulk controls before metadata completeness, mutation replay,
  growing run bounds, A→B→A thumbnail reuse, count+byte eviction, pinned URLs,
  purge during reads, explicit refresh, detail navigation/close, replacement of
  the same set, logout/401 and late promise rejection.
- Synthetic backend fixtures can verify any compact metadata/pagination API,
  owner boundaries and purge/cache invalidation without accessing real data.
  Measure request counts and processing costs with synthetic small/4000/12000
  sets; do not claim a production speedup until operator acceptance.

## Caveats / Not Found

- This research observed code paths only. No live requests, database record
  values, private image bytes, protected logs or browser previews were accessed.
- No synthetic performance benchmark was run in this planning-only research;
  all latency attribution remains a hypothesis beyond the proven request/work
  counts. Server I/O contention, CPU/network limits and production configuration
  are outside this frontend-only ownership.
- No external library lookup was needed. Existing React 19 hooks, MobX and the
  existing API client suffice for the proposed frontend changes.
