# Verified per-run retention

## Ownership and completion

Give each newly managed run a private, versioned, atomically updated artifact manifest, separate from the shared library. Bind it to the source type, run ID, permitted roots and exact output stem. Track artifact role, verified byte count and digest, explicit retention, last verified recovery, controller release, final verification and cleanup progress. Serialize updates per run, including explicit import/retention, and use content-addressed publication locking for shared finals. Do not add implicit management to legacy runs or infer ownership from directory contents.

Website training uses `TrainingService._monitor`, `_finish` and the existing library. A separate future external-controller adapter consumes explicit per-run output and completion evidence; no auto-discovery, mass import, change to the active controller or assumption that a website row exists. Require authoritative successful trainer exit, final verification and controller release separately. An accepted submission, idle GPU, lost process or SSH status is insufficient.

## Recovery rotation

Treat trainer outputs and managed recovery copies as different sets. For a completed intermediate save, stage into a new private, run-owned temporary object outside the library and drawing mirror. Confirm the source is complete and unchanged, then independently verify the destination size and SHA-256. Commit the new recovery pointer durably before retiring only its known, superseded managed predecessor. A failure leaves the previous verified pointer and object intact. On restart reconcile owned pending stages without selecting by glob or timestamp. Never rotate trainer files still needed for final verification. A protected import or pinned version is not a disposable recovery object.

## Final publication

Accept only `<output_name>.safetensors` from a successful run. Verify bytes before `LoraLibrary.import_file`, reuse matching library content, and preserve canonical filenames and existing labels on deduplication. Apply existing character/style metadata for new entries. Create or update character presets once, using the canonical name, never for style or temporary weights. Revalidate the actual local object, not just its sidecar.

Use the backend's existing rclone setup only. Prefer a verified Drive training source for cloud-side copy to isolated staging; use the local verified final as source only when no cloud source exists for a managed website job. Publish without overwriting a conflicting object under `gdrive:nai-colab/loras/<sha256>.safetensors`. Reuse only a verified existing object. Require a trustworthy SHA-256 and size for the actual destination; if metadata is insufficient, hash a bounded backend readback stream. MD5, byte count, filename, source hash or a successful CLI exit alone never permits cleanup. Use fixed roots and sanitized outcome codes, not raw rclone output. Never send configuration to the GPU.

## Cleanup and retry

Persist training outcome separately from publication and cleanup progress so a retry cannot relaunch a trainer. Require both verified finals, successful training, controller release and an intact ownership manifest. Produce a candidate preview first and revalidate identity, digest, protection and containment immediately before each deletion. Only delete explicitly recorded run-owned temporaries, never shared hashes, official slices, pinned epochs, datasets, other jobs or unknown paths. Refuse ambiguous ownership, symlinks and changed files. Record completed deletions; missing already-retired candidates are harmless. Retry from the remaining manifest entries. On uncertain verification stop and preserve recovery. Rollback stops new retention actions and preserves manifests and existing good copies.
