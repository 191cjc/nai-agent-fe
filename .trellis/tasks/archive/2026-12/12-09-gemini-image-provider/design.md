# Design — Gemini image provider

Inventory of the GPT touchpoints: see the 12-09 subagent report summarised in
this file; Gemini API facts: `research/gemini-api-probes.md`.

## Principle

Gemini is a **third image lane** that mirrors GPT wherever GPT exists. GPT
behaviour, stored data and API shapes stay byte-for-byte compatible; every new
field is optional and omitted when it has its default value (canonical identity
rules of the workflow/dataset contracts).

## Backend

### Config (`config.py`)
- `NAI_GEMINI_RELAY_URL` (https, no userinfo/query/fragment; validated like the
  MCP URL), `NAI_GEMINI_RELAY_TOKEN` (`repr=False`), `NAI_GEMINI_IMAGE_MODEL`
  (default `gemini-3.1-flash-image`, validated like other model names),
  `NAI_GEMINI_IMAGE_CONCURRENCY` (default 4, 1..16).
- Enabled only when URL **and** token are set.
- Deploy: `novelai-api.service` gains `EnvironmentFile=-/etc/novelai/gemini-relay.env`
  (file already exists on the server, root 600).

### Provider (`gemini_images.py`, new)
- `GeminiImageProvider(base_url, token, model, transport=None, timeout=600)`;
  same `generate_with_request` contract as `GptImageProvider`.
- Prompt: reuse `gpt_prompt()` / `preparation_prompt()` unchanged (they are
  provider-neutral English instructions; rename not needed).
- Request: `POST {base}/v1beta/models/{model}:generateContent`, header
  `Authorization: Bearer <token>`; body `contents[0].parts` = one `inlineData`
  per reference (png/jpeg sniffed) + one `text`; `generationConfig =
  {responseModalities:["IMAGE"], imageConfig:{aspectRatio, imageSize:"1K"}}`.
- `sample_count` n → n sequential calls inside one group (Gemini rejects
  `candidateCount>1`). `record_request` once before the first call with
  `{provider:"gemini-image", model, aspect_ratio, image_size, n, prompt,
  images:[{sha256,byte_size}]}` — no bytes, no token.
- Response: first candidate's `inlineData` image part (ignore `thought` parts
  and `thoughtSignature`); bounded body (64 MiB cap); decode base64; accept JPEG
  or PNG; re-encode to PNG with Pillow (`Image.open` + verify size ≤ MAX_IMAGE_BYTES
  after encode); result `GeneratedImage(mime_type="image/png")`.
- Error mapping (same codes as GPT):
  - connect error → `provider_unavailable`; timeout/read error/deadline →
    `outcome_unknown` (first call) — **if an earlier sample of the same group
    already succeeded, still raise** (group fails as a whole, no retry; same as
    GPT `n>1` partial semantics = whole group outcome).
  - 401/403 → `provider_auth_error`; 429 with `FreeTier`/`quota`/`billing` →
    `insufficient_balance`, else 429 → `provider_rate_limited`; 400 with
    safety/policy words → `content_policy`, other 4xx → `invalid_request`;
    5xx → `outcome_unknown`.
  - 200 with `promptFeedback.blockReason`, or finishReason in
    {SAFETY, IMAGE_SAFETY, PROHIBITED_CONTENT, IMAGE_PROHIBITED_CONTENT,
    BLOCKLIST, SPII} → `content_policy`; no image part otherwise →
    `invalid_result`.
  - Logged message bounded, token redacted.

### Sizes / neutral parameters (`generations.py`)
- `GEMINI_SAMPLER = "gemini-image"`; `GEMINI_IMAGE_SIZES =
  {(1024,1536):"2:3", (1024,1024):"1:1", (1536,1024):"3:2"}`. Canvases must be
  multiples of 64 (GenerationRequest), so the canvas only selects the aspect
  ratio; Gemini renders at 1K (848x1264 for 2:3). (Changed during
  implementation from the 848x1264 triple.)
- `ReferenceUse.mode` Literal adds `"gemini"`. Gemini groups: Gemini size,
  `GEMINI_SAMPLER`, steps 1, cfg 0, no quality tags, empty negative; key/avoid
  traits allowed for `gpt` and `gemini`; `gpt_quality` stays GPT-only; NAI tuning
  fields rejected as for GPT.
- `PreparationPurpose` gains `provider: Literal["gpt","gemini"] = "gpt"`
  (excluded when `"gpt"` so stored GPT preparation rows keep their identity);
  `quality` only meaningful for GPT. Preparation validation checks sizes/sampler
  of the selected provider.

### Lanes (`generations.py`, `style_experiments.py`)
- Lanes become `novelai | gpt | gemini`. `GenerationManager` takes
  `gemini_provider`, `gemini_parallelism`; lane dicts built from a table
  `{lane: (provider, workers)}` instead of hard-coded pairs. `lane()`:
  preparation → `purpose.provider`; reference mode gpt/gemini → that lane;
  else novelai.
