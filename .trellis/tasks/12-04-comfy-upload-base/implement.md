# Implementation plan

Read first: `prd.md`, `design.md`, `comfy/images.py`, `reference_images.py` (raw-body upload
pattern), `RunService._base_image` / `create_scene` in `comfy/runs.py`, `ComfySceneBase` in
`comfy/scene.py`, `useBase` / `applyBase` / `clearBase` in `scene-store.ts`, `withBase` /
`normalizeBase` in `scene-geometry.ts`, the base section of `SceneBuilder.tsx`.

Privacy: uploaded images are operator content. Never open, decode or preview real uploads or
the `comfy-base-uploads/` directory; tests use synthetic Pillow images only.

## Step 1: normalisation + store (backend)

1. `comfy/base_uploads.py`: `normalise_base`, `BaseUploadStore` (add / list / read / thumbnail /
   delete, owner-scoped), migration `0026_comfy_base_uploads.sql`.
2. `tests/test_comfy_base_uploads.py`: sizes (3000×2000, 1216×832, 500×500, 4:1 edge, 5:1
   rejected), EXIF rotation, transparency → white, metadata dropped, dedupe, owner isolation,
   delete removes files, disk-reserve refusal, file modes.

## Step 2: API + scene + runs (backend)

1. Routes (upload / list / image / thumbnail / delete) with auth, origin and size bounds.
2. `ComfySceneBase.upload_id` + exactly-one validator; `_base_image` branch; wiring in `app.py`.
3. Tests: route round trip; a scene run with an uploaded base compiles, uploads the same PNG
   to the fake ComfyUI and completes; deleting the upload leaves the run intact and a new run
   gets `comfy_scene_base_unavailable`; old `generation_id` scenes unchanged; both / neither
   source rejected.
4. Regenerate `contracts/openapi.json`; ruff; full backend suite in the background with
   `TMPDIR=/var/tmp/...`.

## Step 3: frontend

1. `comfy-api.ts`, `scene-geometry.ts` (+ tests for `withBase` with an upload and
   `normalizeBase`), `scene-store.ts` (+ store tests with a fake client), `SceneBuilder.tsx`,
   `SkeletonEditor.tsx`.
2. `npm test`, lint, typecheck, build.

## Step 4: check in the real app

- Run the app locally with a disposable database and a synthetic image (never real uploads):
  upload, see the canvas size, compile preview, delete. The GPU run itself is the operator's
  check.

## Step 5: spec, wrap-up

Update the spec. Commit and deploy only when asked.
