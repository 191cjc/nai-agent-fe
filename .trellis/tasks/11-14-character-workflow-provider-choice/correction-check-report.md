# Corrected Provider Routing: Independent Check

Date: 2026-11-14. This check covers the operator-confirmed correction: retain
both original content pools as two training sets and route both through the
selected generation provider. Earlier single-content check/release reports
are historical and do not describe this corrected implementation.

## Findings (fixed)

None. The reviewer made no product or test changes.

## Findings (not fixed)

None. No unresolved implementation or specification findings were identified.

## Source and Contract Review

- New launch acceptance always projects both original content pools. Source
  items, prompts, styles and supported draw/recipe metadata remain distinct;
  the actual provider supplies generation settings, samples, concurrency and
  reference settings. Cross-provider explicit canvases map by orientation;
  omitted and same-provider canvases retain their existing semantics. Stored
  source configurations are not mutated.
- Both content pools are validated, while unused provider availability and
  executable settings do not block acceptance. All modes take two queue slots.
  Both runs, their dependencies and the launch use the existing write
  transaction, whose rollback covers second-insert failure.
- Original operation replay precedes current draft/version/provider checks.
  Historical nullable single launches remain single on retry after mode edits,
  restart, provider removal and run deletion. New acceptance supplies both
  legacy content-slot IDs; actual execution providers come from run lanes.
  Existing schema19 and public request/response shapes remain unchanged.
- The frontend always renders both source editors and retains source-specific
  defaults, selections and style pools. Used-provider settings appear once;
  counts and content validation use actual execution settings. Mode changes
  update only dataset_mode. Settings edits preserve saved source item canvases.
  History distinguishes content slots and accepted providers without guessing
  the provider of deleted runs.
- Save/flush, trait-review invalidation, uncertain-operation identity, dialog
  and protected-session cleanup were independently traced through the existing
  workflow store. Four-view preparation/corrections and prior image browsing/
  snapshot paths remain outside this correction.
- Current PRD/design/implementation and the workflow/API/database/deployment
  contracts agree with the corrected two-content behavior. No new migration,
  dependency, API snapshot regeneration or deployment-source edit is required.

## Verification

- Backend: Python 3.14.4, existing frozen environment, offline/no-sync full
  `python -m pytest -q -p no:cacheprovider --basetemp=<private scratch>/pytest`:
  **1397 passed in 213.89s**. Two existing third-party deprecation warnings
  concern Starlette/httpx and AnyIO; no failures or skips were reported.
- Backend lint: `uv run --frozen --no-sync --extra lint ruff check src tests
  --no-cache` passed. `uv lock --check --offline` passed (26 packages).
- Backend type checking: not configured; no Python type-check pass is claimed.
- Frontend independent `npm run lint` passed: ESLint and TypeScript no-emit.
  The implementer's fresh isolated locked `npm ci`, lint and production
  `/novelai/` build evidence was reviewed. Independently verified the exact
  **56-input** set and every SHA-256 in
  `correction-frontend-build-inputs.sha256` against final working source.
- Synthetic deployment regression: Python 3.14 unittest discovery over
  `deploy/tests`: **42 passed in 1.327s**. No live deployment was performed.
- `git diff --check` passed. Product/test hashes remained unchanged throughout
  the final integrated gate:

```text
02624f4118e601b8f6c010ec0318aed56ed4fc0d215c0e31ff8e889226c15bd4  apps/api/src/novelai_api/character_workflows.py
a622a9386cad1fc94e4dfcb1db2ebcdfc791fe1d16cfa9fe904bd69cda7d49f3  apps/api/tests/test_character_workflows.py
04ef074d61664aa1a8784981dff547de64c656c613714271d3a094d86cbd8e22  apps/web/src/CharacterWorkflow.tsx
```

All reviewer checks used explicit credential-free environments and private
disposable directories under `/var/tmp`, with TMPDIR set and cleanup completed.
The existing 3 GiB storage reserve was preserved. Only source, specifications,
built-in libraries and synthetic fixtures were inspected. No real database,
training/reference image, caption, export, protected log or authenticated live
API content was inspected. No frontend/helper/browser automated tests, paid
provider calls, service operations, deployment, commit, archive or journal
operations were performed by this reviewer. Real UI/provider interaction
remains operator acceptance; the checks above establish the synthetic and
static behavior only.
