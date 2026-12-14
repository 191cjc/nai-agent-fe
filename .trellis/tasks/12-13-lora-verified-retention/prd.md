# Verified LoRA recovery and final retention

## Goal

Protect new character and style weights against loss without turning every intermediate save into a library release.

## Background

Website training imports final weights locally and supports explicit epoch imports. External controllers use independent completion and storage paths. The current external controller still verifies all intermediate files at the end and must remain untouched.

## Requirements

- C1. Keep only the latest verified recovery backup per new run. Verify a replacement before retiring its predecessor. Preserve working outputs still needed by training or verification and any explicitly retained version. Recovery weights do not promise exact resume.
- C2. After training succeeds, import the exact unnumbered final into the website library and publish it in the Drive drawing mirror. Deduplicate by SHA-256, preserve filenames and labels, and avoid unnecessary website uploads. No automatic epoch imports, mirroring or presets.
- C3. Require controller release and independently verified matching sizes and SHA-256 on both final copies before any run-end cleanup. Only previewed, explicitly owned temporary files are eligible. Retrying publication or cleanup must not retrain.
- C4. Require separate completion evidence for website runs and future external runs. Keep existing explicit retention and import behavior for protected artifacts.

## Acceptance Criteria

- [x] C1: A partial write, corrupt replacement, disconnect, crash or uncertain result leaves the last verified recovery intact. Successful rotation leaves one recovery copy, excluding trainer-owned source files.
- [x] C2: Both character and style synthetic jobs publish the final under its digest, never a numbered substitute. Deduplication does not overwrite existing objects or labels; no duplicate presets on retry.
- [x] C3/C4: Failed training, active verification, stale ownership, a missing copy or a digest mismatch blocks cleanup for either run source. A cleanup-only retry after partial deletion is idempotent, never relaunches training and preserves pinned, shared, other-run and unrelated files.

## Out of scope

No live controller edits, recovery or deletion of current or historical runs, library-wide sweeps, dataset transfers, training launches, or real credential and private data access.
