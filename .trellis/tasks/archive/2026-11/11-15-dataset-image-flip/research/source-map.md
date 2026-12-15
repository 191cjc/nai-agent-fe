# Source Research

Only source/specs and synthetic test code were read. No private records, images, or dataset exports were accessed.

## Existing Owners

- `apps/api/src/novelai_api/generations.py:499`: `GenerationView` carries original-index review metadata; `GenerationManager.views` at line 1415 batches existing marks; `view` at line 1430 assembles owner detail.
- `apps/api/src/novelai_api/generations.py:823`: reversible discard writes and `is_purged` near line 896 provide transaction/query patterns. Mirror writes additionally enforce training-only ownership and serialize purge checks.
- `apps/api/src/novelai_api/generations.py:560`: summaries expose cover job ID; cover orientation can be projected using metadata only.
- `apps/api/src/novelai_api/app.py:1024`: original PNG route; line 1062 thumbnail route; line 1131 discard mutation. Original bytes and existing derivative caches remain immutable in this design.
- `apps/api/src/novelai_api/db.py`: schema19, ordered explicit migrations and table readiness checks. `migrations/0007_discarded_images.sql` demonstrates owner/job/index mark storage.
- `apps/web/src/saved-results.ts:8`: selection-owned `DatasetReviewChange` union; `toggleDiscard` near line 341 demonstrates explicit mark mutations and navigation guards.
- `apps/web/src/ReviewGrid.tsx:155`: `applyReviewChanges`; near line 256 pending patches survive progressive metadata. Images near line 910 are the only grid elements that should be visually mirrored.
- `apps/web/src/SavedResults.tsx:124`: cover owns a thumbnail Blob; details near line 350 and Save near line 360 need accepted mirror metadata. List metadata avoids extra prompt/image reads for orientation.
- `apps/web/src/App.tsx:324`: main resumed-generation canvas; its Save and miniatures also need metadata when displaying dataset history.
- `apps/web/src/png-export.ts:35`: original-size Canvas sanitizer already strips PNG metadata and alpha/RGB stealth payloads. Add mirror before the existing sanitization, not a second PNG pipeline.
- `apps/web/src/ImageActions.tsx:5`: Save currently keys cancellation by URL/filename; orientation must participate because source Blob URLs remain the same.
- `apps/web/src/dataset-export.ts:195`: all browser dataset ZIP paths share the loop calling `sanitizedPng`; group metadata is re-read at export time, and discarded/purged original indexes are skipped.
- `apps/api/tests/test_discards.py` and `test_caption_overrides.py`: reusable synthetic fixture, auth/Origin, dataset/rerun, and cascade patterns.

## Verification Constraints

The existing workspace/cache/review specs forbid frontend/helper/browser automated tests. Use backend synthetic regressions, independent source review, ESLint/TypeScript, and fresh env-free staged production build. Temporary trees belong under `/var/tmp`. Never inspect real SQLite rows, provider payloads, stored captions, generated/reference images, or dataset ZIPs.
