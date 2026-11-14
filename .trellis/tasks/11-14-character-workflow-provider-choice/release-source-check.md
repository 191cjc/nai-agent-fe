# Independent Release-source Audit

Result: **PASS**. Audited commit
`11de23710c8c8a4ecb98c3b3e889422e3daa57b1` on 2026-11-14 against the final
checked working source and committed frontend build-input evidence.

## Committed-source Parity

- The committed `frontend-build-inputs.sha256` equals its working copy. Its
  exact file set is all 50 committed `.ts`/`.tsx`/`.css` files under `apps/web/src`
  plus six explicit inputs: `eslint.config.js`, `index.html`, `package-lock.json`,
  `package.json`, `tsconfig.json` and `vite.config.ts`. All **56** committed blob
  SHA-256 values equal the final build manifest and current source bytes. There
  are no committed public assets omitted from that source set.
- All **60** API source/schema/contract/dependency inputs, **47** API test files,
  and **11** deployment-source files match their committed blobs. The checked
  application paths have no tracked working-tree changes; the earlier 1381-test,
  Ruff/lock and 42-test deployment-source gate therefore applies to this source.
- Both required migrations are committed and match the checked source:
  `0018_experiment_membership.sql` and `0019_workflow_dataset_modes.sql`.
- The unrelated `.trellis/tasks/11-13-test-suite-simplification/` is absent from
  both this commit's changed paths and its complete tracked tree. Its untracked
  working files were not opened or changed.

## Isolated Committed OpenAPI Check

Exported only committed API source, the committed OpenAPI snapshot and its
source-only contract regression into a private mode0700 directory under
`/var/tmp/nai-release-source-audit-*`. No `.env`, application state, image or
operator configuration was staged.

Using the existing frozen Python 3.14 environment with explicit stage-only
`PYTHONPATH`, scratch `TMPDIR`, `PYTHONDONTWRITEBYTECODE=1`, locale/PATH and no
provider credentials, invoked the existing
`test_openapi_contract_matches_snapshot_without_database_or_provider_calls`
against an empty synthetic path. Verified the imported package came from the
committed stage and `SCHEMA_VERSION == 19`.

The generated deterministic OpenAPI equals the committed snapshot exactly;
the synthetic directory remains empty. All private audit staging was removed
afterward. One existing Starlette/httpx dependency deprecation warning remains.
No full suite was repeated because the checked source is unchanged.

## Findings and Boundaries

No source discrepancy or unresolved release-source finding. This audit made no
product/spec edits and performed no deployment, service, migration, commit,
archive/journal or paid-provider operation. It inspected no real database/media,
protected logs, runtime env/auth or private API responses. Root owns deployment
and host metadata verification separately.
