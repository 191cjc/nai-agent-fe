# Research: Both Content Libraries With Selected Image Provider

- Query: Retain both original character-training content libraries while routing
  both through GPT, both through NovelAI Precise, or through their original split.
- Scope: internal source/spec/synthetic-fixture research only.
- Date: 2026-11-14.
- Output organization: root subsequently chose the existing two-run structure as
  the default after its optional packaging question remained unanswered. This
  report recommends two retained content runs, not a merged global item pool.

## Findings

### Files found and related specs

| File | Relevant responsibility |
| --- | --- |
| `apps/api/src/novelai_api/character_workflows.py` | Saved bundled content/provider configs, draft mode, atomic launch and legacy replay |
| `apps/api/src/novelai_api/dataset_plan.py` | Dataset/character validation, per-item generation projection, frozen definitions |
| `apps/api/src/novelai_api/generations.py` | Shared generation/item types, provider constraints and actual generation lane |
| `apps/api/src/novelai_api/style_experiments.py` | Durable run admission, actual lane/history fields and per-owner queue |
| `apps/api/src/novelai_api/gpt_images.py` | Existing GPT prompt wrapper strips NovelAI numeric weights at submission |
| `apps/api/src/novelai_api/migrations/0019_workflow_dataset_modes.sql` | Already-deployed nullable historical branch ids; no rebuild is needed for two selected-provider runs |
| `apps/api/tests/test_character_workflows.py` | Existing atomic pair, previous single-mode, replay and schema19 synthetic assertions |
| `apps/web/src/CharacterWorkflow.tsx` | Source of existing config factories, two content/style editors and misleading single-mode behavior |
| `apps/web/src/dataset-run.ts` | Exact frontend canvas constants and executable item projection |
| `.trellis/spec/backend/character-workflow-contract.md` | Current workflow write/replay/owner/reference contract; single-mode semantics now need correction |
| `.trellis/spec/backend/character-dataset-contract.md` | Existing GPT/Precise execution, two independent built-in libraries and style pools |

### Smallest behavior gap

`WorkflowStore.launch()` at `character_workflows.py:802` starts with the two
content/config slots, then filters away the other slot at `:823`. That filter
caused the operator's reported problem. Keep both slots and separately choose
the execution provider for each:

| Saved `dataset_mode` | First content slot (`draft.gpt`) | Second content slot (`draft.novelai`) |
| --- | --- | --- |
| `both` / missing | GPT execution config | NovelAI Precise execution config |
| `gpt` | GPT execution config | GPT execution config |
| `novelai` | NovelAI Precise execution config | NovelAI Precise execution config |

Both source content slots must exist and contain executable items/styles in all
new-launch modes. Only requested provider availability and target execution
settings should gate admission. For example all-GPT requires both content pools
but must not require a NovelAI service or launchable NovelAI-only model/settings.
Do not silently fill a missing saved content pool in backend launch: the browser
can expose its existing explicit initialization action for a missing pool.

### Recommended request projection

Keep the existing `WorkflowProviderConfig` and saved `gpt`/`novelai` fields for
compatibility; they currently bundle content and execution settings
(`character_workflows.py:116`). Avoid mutating either saved config to temporarily
convert it. For each launch slot, build a detached request from:

- Source slot: complete selected `items` and its `styles`, preserving order,
  prompt text, ids, draws, recipe references and all already-supported item
  metadata. Retain both full `editor_entries` lists in the draft, including
  unselected/edited entries; they are saved editor state, not execution input.
- Selected provider config: `parameters` including sample count, base/manual
  canvas, prompt-comments policy, seed and provider-specific settings. Copy
  `parameters.style_prompt = source.styles[0]`, since `DatasetRunCreate` requires
  the first style to match the frozen style prompt (`dataset_plan.py:198`).
- GPT target only: target config's `gpt_quality` and `gpt_concurrency`; configured
  server model continues to override `parameters.model` exactly as existing
  launch does. Existing GPT config supplies neutral NovelAI-only parameter
  fields. Ignore the source pool's NovelAI model/sampler/negative/Precise values.
- Precise target only: target config's `precise_type`, strength and fidelity,
  with the existing absent defaults (`character`,1,1). Model/sampler/steps/CFG,
  quality and negative prompt come from the selected NovelAI execution config.
  Do not pass any GPT quality/concurrency field into a Precise character block.
- Common frozen selected references and reviewed traits remain unchanged.
  `DatasetRunCreate.model_validate` remains the final launch validator; ordinary
  standalone dataset paths and generic provider validation do not need edits.

Preserve all source styles rather than replacing the other pool's edited style
pool with the selected provider's styles. The execution parameter snapshot must
use the source first style but the target provider's execution fields. Existing
`gpt_prompt()` (`gpt_images.py:37`) already strips NovelAI numeric weight syntax
for submission while retaining frozen source item/style strings; no rewriting
of stored prompts is needed. Plain English GPT library items are accepted by
the existing NovelAI prompt pipeline without a new text conversion service.

### Canvas conversion is necessary, and should be cross-provider only

`DatasetItem.width/height` override run dimensions in
`dataset_parameters()` (`dataset_plan.py:137`). Changing just `character.mode`
and the base model leaves NovelAI's per-item 832x1216 canvases on GPT requests;
`GenerationRequest.valid_prompt_structure` rejects those (`generations.py:425`).

Exact current shape tables (`apps/web/src/dataset-run.ts:104`, `:210`):

