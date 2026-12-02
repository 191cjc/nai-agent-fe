# Design

## 1. Data model (backend `comfy/scene.py`, frontend `scene-geometry.ts`)

Both new blocks are top-level `ComfyScene` fields, next to `face_detail`. That way `base`
(manual) and `novelai` (full-auto) scenes both get them: `auto_base._repaint` builds the
repaint scene with `chain.scene.model_copy(...)`, so top-level fields carry over automatically.

```python
class ComfySceneStructure(BaseModel):          # 线稿锁结构
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    model: str = Field(DEFAULT_CANNY_CONTROLNET, max_length=200)   # _model_name validator
    strength: float = Field(0.45, ge=0, le=2)
    end: float = Field(0.6, ge=0, le=1)        # start is fixed at 0
    low: float = Field(0.4, ge=0.01, le=0.99)  # Canny thresholds (ComfyUI Canny node range)
    high: float = Field(0.8, ge=0.01, le=0.99) # validator: high >= low

class ComfySceneHandDetail(BaseModel):         # 手部细化, same shape as ComfySceneFaceDetail
    enabled: bool = False
    denoise: float = 0.4; steps: int = 20; threshold: float = 0.3

ComfyScene.structure: ComfySceneStructure = Field(default_factory=ComfySceneStructure)
ComfyScene.hand_detail: ComfySceneHandDetail = Field(default_factory=ComfySceneHandDetail)
```

- Old scene JSON (frozen runs, saved drafts) has no `structure`, so it gets the default
  (enabled). Re-running an old frozen run therefore adds the lock. That is accepted; note it in
  the spec. Alternative if the operator objects: default `enabled=False` in the backend and
  default on only in the web draft.
- `structure` is ignored by skeleton scenes (`compile_scene`), which already use the OpenPose
  ControlNet. Add no warning.
- Defaults (0.45 / 0.6 / 0.4 / 0.8) are a starting point and get tuned by the GPU A/B test.

## 2. Graph (`compile_base_scene`)

New fixed node ids (check they are unused):

| id | node | notes |
|---|---|---|
| `150` | `ControlNetLoader` | `control_net_name=structure.model` |
| `151` | `Canny` (ComfyUI core, `comfy_extras/nodes_canny.py`) | `image=[BASE_IMAGE,0]`, `low_threshold`, `high_threshold` |
| `1102{suffix}` | `ControlNetApplyAdvanced` | single-figure KSampler path |
| `2002{suffix}` | `ControlNetApplyAdvanced` | RegionalSampler base pipe conditioning |
| `{2100+10i+7}{suffix}` | `ControlNetApplyAdvanced` | figure i regional conditioning |

Helper:

```python
def _locked(graph, node_id, positive, negative, structure, vae) -> tuple[list, list]:
    apply = graph.add(node_id, "ControlNetApplyAdvanced", positive=positive, negative=negative,
                      control_net=[CN_CANNY, 0], image=[CANNY, 0],
                      strength=..., start_percent=0.0, end_percent=..., vae=vae)
    return [node_id, 0], [node_id, 1]
```

- `regional()` wraps the text conditionings before they go into `ToBasicPipe` (base and each
  figure) or into the single `KSampler`. Both the first pass (`suffix=""`) and the upscale
  pass (`suffix="u"`) use it.
- Upscale pass: the same Canny image is used. ComfyUI's ControlNet resizes the hint to the
  latent size, so no explicit scale node is needed. Confirm this on the GPU; if the lines come
  out too soft, add `ImageScaleBy` of the Canny output (node `152`).
- Face and hand detailers do not use the ControlNet (they work on crops).
- When `enabled=False`, the graph must be byte-identical to the current output (existing
  tests guard this).

## 3. Hand detailer

- Generalise `face_detail()` into `_detailer(graph, kind, settings, ...)` with node bases:
  face `300/301/3000` (unchanged ids), hand `302/303/3500`.
- Model `bbox/hand_yolov8s.pt` (Bingsu/adetailer). Get the sha256 and size when downloading
  (hf-mirror; keep a backup under `~/lora-kit/models/`, like face_yolov8m.pt).
- Pairing: hands sorted by x1, with two hands per figure expected. Simple rule: assign each
  hand to the figure whose region contains the hand centre (fall back to the nearest region
  centre). This cannot be done in the graph with `ImpactSEGSOrderedFilter` alone. Options:
  1. **Recommended:** per figure, `ImpactSEGSRangeFilter` / a crop by the figure's region box
     (`SEGSFilterByRegion`-like nodes are not available in Impact). Instead, detect hands per
     figure on the region crop: `ImageCrop` to the region → `BboxDetectorSEGS` →
     `DetailerForEach` on the crop → `ImageCompositeMasked` back. Check how much this adds to
     the run time.
  2. Simpler: re-draw all hands with the **base prompt + style only** (no character LoRA).
     Hands rarely carry character identity, so this may be enough. Try it first and fall back
     to option 1 only if needed.
- Order in the graph: decode → face detail → hand detail → save.

## 4. Provisioning (`comfy/profiles.py`)

- `NOOB_CANNY = ComfyModelFile(folder="controlnet", file_name=..., source=..., sha256=..., size=...)`.
  Candidates: `Laxhar/noob_sdxl_controlnet_canny` (HF) or a ModelScope mirror (faster on AutoDL).
  Verify the exact file name, sha256 and size before hard-coding them; prefer the fp16 file if
  there is one. The model is trained on NoobAI eps 1.0, which matches our `NoobAI-XL-v1.1`
  (eps).
- `HAND_YOLO = ComfyModelFile(folder="ultralytics/bbox", file_name="hand_yolov8s.pt", ...)`.
- Add both to `CUSTOM_IMAGE.models`. `MODEL_FOLDERS` already has `controlnet` and
  `ultralytics/bbox`.
- Requirement check: `templates.py` already maps `control_net_name` → `controlnet`, so a
  missing Canny model should surface through the existing missing-model check. Verify with a
  test.

## 5. Frontend

- `scene-geometry.ts`:
  - add `SceneStructure` / `defaultStructure()` and `SceneHandDetail` / `defaultHandDetail()`;
  - add both to the draft defaults;
  - normalise loaded drafts that lack these fields (same place `face_detail` is defaulted).
- `SceneBuilder.tsx`: new section 「结构锁定」, shown when `base || novelai`:
  - controls: checkbox (default on), 强度, 结束时机, and a collapsible 高级 with Canny 低/高阈值;
  - hint text: 「从底图提取线稿锁住构图和肢体；强度越高越贴原图，角色发型和衣服越难改」;
  - give it a `data-step`/`data-mstep` tag so the mobile step tabs include it (put it in the base step).
- Hand detail section next to 脸部细化, with the same layout.
- `comfy-api.ts`: types only (the scene is sent as is).
- Style presets (`ComfyStyleSettings`): do not include structure settings (out of scope).

## 6. Optional: multi-pass base repaint

If the operator wants it, add `ComfySceneBase.passes: list[float] | None` and
`ComfySceneNovelAi.passes`:

- `None` keeps today's behaviour (`denoise` + optional upscale pass);
- a list means: first pass at `denoise`, then the upscale pass, then extra same-size passes at
  each listed strength (node ids `REPAINT_SAMPLER_BASE + n`, seeds `repaint_seed(seed, n)`).

The UI reuses the 「重绘遍数」 list component. Keep this out of the first PR.
