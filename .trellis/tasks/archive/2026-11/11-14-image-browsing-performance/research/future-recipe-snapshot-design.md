# Research: Future dataset recipe snapshots

- Query: Smallest durable, bounded snapshot model for future training sets, including full historical option inventory and zero-hit filtering without regressing paged metadata reads.
- Scope: Internal source and contract inspection only. No runtime private data inspected.
- Date: 2026-11-14

## Findings

### Recommended storage and retrieval boundary

Store a deduplicated `recipe_snapshots` list once in a dataset run's existing `style_experiment_runs.definition_json`, and put only an optional `snapshot_id` on each item's existing `RecipeRef`. No SQL migration is needed: the JSON definition is already immutable and has no schema-level JSON-field whitelist (`migrations/0003_style_experiments.sql:3-24`; `dataset_plan.py:270-295`).

This durable row survives run completion, individual job deletion and image purge. The only source deletion of `style_experiment_runs` is whole-experiment deletion (`generations.py:741-783`), which also deletes that experiment's jobs atomically. Individual job deletion touches only `generation_jobs` (`:1093-1121`). Thus a run-level snapshot naturally shares its set's lifetime. No separate global snapshot store, cross-owner references or image sidecars are required.

On experiment metadata `offset == 0` only, perform a dedicated owner/run-primary-key query:

```sql
SELECT json_extract(definition_json, '$.recipe_snapshots')
FROM style_experiment_runs
WHERE user_id = ? AND id = ?
```

Deserialize only the extracted bounded snapshot list. Do not call `RunStore.get()` or `_state()`: those load the entire definition and instantiate every item (`style_experiments.py:238-260`, `:358-364`). Later pages must not repeat snapshot extraction or validation. SQLite still internally parses the stored JSON to extract the field; the guarantee is no Python deserialization/Pydantic validation of the 4,000 items on review reads, and no repeat work on subsequent pages. A separate table/column would be needed to avoid even that one SQLite JSON scan, but is unnecessary for this change.

The existing metadata endpoint establishes owner visibility before returning any detail (`app.py:882-899`); the additional query must still include the same owner key. Missing run rows/old definitions/style experiments return no snapshots. Jobs created through other supported paths remain readable without a template. Loading snapshot metadata must never consult the current mutable `dataset_recipes` table.

### Exact proposed typed contract

A new small shared module such as `dataset_recipe_snapshots.py` avoids import cycles: it can import `DatasetRecipe` from `recipe_engine.py` (which does not import generations), while `generations.py`, `dataset_plan.py` and `style_experiments.py` import snapshot types. Retain `RecipeRef` in `generations.py`.

```python
class DatasetRecipeSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str              # canonical lowercase UUID pattern, same as RecipeRef.id
    recipe_id: str       # canonical lowercase UUID of source recipe; informational
    name: str            # nonblank, 1..100 characters
    recipe: DatasetRecipe

class RecipeRef(BaseModel):
    # existing id/name, with one new optional excluded-when-None field:
    snapshot_id: str | None = None  # canonical lowercase UUID pattern

class DatasetRunCreate(BaseModel):
    # existing fields ...
    recipe_snapshots: list[DatasetRecipeSnapshot] = []  # excluded when empty

class ExperimentDetail(BaseModel):
    # existing summary/items/next_offset ...
    recipe_snapshots: list[DatasetRecipeSnapshot] = []  # excluded when empty
```

TypeScript mirrors these fields with `recipe: Recipe`. An explicit full-recipe snapshot preserves partition/option/rule ids and labels, raw tags including placeholders, slot labels/value ids/tags, disabled/none choices, glossary and ordering. It does not need sampled counts; derive review coverage from frozen per-job draws and actual review populations. `SampleStats` cannot serve as image counts and is not needed for this requirement.

Use a client-generated UUID per accepted sample batch. All items from that accepted result share it. Same source recipe edited and appended again gets a new snapshot id, so identical partition/option ids from different template versions never merge silently. Repeated item references deduplicate by this id when assembling the run request. Content hashes/canonical cross-language hashing are unnecessary.

Suggested practical bounds, as an explicit new contract rather than an existing fact:

