# New Request: Character LoRA Workflow Provider Choice

The operator requested: “角色lora工作流，新增可以全用gpt或者全用novelai”.
This is source-only scope discovery for a new feature. The completed performance
and future recipe-hit changes remain intact and uncommitted. Code-only/no-deploy
authorization persists. No real database, training image, caption, protected log
or live API content was inspected.

## Confirmed Current Behavior

- `apps/web/src/CharacterWorkflow.tsx:19` labels the last step “双训练集”.
  `DatasetStep` (`:310`) validates both independent provider configurations and
  disables launch unless both image providers are available. One explicit launch
  creates a GPT dataset and a NovelAI Precise dataset.
- `apps/api/src/novelai_api/character_workflows.py:791` checks both providers,
  both configs and the reviewed reference/trait selection, builds both requests,
  and atomically accepts both runs and the launch record. Public `WorkflowLaunch`
  (`:254`) has required `gpt_run_id` and `novelai_run_id` fields.
- View preparation and corrections are GPT-only: backend `prepare()` (`:536`)
  requires a GPT provider, stores GPT-image generation settings, and the service
  claims work through the GPT lane (`:1030`). Browser view actions similarly
  require `capabilities.gpt_image` (`CharacterWorkflow.tsx:109`, `:140`).
- `WorkflowDraft` (`character-workflow-types.ts:28`) holds GPT preparation size /
  quality settings and both training provider configs, with no unified provider
  selection. New drafts use four views; legacy three-view drafts remain supported.
- Trait advice is a separate optional image-capable text service. Existing manual
  trait editing/confirmation needs no provider call (character workflow spec,
  “Advice and review”). “All NovelAI” image generation must not be conflated with
  making NovelAI perform text/vision advice it does not implement.

## Product Scope Needing Clarification

Does “all GPT / all NovelAI” apply only to the final dataset-launch stage
(single selected branch plus existing paired mode), or also to initial four-view
generation and corrections? The first needs launch selection, selected-provider
validation and launch-history shape changes. The second additionally changes
preparation request/settings/prompt/reference projection, durable lane claims,
provider capability gates, and mixed-provider revision/history handling.

Recommend covering view generation/corrections and dataset image generation if
the operator means a workflow usable without the other image provider. A
dataset-only change is smaller but leaves view preparation dependent on GPT.
Do not silently interpret one scope as the other or dispatch implementation
before this user-owned boundary is answered. Preserve no-paid-retry, owner
isolation, selected-view consistency, trait review and atomic/idempotent launch
semantics in either design.

No product code was edited for this new request, and no deployment, migration,
service operation or commit was performed.

## Resolved Scope

The operator answered “不包括四视图和回改”: implement provider choice only in
the final dataset stage. The prior scope review explicitly described single GPT,
single NovelAI and existing paired launch. This answer resolves the user-owned
boundary and authorizes that alternative. Preparation/correction and advice stay
outside scope. No additional planning approval question is needed.
