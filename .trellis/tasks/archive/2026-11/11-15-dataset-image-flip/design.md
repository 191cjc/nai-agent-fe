# Reversible Dataset Mirroring Design

## Boundaries and Storage

Store only owner/job/original-index horizontal-mirror marks in an additive schema-20 table, using the established discarded-image table and short write-transaction patterns. Original PNGs, thumbnails, manifests, signed upstream links, provider snapshots, and run definitions stay immutable. The browser renders original pixels according to the accepted mark and applies the same transform when exporting.

This avoids rewriting private originals or invalidating every image-byte cache. It also avoids image decoding in the mutation handler. A mirror is a training-version edit; original-byte image/reference routes keep their documented meaning. The existing Pillow dependency is not needed for the edit itself.

## API Contract

- Add `GenerationView.mirrored_images: list[int]`, sorted and default empty. Batch lookup marks alongside existing discard/caption/purge metadata in `GenerationManager.views`; single detail uses the same store projection.
- Add owner- and Origin-protected idempotent `PUT`/`DELETE /api/generations/{job_id}/images/{image_index}/mirror` returning 204 to set/clear the horizontal mirror. Missing/foreign/invalid slots return safe 404, owned non-dataset targets return a documented 422, purge intent returns 409 `image_purged`, and missing/failed source images cannot be marked.
- Validate dataset ownership and original-index eligibility. Serialize final purge-intent check with mark writes in `Database.connect(write=True)`. Never restore a purged slot by clearing an edit.
- Add a backward-compatible `ExperimentSummary.cover_mirrored` flag, default false, with owner-scoped batched metadata lookup for selected cover job/index zero; no per-cover prompt hydration or unbounded history materialization.
- Explicit migration/readiness registration and deterministic Python-3.14 OpenAPI update are required. Do not migrate an operator database during development.

## Browser State and Rendering

- Share image-mirror lookup near `result-images.ts`; old APIs lacking the optional field behave as unedited.
- Extend `SavedResultsStore` with mirror state, busy/error handling, and an explicit set/clear action. Capture selection, job, original image index and ownership epoch. Publish successful writes to the selection-owned review-change channel even if image details closed; protect current-detail writes and errors against navigation/reset.
- Extend the review-change union and the grid's patch owner so edits arriving while metadata pages load survive page replacement. Mirror only the image element using a shared class/transform; badges, text, controls, and navigation stay untransformed. Original Blob-cache ownership, keys, budgets, expiry and URL revocation remain valid.
- Pass cover orientation with existing list metadata. Refresh cover metadata after accepted edits without resetting the dataset/filter context or submitting work.
- Apply metadata to relevant resumed dataset displays as well, including the main generation canvas/miniatures when viewing a dataset history job. Reconcile matching idle retained-result metadata through the existing AppStore callback boundary if needed; never clear/stop a busy paid job.
- Image details show a pressed/current mirror state, restore-original action, saving/error feedback, and the manual directional-caption hint. Only eligible dataset images offer editing.

## Export Data Flow

Existing flows are `fresh job metadata -> api.image(original path) -> sanitizedPng -> Save/ZIP`. Extend `sanitizedPng` with a default-false horizontal-mirror option. At original image dimensions, translate by canvas width and scale X by -1 before drawing exactly once, then retain all existing alpha/RGB stealth-bit and ancillary metadata removal.

`ImageSaveButton` captures orientation alongside URL/filename. Orientation changes must cancel or invalidate a pending encode/download even though the original Blob URL is unchanged. Its live ownership predicate includes the edit state. All dataset ZIP paths share `buildDatasetZip`, which passes each fresh job/index mark to the same sanitizer. An export is based on its accepted metadata pass, as with existing caption/discard export behavior; edits made after that snapshot affect a subsequent export.

## Compatibility, Tradeoffs, and Rollback

No dependencies or image-file format changes. Existing consumers default missing edit metadata to false. The updated API must be available before the web uses mirror mutations. Keep the schema-compatible API after migration; rollback the web only with awareness that older clients ignore mirror marks and can export original orientations. Do not downgrade the schema or delete edit marks as a rollback step.

Captions remain operator-owned and unchanged, including directional labels. Existing standalone external file readers see originals and would need their own future integration to honor mirror marks. Already-downloaded ZIPs do not change. Deployment is not part of this task.

## Verification and Privacy

Backend tests use fake providers, synthetic records, and synthetic image fixtures only. Prove original bytes/checksums and sibling identities are unchanged, durable marks are preserved, and no additional provider call occurs. Use synthetic schema19 upgrade/retry/restart/online-backup cases. Frontend verification is source review plus lint/type-check and an environment-free staged build; no frontend/helper/browser automated tests or private-image probes under existing contracts.
