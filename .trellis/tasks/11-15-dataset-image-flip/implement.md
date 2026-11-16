# Implementation Plan

## Planning Gate

- [x] Read relevant source, guideline indexes, dataset review, API, database, workspace, export, and cache contracts.
- [x] Confirm reversible replacement without duplicate samples with the operator.
- [x] Persist converged PRD, design, execution plan, research, and implement/check manifests.
- [x] Operator explicitly approved the latest final scope summary with “开始” before task activation.

## Ordered Execution

1. Activate this task after final approval; load Phase 2.1 context and dispatch a Trellis implement agent with this task path and explicit ownership of API/web feature files and synthetic backend tests. Preserve pre-existing edits and all other task directories. Read `trellis-before-dev` before edits; child-side context pull is the fallback if native context injection is unavailable.
2. Implement schema20 mirror marks, readiness, owner-scoped batched reads, idempotent protected writes, purge serialization, view metadata, and cover orientation. Update OpenAPI and TypeScript definitions together. Use the existing auth/error/store conventions.
3. Implement shared mirror lookup, detail actions and busy/error state, selection-owned review patches, grid/cover/current-result presentation, and caption guidance. Review progressive metadata, close/navigation/logout and purge boundaries.
4. Extend existing PNG sanitizer and Save ownership handling, then pass fresh job/index mirror state from the shared ZIP builder. Preserve dimensions, metadata removal, abort behavior, and original image caches.
5. Add focused synthetic backend regressions for state/isolation/lifecycle and upgrade/restart/backup. Reuse existing fake fixtures; never run queries against real records or inspect real image/export content.
6. Dispatch an independent Trellis check agent after implementation. Review all affected source and repair evidenced issues. Verify public schema/consumer parity, stable index handling, stale response guards, restore, and export orientation exactly once.
7. Update owning specs with the final executable mirror contract, record actual validation and limitations, and use finish-work for task/session closure. Commit only task-owned changes when the workflow permits; never stage unrelated operator changes. Deployment is excluded.

## Validation

Use private disposable directories created by `mktemp -d /var/tmp/nai-image-flip-XXXXXX`; set `TMPDIR` to that directory for tests and remove all such directories when finished. Never change the storage-reserve checks.

Backend, from `apps/api`, using Python 3.14 and frozen declared test/lint extras:

```sh
uv sync --frozen --python /usr/bin/python3.14 --extra test --extra lint
env -u NAI_NOVELAI_MCP_TOKEN -u NAI_CODEX_API_KEY -u NAI_DANBOORU_SEARCH_API_KEY -u OPENAI_API_KEY -u CODEX_API_KEY uv run --frozen --extra test --extra lint python -m pytest -q
uv run --frozen --extra lint ruff check src tests
uv lock --check --offline
```

Run the focused mirror/API/migration/review regressions first, then the existing backend suite once feature code settles. Python type checking is not configured. Intentionally regenerate OpenAPI using existing schema-only synthetic settings on Python 3.14; do not create/connect to a real DB.

Frontend, from `apps/web`:

```sh
npm run lint
```

Build from an allowlisted source/config/lockfile copy under the private verification directory, without `.env*`, with a clean process environment and production `NAI_WEB_BASE_PATH=/novelai/`. Use the locked dependencies and `npm run build`; keep outputs outside the operator home. Review canvas mirror matrix, Save orientation invalidation, grid metadata replay, covers, cache reuse, all ZIP entry points, and session/purge races independently. Do not add frontend/helper/browser automated tests or perform private runtime browsing.

## Review and Rollback Points

- Schema/API: preserve immutable generation inputs and source PNG bytes; original image routes retain original-byte semantics. Roll back source changes as a coherent unit, never delete real marks or downgrade a real schema.
- UI/export: share one mirror predicate and one sanitizer; no double transform, stale downloads, text/badge mirroring, sample duplication, or weakening of discard/purge checks.
- Before completion: record exact check results, outstanding operator interaction acceptance, and removal of `/var/tmp` verification artifacts. No deployment or paid probes.

## Implementation Change Boundary

The missing behavior is a durable image-level horizontal mirror that is consistently reflected by review and browser export. Its owners are existing review metadata in the API and existing image rendering/sanitization in the web.

- Backend ownership: `apps/api/src/novelai_api/{app.py,generations.py,db.py}`, additive migration `0020_mirrored_images.sql`, OpenAPI snapshot, focused synthetic tests, and only necessary existing migration assertions. These own persistence, validation, batching, compatibility, and backend verification.
- Frontend ownership: `apps/web/src/{api.ts,result-images.ts,saved-results.ts,SavedResults.tsx,ReviewGrid.tsx,png-export.ts,ImageActions.tsx,dataset-export.ts,App.tsx,store.ts}` and the existing stylesheet if necessary. These own shared marks, view lifetime, coherent displays and exports. Only touch files whose behavior actually requires it.
- Main session owns task/spec updates, integration review, final quality verification and finish-work. No unrelated source refactor, external upload/export tools, real records/images, deployment, or changes to other tasks. Existing concurrent changes in specs and journals must be preserved.

## Completed Execution

- [x] Phase2 implementation dispatched with explicit backend/frontend ownership.
- [x] Schema20, protected mutations, batched mark/cover metadata and synthetic regressions complete.
- [x] Single-image mirror/restore, coherent previews and shared sanitized Save/ZIP complete.
- [x] Independent full-scope check complete; corrected only an old additive-field test expectation.
- [x] Backend regression coverage, Ruff, offline lock, frontend ESLint/TypeScript, env-free staged production build and source manifest checks complete; see `verification.md` for exact results.
- [x] Executable mirror contract and relevant API/database/review/cache references synchronized.
- [ ] User confirmation of the single concrete work-commit plan.
- [ ] Work commit, followed by archive/journal finish-work bookkeeping.
