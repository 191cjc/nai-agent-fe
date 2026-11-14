# Code Completion Record

Correction: this historical record describes the superseded single-content
interpretation. The operator later required both original content pools using
the selected provider; see `correction-completion.md` and current PRD/design.

Date: 2026-11-14. Final dataset-stage provider selection is implemented in the
working tree. The operator explicitly excluded view preparation and corrections
and requested code/local verification only. Prior image-browsing performance
and future-template hit lookup changes remain intact and uncommitted.

## Delivered

- Saved `dataset_mode` selects GPT only, NovelAI only or both (legacy default).
  Default omission preserves old canonical create/save/retry identities. The
  launch request shape is unchanged and derives selection from an acknowledged
  saved version. Four-view preparation, corrections and advice retain their
  existing provider behavior.
- Admission validates only selected providers/executable configs, uses one or
  two queue slots and creates all requested runs, dependencies and launch in
  one transaction. Original operation replay precedes current mutable checks;
  later mode/config edits, provider removal, restart or deleted runs cannot
  create replacements.
- Required nullable launch ids distinguish unrequested from deleted branches.
  The browser saves a three-way selector, retains both configs and trait review,
  renders selected editors/history only and validates nullable id/run consistency.
  Existing per-branch Stop, review, caption and export actions remain in place.
- Explicit schema19 migration preserves every old launch value, rowid and
  owner/workflow PK/FK while allowing one nullable id and prohibiting both null.
  Migration/version publication are atomic. Source-only deployment preflight
  accepts19 and refuses future versions; no real migration was executed.
- Workflow/API/database/deployment and linked index specs document the new
  executable contract. Implementation evidence is in `backend-implementation.md`
  and `frontend-implementation.md`; independent review is in `check-report.md`.

## Verification

- Focused workflow/four-view tests: **45 passed**. API contract and synthetic
  deployment-source checks: **24 passed, 6 subtests passed**. Backend Ruff and
  offline frozen lock passed. Python type checking is not configured.
- Final integrated backend gate: **1381 passed**, 222.69 seconds; full Ruff and
  offline frozen lock passed. Independent deployment-source unittest discovery:
  **42 synthetic cases passed**. Existing dependency deprecation warnings remain.
- Independent frontend source review found no unresolved issues; independent
  final ESLint/TypeScript also passed. Fresh env-free
  locked `/novelai/` production build, ESLint and TypeScript passed. All **56**
  final explicit inputs match the staged source set/SHA-256 manifest in
  `frontend-build-inputs.sha256`; main/checker independently verified it.
- Synthetic migration tests cover failed rebuild rollback, every old row/value,
  explicit rowids/order, canonical identities, PK/FK/check constraints, repeated
  upgrade and online backup. Provider tests use offline fake providers only.
- Disposable verification directories are private under `/var/tmp` with TMPDIR,
  explicit credential-free environments and cleanup. No `.env`, real database,
  media, caption, export, protected log or live API content was inspected. No
  frontend/helper/browser automated tests or paid calls were added or run.
- Final source whitespace check passed. All implementation/reviewer scratch was
  removed. Existing Vite chunk advice and npm install-script policy are unchanged.

## Operator Boundaries

No deployment, production migration, service operation, Git commit, task archive
or journal auto-commit was performed. The task remains available in progress
until a later authorized commit/finish operation. The unrelated
`11-13-test-suite-simplification` task was left untouched.

A separately authorized future release requires the compatible schema19 API
before the matching web; this record grants no release authorization. Local
synthetic checks establish code behavior, not production latency or interactive
provider/image acceptance.

## Later Authorized Release

The operator subsequently requested redeployment. Source
`11de23710c8c8a4ecb98c3b3e889422e3daa57b1` was committed and successfully published
as API/web release `20261114T085153Z-11de23710c8c`, including schema17→19 upgrade,
private backup and metadata/checksum preservation verification. This later
authorization supersedes the earlier code-only restriction for that release;
the implementation-stage record above remains historical. See `release.md` and
`release-source-check.md` for results. No remote push or automatic archive/journal.
