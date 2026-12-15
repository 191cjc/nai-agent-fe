# Historical Recipe Hit Review: Current UI Evidence

Date: 2026-11-14. Source-only investigation for the operator's follow-up:
“训练集的缩略图查看新增可以根据当时的模板，快速查询哪些提示词命中了多少次，并且能快速筛选”.
This does not reopen or replace the completed performance implementation. No
private database rows, media, captions, exports, API responses or logs were read.

## Existing Behavior

- `apps/web/src/ReviewGrid.tsx:59`: `drawChips()` derives options and slot-value
  chips solely from each item's frozen `draws`; it does not fetch a current
  recipe. Labels come from the frozen combined `partition：option` label.
- `ReviewGrid.tsx:75`: selection is OR within a partition/value group and AND
  across groups. Legacy items without draws do not match active draw filters.
- `ReviewGrid.tsx:401`: tiles include retained image slots and null-index
  placeholders for jobs that have not succeeded or contain no images. Fully
  purged jobs produce no tiles.
- `ReviewGrid.tsx:419`: the existing count pass increments once per chip per
  tile, after hiding discarded slots. It does not deduplicate repeated
  `(group, key)` values within the same image. It also counts the null-index
  placeholders despite the panel's “图片张数” wording.
- `ReviewGrid.tsx:782` and `:798`: “按随机词筛选” opens all observed groups,
  with option counts sorted descending and a clear action. There is no separate
  search for template/partition/option names, selected-filter summary, or explicit
  historical-template coverage explanation.
- `ReviewGrid.tsx:419`: counts are independent of the category/caption/draw
  filters; only hide-discarded changes their scope. A new UI must describe its
  count scope instead of implying it is the size of the current intersection.
- `ReviewGrid.tsx:260`: metadata completeness already distinguishes complete
  from loading/capped/error. New statistics must use this state and must never
  imply full-set counts before complete. Preserve the existing global-action
  guards and progressive first-preview path.
- `apps/web/src/styles.css:1001`: the current panel has a compact unbounded
  wrapped chip layout. Large templates need bounded scrolling and a quick
  lookup without changing image request scheduling.

## Smallest Candidate Boundary

Improve the existing review draw panel, rather than introducing another filter
mechanism. Use historical frozen draw IDs/labels, expose quick option lookup,
display a precise count unit and partial-result state, and make selected filters
easy to see/remove. Keep filtering by immutable IDs and preserve same-group OR /
cross-group AND. Do not consult the current mutable template to relabel past
draws or invent missing historical options. No image decoding is needed.

Expected UI files, subject to the operator's product-scope decision:
`apps/web/src/ReviewGrid.tsx` (owned count/filter data flow and controls),
`apps/web/src/styles.css` (bounded accessible panel), and the owning recipe/review
spec. A narrowly scoped module is justified only if it owns the draw identity,
deduplication and count contract together; avoid generic faceting infrastructure.

## Product Decisions

The request's “当时的模板” must be resolved against persistence findings in
`historical-recipe-source.md`. Distinguish observed historical draw coverage
from a complete template inventory including options that were never sampled.
Also distinguish frozen sampling hits from tag occurrences in final, possibly
edited captions. Neither a current recipe nor substring matching proves an old
template option hit.

Any proposal must state whether it counts images, generated entries, or actual
draw occurrences; reruns/multiple images/manual edits/removed draws affect those
units differently. Preserve existing search and selection semantics until that
scope is reviewed. This investigation does not authorize a new schema or a
historical reconstruction migration.
