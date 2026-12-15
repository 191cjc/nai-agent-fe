# Code Completion Record

Date: 2026-11-14. Implementation is complete in the working tree. The operator
explicitly requested code only and prohibited deployment while away.

## Delivered

- Schema18 `experiment_membership` projection, atomic validated historical
  migration and indexed scalar queries replace repeated history-wide JSON/model
  validation. Original rowid/large-decimal ordering, raw legacy identities,
  reruns, cover and summary semantics are preserved. Byte routes use narrow owned
  status/count metadata. The only public schema addition is `member_count`.
- Review metadata publishes each first/next 100-group batch immediately, bounded
  by the initial member count and 12,000 cap. Partial/capped/error states gate
  global actions. Accepted grid/detail edits replay over later pages; purge
  invalidates prior metadata/preview work before mutation.
- Browser WebP reuse is limited to 240 entries/16 MiB per open grid, with pinned
  visible URLs and bounded page-owned transients. Private server sidecars have
  256 MiB/8192-entry limits, atomic 0600 publication, safe deletion/retry and
  startup metadata accounting. Same-key misses coalesce before original reads.
- API/database/retention/review/cache/deployment-source contracts and meaningful
  synthetic regressions were updated. Existing original PNG, no-store, session
  authorization and permanent-purge boundaries remain in force.

## Verification

- Independent backend gate: **1345 passed**, full Ruff and offline frozen lock
  check passed. Two existing dependency deprecation warnings remain.
- A final additional 10,000-member target experiment case passed in the fresh
  **8-test** projection module, preserving the earlier unrelated-history cases.
  This changed only test data parameters; product code stayed identical to the
  full-suite gate, so no redundant full-suite rerun was performed.
- Frontend ESLint/TypeScript and a clean locked production build passed; all 53
  explicit source/build inputs matched the private staged tree. Existing Vite
  main-chunk size advice remains.
- Deployment-source tests: **21 passed plus 6 subtests**, all synthetic/mocked.
- Scoped implementation and independent review evidence is in
  `metadata-implementation.md`, `frontend-implementation.md` and `check-report.md`.
- Synthetic counters prove one returned request model for a one-row page despite
  10,000 owner-history rows, with no read-time legacy-context validation and no
  temporary page-sort tree. Restart/memory-eviction tests prove WebP reuse without
  original PNG reads/renders. Production latency is not measured.

Verification used private `/var/tmp` scratch, synthetic fixtures, offline fake
providers and no real database/media/log/API inspection. Scratch was removed.

## Operator Boundaries and Deferred Work

- No deployment, production migration, private-dataset backfill, service operation,
  Git commit, task archival or journal auto-commit was performed. Keep the task
  record available until a later authorized commit/finish operation.
- A future authorized release needs the explicit schema18 migration and compatible
  API before web. No migration has been run against the operator's real state.
- Existing offset pagination is not a transactional snapshot under earlier-ordinal
  concurrent inserts; the pass is finite. Directory-sweep accounting redesign,
  original-image transfer/streaming and persistent browser caching remain outside
  this task.
- The unrelated `11-13-test-suite-simplification` task was left untouched.

## Completed Follow-up: Future Template Hit Review

The operator approved prioritizing future sets and convenient data-model changes.
The complete generation-time recipe is now frozen once per accepted batch/version
in the durable run definition, with compact per-item snapshot references. This
extension adds no further SQL migration; the earlier performance schema18 work
remains undeployed. Template changes/deletion cannot alter a retained snapshot;
continuations preserve the remaining subset and reruns inherit original refs.

Thumbnail review now has “模板命中与筛选”: template/group navigation, complete
zero-hit choices, names/tags/id lookup, descending image counts and removable
same-template OR/AND conditions. Counts are successful retained images, once per
option/value per image, including reruns, honoring hide-discarded and excluding
purged/unavailable/failed placeholders. Partial counts are explicit; final edited
caption frequency is not claimed. Complete future draw traces replace silent
128-record truncation with the shared 1024 safety ceiling.

Snapshots arrive only on the first metadata page without Python whole-run item
hydration, and are absent from queue polling payloads. Compact shared slot maps,
sparse counts and paged group inspection avoid the reviewed Cartesian expansion;
at most 80 active choices or 40 search-group links mount at once. Progressive
previews, thumbnail reuse, selection, detail and purge behavior are preserved.

Final quality gate: **1363 backend tests passed**, all backend Ruff and offline
lock checks passed; frontend independent review, ESLint/TypeScript and the final
fresh env-free locked `/novelai/` build passed with SHA-256 parity for **56**
explicit inputs. Existing dependency deprecations and Vite chunk advice remain.
See `recipe-snapshot-backend-implementation.md`,
`frontend-extension-implementation.md` and `extension-check-report.md` for exact
checks, review fixes and limitations. No real data was inspected; no frontend,
helper or browser automated tests were run. All disposable verification trees
were private under `/var/tmp` and removed.

All code remains uncommitted. No deployment, production migration, service
operation, real-data backfill, task archive or journal auto-commit occurred.

## Subsequent Integrated Verification

The separately approved final dataset-stage provider choice is recorded in
`../11-14-character-workflow-provider-choice/completion.md`. Its final independent
gate includes this entire performance/snapshot working tree: **1381 backend tests**,
full Ruff/offline lock, **42 synthetic deployment-source checks**, independent web
source review/ESLint/TypeScript and a fresh env-free locked build with all **56**
final input hashes matching. It adds explicit schema19 without executing any real
migration; four-view preparation and corrections remain unchanged. All previous
code-only/privacy/no-deployment boundaries persist.

The operator later authorized deployment. The combined source was committed as
`11de23710c8c8a4ecb98c3b3e889422e3daa57b1` and successfully published as
`20261114T085153Z-11de23710c8c`; schema19, private backup, original table counts,
configuration preservation and all retained-file checksums passed. See
`../11-14-character-workflow-provider-choice/release.md`. Earlier no-deployment
statements describe the implementation stage; the later release was authorized.

The workflow follow-up was subsequently corrected to retain both original content
pools for every provider mode. The final combined gate passed1397 backend tests
and was deployed as `20261114T102556Z-787f7725f887`; earlier image browsing and
template-hit changes remain intact. See
`../11-14-character-workflow-provider-choice/correction-release.md` for private
backup, schema19/count/config and all23141 retained-file preservation results.
