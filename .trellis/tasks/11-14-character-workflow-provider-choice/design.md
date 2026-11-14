# Provider Choice with Both Content Pools

## Behavior Boundary

The defect conflates content-pool identity with provider identity in
CharacterWorkflow DatasetStep/ProviderEditor and WorkflowStore.launch. Keep the
historical gpt/novelai draft slots, but route BOTH content pools according to the
saved mode. Do not filter out a content pool. Reuse atomic two-run admission and
existing execution lanes; preparation/corrections/advice remain unchanged.

## Detached Projection

For each content slot, execution provider is that slot in both mode, otherwise
the selected provider. Source items/styles come from the content config; executable
GenerationRequest/quality/concurrency/Precise settings come from the provider's
config. Synchronize parameters.style_prompt to the source pool's first style.
Preserve item prompts and all supported draw/recipe metadata; existing character
style_edits/negative_edits restrictions remain, with no silent metadata removal. Only when provider
changes, map explicit item canvases by orientation to target sizes. Omitted item
canvases remain omitted, using target execution fallback. Same-provider custom
canvases/definitions remain unchanged. Never mutate either stored config.

Both content pools/configs must be valid. Validate only actual used execution
provider settings/availability. Every mode takes two slots and creates both frozen
runs/dependencies and launch atomically. No new paid retry path.

## Wire and History

Keep dataset_mode, default omission and WorkflowOperation shape unchanged. Keep
schema19 nullable launch IDs for historical mistaken single launches. New IDs
identify original content slots, not providers; new acceptance creates both.
Original replay remains before mutable checks and returns original single/pair
ids. No schema20, sentinel, legacy rewrite or replacement work.

RunState.lane and character.mode expose actual provider. Live/history labels must
use those values, independently of current draft mode/field name. Distinguish both
content slots. Deleted history uses slot labels and existing missing-run text;
do not guess provider for an absent run.

## Browser

Always render both content/style editors. Categories/defaults/resets follow the
original source slot. Show execution controls once per used provider; all-one
mode applies the chosen provider settings to both pools and explains it. Validate
both content projections with actual target sizes and negative settings. Counts
use actual selected-provider sample_count. Preserve selected/unselected editor
rows, styles, configs and trait review. Save/flush and pending operation identity
remain immutable. No automatic submission on mode change.

## Ownership and Validation

Backend owns character_workflows.py, focused synthetic tests and intentional
OpenAPI update if needed. No database/migration/deploy changes expected. Frontend
owns CharacterWorkflow.tsx plus a minimal helper/types if needed. Main owns
corrected task/spec contracts. Preserve earlier browsing/snapshot work and the
unrelated untracked task. Checker reviews all layers and runs final gates.

Test distinct content/style preservation in all modes, target settings/reference
lanes/canvases, inactive execution independence, two-slot rollback, stored config
immutability and historical single/pair replay. All tests synthetic, Python3.14,
private /var/tmp scratch with credential-free environment; no web automated tests.
Fresh final web build must match exact source set/hashes and remove scratch.

After local validation root replaces the mistaken release under the existing
redeployment authorization using committed source, private backup, idle gates,
API-first publication and metadata-only preservation/health/static checks.
