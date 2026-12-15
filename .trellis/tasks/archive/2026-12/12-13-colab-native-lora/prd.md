# Native on-demand Colab LoRA loading

## Goal

Make Colab rendering reuse verified GPU files and fetch only missing LoRAs from the native Drive mirror, with specific failure feedback.

## Background

The Anima connection already defers LoRA selection. The current missing-model transfer path can fall back to a slow website upload and hide the original error. Integration depends on the verified target and runtime contract from `12-13-colab-drive-readiness`.

## Requirements

- B1. Keep Hugging Face base models, existing workflow selection and deferred LoRA loading. No full-library or preset-family synchronization on Colab startup.
- B2. On an authorized Colab drawing runtime, read only the requested hash from the native mirror, verify size and SHA-256, and publish atomically to the GPU cache. Serialize identical requests and recheck cache inside the lock.
- B3. Report missing mount, missing mirror object, timeout and invalid contents accurately to the owner. A failed Colab transfer must not invoke GPU rclone, website SFTP or rendering with the wrong weights.
- B4. Preserve approved non-Colab transfer behavior.

## Acceptance Criteria

- [x] B1/B2: Cold and warm startup transfer zero library LoRAs. A synthetic workflow with two requested names, one cached, copies only the missing object. A repeat copies none. Concurrent requests for the same missing digest publish once.
- [x] B2/B3: A missing or lost mount, absent object, replacement runtime, timeout, interrupted copy, wrong size and same-size bad hash never publish partials or trigger fallback. The reason survives scene checks and queued runs; no failed check submits a render.
- [x] B4: Other targets retain their configured Drive-first and SFTP paths, including timeout and missing-object handling.

## Out of scope

No real Drive access, GPU actions, mirror backfills, changes to prompt or graph semantics, or global changes to other hosts.