- At most 16 snapshots per run.
- Each serialized full recipe at most 1,048,576 characters, matching the existing recipe-save size contract (`dataset_recipes.py:79-85`, migration `0014_dataset_recipes.sql:10`).
- At most 4 MiB UTF-8 serialized bytes for the complete snapshot list; reject overflow before admission. This aggregate bound avoids 16 individually valid large recipes adding an unbounded first-page response. Apply the same server constants to synthetic tests and surface a readable front-end preflight error.
- Existing recipe limits remain: 40 partitions / 4,000 options total / 20 slots each with at most 100 values / 100 rules (`recipe_engine.py:98`, `:236-267`, `:486-487`).
- Reject duplicate snapshot ids and unresolved `item.recipe.snapshot_id`, and require the referenced snapshot's `recipe_id` to equal `item.recipe.id`. Omit unreferenced snapshots in the front-end collector; preferably reject them server-side to prevent wasting the bounded frozen definition.
- Do not require a saved recipe row: the editor intentionally permits sampling unsaved templates (`RecipeEditor.tsx:1474`), and recipe deletion must not invalidate retained snapshots. A client-declared snapshot has the same provenance trust as the already client-declared frozen items; it is not a signed proof of server sampling.

### Front-end flow and immutability

1. Extend `RecipeDraftResult` (`RecipeEditor.tsx:53`) with one snapshot captured from a deep clone of the exact recipe input that produced the accepted result. `SamplePanel` already ignores stale response keys (`:1397-1452`); preserve that check. Creating the snapshot only at accepted append/replace is sufficient; ordinary preview requests remain pure and unstored.
2. Add `recipeSnapshot?: DatasetRecipeSnapshot` to draft `DatasetEntry` as an in-memory shared object reference. Set `entry.recipe.snapshot_id` at the same time as attaching the shared snapshot. A deep clone at acceptance prevents later editor changes from mutating older draft entries; do not serialize a full recipe into every submitted `DatasetItem`.
3. `DatasetRunConfig.acceptRecipe()` (`DatasetRun.tsx:246-261`) assigns the shared object to all appended entries. Existing prompt edits via spread (`dataset-run.ts:51-54`) retain it. Append/replace naturally preserves or removes the appropriate snapshots with their entries; no parallel registry requiring garbage collection is needed.
4. `GenerationStore.startDatasetRun()` (`store.ts:513-562`) prepares items, collects only the selected entries' referenced snapshots, validates duplicate/conflicting ids and bounds, then passes the list to `StyleRunStore.startDataset()` (`style-run-store.ts:154-166`). Snapshot objects must be detached/frozen when constructing the request definition so the existing retained POST/reconciliation identity cannot mutate during a retry.
5. `api.ts:664-675` currently constructs an explicit allowlisted request body; add `recipe_snapshots` there or the new field will silently vanish. The TypeScript run definition gains an optional field even if ordinary run state responses omit it.
6. Review stores the snapshot catalog from the first accepted metadata page alongside the existing incremental items, clears it when the selection/pass resets, and uses `(snapshot id, partition id, option id)` for identities. For new sets, seed inventory from complete template definitions, then add image-hit counts as pages arrive. Labels/slot values/tags come from that specific immutable snapshot, never from the current saved recipe. Legacy items without `snapshot_id` retain the existing observed-draw fallback under a distinct historical-record scope.

`CharacterWorkflow.restoredEntries()` currently explicitly copies each optional draft field (`CharacterWorkflow.tsx:43-50`); if recipe snapshots can enter persisted workflow editor entries, extend its copy/types/serializer too. The ordinary style recipe editor currently feeds `DatasetRunConfig` only, so do not widen workflow persistence without tracing an actual path. Recipe additions to `DatasetEntry` alone are not a reason to rewrite every workflow schema.

### Durable state, continuation and retries

