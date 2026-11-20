# ComfyUI scene builder

## Goal

Make the ComfyUI page usable for everyday character images without hand-written
API JSON. The operator pastes one `ssh` command to bring a rented GPU server
online, builds a scene by posing skeletons and assigning characters/LoRAs, and
runs the workflow verified during 11-17..11-20 testing (OpenPose skeleton +
regional prompts + T4 style repaint).

## Background (confirmed 2026-11-20)

- Existing feature (task `11-16-remote-comfyui-workflows`): servers, profiles,
  provisioning, LoRA library, API-JSON templates with bindings, runs, results
  gallery. Templates still require a hand-made API JSON; this task adds a
  first-class builder next to it and keeps templates for advanced use.
- Verified recipe: NoobAI-XL v1.1 + `aoqistyle`; character LoRAs model-only;
  `AttentionCouplePPM` regions (base 0.3 / regions 0.7) with `CLIPNegPip`
  negatives; `noob_openpose_pre` ControlNet with a synthetic COCO-18 skeleton;
  T4 = 1.5x upscale + three style-only repaints (0.4 / 0.35 / 0.3); optional
  regional repaint (character LoRAs kept at reduced strength during repaint).
- Operator decisions:
  - Skeleton: a real joint editor — drag every joint, any pose, save/load own
    presets. Not limited to fixed poses.
  - People: operator chooses the number of figures and, per figure, a
    character LoRA or none. No hard cap (two LoRAs is only today's tested
    practical limit; the UI may warn, not block).
  - Repaint: T4 by default, adjustable (passes, denoise), switchable to
    regional repaint, or off.
  - Server: paste e.g. `ssh -p 26130 root@i-2.gpushare.com`; the project parses
    it, connects with the imported key, detects the operator's custom image
    (`/root/comfyui-nai`), fills in whatever is missing (LoRAs, ControlNet,
    nodes) and starts ComfyUI — one action.

## Requirements

- R1 One-line connect: a field accepts an `ssh` command (`-p`, `user@host`,
  optional `-i`/`-o` ignored). It creates or reuses the server record, tests
  the connection, handles host-key trust (auto-accept a fingerprint already
  trusted for the operator's image; otherwise show it for confirmation),
  detects the install, provisions missing parts and starts ComfyUI. Progress
  is shown live; failures say what to do.
- R2 Character presets: named presets holding LoRA file, trigger word, default
  strength, positive feature tags and negative tags. Seeded with Heilong,
  Bailong and Miya from the verified prompt dictionaries. Editable.
- R3 Skeleton editor: canvas at the chosen output size/orientation. Add/remove
  figures; per figure drag all 18 COCO joints, hide/show occluded joints,
  move/scale/rotate/mirror the whole figure, undo/redo. Shows each figure's
  region box (auto from the skeleton, manually adjustable). Live preview of
  the exact pose image sent to ControlNet.
- R4 Pose presets: save the current scene skeleton (all figures, canvas
  aspect) as a named preset; load, rename, delete. Ship built-ins from the
  tested poses (stand, wave, hands on hips, close duo, hugs, vertical poses).
- R5 Figure assignment: per figure choose a character preset or "no LoRA",
  edit its prompt (features + action), optional per-figure LoRA strength.
  Optional automatic cross-negatives (other figures' distinctive tags as
  NegPip negatives).
- R6 Scene settings: style LoRA + strength, scene/base prompt, global
  negative, auto position hints, ControlNet strength/end, sampler basics, seed
  mode and image count; repaint mode (T4 adjustable / regional / off); option
  to also keep the first-pass image.
- R7 Run: the server compiles the scene into a ComfyUI graph, uploads the pose
  image, and runs it through the existing run queue. Results land in the
  existing gallery with the frozen scene (re-openable into the builder).
- R8 Compatibility and safety: existing templates/runs keep working; all
  routes authenticated, owner-scoped, Origin-checked; no unescaped shell
  input from user text; tests use fake SSH/ComfyUI and synthetic data only.

## Out of scope (v1)

- Hand/face keypoints, depth ControlNet, 3D posing, pose extraction from
  reference images (possible later).
- Training LoRAs from the page; renting/stopping servers via provider API.

## Acceptance criteria

- AC1 (R1): Pasting a valid ssh command against a fake custom-image server
  yields a ready server with ComfyUI started in one action; a malformed command
  is rejected with a hint; an unknown host key requires confirmation.
- AC2 (R3, R4): A pose built by dragging joints round-trips through save/load
  exactly; the server-rendered pose PNG matches the editor preview geometry.
- AC3 (R5, R6, R7): A two-figure scene compiles to a graph equivalent to the
  verified test workflow (same nodes/parameters for the same inputs), runs on
  a fake ComfyUI, and its results show the frozen scene.
- AC4 (R2, R5): Character presets seed correctly and cross-negatives exclude
  tags shared by both figures.
- AC5 (R8): Existing template runs pass unchanged; owner isolation, Origin and
  quoting tests pass.
