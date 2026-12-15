# Refine a ComfyUI image (phase 1)

Operator (2026-11-29): deep-refine one chosen output — continue repainting it, adjust one
character without touching the rest; later phases add face/hand detailers, tiled upscale
and saving lettering/blur back to the gallery.

## Scope (phase 1)
- `ComfySceneBase` accepts either a NovelAI result (`generation_id` + `image_index`) or a
  ComfyUI gallery image (`comfy_image_id`, plus informational `source_run_id`). Exactly one.
- 「精修」 on a gallery image opens its run's frozen scene with that image as the base
  (canvas = image size, figures/presets/LoRA strengths kept, regions resolved to boxes).
- `base.inpaint`: only figures with `repaint` repaint, inside their region boxes; the
  final image is composited back onto the base through feathered box masks, so pixels
  outside are identical. Face detail runs before the composite. Face re-splitting is
  skipped in inpaint mode.
- Gallery run detail shows "精修自" with a link back to the source run.

## Out of scope
Brush masks, hand detailer, tiled upscale, lettering persistence (later phases).
