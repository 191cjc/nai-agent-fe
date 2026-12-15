# Implementation plan

Order (each step ends green on `pytest` + web typecheck/tests):

1. Migration + stores: character presets, pose presets (with built-in seed
   poses ported from the tested scripts), run `source_kind`/scene columns.
2. `comfy/scene.py`: spec model (pydantic), pose PNG renderer, graph compiler
   for T4 / regional / off; golden fixtures reproducing the verified duo/trio
   jobs; cross-negative and position-hint unit tests.
3. Run path: scene run creation endpoint, worker pose upload + seed injection,
   first-pass pairing; fake-ComfyUI lifecycle test.
4. One-line connect: parser (fuzz/negative tests), connect orchestration
   reusing host-key/probe/provision; custom-image profile; fake-SSH test.
5. Frontend: scene tab, skeleton editor (drag, transform, hide joint, undo,
   region boxes, preview), preset drawer, character preset editor, settings,
   connect box, gallery "open in editor". Component tests for editor math.
6. Deploy per existing release process; operator-attended real-server check
   on the current rental (generate one duo scene, compare with test pages).

Review gates: after step 2 (compiler parity) and after step 5 (UI walkthrough
with the operator).

Validation: `uv run pytest` (api), `npm run typecheck && npm test` (web).
Rollback: revert commits; migration is additive.
