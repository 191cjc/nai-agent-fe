# Implementation Plan
1. Place stripped CC0 mannequin at `apps/web/src/assets/anime-mannequin.vrm` and configure Vite `assetsInclude`.
2. Implement backend modules (`pose_renders.py`, `pose3d_presets.py`, `builtin_poses3d.json`) and wire into `scene.py`, `runs.py`, `profiles.py`, `templates.py`, `routes.py`, `app.py`.
3. Add comprehensive backend tests in `apps/api/tests/test_comfy_pose3d.py` and run `pytest`.
4. Install `three`, `@pixiv/three-vrm`, `@types/three` via pinned Tencent HTTPS npm mirror.
5. Implement frontend (`pose3d.ts`, `pose3d.test.ts`, `Pose3DEditor.tsx`, `comfy-api.ts`, `scene-geometry.ts`, `scene-store.ts`, `SceneBuilder.tsx`, `styles/comfy.css`).
6. Run frontend tests, `eslint`, `tsc --noEmit`, `vite build`, and backend `pytest` + `ruff`.
7. Update `.trellis/spec/backend/remote-comfyui-contract.md`.
