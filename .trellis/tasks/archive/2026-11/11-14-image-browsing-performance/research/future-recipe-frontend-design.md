# Research: Future Recipe Snapshot Frontend Handoff

- Query: Where must generation-time recipe snapshots flow through the frontend so future training sets can show zero-hit template options and filter quickly?
- Scope: Internal source/spec inspection only. No actual database content, generated/reference images, captions, exports, runtime logs or API responses were inspected. No product files changed.
- Date: 2026-11-14

## Findings

### Creation pipeline and exact handoff points

1. `apps/web/src/RecipeEditor.tsx:53` defines `RecipeDraftResult` as sampled items, `{id,name}` recipe reference and replace mode. `SamplePanel` creates a cache key from the recipe/count/seed/ref/open state (`:1397`), fetches the complete deterministic sample at `:1429`, and hands that same result to `onGenerate` at `:1452`. This is the right freeze boundary: capture a cloned recipe together with its revision/snapshot identity only when the current successful sample is accepted. Do not look up the current saved recipe later.
2. `apps/web/src/DatasetRun.tsx:246` accepts a sampled batch; append mode can combine different recipes or different revisions of the same recipe, and renames colliding sampled item IDs. It currently retains only `result.recipe` on each draft entry (`:256`). Add a shared immutable snapshot descriptor here or in the result; all entries in one accepted batch may point at the same in-memory snapshot object. Replace mode discards the old entries automatically.
3. `apps/web/src/dataset-run.ts:31` defines `DatasetEntry`, and `datasetItems()` at `:123` serializes only selected entries after validation. The recipe wire projection at `:156` currently forwards `entry.recipe` unchanged. Keep the wire reference compact (`id`, frozen name, snapshot reference); do not accidentally serialize a full recipe on every item.
4. `apps/web/src/store.ts:513` constructs the parameters and calls `datasetItems()` (`:526`), then `runs.startDataset()` (`:559`). Collect/deduplicate snapshots from the same selected entries whose items were prepared here, then pass them as a run-level option. Snapshots from removed/unselected entries should not be submitted merely because they were sampled earlier.
5. `apps/web/src/style-run-store.ts:155` freezes a dataset definition and assigns a new run UUID. It currently shallow-copies each item and copies style/reference arrays, then stores the definition during create (`:168-176`). Deep-copy snapshot objects (using the existing clone helper or structured clone) at this boundary; avoid retaining mutable draft arrays in an uncertain submission's frozen definition.
6. `apps/web/src/api.ts:261` defines `ExperimentRunDefinition`, inherited by `ExperimentRunState`. `createDatasetRun()` at `:664` explicitly constructs an allowlisted POST body, so adding a type alone does not send a new run snapshot field. Add the field to this body and to the types. Existing unknown-outcome handling reconciles by reading run ID (`style-run-store.ts:224-240`); it does not resubmit or resample automatically.

### Snapshot identity and draft lifetime

- A saved recipe's ID alone is insufficient: the user can append a sample, edit the recipe, and append another sample with the same partition/option IDs. The run needs distinct frozen snapshot references for these revisions; equal IDs/labels must not silently merge revisions.
- Prefer one snapshot body per distinct revision, with a compact snapshot reference on each item. A deterministic identity over canonical snapshot content allows repeated batches of an unchanged revision to share one body. A per-sampling UUID is simpler but duplicates unchanged revisions and must remain stable across the frozen run definition.
- `RecipeEditor.tsx:20-43` already uses immutable history changes with `clone()`; `apps/web/src/recipe.ts:183` provides the shared `structuredClone` helper. Explicitly clone at accepted handoff so future editor changes cannot change an earlier batch's snapshot.
- Drafts are currently local component state (`DatasetRun.tsx:200`); this feature need not invent draft persistence. Defaults are empty for style recipes (`dataset-defaults.ts:5`) and character entries have no recipe metadata (`:9`).
- Existing prompt updates use object spread (`DatasetRun.tsx:79`, `:144`, `dataset-run.ts:51`), so a new snapshot descriptor survives ordinary editing and selection. `markEdited()` appends the edited draw marker but keeps other metadata.
- Plain text import/custom prompt creation (`DatasetRun.tsx:89-100`; `apps/web/src/prompt-io.ts:73`) intentionally creates entries without recipe draws or snapshots. Export/re-import is not a lossless recipe snapshot format; do not infer a template from the category string. Restore/default/replace clears obsolete draft snapshots naturally if snapshots are referenced only by entries rather than an unbounded separate cache.

### Existing review data flow and extension boundary

