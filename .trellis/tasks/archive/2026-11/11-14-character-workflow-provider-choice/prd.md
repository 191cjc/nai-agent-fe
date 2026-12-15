# Character Workflow Provider Choice — Corrected Scope

## Goal and Operator Correction

The operator corrected the shipped interpretation:
“不是只用一个训练集，而是另一个训练集的内容改为用选中的生图方式一起实现”.
Keep BOTH original training content pools. “全用 GPT” generates both pools through
GPT; “全用 NovelAI” generates both through NovelAI; mixed mode retains each pool's
original provider. Four-view preparation and corrections remain excluded. Earlier
single-branch PRD/design/reports are superseded, not evidence of operator intent.
Historical implementation/release reports remain unchanged.

The operator explicitly confirmed the output organization:
“保留两套训练集，两套都用选中的服务生成（推荐）”. Both pools and edited
selections must always be included in their own runs. Correcting and replacing the mistaken release
is covered by the existing deployment request. Never rewrite/recreate accepted work.

## Requirements

- R1: dataset_mode (both/gpt/novelai) selects providers, not content pools. Omit
  default both canonically. Every NEW launch creates two runs atomically, keeping
  each source pool's selected items, prompts, styles and supported metadata.
- R2: All-one modes share the selected provider's execution config (model, quality,
  negative, seed, samples, concurrency/reference settings), while retaining both
  independent content/style pools. Map cross-provider explicit item canvases by
  orientation to existing target sizes. Same-provider definitions remain unchanged.
  Projection/mode changes never mutate saved source configs/editor state.
- R3: Validate BOTH content pools; require only actual execution providers/settings.
  Every mode takes two queue slots; failure leaves zero partial runs/dependencies/
  launches. Common view/trait/reference/owner checks remain.
- R4: Always show both content editors with original library defaults, selected
  rows and style pools. Show execution settings once per used provider, accurate
  capabilities/counts, and “全用 GPT / 全用 NovelAI / 分别使用 GPT 和 NovelAI”.
  Explain that both pools share selected-provider settings in all-one modes.
  Mode switches retain both configs, edits and trait review.
- R5: Original operation replay precedes mutable checks; retain original single/
  pair ids after mode/config/version/provider edits, restart/deletion. Labels use
  actual provider and distinguish content pools. Preserve schema19/history; no
  SQL migration or legacy rewrite/recreation.
- R6: Frozen Python3.14 synthetic/fake-provider verification only: full backend
  pytest/Ruff/offline lock, independent frontend source/ESLint/TypeScript, fresh
  env-free locked build with exact source hashes. Private /var/tmp scratch/TMPDIR,
  cleanup; no frontend/helper/browser automated tests or lowered storage reserve.

## Acceptance Criteria

- AC1: Both runs exist in all modes; distinct synthetic prompts/styles prove
  neither pool is omitted, duplicated or replaced.
- AC2: All-GPT works without NovelAI service/executable config and vice versa;
  both content pools still must be configured/valid. Frozen target settings,
  canvases/reference lanes are correct and saved configs unchanged.
- AC3: One free slot refuses every mode without partial work; two accept both.
  Injected second-run failure rolls back the entire acceptance.
- AC4: Missing/default canonical identities stay identical. Historical single and
  pair replay returns exactly original ids without new work after mutable changes.
- AC5: Both libraries, custom rows, selections and styles survive mode/save/reopen;
  actual-provider labels are truthful. All gates pass; replacement release uses
  private backup and metadata-only preservation/health/static verification.

## Boundaries

No preparation/correction/advice/standalone-dataset changes, prompt translation,
content deduplication, legacy backfill, paid generation, dependency, schema20,
provider configuration change, unrelated task cleanup or real content inspection.
