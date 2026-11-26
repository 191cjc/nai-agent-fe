# T4 repaint keeps a reduced character LoRA

## Background

GPU tests 2026-11-24/25 (galleries cy_v1l, zx_*l, wlt_l20/l35/l50): adding the character
LoRA at ~0.35 to the T4 style repaint kept character details the style-only repaint
redrew wrongly (e.g. Ciyuan's three-diamond forehead mark), while keeping most of the
style. The operator wants this in the drawing workflow. The template-workflow UI was
removed (04beb28); the drawing workflow is the scene builder ("场景"), so the feature goes
there.

## Requirements

- `ComfySceneRepaint.character_lora_scale: float` in [0, 1], API default `0` (existing
  scenes, drafts and frozen runs compile exactly as before; golden fixtures unchanged).
- T4 mode with scale > 0: for every figure with a character LoRA, after the repaint style
  LoRA, add `LoraLoader` (model + clip, strength = figure strength x scale), node id
  `1601 + figure index`, chained; repaint texts use the resulting clip, repaint samplers
  the resulting model. Repaint positive text is prefixed with the LoRA figures' triggers.
  (Matches the tested graph: char LoRA in the repaint chain with clip, trigger first.)
- More than one LoRA figure with scale > 0 in T4: warning that the LoRAs apply to the
  whole image during repaint and may mix features (regional repaint avoids that).
- `regional` and `off` modes ignore the field.
- Web: T4 mode shows "角色 LoRA 保留比例" (0-1, step 0.05) with a short hint; new scenes
  and drafts without the field default to 0.35; the select label mentions it.
- Run summary shows the ratio when > 0.

## Acceptance

- Backend tests: scale 0 = unchanged graph (golden); single figure scale 0.35 adds node
  1601 with strengths 0.35 wired into repaint samplers and both repaint texts, trigger
  prefixed; no LoRA figure -> nothing added; multi-figure warning; regional ignores it;
  validation bounds.
- Web: normalization default/clamp, type check, `npm test`, lint/build as the repo does.
- Spec `remote-comfyui-contract.md` scene section updated.