- `DatasetRunCreate.definition()` should serialize `recipe_snapshots` only when nonempty and sort it by snapshot id, so legacy definitions remain byte/structurally unchanged and list order does not cause a retry conflict.
- The current retry comparison JSON-loads both definitions and ignores only server-chosen seeds/renderer version (`style_experiments.py:296-315`). New nonempty snapshots must participate in this comparison. Reusing a run id with a changed recipe under the same snapshot id must yield `experiment_run_conflict`. Do not normalize away snapshot contents or mutate stored definitions.
- Add an internal `RunState.recipe_snapshots` with a default empty list and `exclude=True`, analogous to `item_seeds` (`:111-114`), if only server continuation needs it. `_state()` then hydrates it from the definition. This avoids repeating large templates in queue polling responses. Full typed validation on each run-state hydration adds some work; review detail must still use the dedicated projection query. If profiling later proves that hydration costly, address the informational snapshot read model separately rather than restoring per-page whole-run deserialization.
- `continuation_request()` rebuilds a new request from never-claimed items (`style_experiments.py:153-210`). Include the subset of snapshots actually referenced by the remaining items, preserving ids and exact contents. A continuation has its own experiment id and must not depend on its original run surviving.
- `group_parameters()` copies each item into job context (`:715-726`), which automatically retains `RecipeRef.snapshot_id`. Reruns preserve the source item and original experiment id (`reruns.py:62-116`), so they resolve against the original set's retained snapshot list; no full snapshot needs copying into rerun batch definitions or every job.
- Later metadata refresh must treat the snapshot list as part of the accepted pass, ignore stale fetches, and preserve the prior performance change's truthful partial/capped/error state. Counts cannot be called full-set while metadata is incomplete.

### Could a compact review catalog suffice?

For zero-hit lookup alone, a compact immutable catalog of partition ids/labels, option ids/labels/tags, slot ids/labels/value ids/tags, glossary and rule labels would suffice. It would avoid recipe engine cross-validation on read and drop conditions/resources/effects irrelevant to basic lookup. However, it would **not preserve the user's requested full generation-time template**, and effects/style additions can contain additional useful prompt tags. Reconstructing the full template from that catalog is impossible. Recommended scope: store the full recipe once; initially expose the bounded full snapshot only on page zero. A compact response projection can be added only if response/render profiling justifies that extra contract, while retaining the full frozen source in storage.

### Expected affected files

- `apps/api/src/novelai_api/dataset_recipe_snapshots.py` (new) — typed snapshot model, serialization/budget helper; no database schema change.
- `apps/api/src/novelai_api/generations.py` — optional `RecipeRef.snapshot_id`, detail snapshot field and/or dedicated owner-scoped snapshot extraction.
- `apps/api/src/novelai_api/dataset_plan.py` — create schema, reference/budget validation and immutable definition serialization.
- `apps/api/src/novelai_api/style_experiments.py` — internal state hydration and continuation preservation.
- `apps/api/src/novelai_api/app.py` — page-zero-only detail enrichment (or call a store projection with an explicit flag).
- `apps/api/contracts/openapi.json` — intentional public request/detail additions.
- Synthetic API recipe/dataset/run/detail tests — snapshot isolation, same-id conflict, duplicate/unresolved references, mixed edited versions, overflow, legacy empty omission, continuation and owner isolation. Add a 4,000-item detail work-count regression proving no run-item hydration for snapshot retrieval.
- `apps/web/src/recipe.ts`, `RecipeEditor.tsx`, `dataset-run.ts`, `DatasetRun.tsx` — typed accepted snapshot handoff and draft association.
- `apps/web/src/store.ts`, `style-run-store.ts`, `api.ts` — selected-entry collection and frozen/allowlisted POST propagation.
- `apps/web/src/ReviewGrid.tsx` plus a scoped lookup helper/component if needed — historical inventory, partial counts and exact snapshot-aware filtering; related review CSS as required.
- `.trellis/spec/backend/dataset-recipe-contract.md`, `dataset-run-contract.md`, `api-contract.md` and applicable review contract — durable snapshot/reference, legacy and read-cost guarantees.

## Related Specs

- `.trellis/spec/backend/dataset-recipe-contract.md` — pure sampling, immutable ids, legacy frozen-field omission and mutable saved recipes.
- `.trellis/spec/backend/dataset-run-contract.md` — frozen item definitions and retry semantics.
- `.trellis/spec/backend/durable-experiment-contract.md` — durable queue/continuation lifecycle.
- `.trellis/spec/backend/dataset-review-contract.md` — review populations and whole-set deletion.
- `.trellis/spec/frontend/viewer-cache-contract.md` — incremental metadata/cache ownership.

## External References

None required. SQLite JSON extraction is already used extensively by repository migrations and metadata queries; no new service or dependency is required.

## Caveats / Not Found

Bounds above are proposed implementation decisions, not pre-existing public guarantees. No measured live latency or private-data prevalence is asserted. Persisted full snapshots are private user recipe content and remain subject to the operator's no-inspection rule. Old sets cannot gain complete historical templates retroactively, and inherited draw records remain sampling traces rather than proof that final edited prompt/caption text contains every selected option.
