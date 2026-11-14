# Research: Historical recipe source for thumbnail hit counts

- Query: Do retained dataset runs contain their generation-time recipe template or sampling statistics, and what can thumbnail statistics recover faithfully?
- Scope: Internal source/spec inspection only; no real records, images, captions, exports, browser/API data or protected logs accessed.
- Date: 2026-11-14

## Findings

### Full historical template and SampleStats are not retained

- `apps/web/src/RecipeEditor.tsx:53` defines `RecipeDraftResult` as sampled `items`, recipe `{id, name}`, and replace mode. `SamplePanel` forwards only these fields (`:1452`), dropping the complete recipe and `SampleResult.stats`.
- `apps/web/src/DatasetRun.tsx:246` maps sampled items to draft entries with their draws, style/negative edits, recipe reference and shape. It does not retain the recipe object or sampling seed/statistics (`:255`).
- `apps/web/src/dataset-run.ts:31` defines draft recipe metadata as draws, edits and `{id,name}` only. `prepareDatasetItems` serializes those fields (`:156`) into the ordinary `DatasetItem`.
- `apps/api/src/novelai_api/generations.py:200` defines `DatasetDraw`, and `:227` defines `RecipeRef` with only id/name. `DatasetItem` (`:234`) has no recipe template, template version, glossary or full option inventory.
- `apps/api/src/novelai_api/dataset_plan.py:160` accepts frozen items. `DatasetRunCreate.definition()` (`:270`) serializes parameters, items, optional per-item seeds/styles/character configuration; there is no independent recipe/template or SampleStats field.
- `apps/api/src/novelai_api/style_experiments.py:238` loads these same stored items into `RunState`; `group_parameters()` (`:716`) copies the specific item into each generated job's `ExperimentContext`. `JobStore.experiment()` (`apps/api/src/novelai_api/generations.py:1072`) returns paged jobs, so the retained draw snapshot is directly available on the existing metadata path.
- Sampling is explicitly pure and not stored (`apps/api/src/novelai_api/app.py:504-515`). `SampleStats` exists (`recipe_engine.py:1132`), but is returned to the preview only. It is also calculated before overflowing sampled prompts are omitted (`:1217-1251`), so even a retained preview statistic would need a defined population before use as generated-image coverage.
- Saved recipe rows are mutable current recipes (`dataset_recipes.py:23`, `:103-114`), not version history. Migration `0014_dataset_recipes.sql:3-5` explicitly says runs freeze draws and remain unchanged when recipes are deleted. Loading a current recipe by id cannot establish its historical contents.

### Frozen draw semantics

- `Sampler._fill()` (`recipe_engine.py:912`) substitutes selected slot tags into content and selected slot labels/tags into display labels. The resulting label is `partition label: resolved option label`, with the full-width colon (`:936`). An option with no label falls back to its resolved tags, then `无`.
- `_record()` (`recipe_engine.py:1079`) records active surviving draws as partition id, option id, resolved label and selected slot **ids** in `values`. Draw labels are capped at 100 characters; at most 128 draw records are emitted (`:1104-1106`). The snapshot therefore does not guarantee all choices or full underlying prompt/tag text survive.
- Skips use the actual partition id, pseudo-option `-skip`, and a reason `invisible`, `condition`, `conflict` or `removed` (`:1089-1093`). They are outcomes, not selected template options.
- Withdrawn draws use pseudo-option `-removed`, a human display label mentioning the removed draw, and `by:<withdrawing id>` (`:1094-1097`). The removed option id and its slot values are not preserved in those records, so reliable counts by the original removed option cannot be reconstructed from them.
- Rule hits use partition `-rule`, option rule id; region-dependent style removals use `-style`/`region-removed`; child flags use `-meta`/`child` (`:1098-1103`). Multiple different removed style tags share one option id, so an image-hit statistic must deduplicate matching chip keys per job/image rather than count every record as another hit.
- Fill partitions can have multiple active draws (`recipe_engine.py:955-987`). Slot values can repeat across those draws; count a given option/value once per image if reporting image coverage. Raw draw occurrences are a different metric.
- Manual draft content edits preserve draws and append `-meta`/`edited` once (`apps/web/src/dataset-run.ts:48-54`). Counts based on draws describe historical sampling, not guaranteed final caption tokens.
- Reruns preserve their source item's draws/recipe reference and set `rerun_of` (`apps/api/src/novelai_api/reruns.py:62-116`). Prompt edits change `item.prompt` without adding the draft `edited` marker (`:89`); thus absence of that marker does not prove the final prompt still matches the draws. Reruns add generated images, but must not be treated as additional original template sampling trials if reporting sampling frequency.

### Feasible scope from existing historical data

- The faithful immediate feature is an improved searchable, grouped **historical draw-hit / image coverage** browser sourced solely from frozen draws. Existing partition/option ids support exact filtering; labels support human lookup. Show observed options and slot ids, plus explicitly separated diagnostic outcomes. Do not pretend the observed inventory is a complete historical template.
- Zero-image hits can be shown for an option observed on a failed/queued/discarded/purged job when the inventory is built from all loaded frozen metadata and the count population excludes those jobs/images. An option never observed anywhere cannot be recovered as an original zero-hit template option.
- Complete historical option/tag/slot-label inventories, including genuinely never-selected options, require a new frozen template snapshot contract for future runs. Older runs cannot be backfilled accurately from current saved recipes. Such a contract is a distinct cross-layer scope decision, not merely a front-end lookup.
- Progressive metadata loading from the existing performance change must remain useful: counts over accepted metadata need explicit partial/capped/error labeling, and no global batch action may silently become safe before metadata is complete. Image success, discarded/purged status, originals versus reruns, and “once per image” versus “raw occurrences” must be explicit metric decisions.

## Files Found

- `apps/web/src/RecipeEditor.tsx` — preview response and narrowed handoff to the dataset draft.
- `apps/web/src/DatasetRun.tsx` / `dataset-run.ts` — frozen draft metadata and manual-edit flag.
- `apps/api/src/novelai_api/recipe_engine.py` — draw records, withdrawal/skip semantics and ephemeral preview statistics.
- `apps/api/src/novelai_api/dataset_plan.py` — durable dataset definition serialization.
- `apps/api/src/novelai_api/style_experiments.py` — durable state hydration and per-job context.
- `apps/api/src/novelai_api/generations.py` — public item/draw types and paged experiment metadata.
- `apps/api/src/novelai_api/reruns.py` — inherited draw metadata on edited reruns.
- `apps/api/src/novelai_api/dataset_recipes.py` and migration `0014_dataset_recipes.sql` — mutable saved recipes, with frozen runs independent of deletion.

## Related Specs

- `.trellis/spec/backend/dataset-recipe-contract.md` — immutable ids, optional frozen draw fields, pure sampling and source-only privacy requirements.
- `.trellis/spec/backend/dataset-review-contract.md` — image lifecycle, discard/purge and review filtering.
- `.trellis/spec/frontend/viewer-cache-contract.md` — progressive metadata completeness and bounded image browsing.

## External References

None required; all conclusions come from repository source and contracts.

## Caveats / Not Found

No complete generation-time template snapshot or retained SampleStats was found in the canonical editor → draft → durable definition → job context → experiment detail path. No real runtime data was inspected to confirm storage prevalence. Historical label snapshots can be truncated and are display-only; never use them as stable identity or parse them to infer missing option ids, full tags or slot definitions.
