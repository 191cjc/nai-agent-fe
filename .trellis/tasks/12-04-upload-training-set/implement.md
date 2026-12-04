# Implementation plan

Read first: `prd.md`, `design.md`, `comfy/training.py` (`ComfyTrainingCreate`, `create`, `_pack`,
`_run`), `comfy/images.py` (store helpers), `comfy/base_uploads.py` (normalisation / store
pattern from the previous task), `TrainingLauncher.tsx`, the training tab in
`ComfyWorkspace.tsx`, `.trellis/spec/backend/lora-training-contract.md`.

Privacy: uploaded training sets are operator training-set content. Never open, extract,
decode, preview or read captions of real sets or of `comfy-training-sets/`; tests build
synthetic zips in memory.

Depends on the upload-base task being merged first (schema number, shared helpers).

## Step 1: processing (backend, pure)

1. `comfy/training_sets.py`: `process_zip(part_path, out_dir, ...) -> result` with the limits
   and rules of design §4.
2. `tests/test_training_sets.py`: happy path (subfolders, JPEG + EXIF, transparent PNG,
   5000×3000 → 4096×2458, multi-line UTF-8 BOM caption), every error code, ignored files,
   zip bomb (high ratio member, too many entries), encrypted member, deterministic output order,
   no metadata in output, temp dir removed on failure.

## Step 2: store, streamed upload, API (backend)

1. Migration + `db.py` registration (schema bump; update the version asserts and the
   downgrade drop lists in tests, as in the previous task).
2. `TrainingSetStore`: streamed upload to disk (size cap, disk reserve, cleanup on abort),
   processing in a worker thread, list/get/rename/delete, startup sweep.
3. Routes; wiring in `app.py`.
4. Tests: upload round trip, oversize while streaming (no row, no files), Content-Length cap,
   owner isolation, set count limit, delete while processing 409, sweep.

## Step 3: training from a set (backend)

1. `ComfyTrainingCreate.training_set_id` + exactly-one validator; `_pack` branch; column on
   `comfy_trainings`; view field.
2. Tests with the fake GPU host: the tar contains the stored PNGs and `trigger, caption`;
   set not ready / other owner / tampered file → errors; existing item-based tests unchanged.
3. openapi, ruff, full backend suite (background, `TMPDIR` under /var/tmp).

## Step 4: frontend

1. API helpers + XHR uploader with progress / cancel (unit-tested with a fake XHR).
2. Shared `TrainingForm`; `TrainingLauncher` uses it unchanged in behaviour.
3. Training tab card, polling, error texts; mobile layout check.
4. `npm test`, lint, typecheck, build (build output under /var/tmp).

## Step 5: spec, wrap-up

Spec + database guidelines + `deploy/nginx-novelai.conf.example`. Commit / deploy only when
asked; the live nginx snippet is changed at deploy time after confirming. A real GPU training run on an
uploaded set is the operator's check.
