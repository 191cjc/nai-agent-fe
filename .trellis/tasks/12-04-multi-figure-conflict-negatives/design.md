# Design

## 1. Scene field and back-compat (`comfy/scene.py`)

Replace the boolean in effect with a mode, and keep the old key readable:

```python
class ComfyScene(BaseModel):
    conflict_negatives: Literal["auto", "off"] = "auto"   # auto = on when >= 2 figures
    cross_negatives: bool | None = None                    # legacy, read-only alias

    @model_validator(mode="before")
    def _legacy_cross(cls, data):
        # Old JSON without conflict_negatives: an explicit cross_negatives=false keeps the
        # old behaviour (off) so frozen runs replay as they were; true or missing -> auto.
        if isinstance(data, dict) and "conflict_negatives" not in data \
                and data.get("cross_negatives") is False:
            data = {**data, "conflict_negatives": "off"}
        return data
```

- Open question for the operator: should old runs with `cross_negatives=false` (skeleton or
  full-auto) also switch to auto when re-run? The recommended default above keeps them off;
  flipping it is one line.
- The web draft drops `cross_negatives` and sends `conflict_negatives`. Normalise old local
  drafts the same way.
- `cross_negatives` stays in the schema (deprecated) until old drafts are gone; it is
  ignored once `conflict_negatives` is present.

## 2. Classifier (new module `comfy/feature_conflicts.py`)

Pure functions only, no I/O, fully unit-tested.

```python
@dataclass(frozen=True)
class Tag:            # one normalised feature tag
    text: str         # original spelling (kept for the prompt)
    key: str          # _norm(text)
    tier: int         # 1 exclusive, 2 unique part / hairstyle, 3 clothing & misc, 0 skip
    slot: str | None  # exclusive category ("hair_colour", "eye_colour", "hair_length", "skin")
    value: str | None # canonical value inside the slot ("white", "long", ...)
    part: str | None  # generic part for tier 2 ("horns", "animal ears", "tail", "wings", ...)

def classify(tag: str) -> Tag
def conflict_tags(own: list[str], others: list[list[str]], limit: int = 24
                  ) -> list[tuple[str, float]]   # (tag, weight), ordered by priority
```

### Tier 1: exclusive slots

| slot | match | canonical value |
|---|---|---|
| hair_colour | existing `_HAIR` + `multicolored / two-tone / gradient / streaked hair` | colour group |
| eye_colour | `<colour> eyes`, `heterochromia` | colour group |
| hair_length | `short / medium / long / very long / absurdly long hair` | ordinal 0–4 |
| skin | `dark skin`, `dark-skinned female/male`, `tan`, `pale skin` | dark / tan / pale |

- Colour groups count as the same value, so they never negate each other: {white, silver,
  platinum, grey, gray}, {blonde, yellow, golden, orange?}, {aqua, light blue}, {pink, light
  pink}, {purple, violet, lavender}, {red, crimson}, {amber, yellow, golden}. Keep the table
  small and explicit; tests pin it.
- Hair length is ordinal. Negate the other's length only when it is **two or more steps**
  away (short vs long). Adjacent steps (long vs very long) are left alone, because the tags
  overlap in training data.
- Weight:
  - **1.3** when the own figure has a *different* value in the same slot (a real conflict);
  - **1.0** when the own figure has no value in that slot.

### Tier 2: unique parts and hairstyles

- A part table maps tags to a generic part:
  - `*horns` / `horn` → horns
  - `* ears` (cat, fox, wolf, rabbit, animal) → animal ears; `pointy ears` → pointy ears
  - `* tail` → tail
  - `* wings` → wings
  - `halo` → halo
  - `* mark` / `facial mark` / `forehead mark` → facial mark
  - `mole*` → mole
  - `scar*` → scar
  - `glasses` / `eyewear` → glasses
  - `fang(s)` → fang
  - `freckles` → freckles
- Hairstyles (ponytail, twintails, braid(s), side braids, hair bun / double bun, bob cut,
  hime cut, ahoge, drill hair) are tier 2 without a generic part.
- Rule: if the own figure lacks the generic part, negate the other's specific tag **and** the
  generic part (weight 1.0). If both figures have the part, negate only the other's specific
  tags that the own figure does not have (`white horns` vs `black horns`).

### Tier 3: everything else

Tags not in the skip list and not in tier 1 or 2 (clothes, accessories, colours of clothes):
negate if the own figure lacks them, at weight **0.8**. This keeps today's behaviour for
whatever the tables do not know.

### Skip (tier 0)

- group / composition tags (`_GROUP_TAG`);
- quality tags (`QUALITY` split);
- the style trigger and the character LoRA triggers;
- body and age words: `mature female`, `child`, `petite`, `* breasts`, `tall`, `muscular`,
  etc. Phase 2 could negate them when two figures state opposing values.

### Limit

- Sort by (tier, -weight, the order the other figures appear in), and de-duplicate against
  the own tags with the existing `_dedupe`.
- Cut at `limit` (default 24, constant `CONFLICT_LIMIT`).
- 5-person scenes hit the limit first on tier 3; tiers 1 and 2 are almost always kept.

## 3. Wiring

- `figure_negatives()`:
  - returns `list[tuple[str, float]]`: the preset negative and the extra negative at weight 1.0,
    plus `conflict_tags(...)` when `conflict_negatives == "auto"` and there are 2 or more
    figures with presets;
  - drop the old cross-negatives code (superseded).
- Rendering:
  - **base / full-auto (plain negative prompt):** `tag` at weight 1.0, otherwise
    `(tag:1.3)` / `(tag:0.8)`. Keep a tag that is already weighted by the author as it is.
  - **skeleton NegPiP (`figure_text`, line ~699):** `_negative_tag` gets a weight parameter:
    `(tag:-1.0)`, `(tag:-1.3)`, `(tag:-0.8)`.
- Face detailer: it already uses `figure_detail_texts`, so it inherits the change.
- Hand detailer (base prompt only): unchanged.
- `ComfySceneCompileResult`: add `figure_negatives: list[list[str]]`, the auto-added tags per
  figure as rendered. The UI shows them from the existing `/api/comfy/scenes/compile` preview,
  so there is no second implementation in TypeScript.

## 4. Frontend

- `scene-geometry.ts`:
  - `conflict_negatives: 'auto' | 'off'` (default `'auto'`);
  - remove `cross_negatives` from new drafts;
  - in `withBase`, stop forcing `cross_negatives: true`;
  - in `normalise`, map legacy `cross_negatives === false` → `'off'` only for drafts that lack
    the new key (same rule as the backend).
- `SceneBuilder.tsx`:
  - checkbox 「冲突特征自动互斥（多人时，把其他人物与本人物冲突的特征加入本人物区域的负面词）」;
  - the hint mentions the priority and the limit.
- Per figure card: a collapsible 「自动负面词」 that lists `figure_negatives[i]` from the last
  compile preview, with a 「刷新」 button that calls `compileScene`. It is the operator's own
  data on their own screen; the assistant never reads it.
- Mobile: the same details block inside the collapsed character card.

## 5. Spec

`remote-comfyui-contract.md`: replace the cross-negatives paragraph with the tiers, the
weights, the limit, the legacy mapping and the compile-preview field. Regenerate the openapi.
