# Training-set Change Requests (Dataset Review Requests)

## Scope / Trigger

Use when changing the import, listing or decision routes for scorer/tagger change
requests, the per-image training-word edits they produce, or the browser caption
builders that apply those edits. An offline program (WD14 tagger, CCIP, aesthetic
scorer, head detector on the GPU host) proposes changes; nothing changes a training
set until the owner accepts an item on the 「训练集修改请求」 page.

Privacy follows the tiered policy in `AGENTS.md` (updated 2026-12-15): requests/items
confirmed to belong to a **character** training set may be inspected (excluding
`dataset_review_requests.tag_filter_json`, which is always RED along with
`review_tag_filters.patterns_json`). For **style** training sets or unverified-origin
requests, request contents (`title`, `thresholds_json`, `score_keys_json`, `tags_json`,
`applied_tags_json`, `reason`, `scores_json`) remain RED — only `id`, `status`,
`action`, and `COUNT(*)` may be queried. Develop and verify with synthetic data only.

## Signatures

- `POST /api/dataset-review-requests` (201, `ReviewRequestSummary`) imports one
  version-1 JSON document:
  `{version: 1, title, source?, thresholds?: {name: number}, items: [{job_id, image_index,
  action, tags?, scores?, reason?}]}`.
- `GET /api/dataset-review-requests?limit=1..100&offset=` → `{items, next_offset}`, newest first.
- `GET /api/dataset-review-requests/{id}` → summary: counts per status, `action_counts`,
  `thresholds`, `score_keys` (sorted union of item score names, first 100), `tag_filter`
  (this request's filter patterns).
- `DELETE /api/dataset-review-requests/{id}` → 204; `409 request_has_accepted` while any
  item is accepted (deleting would otherwise orphan applied effects).
- `GET /api/dataset-review-requests/{id}/items?action=&status=&sort=item|score_asc|score_desc&score_key=&limit=1..200&offset=`
  → `{items: ReviewItem[], total, next_offset}`. Items carry `image_url` (existing original
  route; append `/thumbnail` for previews), `experiment_id`, `ordinal` and the image's
  current `discarded` / `mirrored` / `purged` state (batched reads, never per item), and
  `applied_tags` (accepted tag items: the tags actually applied; otherwise `null`).
- `POST /api/dataset-review-requests/{id}/decisions`
  `{decision: accept|reject|undo, item_nos: int[1..1000] | filter: {action?, status?}}`
  (exactly one target) → `{accepted, rejected, reset, unchanged, failed, filtered_tags,
  fully_filtered, failures[≤100], items}`; `items` lists the resulting state of each named
  item (item_nos mode only). `filtered_tags` counts tags dropped by the tag filter across the
  items this call accepted; `fully_filtered` counts accepted items whose every tag was dropped.
- `GET /api/dataset-review-tag-filter` → `TagFilter {patterns: string[], updated_at: int|null}`
  (the owner's global list; `[]`/`null` before the first save).
- `PUT /api/dataset-review-tag-filter` `{patterns: string[]}` → `TagFilter` (replaces the list).
- `PUT /api/dataset-review-requests/{id}/tag-filter` `{patterns: string[]}` → `ReviewRequestSummary`
  (replaces the request's own list; safe 404 for foreign/unknown ids).
- Pure matcher: `novelai_api/tag_filter.py` (`clean_patterns`, `compile_filter`) and
  `apps/web/src/tag-filter.ts` (`cleanPatterns`, `compileTagFilter`, `splitPatternText`),
  both tested against `apps/web/src/test-fixtures/tag-filter-cases.json`.
- `GenerationView.caption_tag_edits: {index: {add: string[], remove: string[]}}`, default `{}`,
  batched in `GenerationManager.views()` via `JobStore.caption_tag_edits`.
- Browser review UI must work without hover (iPad shows the desktop layout): tile tag lists expand on tap
  (`TagChips`, every tag with its Chinese gloss from the shared `prompt-zh` dictionary via
  `review-tag-gloss.ts`, loaded lazily), and the image viewer shows the full tags, reason, scores and the
  item actions with previous/next navigation. Never put information only in `title` tooltips.
- Browser: `applyCaptionTagEdit(protected, content, edit)` and `imageTagEdit(job, index)` in
  `caption-tag-edits.ts`; `datasetCaption(..., override, edit)` in `dataset-caption.ts`
  (re-exported by `dataset-export.ts`). Both modules are pure and tested by `node --test`.

## Schema 28 (`0028_dataset_review_requests.sql`)

- `dataset_review_requests(id PK, user_id, title, source, thresholds_json, score_keys_json, created_at)`.
- `dataset_review_items(request_id → CASCADE, item_no ≥1, user_id, job_id → generation_jobs
  CASCADE, image_index 0..7, action, tags_json, scores_json, reason, status
  pending|accepted|rejected, decided_at, decided_seq, applied, PK(request_id, item_no))`.
  `decided_seq` is a per-owner acceptance order; `applied` marks that this item's
  acceptance created the discard/mirror mark.
- `image_caption_tags(user_id, job_id → CASCADE, image_index, add_json, remove_json,
  updated_at, PK(user_id, job_id, image_index))`.
- Registered in `Database.migrate`; `check_ready` probes all three tables (including
  `score_keys_json`, `decided_seq`, `applied`, `add_json`, `remove_json`). Tests that
  simulate an older schema must drop the three tables before lowering `user_version`.

## Schema 29 (`0029_review_tag_filters.sql`)

- `review_tag_filters(user_id PK → users, patterns_json, updated_at)`: the global list.
- `dataset_review_requests.tag_filter_json TEXT NOT NULL DEFAULT '[]'`: per-request additions.
- `dataset_review_items.applied_tags_json TEXT` (nullable): tags an accepted tag item applied.
  The migration backfills `applied_tags_json = tags_json` for already accepted tag items (no
  filter existed), so rebuilt edits are unchanged by the upgrade.
- Registered in `Database.migrate`; `check_ready` also probes `review_tag_filters.patterns_json`,
  `tag_filter_json` and `applied_tags_json`. Tests that simulate an older schema must drop
  `review_tag_filters` with the three schema-28 tables before lowering `user_version`.
- `deploy/redeploy.py` accepts live schemas 3..29 (no busy-status table added).

## Tag Filter

- Effective filter for a decision = owner's global list ∪ the request's list, read inside the
  decision transaction. It applies only when an `add_tags` / `remove_tags` item is accepted.
- Matching: whole tag, case-insensitive, `_` treated as a space and whitespace collapsed on
  both sides; `*` matches any run of characters (including none). `?`, `[` and every other
  character are literal (no regex/glob classes). `* hair` matches `white hair`, `long_hair`,
  not `hair flower` or `hair`; `*horn*` matches `horn`, `horns`, `blue horns`.
- Pattern validation (both routes): trimmed, whitespace-collapsed, no commas (`,` / `，`) or
  control characters, ≤100 characters, at least one character besides `*`/spaces/`_` (a
  `*`-only pattern would filter every tag), deduplicated by comparison form keeping the first
  spelling, ≤500 after deduplication (≤2000 raw entries). Errors return
  `422 tag_filter_invalid` with the first problem's `message` and 1-based `pattern_no`
  (`null` for list-level problems such as too many patterns).
- Accept stores `applied_tags_json` = item tags minus filtered tags (order kept). If every tag
  is filtered, the item is still accepted with `applied_tags = []` and changes nothing.
  `image_caption_tags` is rebuilt from the *applied* tags of accepted items in `decided_seq`
  order (later wins). Undo and reject set `applied_tags_json` back to NULL and rebuild.
- Changing either list never changes already accepted items or their edits; to re-apply a
  filter, undo the item and accept it again.
- Page (「训练集修改请求」): a collapsible 「训练词过滤」 panel edits the global list and the
  selected request's list (one pattern per line, commas also split; validated in the browser
  with the shared module before saving). Tag tiles strike through tags the saved effective
  filter would drop (pending/rejected) or that were dropped (accepted, from `applied_tags`).
  The 「接受当前筛选下全部」 confirmation states the filter rule counts; decision messages
  report `filtered_tags` / `fully_filtered`.

- Import validation is all-or-nothing. Structural problems return
  `422 review_request_invalid` with the first problem's location and
  `items: [{item_no, reason: "invalid"}]`; target problems return
  `422 invalid_review_items` with `items: [{item_no, reason}]` (≤100) and `invalid_count`.
  Reasons: `not_found` (missing, foreign, unfinished or out-of-range — indistinguishable,
  no data about other owners), `not_dataset` (owned image outside a training set),
  `duplicate` (same job/index/action repeated). `item_no` is the 1-based position.
- Bounds: ≤20000 items; tag actions need 1..64 tags (trimmed, whitespace-collapsed,
  no commas/control characters, ≤100 chars, deduplicated); other actions carry no tags;
  `scores` ≤32 finite numbers, `thresholds` ≤64; `reason` ≤64 chars; title ≤200, source ≤200.
- Targets are checked and the request inserted in one write transaction.
- Accept: discard → `discarded_images` row; mirror → `mirrored_images` row (export applies
  it); add/remove tags → `image_caption_tags` is rebuilt from the applied tags of the image's
  accepted tag items in `decided_seq` order, so a later acceptance of the same tag wins and
  add/remove stay disjoint. Reject never changes the training set.
- Undo returns an item to pending; reject of an accepted item reverts it too. A discard or
  mirror mark is removed only if this item created it (`applied`) and no other accepted
  item for the same image/action still wants it (ownership transfers to that item).
  A mark that existed before acceptance (manual review) is never removed by undo.
- Durable purge intent (including pending physical cleanup) makes accepting any action,
  and reverting a created discard/mirror mark, fail per item with `image_purged`. Other
  items in the batch continue; failed items keep their status.
- Every decision call runs in one `BEGIN IMMEDIATE` transaction, serialized with discard
  restore, mirror writes and `begin_discarded_cleanup`. Decisions invoke no generation.
- Discarding while reviewing: the page's 「弃置图片」/「恢复图片」 buttons (tag item tiles and
  the selection bar) call the existing manual routes
  `PUT/DELETE /api/generations/{job_id}/images/{index}/discard`. Such marks are ordinary
  manual marks (no item owns them), so undo/reject of any request item never removes them.
  Restoring a purged image returns the existing `409 image_purged`.
- Deleting a generation job cascades its items and per-image edits; deleting a request
  with no accepted items leaves the training set unchanged.
- Browser captions: group caption (override or derived), then the image's edit. Content
  tags exactly matching a removed tag are dropped; added tags not yet present are
  appended. The trigger, shared prefix and character style lead can never be removed.
  Zip export and server training items (`trainingItems`) build captions per image.

## Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Missing session / mutation without Origin | 401 / 403 |
| Foreign or unknown request id | Safe 404 `not_found` on every route |
| Malformed JSON shape, NaN/Infinity score, >20000 items | 422 `review_request_invalid`, nothing stored |
| Foreign/missing/failed/out-of-range target | 422 `invalid_review_items`, reason `not_found` |
| Owned non-dataset target / repeated target | reason `not_dataset` / `duplicate` |
| Both or neither of `item_nos` / `filter` | 422 |
| Accept on purged image | per-item `image_purged`, status unchanged |
| Unknown `item_no` in item_nos | per-item `not_found` |
| Delete request with accepted items | 409 `request_has_accepted` |
| Tag filter pattern `*`, comma, control char, >100 chars, >500 patterns | 422 `tag_filter_invalid` (+`pattern_no`) |
| Foreign/unknown request on `PUT …/{id}/tag-filter` | Safe 404 `not_found` |
| Accepted tag item whose tags are all filtered | accepted, `applied_tags: []`, `fully_filtered` +1 |

## Tests Required

`apps/api/tests/test_dataset_review_requests.py` (synthetic data, fake providers): import
validation, owner isolation, accept/reject/undo per action, later-wins tag replay,
pre-existing manual marks, cross-request mark ownership, purged failures, filter batch
counts, paging/filter/score sort, delete/cascade, schema27→28 preservation and readiness
probes; tag filters: shared matcher/validation cases, route validation and owner isolation,
accept with global ∪ request filter, all-filtered items, later-wins replay of applied tags,
undo/reject clearing applied tags, later filter changes not altering accepted items, manual
discard from tag tiles surviving undo, schema28→29 backfill and readiness probes.
`apps/web/src/caption-tag-edits.test.ts` covers caption application and
`apps/web/src/tag-filter.test.ts` the browser matcher. Review the OpenAPI snapshot and
`apps/web/src/api.ts` together.

## Wrong vs Correct

- Wrong: write accepted tag edits into `caption_overrides` (group-wide) or let a removal
  drop the trigger word.
- Correct: keep per-image edits in `image_caption_tags` and apply them after the group
  caption with the lead protected.
- Wrong: undo by deleting the discard mark unconditionally, restoring an image the owner
  discarded by hand before the request.
- Correct: track whether the acceptance created the mark and transfer that ownership.
- Wrong: rebuild caption edits from `tags_json` or re-filter accepted items when a filter
  changes (operator decisions already made would silently change).
- Correct: freeze the filtered result in `applied_tags_json` at accept time and rebuild from it.
