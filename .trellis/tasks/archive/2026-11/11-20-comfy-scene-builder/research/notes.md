# Verified recipe notes (from 11-17..11-20 tests)

Fixtures in this folder are real ComfyUI API graphs that produced the accepted
test pages (prompts authored by the assistant, no private data):

- `verified_single_t4.json` — single character, char LoRA (LoraLoader 1.0) +
  style LoRA, T4 (upscale 1.5 lanczos, KSampler denoise 0.4/0.35/0.3, seeds 1/2/3,
  steps 20, style-only model and prompts without the char trigger).
- `verified_duo_t4.json` — two figures: style LoRA (node 11) → char LoRAs
  model-only 0.7 chained → CLIPNegPip (node 14) → per-figure CLIPTextEncode
  (30, 31) + LatentToMaskBB (base 40 value 0.3, figure masks 41/42 value 0.7)
  → AttentionCouplePPM (50) → ControlNetApplyAdvanced (142; strength 0.6, end
  0.6; LoadImage 141 pose png) → KSampler 28 steps cfg 5 euler_ancestral →
  T4 on style-only model (60/61/62).
- `verified_duo_regional_repaint.json` — same first pass; repaint uses
  char LoRAs at 0.35 (100/101) + CLIPNegPip (110) + second coupling (114) with
  masks on the upscaled latent (113, 130/131) and figure prompts (120/121).
- `verified_trio_t4.json` — three figures (cond_1..3).

Prompt shapes:

- Base: `aoqistyle, <Q>, 2girls, multiple girls, side-by-side, white hair girl on left, brown hair girl on right, standing, cowboy shot, looking at viewer, smile, simple background`
  where Q = `masterpiece, best quality, newest, absurdres, highres`.
- Figure: `<trigger>, <Q>, 1girl, <features>, <action...>, (other-figure tag:-1.0), ...`
- Negative: `worst quality, old, early, low quality, lowres, signature, username, bad id, bad hands, mutated hands, extra arms, extra legs, fused bodies, multiple views, ...`

Character presets to seed (trigger = LoRA name stem without `_v2`):

- aoqiheilong (aoqiheilong_v2.safetensors) POS: white hair, very long hair, wavy hair, yellow eyes, pointy ears, dragon horns, purple wings, demon wings, demon tail, heart tail, brown leotard, frilled leotard, detached sleeves, see-through sleeves, single thighhigh, brown thighhighs, leg ribbon, cross-laced footwear, high heels, huge breasts
- aoqibailong (aoqibailong_v2.safetensors) POS: brown hair, very long hair, double bun, purple eyes, dragon horns, white horns, hair flower, white flower, pink wings, dragon wings, white leotard, gold trim, frilled leotard, white ascot, elbow gloves, white gloves, single thighhigh, white thighhighs, thigh strap, leg ribbon, white high heels, huge breasts
- aoqimiya (aoqimiya_v2.safetensors) POS: mature female, blonde hair, very long hair, wavy hair, side braids, hair ribbon, white ribbon, hair between eyes, green eyes, white sweater, sleeveless turtleneck, sweater dress, aran sweater, cleavage cutout, white thighhighs, barefoot, huge breasts

Pose scripts (`pose_*_reference.py`) define COCO-18 keypoints (index 0 nose,
1 neck, 2-4 R arm, 5-7 L arm, 8-10 R leg, 11-13 L leg, 14/15 eyes, 16/17 ears),
the limb table, colours and ellipse limb drawing used for the ControlNet image;
`pose_*_meta.json` hold the tested base/action prompts and region boxes.
Built-in pose presets should be derived from these (close duo stand / wave+hips,
trio, sidehug, facehug, backhug, piggyback, sitlean, forehead, shoulder, chair,
ledge, lap, headpat, headtohead) plus a single standing figure.
