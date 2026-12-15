# Design: Anima Single-Figure 3D VRM Pose Control

## Backend
1. `comfy/pose_renders.py`: Owner-scoped private disk store under `<state>/comfy-pose-renders/<user_id>/` (`0700`/`0600`, atomic write, SHA-256 deduplication, auto-evict >200). Normalises PNG/JPEG/WebP on black background, strips metadata, validates 256..4096.
2. `comfy/pose3d_presets.py` + `comfy/builtin_poses3d.json`: Built-in read-only single-figure 3D pose presets (UUIDv5) + owner-scoped custom 3D pose preset CRUD stored atomically under `<state>/comfy-pose3d-presets/<user_id>.json` (`0700`/`0600`).
3. `comfy/scene.py`: Add optional `pose3d: ComfyScenePose3D | None = None` to `ComfyScene`. Validate Anima-only, no `scene.base`, `len(figures) <= 1`. In `compile_anima_scene`, attach `LoadImage` (`POSE_IMAGE = "141"`) + `AnimaLLLiteApply_sdscripts` (`CN_APPLY = "142"`, `lllite_name`, `strength`, `start_percent`, `end_percent`, `preserve_wrapper=True`) only before `FIRST_SAMPLER`.
4. `comfy/runs.py`: Resolve `pose3d.render_id`, verify exact `(canvas.w, canvas.h)`, freeze bytes into run `.pose.png` with `pose_png_sha256`. Guard `_upload_pose` not to fall back to 2D `render_pose()` for 3D pose runs. Support `check_scene` placeholder SHA when checking GPU requirements prior to rendering. Propagate `pose3d_sha256` to variant runs.
5. `comfy/profiles.py` & `comfy/templates.py`: Add `ANIMA_3DPOSE_OUTLINE` & `ANIMA_3DPOSE_0PX` to `ANIMA_MODELS` (reusing existing `ComfyUI-Anima-LLLite` custom node). Register `("AnimaLLLiteApply_sdscripts", "lllite_name"): "controlnet"` in `LOADER_MODEL_INPUTS`.
6. `comfy/routes.py` & `app.py`: Register `/api/comfy/pose-renders` (`POST`, `GET /{id}/image`) and `/api/comfy/pose3d-presets` (`GET|POST|PUT|DELETE`).

## Frontend
1. `src/assets/anime-mannequin.vrm`: Stripped CC0 VRoid mannequin (`781 KB`), imported via Vite `?url` so it emits as a flat hashed asset compatible with `deploy/redeploy.py`.
2. `src/pose3d.ts`: Pure types, bone metadata, body presets, camera presets, mirror transform, VRM Pose JSON import/export, and unit tests (`src/pose3d.test.ts`).
3. `src/Pose3DEditor.tsx`: `React.lazy` WebGL editor using `three` + `@pixiv/three-vrm`, `OrbitControls`, `TransformControls`, 4px screen-space outline shader, body sculpting, joint picking, external PNG upload (black letterbox to exact canvas size), and imperative offscreen PNG capture.
4. `src/scene-geometry.ts`, `src/comfy-api.ts`, `src/scene-store.ts`, `src/SceneBuilder.tsx`, `src/styles/comfy.css`: Wire `pose3d` draft state, render-on-submit caching, 3D preset CRUD, and `3D 姿势` mode UI.
