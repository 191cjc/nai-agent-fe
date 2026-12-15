# Reversible Dataset Image Mirroring

## Scope / Trigger

Use when changing training-image orientation edits, review metadata, image
presentation, or browser PNG/ZIP export. A horizontal mirror changes one existing
sample's training version. Original pixels remain available for restoration.

## Signatures

- `PUT /api/generations/{job_id}/images/{image_index}/mirror` sets a horizontal
  mirror; `DELETE` on the same path clears it. Both are idempotent, bodyless,
  owner- and Origin-protected mutations returning `204`.
- `GenerationView.mirrored_images: list[int]` is a sorted array of original
  image indexes, default empty. Browser consumers accept an absent field as empty.
- `ExperimentSummary.cover_mirrored: bool = False` describes the selected cover
  job's original image index zero.
- Schema20 adds `mirrored_images`, an owner/job/original-index metadata table
  cascading with generation deletion. Register the migration and readiness probe.
  Mirror flags and online backups contain no image bytes.
- `WorkspaceApi.setImageMirrored(jobId, index, mirrored)` sets an absolute state.
  Shared helpers near `result-images.ts` own mirror lookup and mark projection.
- `sanitizedPng` accepts an optional horizontal-mirror flag defaulting to false.
  Single-image Save and every browser dataset ZIP use this one sanitizer.

## Contracts

- Allow edits only for an owned, succeeded, available training-dataset image,
  including rerun members. Keep the original job/index identity and sample count.
  Validate the final purge check and mark write in one short write transaction;
  neither setting nor clearing a mirror can restore a purged image.
- Batch mark reads for generation pages, and batch cover flags for list pages.
  Do not hydrate unrelated prompts or introduce one lookup per image/cover.
- Retain source PNGs, server thumbnails, manifests, expiry, references, frozen
  generation inputs, captured provider requests, and captions. Mirroring invokes
  no generation or advice. Directional captions remain operator edited; the UI
  explains that a mirror does not update training words automatically.
- Original image/thumbnail routes continue serving original bytes. Apply mirror
  metadata only to the rendered image element in details, grid, relevant resumed
  results/miniatures, and covers. Text, badges, and controls retain their layout.
  Existing original-Blob cache keys/bounds/URL ownership remain valid.
- Show explicit mirror state and restore-original behavior with saving/errors.
  A successful detail write updates the selection-owned review channel even if
  the detail dialog closed. Pending metadata pages cannot overwrite the accepted
  mark. Reject late callbacks after set replacement, logout, reset, or purge.
- Reflect edits in a matching idle retained result without stopping, clearing,
  or modifying an active paid generation. Do not let stale metadata silently
  replace an accepted local mark in a still-open view.
- Browser export reads current owner metadata and applies its per-index mirror
  exactly once. Preserve original canvas dimensions; mirror with width translation
  and X scale `-1` before drawing, then perform existing PNG text/ancillary and
  alpha/RGB stealth-carrier removal. Preserve cancellation and discarded/purged
  filtering. Changes after an export's metadata snapshot affect a later export.
- Include mirror state in Save cancellation and its live ownership predicate:
  changing orientation can invalidate a pending download while leaving the
  original Blob URL unchanged. Never download stale-orientation bytes or fall
  back to an unsanitized original after encoding failure.
- External tools reading original files directly and previously downloaded
  exports keep their original pixels. This feature's edited-byte output contract
  covers the browser Save/ZIP flows. Publish the compatible API before the web;
  older web clients ignore marks and can export the original orientation.

## Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Missing session / missing or wrong mutation Origin | Existing `401` / `403` |
| Missing/foreign job, invalid slot, failed or unavailable source | Safe `404 not_found` |
| Owned non-dataset target | `422 mirror_dataset_required` |
| Durable purge intent, including pending physical cleanup | `409 image_purged` |
| Repeated set or clear | `204`, same absolute state, no duplicate work |
| Legacy image with no mark / missing optional browser field | Original orientation |
| Close details with an accepted write still pending | Update its still-open grid only |
| Navigation/logout/orientation changes during Save | Cancel/suppress stale download |
| Discarded or purged image in ZIP | Existing skip/count behavior |

## Good / Base / Bad Cases

- Good: mirror index one of a three-image job, reopen the set, and export it.
  That sample has reversed horizontal pixels; siblings, captions, dimensions,
  and original storage checksums are preserved. Restore exports the source
  orientation again without generating another image.
- Base: an older API/result without mirror metadata renders/exports unchanged.
- Bad: change only the CSS preview while exporting the original orientation,
  overwrite an original PNG, mirror text/badges, double-mirror export pixels,
  or let an older metadata page erase a just-saved mark.

## Tests Required

Use `apps/api/tests/test_mirrored_images.py` with synthetic fixtures, disposable
SQLite/results, and fake providers only.
Cover set/restore/idempotency, multi-image isolation, stable URL/index/counts,
unchanged source bytes/parameters/captions, owner/Origin checks, ordinary/failed/
missing/purged targets, purge-write serialization, list/detail cover parity,
schema19 upgrade/retry/restart/online backup, cascade, and no extra provider calls.
Review deterministic Python3.14 OpenAPI and the TypeScript consumer together.

Offline `npm test` (`node --test`) unit tests are allowed (no browser E2E
tests; see `frontend/quality-guidelines.md`). Independently source-review progressive review patch replay, matching
retained results, covers/cache reuse, the original-size Canvas transform,
sanitization, all export entry points, Save orientation cancellation, and
selection/session/purge races. Run ESLint/TypeScript and a fresh env-free staged
production build. Operator interaction remains the runtime acceptance step.
All disposable verification directories belong privately under `/var/tmp` and
must be removed. Real-data inspection outside tests follows the tiered privacy policy in `AGENTS.md`.

## Wrong vs Correct

- Wrong: use the original Blob URL alone as the identity of a pending Save,
  allowing it to finish after the operator restores/mirrors the same image.
- Correct: capture and recheck URL, job/index, session/selection, and orientation;
  cancel encoding or suppress the obsolete download when any ownership changes.
- Wrong: reencode originals or clear caches to implement reversible orientation.
- Correct: persist a small mark, reuse immutable original bytes, and apply one
  shared orientation rule to display and sanitized export.
