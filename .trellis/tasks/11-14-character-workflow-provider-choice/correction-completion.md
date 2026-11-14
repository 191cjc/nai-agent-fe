# Both Content Pools: Corrected Completion

The operator corrected the earlier interpretation and explicitly selected:
“保留两套训练集，两套都用选中的服务生成（推荐）”. The earlier shipped
single-content implementation/report is superseded by this correction.

## Delivered

- All new launches retain both original content pools as two training sets.
  All-GPT routes both through GPT, all-NovelAI routes both through NovelAI,
  and mixed mode keeps each original provider. Each source retains its selected
  content, ordered style pool and supported metadata; used provider settings
  supply execution options/sample counts. Cross-provider explicit canvases adapt
  by orientation. Saved configs and same-provider definitions stay unchanged.
- Both runs/dependencies and launch are atomic, always requiring two queue
  slots. Both content pools are validated; unused provider services/executable
  settings do not gate creation. Existing common references/review/owner checks,
  canonical identities and immutable pending operation behavior remain.
- Both content/style editors are always visible. Used-provider settings render
  once, count previews include both pools and history reports actual provider.
  Four-view preparation/corrections, prior browsing/snapshot features and
  existing accepted work are unchanged. Historical singles remain historical
  singles on exact replay and are never expanded or regenerated.
- No SQL migration, OpenAPI, dependency or deployment-tool change is needed;
  schema19 and old history stay compatible. Product edits touch only workflow
  backend/tests and CharacterWorkflow.tsx. Specs/task artifacts were corrected.

## Verification

- Focused workflow/four-view/OpenAPI: **63 passed**.
- Independent full backend: **1397 passed**, 213.89s; Ruff and offline lock pass.
- Independent synthetic deployment regressions: **42 passed**.
- Frontend independent source/ESLint/TypeScript and fresh env-free locked
  /novelai/ production build pass. All **56** exact source inputs match
  `correction-frontend-build-inputs.sha256`; no source changed after validation.
- Private /var/tmp verification scratch was removed. No frontend/helper/browser
  automated tests, paid probes, real content inspection or lowered reserves.
  See correction-backend-implementation.md, correction-frontend-implementation.md
  and correction-check-report.md for evidence.

## Release State

Corrected code is ready for a committed-source release under the prior deployment
authorization. A metadata-only live check found an existing 100-item run still
generating (16 processed at observation). The deployment contract refuses busy
state; no job/run was stopped or rewritten and no release switch was attempted.
Finish source/commit verification, then resolve the idle release window without
interrupting paid work. The unrelated test-suite-simplification task stays excluded.

Corrected source was committed as `787f7725f8870da5ae594895f20aac0a4872c9db`.
Independent exact committed-source audit (56 web inputs, API/tests/deploy parity,
isolated synthetic OpenAPI/schema19) and host prerequisite check passed; see
`correction-release-source-check.md`. All source/audit scratch is removed.
At the final live status check the run had processed19/100, with one in-flight
generation. The operator was asked to choose waiting for completion or explicitly
stopping remaining generation after in-flight completion. No stop, service switch,
real migration or new deployment has been performed for this correction yet.

## Subsequently Authorized and Completed Release

The operator then said “可以部署了”. A new status-only check found zero active
work, so no task stop was needed. Corrected source787f772 was successfully deployed
as `20261114T102556Z-787f7725f887` for API and web. Schema remains19; private backup,
all20 table counts/integrity/foreign keys, configuration preservation and all23141
protected-file checksums passed. HTTP/OpenAPI/static checks passed and private
scratch was removed. See `correction-release.md`; the pending release notes above
are historical. No remote push or automatic archival/journal action was performed.
