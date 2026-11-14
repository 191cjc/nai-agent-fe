# Independent Corrected Release-source Audit

Result: **PASS**. Audited correction commit
`787f7725f8870da5ae594895f20aac0a4872c9db` on 2026-11-14 against the final
validated working source and committed frontend build-input evidence.

## Committed-source Parity

- The committed `correction-frontend-build-inputs.sha256` equals its working
  copy. Its exact set is all 50 committed files under `apps/web/src` plus the
  six explicit package/config inputs: `eslint.config.js`, `index.html`,
  `package-lock.json`, `package.json`, `tsconfig.json` and `vite.config.ts`.
  All **56** manifest SHA-256 values equal both Git blobs and current working
  bytes. There are no omitted committed public assets.
- All **60** API source/schema/contract/dependency inputs, **47** API test files
  and **11** deployment-source files match their committed blobs. Those source
  scopes have no tracked or untracked working changes.
- This commit changes exactly three application/test files:
  `apps/api/src/novelai_api/character_workflows.py`,
  `apps/api/tests/test_character_workflows.py` and
  `apps/web/src/CharacterWorkflow.tsx`. Their committed SHA-256 values equal
  the final integrated gate hashes in `correction-check-report.md`.
  The previously completed **1397-test** backend, Ruff/offline-lock,
  frontend ESLint/TypeScript and **42-test** synthetic deployment gates
  therefore apply to this committed source. The unchanged full suites were
  not repeated.
- `0018_experiment_membership.sql` and
  `0019_workflow_dataset_modes.sql` are present and unchanged. This correction
  adds no migration or public API snapshot change.
- The unrelated `.trellis/tasks/11-13-test-suite-simplification/` is absent
  from the committed tree. Its untracked files were not opened or changed.

## Isolated Committed OpenAPI Check

Exported only committed API source/dependency files, the committed OpenAPI
snapshot and its source-only contract regression into a private mode 0700
directory under `/var/tmp/nai-correction-release-source-check-*`.

Used the existing frozen **Python 3.14.4** environment with an explicit
credential-free environment, stage-only `PYTHONPATH`, scratch `TMPDIR` and
bytecode generation disabled. Verified the imported package came from that
committed stage and `SCHEMA_VERSION == 19`, then invoked the existing
`test_openapi_contract_matches_snapshot_without_database_or_provider_calls`
against an empty disposable synthetic directory.

The generated deterministic OpenAPI matches the committed snapshot exactly,
and the synthetic directory remains empty. The isolated check exited 0 and
all private audit scratch was removed. One existing Starlette/httpx dependency
deprecation warning remains.

## Findings and Boundaries

No committed-source discrepancy or unresolved release-source finding. This
audit wrote only this report and made no product/spec edits. It performed no
deployment, service operation, real migration, commit, archive/journal or paid
provider call. No real database/media, runtime environment/authentication,
protected log or live API content was inspected. Active paid work was neither
stopped nor otherwise changed. Root owns release scheduling and host metadata
verification separately.
