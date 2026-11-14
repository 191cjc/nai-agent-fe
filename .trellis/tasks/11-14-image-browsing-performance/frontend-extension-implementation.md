# Future Recipe Hit Lookup: Frontend Implementation

Date: 2026-11-14. Source changes and local verification only. No deployment,
service operation, real-state migration, commit, paid request, real-data read,
browser preview or frontend/helper/browser automated test occurred.

## Changed Files

- `apps/web/src/recipe.ts`: shared full snapshot and compact recipe-reference
  types. `RecipeEditor.tsx` captures one detached exact-input snapshot with a new
  UUID when the current accepted sample is appended/replaced. `DatasetRun.tsx`
  shares that object across the batch's local entries.
- `dataset-run.ts`: optional shared draft snapshot and selected-entry collector;
  deduplicates by reference ID, rejects missing/conflicting source references,
  omits unused snapshots and runs readable count/size preflight. Wire items
  contain only the recipe reference, not the full template.
- `store.ts`, `style-run-store.ts`, `api.ts`: collect selected snapshots, detach
  nested item/snapshot values in the retained create definition, and explicitly
  allowlist `recipe_snapshots` in the dataset POST body. Typed first-page detail
  snapshots have a bounded structural guard in new `recipe-snapshots.ts`.
- `ReviewGrid.tsx`: accept first-page snapshots under the existing metadata-pass
  cancellation guard, build a memoized compact catalog and sparse image-hit map,
  and apply single-template scope plus existing OR/AND draw conditions. Preserve
  all previous metadata, thumbnail cache, selection, edit replay and purge code.
  Generic filter-result text distinguishes actual image tiles from records with
  no available image, and the pagination footer reports tile counts as items.
- New `review-draws.ts`: immutable template inventories, shared slot choice maps,
  deduplicated per-job draw keys, sparse successful-image coverage, and cached
  compact group lookup. New `ReviewDrawPanel.tsx` and `styles.css`: template and
  partition/attribute picker, zero-hit choices, searchable names/tags/IDs/glosses,
  per-group hit ordering, persistent selected conditions and bounded paging.

## Source Review

- Each sampling acceptance clones the exact still-current recipe; later editor
  changes cannot change earlier draft templates. Selected entries alone contribute
  one snapshot per ID, and uncertainty reconciliation retains a detached POST
  definition. Ordinary custom/text-import entries carry no invented snapshot.
- Zero-hit choices come from the corresponding complete frozen template. Template
  names and option IDs from different snapshots never merge. Scope changes clear
  incompatible word conditions; partition/attribute browsing retains same-template
  selections. Selected chips include the group label and remain removable when
  lookup text or the inspected group changes.
- Image coverage counts successful retained slots, including reruns, after the
  hide-discarded option. Per-job `(group,key)` deduplication prevents repeated fill
  slot values or repeated diagnostic records from counting one image twice.
  Failed/unfinished placeholders contribute zero but remain available for the
  pre-existing failure/rerun workflows; panel copy states that zero-image hits
  may still match such records. Purged slots are omitted via the shared retained
  index helper. Counts precede category/caption/draw filtering, as explained.
- Full source snapshots remain separate from frozen draws: edited prompts and
  reruns can differ from final caption text. The panel reports historical draw
  image coverage, not a final tag-frequency claim. Missing historical catalogs
  have an explicit observed-record-only fallback rather than fabricated zeros.
- A review finding exposed a potential shared-slot Cartesian expansion. The final
  design keeps one choice map per snapshot slot and references it from compact
  partition groups. It never creates/clones all partition×slot×value zero rows.
  Observed hits are sparse; lookup reuses shared choice-map results for equal
  residual terms. Only a chosen group's choices are materialized/sorted, at most
  80 mounted per page; all-template lookup mounts at most 40 matching groups per
  page. Every zero choice remains reachable through template/group navigation.
- Catalog/count memo dependencies are snapshots, loaded jobs/chips and discard
  visibility, not preview state. The memoized panel gets stable filter callbacks.
  First previews still start after the first accepted metadata batch, before later
  pages; snapshot receipt does not start any additional API/image request.
  Loading/capped/error states explicitly mark partial statistics and retain
  previous global-action completeness guards.

## Verification

1. Workspace ESLint and TypeScript no-emit passed after the compact-group rewrite.
2. Fresh private `/var/tmp/nai-recipe-web-build-*` stage passed locked
   `npm ci --no-audit --no-fund`, `npm run lint` and `npm run build` with
   `NAI_WEB_BASE_PATH=/novelai/`. The build process inherited only explicit PATH,
   scratch TMPDIR/npm cache/config paths, HTTPS registry and base path. No `.env`
   file, provider credential or private application file was copied/inherited.
3. The fresh staged gate was repeated after the final pagination count wording
   correction so its evidence binds the final product source. Exact locked
   package origins/integrities were checked (the existing lock uses
   public `mirrors.tencentyun.com` HTTPS tarballs). SHA-256 parity and exact staged
   source-file set matched all **56** explicit source/build inputs after the
   build. Scratch, dependency tree, temporary configs and cache were removed.
4. `git diff --check` passed. No automated frontend/helper/browser tests were
   added or run. Interactive operator acceptance and production performance were
   not measured.

Existing Vite main-chunk size advice remains. npm 11 also emitted its esbuild
install-script-policy notice; the locked build succeeded without changing that
policy. Backend normalized snapshot validation remains the authority for canonical
size/reference semantics; frontend preflight gives early readable bounds.