| Shape | GPT | NovelAI Precise |
| --- | --- | --- |
| portrait | 1024 x 1536 | 832 x 1216 |
| square | 1024 x 1024 | 1024 x 1024 |
| landscape | 1536 x 1024 | 1216 x 832 |

For the slot whose original provider differs from execution provider, copy each
item with explicit dimensions mapped by its existing aspect orientation to the
target table. Leave dimensions omitted when both are absent, so target run size
remains authoritative. Preserve same-provider item dimensions byte-for-byte,
including valid custom canvases; do not regenerate stored items from built-in
libraries or infer an explicit canvas from a prompt when the API item omitted it.
The frontend preview/item counts must mirror this projection instead of reporting
errors from the source provider's old sizes. A small workflow-local mapping can
be tested against these established constants without changing generic plans.

### Lane, history, atomicity and schema compatibility

- `run_lane()` (`style_experiments.py:75`) derives the lane from
  `request.character.mode`; no scheduler change is required for two GPT runs or
  two NovelAI runs. GenerationManager repeats that actual-reference-mode routing
  at `generations.py:1409`. Same-owner same-lane runs queue in existing order;
  this does not promise concurrent execution of both run records.
- `RunState` (`style_experiments.py:81`) already returns `lane: gpt|novelai`,
  `character.mode`, `parameters`, `styles`, `items`, `sample_count`, `parallelism`
  and `name`. History labels should use `run.lane` for actual provider and name
  the content slot independently. A second-slot run can have `lane='gpt'`.
- Keep schema19's `gpt_run_id` and `novelai_run_id` as legacy wire/storage slot
  names; new rows populate both with the first/second content runs. Do not
  tighten them back to NOT NULL: already-accepted single runs must remain
  readable and retryable. No schema20 or actual-data rewrite is needed.
- A deleted historical run cannot supply `lane`; show a truthful content-slot
  label plus the existing deleted message, not a guessed actual provider.
  If the product insists on showing its provider even after deletion, derive
  it server-side from the already-frozen launch snapshot, rather than today's
  mutable draft; that would be an additional response-contract choice.
- Exact old-operation lookup must remain before current mode/config/version/
  provider/media checks, outside and inside the write transaction
  (`character_workflows.py:802`,`:889`). An accepted old single launch returns its
  one original id forever; never manufacture a missing second run on replay.
  A new operation on a saved all-GPT/all-NovelAI mode uses corrected two-content
  semantics. Canonical missing/default-both draft omission stays unchanged.
- Two requested content runs always need two queue slots, even on the same
  provider. Existing `RunStore.create_in_transaction` (`style_experiments.py:280`)
  and pair test already prove the second failure rolls back the first. Keep
  dependencies and launch insertion inside that same transaction.

### Meaningful synthetic verification

1. Use distinguishable first/second synthetic item ids, prompts, style pools,
   draws and canvases. For each mode assert both resulting runs retain their own
   source content and style order, actual lane/reference mode matches the table,
   and the target execution settings are used by both converted/native requests.
2. Cover absent/inexecutable *inactive execution settings* without dropping the
   inactive slot's content validation. Missing content pool, empty items or blank
   source styles must reject atomically. Missing selected service/model, invalid
   GPT concurrency or selected Precise settings must create no run/launch.
3. Test all three explicit item orientations plus omitted dimensions; converted
   slot gets exact target sizes, same-provider custom sizes remain unchanged,
   and rejected inputs cannot be repaired by discarding metadata.
4. With nine unfinished runs, every mode now rejects with zero partial work;
   with eight, both content runs are accepted. Replace prior single/last-slot
   assertions, preserving their historical single-launch replay coverage with
   a synthetic pre-correction fixture.
5. Run both same-provider lanes against fake transports: GPT must receive all
   frozen refs for each content pool; Precise rotates one frozen ref per item.
   Native pair behavior remains identical. Later edits cannot alter frozen data.
6. Save/switch/reopen retains both configs, editor entries, source styles and
   trait review; new operation chooses saved acknowledged mode. Replaying an
   accepted old single or new pair after mode/config edits, provider loss,
   deletion and restart returns original ids and never adds a counterpart.
7. History displays actual provider from each run, retains both accepted slots,
   and preserves deleted/single legacy history and existing Stop/review/export.
   Frontend verification remains source review, lint/TypeScript and clean build.

## Caveats / Not Found

- Research used source, specs and synthetic fixtures only; no real DB/media,
  private API response, prompt/caption export, runtime env or protected log was
  opened. No product/spec edits, deployments, service or Git operations ran.
- The previous workflow config does **not** have `recipe_snapshots`; its saved
  editor draws remain capped at128 and metadata at20000 chars, whereas generic
  dataset items support1024. Existing workflow item `recipe.snapshot_id` therefore
  cannot gain a missing catalog merely by cross-provider projection. Preserve
  supported metadata; do not widen this provider correction into a workflow
  recipe-snapshot feature or silently drop references to make validation pass.
- A merged single-run alternative would additionally need an item-id collision
  policy, combined MAX_ITEMS4000 limit and a decision about two independent style
  pools (the existing character plan has one rotated pool and rejects per-item
  style edits). Root's retained two-run direction avoids those unrelated changes.
- No external references were needed: runtime authority is current repository
  types/validators, Python3.14 test environment and deployed schema19. Source
  validation cannot establish real paid-model pose/quality behavior.
