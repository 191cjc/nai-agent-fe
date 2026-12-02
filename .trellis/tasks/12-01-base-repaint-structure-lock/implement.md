# Implementation plan

Read first: `prd.md`, `design.md`, `.trellis/spec/backend/remote-comfyui-contract.md`
(sections: NovelAI-base repaint, face detail, full-auto, brush regions), and the code in
`apps/api/src/novelai_api/comfy/scene.py` (`compile_base_scene`, `face_detail`).

Privacy: never read real prompts, run definitions, DB rows, base images or outputs. Use
synthetic scenes in tests. GPU tests use no-style images only, or the operator checks them.

## Progress (2026-12-01)

- Steps 1 and 2 are done (not committed): backend model + graph wiring, `NOOB_CANNY` in
  `CUSTOM_IMAGE`, tests, openapi, web 「结构锁定」 section, spec entry. Old runs get the lock
  by default (operator did not object).
- Models verified on hf-mirror:
  - Canny: `Eugeoter/noob-sdxl-controlnet-canny` @ `3c1b6e45cbd0df09368599c1d205be459a67c552`,
    `noob_sdxl_controlnet_canny.fp16.safetensors`, 2502139104 B, sha256
    `e37bcdb2f4a6d1782daf6a943a326bee6e6d3027c34f6016460a2c937ba9fba0`.
  - Hand: `Bingsu/adetailer` @ `53cc19de382014514d9d4038601d261a7faa9b7b`, `hand_yolov8s.pt`,
    22507643 B, sha256 `70b540063fbc385736d8258970744a4afbc4cbf7932134bae3b24cdadeadec06`.
- Step 4 code is done too (design option 2: one DetailerForEach over all hands, style model,
  prompt = style trigger + quality + `HAND_PROMPT`, no scene prompt; `HAND_YOLO` in
  `CUSTOM_IMAGE`). Only the GPU effect check is left.
- A/B kit: `gpu-ab.py` in this directory (variants a-off, b/c/d lock 0.35/0.45/0.6 at end 0.6,
  e = 0.45 + hands; prints only names, Canny inputs and timings). Tested against a fake
  ComfyUI; see its docstring for usage.
- Open questions for the GPU check (from the code review):
  - upscale pass reuses the base-size Canny image; if contours look jagged/thick, run Canny on
    the upscaled image (node 152) for the "u" pass;
  - the lock is on the base pipe and every figure pipe; if character LoRAs cannot change hair
    or outfit, try the lock on the base pipe only or a lower strength / earlier end.
- Step 3 done 12-01 (GPU A/B on the operator's two latest manual tasks, replayed implicitly;
  galleries structlock_manual_test / structlock_manual2_test). Operator: few wrong limbs,
  liked p/r, then picked u ("21": first pass -0.1, lock 0.25 end 0.6, upscale denoise +0.1,
  4x-AnimeSharp to 1.5x). Defaults changed accordingly (base denoise 0.55, upscale_denoise
  0.5, lock 0.25) and AI upscale added (`upscale_model`, `ANIME_SHARP`; the site is
  non-commercial, so CC BY-NC-SA is fine). Follow-up y (lock 0.2) / z (lock 0.25 end 0.5)
  running for a final strength/end pick. Hand detailer stays off by default (no verdict yet).

## Step 1: structure lock, backend (first deliverable)

1. `scene.py`:
   - add `DEFAULT_CANNY_CONTROLNET`, `ComfySceneStructure`, `ComfyScene.structure`;
   - add node ids `CN_CANNY="150"` and `CANNY="151"`, and the `_locked()` helper;
   - wire `_locked()` into `regional()` for the single-figure and multi-figure paths and for
     both passes.
2. `profiles.py`: add `NOOB_CANNY` (verify file name, sha256 and size from the source first)
   to `CUSTOM_IMAGE`.
3. Tests (`tests/test_comfy_scene.py`, `tests/test_comfy_scene_runs.py`):
   - the enabled graph has 150/151 plus apply nodes on base and figure conditionings, for both
     passes, single and duo;
   - the disabled graph equals the current graph;
   - validation: high < low is rejected, end is in range;
   - a scene without a `structure` key parses with defaults;
   - a full-auto chain carries `structure` into the repaint run;
   - the missing-model check reports the Canny model.
4. Regenerate `contracts/openapi.json`. Run ruff and the backend tests in the background with
   `TMPDIR=/var/tmp/...`, because the full suite can be OOM-killed.

## Step 2: structure lock, frontend

1. `scene-geometry.ts`: types, defaults, draft normalisation; add tests to
   `scene-geometry.test.ts`.
2. `SceneBuilder.tsx`: the 「结构锁定」 section for base and novelai, with mobile step tags.
3. Run `npm test` / typecheck / build in `apps/web`.

## Step 3: GPU verification (needs the operator's rental to be on)

1. Upload or download the Canny model to `<install>/ComfyUI/models/controlnet/`, or let the
   site's one-click connect fill it in.
2. Confirm the ComfyUI `Canny` node's input names and ranges (`/object_info/Canny`).
3. A/B test on a synthetic or no-style base (or ask the operator to run their own reviewed
   base):
   - lock off vs strength 0.35 / 0.45 / 0.6 at end 0.6;
   - check limbs and whether the character LoRA's features still show;
   - pick the defaults from the result;
   - record the timing (expect about +10–20% per pass).
4. Make sure ComfyUI runs with `--disable-dynamic-vram` (START does this since 80c5b9e). Never
   restart the shared ComfyUI without the operator's consent.

## Step 4: hand detailer

1. Get `hand_yolov8s.pt` (sha256 and size) and add `HAND_YOLO` to profiles.
2. Generalise `face_detail` into a shared detailer and add `ComfySceneHandDetail` and the
   nodes `302/303/3500+`. Try design option 2 first (base prompt, no character LoRA).
3. Tests, then the frontend section 「手部细化」, then the GPU check.

## Step 5: docs and wrap-up

- Spec: update `remote-comfyui-contract.md` with the structure lock, the hand detail, the new
  node ids, the models, and the note that old frozen runs get the lock by default.
- Commit and deploy only when the operator asks. `deploy/redeploy.sh` refuses while runs are
  active, so retry when the site is idle.

## Optional Step 6: multi-pass base repaint

See design §6. Ask the operator first.
