# Execution and Validation

The user selected the dataset-only alternative after scope review. Implement now
without another confirmation gate; code-only/no-deployment/no-commit restrictions
persist.

- [x] Backend mode default/legacy omission; selected-only atomic admission and
  nullable launch projection; schema19 preserving migration; latest readiness and
  source preflight; synthetic workflow/migration/API tests and OpenAPI review.
- [x] Frontend persisted three-way selector, selected-only editors/validation and
  capability gate, accurate launch labels/history, nullable-id response guards;
  lint/TypeScript and source review.
- [x] Independent Trellis check for request/save/admission/history dataflow,
  migration/replay/rollback/owner invariants; local fixes and final full backend
  Python3.14 pytest/Ruff/offline lock plus synthetic deploy-source tests.
- [x] Final private `/var/tmp` env-free locked web build with explicit source-file
  and SHA-256 parity; remove scratch. Never weaken3GiB reserve or run frontend,
  helper/browser automated tests or real provider checks.
- [x] Update workflow/API/database/deployment executable specs and completion
  evidence; leave changes uncommitted/unarchived and never run live migration,
  deployment, services or automatic journal actions.

Backend checks: frozen uv extra test/lint, PYTHONDONTWRITEBYTECODE=1, private TMPDIR
and caches, pytest -p no:cacheprovider, Ruff --no-cache, uv lock --check --offline,
Python3.14. Strip provider credentials; use source fixtures/fake providers only.
Frontend checks: npm run lint and fresh private env-free npm ci/build with /novelai/
base, explicit sources excluding .env/private files. Deploy-source tests are
synthetic/mocked and do not call deployment entrypoints against real state.