- Missing provider → `gemini_image_unavailable` (503 where GPT returns
  `gpt_image_unavailable`).
- `style_experiments.run_lane()` maps character mode; `continuation_request`
  overrides `model` with the lane's current model (`gpt_model` / `gemini_model`
  → pass a `models: dict[lane,str]`); `set_parallelism` accepts external lanes
  (`gpt`, `gemini`) and returns `"not_external"` for novelai (API keeps code
  `parallelism_unsupported`).
- `DatasetRunCreate.gpt_concurrency` is accepted for Gemini runs too (field name
  kept for API compatibility; documented as "external image lane concurrency").
  Cap check uses `manager.parallelism(lane)`.

### Migration `0030_gemini_lane.sql` (schema 30)
SQLite cannot alter the `lane` CHECK. Rebuild `style_experiment_runs` with
`CHECK(lane IN ('novelai','gpt','gemini'))`, keeping every column, rowid,
`style_experiment_active_queue` index. Because `foreign_keys=ON` and
`style_experiment_inflight` cascades on delete, the migration first copies
inflight rows to a temp table, drops `style_experiment_inflight`, rebuilds
runs, recreates inflight (same DDL) and restores rows — all in one
`BEGIN IMMEDIATE … COMMIT`. Migration test with synthetic rows (incl. an
inflight row) asserts row/rowid/inflight preservation.

### Dataset runs (`dataset_plan.py`)
- `CharacterRequest.mode` / `CharacterPlan.mode` add `"gemini"`; `use()` sends
  all references + key/avoid traits like GPT, no `gpt_quality`.

### Workflows (`character_workflows.py`, `workflow_routes.py`)
- `dataset_mode` Literal adds `"gemini"` = both content pools executed on the
  Gemini lane, using the **gpt** slot's execution config for model-neutral
  fields (samples, concurrency); prompts/styles of both pools unchanged (same
  rule as "全用 GPT"). Launch `providers` dict gains `"gemini"`; `mode = "gemini"`
  for that provider; key/avoid passthrough like GPT; canvas remap gains the
  Gemini canvas triple (same as GPT); run names label
  "Gemini". Two runs stored in the existing two slot columns (content slots) —
  no launch-table change.
- `PreparationSettings` gains `provider: "gpt"|"gemini"` (default gpt, omitted
  when gpt), sizes validated per provider; `prepare()` requires the chosen
  provider (503 `gemini_image_unavailable`), builds the request with the
  provider's sampler/model; dispatch gate `lane_ready(purpose.provider)`.
- `workflow_routes` / `admin.py` pass `gemini_model` alongside `gpt_model`.

### Capabilities (`GET /api/capabilities`)
Adds `gemini_image: bool`, `gemini_image_model`, `gemini_concurrency_max`.

### OpenAPI snapshot regenerated.

## Frontend
- `api.ts`: unions add `'gemini'`; `ExperimentLane` adds `'gemini'`;
  `Capabilities` gemini fields; dataset_mode guard adds `'gemini'`; error text
  `gemini_image_unavailable`; `content_policy` text made provider-neutral
  ("被图像服务内容审核拒绝").
- `dataset-run.ts` / `store.ts`: `GEMINI_SIZES`, character settings
  `geminiSize/geminiSamples/geminiConcurrency`; Gemini neutral parameters
  (`sampler:'gemini-image'`, model from capabilities).
- `character-prompts.ts` / `style-presets.ts`: Gemini uses the GPT library and
  GPT style presets (both natural-language instruction models).
- `CharacterDataset.tsx`: third radio "Gemini 参考图生成" (disabled without
  capability), settings block (size, images per item, concurrency), prompt
  preview identical to GPT.
- `DatasetRun.tsx`, `StyleExperiment.tsx` (`LANES` + parallelism control for
  gpt|gemini), `SavedResults.tsx`, `character-summary.ts` labels.
- `CharacterWorkflow.tsx`: dataset_mode option "全用 Gemini" (disabled without
  capability, shows Gemini settings using the GPT slot config); preparation panel
  provider select GPT/Gemini with matching size list, enabled per capability.
- Types in `character-workflow-types.ts`.

## Compatibility / rollback
- All new fields optional with omitted defaults; old drafts/runs/launches load
  unchanged. Schema 30 is forward-only (like earlier rebuilds); the backup made
  by `deploy/redeploy.sh` is the rollback point. Without Gemini env vars the
  app behaves exactly as today except for the new disabled options.

## Tradeoffs
- Reusing the GPT prompt templates: fastest path, consistent identity rules;
  Gemini-specific tuning can follow once outputs are judged.
- 1K only: closest to existing NAI/GPT canvas sizes; 2K/4K deferred.
- JPEG→PNG conversion keeps the PNG-only storage/thumbnail/export pipeline.
