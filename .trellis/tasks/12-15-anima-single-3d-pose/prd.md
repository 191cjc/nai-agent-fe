# PRD: Anima Single-Figure 3D VRM Pose Control

## Goal
Add optional browser-based 3D anime VRM mannequin pose control to the online Anima single-figure direct-generation (no 2D base image) workflow.

## Scope (MVP)
- Entry point in `SceneBuilder.tsx` under `底图来源` (`3D 姿势` mode alongside `上传底图` / `NovelAI 自动` / `单人直出`), restricted to Anima single-figure no-base scenes; default off so all existing workflows remain unchanged.
- Lazy-loaded WebGL 3D mannequin editor (`three` + `@pixiv/three-vrm`) using a stripped CC0 VRoid mannequin (`~781 KB`) with black background, PBR 3-point lighting, and 4px complementary-color inverted-hull outline matching `anima_3dpose_outline_7000.safetensors`.
- Interactive editing: OrbitControls camera (rotate/zoom/pan), FOV, aspect-locked framing, quick camera angles, 3 body presets + sculpting sliders (scale/head/bust/waist/hip), built-in & custom 3D pose presets, joint selection (3D markers + grouped bone list), TransformControls rotation gizmo + XYZ degree sliders, left/right pose mirror, reset, undo/redo, VRM Pose JSON import/export, and external 3D pose PNG upload escape hatch.
- Offscreen exact-resolution (`canvas.w x canvas.h`) PNG rendering uploaded to `/api/comfy/pose-renders` and frozen into each run directory as `.pose.png` with SHA-256 verification.
- ComfyUI `compile_anima_scene` wires `AnimaLLLiteApply_sdscripts` (`anima_3dpose_outline_7000.safetensors` / `anima_3dpose_6200.safetensors`) before first-pass `KSampler` only (not on 1.5x upscale pass).
- `profiles.py` & `templates.py` include the 3D pose LLLite models and `AnimaLLLiteApply_sdscripts` requirement check.

## Non-Goals
- Multi-figure 3D pose control or 2D-base-image pose replacement (out of scope for MVP).
- GPU rental, ComfyUI image generation, or model training.
- Database schema version bump (reuses existing schema v33 + private owner-scoped state files).
