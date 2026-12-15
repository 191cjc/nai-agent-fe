# Review request tag filter and discard while reviewing

## Goal

Global + per-request tag filter (exact/`*` wildcard) applied when accepting tag items of
training-set change requests, with the applied tags stored per item; discard/restore images
from tag item tiles through the existing manual discard API.

## Requirements (operator decisions, final)

- Filter scope: per-owner global list (setting) ∪ per-request list, used when accepting
  `add_tags` / `remove_tags` items.
- Matching: whole tag, case-insensitive, whitespace collapsed, `_` = space on both sides;
  `*` matches any run (including empty); `?` and `[` are literal. Same matcher in Python and
  TypeScript, tested against the same cases.
- Accept stores `applied_tags` (item tags minus filtered); `image_caption_tags` is rebuilt from
  applied tags in `decided_seq` order. All-filtered items are accepted and change nothing.
  Undo/reject clear applied tags. Later filter changes never alter accepted items. Decision
  results report `filtered_tags`.
- Validation: patterns trimmed, whitespace-collapsed, no commas/control chars, ≤100 chars,
  deduplicated, ≤500 per list, `*`-only patterns rejected.
- API: get/put global filter, put request filter (owner-only, safe 404), summary has filter,
  items have `applied_tags`.
- Schema 29 migration, readiness probes, 28→29 upgrade test, deploy accepted schemas.
- UI: filter editors, struck-through filtered tags, applied tags on accepted items, batch accept
  confirmation mentions the filter; 弃置图片/恢复图片 on tag tiles + batch, via
  `PUT/DELETE /api/generations/{job}/images/{i}/discard`.

## Acceptance Criteria

- [ ] Backend tests in `apps/api/tests/test_dataset_review_requests.py` cover the above.
- [ ] `tag-filter.test.ts` shares the matcher cases with the Python tests.
- [ ] Full API suite, ruff, web tests, lint and build pass (except the known snapshot wording).
- [ ] Spec `dataset-review-request-contract.md`, OpenAPI snapshot and `api.ts` updated together.
