# Design

## Boundaries

Builds on `apps/api/src/novelai_api/comfy/*` and `apps/web/src/ComfyWorkspace.tsx`.
Templates (API JSON) stay as the advanced path. The builder adds a new kind of
run source: a **scene spec** compiled server-side into an API graph.

## Data model (new migration)

- `comfy_character_presets(id, user_id, name, lora_sha256|null, trigger,
  strength, positive, negative, created_at, updated_at)` — LoRA references the
  existing project LoRA library by hash (file name resolved at compile time).
- `comfy_pose_presets(id, user_id, name, aspect_w, aspect_h, figures_json,
  builtin, created_at, updated_at)` — figures in normalized canvas coordinates
  (0..1), 18 joints each, `null` for hidden joints, plus optional region box.
- `comfy_runs` gains `source_kind ('template'|'scene')`, `scene_json`,
  `compiled_json`, `pose_png_sha256`; template columns become nullable for
  scene runs. Old rows default to `template`.

## Scene spec (frozen per run)

```
{version:1, canvas:{w,h}, style:{lora, strength}, base_prompt, negative,
 position_hints:bool, controlnet:{strength,end}, sampler:{steps,cfg,name,scheduler},
 figures:[{joints:[[x,y]|null]*18, region:{x,y,w,h}|auto,
           character_preset|null, lora_strength, prompt, extra_negative}],
 cross_negatives:bool,
 repaint:{mode:'t4'|'regional'|'off', scale, passes:[denoise...], steps, regional_lora_scale},
 keep_first_pass:bool, seeds:{mode:'random'|'fixed'|'increment', value}, count}
```

## Compiler (`comfy/scene.py`)

Pure function `compile(scene, presets, library) -> (graph, pose_png)`.
Ports the node layout used in `/var/tmp/trio1119` jobs: checkpoint → style
LoRA → character LoRAs (model-only, chained) → `CLIPNegPip` → per-figure
`CLIPTextEncode` + `LatentToMaskBB` → `AttentionCouplePPM` (dynamic cond_N/mask_N)
→ `ControlNetApplyAdvanced` (pose PNG via `LoadImage`) → KSampler → T4 chain
(`ImageScaleBy` + N KSamplers on style-only model) or regional chain
(reduced-strength LoRAs + second coupling) → SaveImage (+ first-pass SaveImage).
Position hints derived from figure order/centres and preset hair tags.
Cross-negatives: tags in other figures' presets minus own tags → `(tag:-1.0)`.
Golden tests compare against fixtures equal to the verified job JSON.

Pose PNG rendering (Pillow, server-side) reuses the COCO-18 limb/colour table
and ellipse limb drawing from `pose_close.py`; the browser preview uses the
same table so geometry matches (AC2).

## Run execution

`RunService` worker: for `scene` runs, before each `/prompt`, upload the pose
PNG through the tunnel to ComfyUI `/upload/image` (name = sha256.png,
idempotent), then submit `compiled_json` with the item seed applied to the
first-pass KSampler (repaint seeds fixed as today). Outputs collected as now;
first-pass images tagged so the gallery can pair them.

## One-line connect

`POST /api/comfy/connect {command}` → strict parser (shlex; accepts `ssh`,
`-p N`, `user@host`, ignores `-i/-o` values; rejects anything else) → upsert
server by (host, port, user) with the default imported key → host-key scan →
auto-trust if fingerprint is in the owner's trusted-image list, else return
`needs_confirmation` with fingerprint → probe → choose install dir
(`/root/comfyui-nai` if present) → provisioning job with a "custom image"
profile (verify checkpoint, openpose ControlNet, ComfyUI-ppm/Impact nodes,
upload referenced LoRAs, start ComfyUI). Reuses existing provisioning/progress.

## Frontend

New "场景" tab (default tab) in `ComfyWorkspace`:
left — characters/figures list and prompts; centre — skeleton canvas (SVG,
pointer-drag joints, figure transform handles, region boxes, undo stack);
right — scene/repaint settings, server picker with connect box, Run button.
Pose preset drawer (built-in + own). Gallery items from scene runs get
"在编辑器中打开". Store in `comfy-store.ts` (MobX), API in `comfy-api.ts`.

## Compatibility / rollback

Migration only adds tables/columns with defaults; template runs untouched.
Feature is additive; rollback = hide tab and leave tables unused.
