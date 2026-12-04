# Implementation plan

Read first: `prd.md`, `design.md`, and the existing `figure_negatives` / `_negative_tag` /
`figure_text` / `figure_detail_texts` in `apps/api/src/novelai_api/comfy/scene.py`.

Privacy: never read real presets, prompts, DB rows or outputs. Tests use synthetic presets and
the repo's `SEED_CHARACTERS`. Only the operator judges the GPU results.

## Step 1: classifier (backend, pure)

1. Add `comfy/feature_conflicts.py` with `classify` and `conflict_tags`, plus the tables (colour
   groups, hair-length ordinal, parts, hairstyles, skip list).
2. Add `tests/test_feature_conflicts.py` covering:
   - white + yellow eyes vs black + blue eyes → each figure gets the other's colours at 1.3;
   - white vs silver hair → nothing;
   - long vs very long → nothing; short vs long → negated;
   - other has dragon horns, own has no horns → `dragon horns` and `horns`;
   - both have horns in different colours → only the colour tag;
   - group, quality and trigger tags are never added;
   - the limit cuts tier 3 first;
   - an author-weighted tag `(x:1.2)` is handled the way `_negative_tag` handles it today;
   - deterministic order.

## Step 2: scene wiring (backend)

1. Add `conflict_negatives` and the legacy validator; make `figure_negatives` weighted; update
   `_negative_tag` to take a weight; render the plain negatives with weights.
2. Add `figure_negatives` to `ComfySceneCompileResult` (computed in `compile_preview`).
3. Update the tests in `test_comfy_scene.py`:
   - the old `cross_negatives` cases are rewritten to the new rule;
   - legacy JSON (false → off, true or missing → auto);
   - a single figure gets nothing added;
   - skeleton NegPiP gets negative weights;
   - the base path gets positive weights in the negative prompt;
   - the face detailer inherits the change.
   Also update `test_comfy_scene_runs.py` and `test_comfy_scene_autos.py` where they set
   `cross_negatives`.
4. Regenerate `contracts/openapi.json`, run ruff and the backend suite (in the background, with
   `TMPDIR` under /var/tmp).

## Step 3: frontend

1. `scene-geometry.ts`: types, defaults, `withBase`, normalise; update
   `scene-geometry.test.ts`.
2. `SceneBuilder.tsx`: the checkbox text and the per-figure 「自动负面词」 block (compile
   preview); `comfy-api.ts` type for `figure_negatives`; scene-store keeps the last preview.
3. Run `npm test`, typecheck and build.

## Step 4: GPU check (needs the rental)

Replay the operator's latest multi-person manual task (implicit-replay kit in
`/var/tmp/ab1201`, see memory `implicit-task-replay`) with conflict negatives off vs auto at
the recommended u4 settings, several seeds each. Stage the results into a test gallery without
opening them; the operator judges.

## Step 5: spec, wrap-up

Update the spec. Commit and deploy only when asked (`deploy/redeploy.sh` refuses while runs are
active).
