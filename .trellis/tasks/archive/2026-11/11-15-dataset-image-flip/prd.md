# Dataset Image Mirroring

## Goal

Let the operator correct the orientation of specific saved training images with a reversible horizontal mirror, without increasing the number of training samples.

## Background and Confirmed Decisions

- The operator requested image mirroring/basic corrections and approved task creation on 2026-11-15.
- The operator selected replacement of the existing image's training version with the original retained for restoration, rather than adding a second training sample.
- Saved datasets already offer a thumbnail grid, explicit image details, caption editing, and browser PNG/ZIP export. Original image indexes remain stable across discard and purge.
- The operator approved the final scope and authorized implementation with “开始”: horizontal mirror and restore on one retained dataset image at a time.

## Requirements

- R1: Image details expose a horizontal-mirror action and an explicit restore-original action/state. Restrict edits to owned, succeeded, retained images in training datasets, including reruns.
- R2: Accepted edits persist across reopening and restart. Mirroring never overwrites original image bytes, adds a generation/sample, or changes an image's identity, dimensions, expiry, frozen generation settings, or caption.
- R3: Dataset grid previews, full-image details, relevant result displays, and dataset covers show the accepted orientation. Reused cached original bytes must display the current edit state.
- R4: Single-image Save and all existing browser training ZIP exports apply the accepted orientation exactly once, preserve dimensions, and retain existing PNG metadata sanitization and discard/purge filtering.
- R5: Show a concise hint that mirroring does not change training captions; directional tags can be edited with the existing caption editor. No automatic caption rewriting.
- R6: Writes remain owner- and Origin-protected, idempotent, and isolated from purge/restore races. Closing details, changing images/sets, logout, or late metadata responses cannot apply edits to a different image or resurrect purged images.
- R7: Editing invokes no paid generation/advice. Verification uses source inspection and synthetic fixtures/disposable databases only; no actual database records, generated/reference images, captions, or exported datasets are inspected. Temporary verification directories belong under `/var/tmp` and are removed afterwards.

## Acceptance Criteria

- AC1 (R1, R2): Mirroring one retained image leaves siblings/sample counts unchanged; restore returns its original orientation; both states survive reopen/restart.
- AC2 (R3): After an accepted edit, returning to the mounted review grid reflects it, including with cached preview bytes and metadata pages still loading.
- AC3 (R4): Save, single-set ZIP, merged-set ZIP, and selected-history ZIP use the current orientation and original dimensions with existing metadata removal.
- AC4 (R2, R5): Captions and generation parameters are unchanged; the UI explains manual directional-caption review.
- AC5 (R6, R7): Synthetic backend tests cover owner/Origin checks, invalid/foreign/non-dataset/failed/purged targets, repeat writes, migration/restart/backup, cascade, and no provider calls. Source review covers presentation/export and asynchronous lifecycle behavior.
- AC6: Backend regression suite, Ruff, lock checks, frontend ESLint/TypeScript, and a fresh environment-free staged production build pass. Interactive frontend acceptance remains with the operator under the existing no-browser-test contract.

## Out of Scope

- Vertical flips, rotation, crop, resize, color adjustment, random augmentation, selected-image batch edits, or mirrored duplicate samples.
- Automatic directional tag rewriting, changed reference images, or changes to generation/provider requests.
- Rewriting original stored PNGs, original-byte image routes, private server files, backups, or previously downloaded exports. Standalone external tools that read original storage directly are outside the browser-export contract.
- Deployment and any inspection of real private content.