- `apps/web/src/ReviewGrid.tsx:350-377` fetches experiment metadata incrementally and publishes every accepted batch. A run-level snapshot inventory should be accepted once from an explicit response field (or separate owner-scoped metadata fetch), with the same controller/selection lifetime checks. Do not fetch a mutable recipe or block first-preview publication waiting for a full history scan.
- `apps/web/src/api.ts:234` owns `ExperimentDetailPage`; add the agreed snapshot response type there. `WorkspaceApi.experiment()` at `:630` already checks history item parameters but not recipe snapshots. Snapshot validation should fail safely and visibly; it must not silently label absent/malformed inventory as complete.
- `ReviewGrid.tsx:59-81` owns draw chip extraction and AND-across-groups / OR-within-group filtering. Extend this one path rather than adding an unrelated substring filter for template choices.
- Current count construction (`ReviewGrid.tsx:419`) counts every chip in every tile. It must deduplicate `(group,key)` within a job and count only successful retained real image slots; failed/queued null-index placeholders contribute no image hits. Apply hide-discarded as already done, include successful reruns as image coverage, and keep counts independent of category/caption/draw filters unless a new scope is explicitly shown.
- Initialize a catalog from the frozen snapshot's partitions/options, used slots/values, and rules with count zero, then add hits from the accepted metadata's actual frozen draws. This provides genuinely never-selected zero-hit options for future runs. Keep skip/removal/meta/style diagnostic outcomes distinct from template options. A source draw whose old option was withdrawn does not retain the old option ID, so do not parse its label to reconstruct a hit.
- Full recipe inventory makes search useful: query partition name/ID, option name/ID, original English tags, slot/value labels/IDs/tags, and optionally frozen glossary text. Reuse existing `glossOption()` (`recipe.ts:568`) if Chinese tag gloss lookup is desired; the editor already searches labels/IDs/tags/glosses (`RecipeEditor.tsx:255-260`). Labels remain display-only identity.
- Reuse `optionSlotIds()` (`recipe.ts:329`) to discover explicit attribute bindings, slot settings and legacy placeholders rather than inventing another slot-discovery function. Pair used slot IDs with `recipe.slots` to show value labels and zero-hit values for each relevant partition.
- Repeated IDs across different snapshots require snapshot-qualified identity. A simple UI is a snapshot/revision selector plus partition/option controls for the chosen snapshot; switching snapshot should clear or visibly preserve incompatible draw conditions and must never produce an impossible hidden AND between conditions belonging to different snapshots. An explicit snapshot filter should state whether it also narrows the grid before an option is selected.

### Performance and interaction safeguards

- Build catalog/chip/count indexes using `useMemo` on accepted metadata, snapshot inventory and hide-discarded. Preview Blob arrival must not invalidate these aggregates.
- Separate panel lookup text from the existing caption query. Searching the option list should not silently filter images until an option is selected. Keep selected-condition chips outside the lookup-filtered list so selections remain removable when a search hides their row.
- The panel's current markup (`ReviewGrid.tsx:798`) and CSS (`apps/web/src/styles.css:1001-1006`) wrap every observed chip without a bound. Use a bounded scrolling option list and partition/snapshot navigation or a result cap with an explicit more action so a large template does not create thousands of visible controls.
- Preserve page reset only when image filters change, existing selection across pages, stable server offsets, purge/cache invalidation, 60 shown tiles, four preview workers, and metadata-completeness guards on global batch actions.
- Until `metadataStatus === 'complete'`, option counts (including zeros) are partial; a displayed zero must not imply the complete run never hit it. Snapshot inventory completeness is distinct from image-hit completeness.
- Historical draws describe the source sample; edited prompts and reruns may no longer contain those final tags. Explain this briefly in user terms; the existing caption search remains the route for actual current training-text search.

## Files Found

- `apps/web/src/RecipeEditor.tsx` — deterministic cached sampling and accepted handoff freeze.
- `apps/web/src/DatasetRun.tsx` — recipe append/replace, draft entry editing and run launch.
- `apps/web/src/dataset-run.ts` — draft and wire-item projection plus edited marker.
- `apps/web/src/store.ts` — selected-item validation and run snapshot collection boundary.
- `apps/web/src/style-run-store.ts` — frozen submit object, unknown-outcome reconciliation and queue state.
- `apps/web/src/api.ts` — item/run/detail types and explicit dataset POST body.
- `apps/web/src/recipe.ts` — full recipe types, clone, slot discovery and tag glossary helpers.
- `apps/web/src/ReviewGrid.tsx` — progressive metadata, existing draw chips, counts and filters.
- `apps/web/src/styles.css` — current draw panel/chip layout.
- `apps/web/src/dataset-defaults.ts` / `prompt-io.ts` — no-snapshot default/custom/import paths that should remain valid.

## Related Specs

- `.trellis/spec/backend/dataset-recipe-contract.md` — immutable IDs, deterministic sample handoff, optional frozen fields and frontend lint/build/source-review verification.
- `.trellis/spec/backend/dataset-run-contract.md` — run lifecycle, idempotency, sampled items, reruns and continuation.
- `.trellis/spec/frontend/viewer-cache-contract.md` — progressive publication, partial states, selection-owned preview reuse and URL teardown.
- `.trellis/spec/frontend/style-experiment-contract.md` — caption query and preserved selection behavior.

## External References

None needed; all findings are grounded in repository source and contracts.

## Caveats / Not Found

- Final wire field names, canonical snapshot identity, run storage, continuation propagation and response retrieval are backend design decisions still being coordinated by the main session.
- No complete historical template snapshots exist in the present handoff. Operator explicitly prioritizes future sets, so no historical reconstruction or backfill is needed.
- Full templates can be large. Do not place one recipe body inside each `DatasetItem` or repeated generation job; avoid repeatedly returning it in every metadata page/queue poll if a bounded once-per-open lookup can satisfy the UI.
- No frontend/helper/browser automated test was added or executed. Future implementation verification must use source review, lint, TypeScript and a private env-free locked build, never real data previews.
