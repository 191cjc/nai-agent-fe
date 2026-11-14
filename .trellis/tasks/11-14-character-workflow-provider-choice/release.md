# Authorized Release

The operator requested “重新部署吧” after the integrated code completion report.
This supersedes the earlier code-only/no-deployment restriction for this release.
Deploy the completed image-browsing performance, future-template hit lookup and
final dataset-stage provider-choice changes together. Preparation/corrections
remain unchanged. Normal committed-source staging, private backup, schema19
migration and API-first publication are included in the deployment request.

## Plan

- Commit the reviewed application/tests/spec/deploy changes as one integrated
  release unit. Keep the unrelated test-suite-simplification task excluded.
- Verify committed application inputs and the final frontend input manifest;
  run read-only source/host prerequisites and aggregate active-status gates.
- Use the documented redeployer with clean locked builds under private /var/tmp,
  private verified SQLite backup, guarded idle shutdown, explicit schema upgrade,
  exact running OpenAPI/readiness/401 validation and API-first web activation.
- Verify only allowed metadata/status/counts/checksums and public build assets;
  never inspect protected record values, generated/reference media or logs.
  Preserve configuration/private media. No paid provider checks.
- Record release id/source hash, non-content verification and final state here.
  No unrelated task cleanup, automatic archival/journal or remote Git push.

## Baseline Evidence

Final integrated code gate: 1381 backend tests, full Ruff/offline lock, 42
synthetic deployment tests, independent frontend source/ESLint/TypeScript checks,
and a fresh env-free locked production build with 56 exact source hashes.
See completion.md and check-report.md. No product edits since that gate.

## Result — Successful

Completed 2026-11-14; final metadata verification finished by 09:09 UTC.

- Source commit: `11de23710c8c8a4ecb98c3b3e889422e3daa57b1`.
- API and web release: `20261114T085153Z-11de23710c8c`, selected by both current
  pointers. No unrelated task was committed or deployed and no remote push ran.
- Independent committed-source audit passed, including exact 56-file web parity,
  API/tests/deploy parity, migrations18/19 and an isolated synthetic OpenAPI check.
  See `release-source-check.md`.
- Documented full redeployment completed successfully. Clean locked API/web
  builds ran under private `/var/tmp`; dependency installation was slow but
  progressed without service interruption during the build phase. Idle gates
  passed before the guarded stop; no run was stopped/recreated to force release.
- Verified mode0600 private SQLite backup:
  `/var/lib/novelai/backups/20261114T085153Z-11de23710c8c.sqlite3`.
  Backup schema17, all original table counts, integrity and foreign keys match
  the baseline. Backup contents were not inspected.
- Live database is schema19. All 19 pre-existing table counts are unchanged;
  only `experiment_membership` was added. Integrity and foreign-key checks pass.
  Aggregate job/run/preparation/advice counts were zero after verification.
- Every baseline protected original/reference/manifest file matches its old
  size and SHA-256: **23053 files**, **19836944806 bytes**. Checksums were computed
  without decoding/printing media or reading manifest/prompt content. Derived
  thumbnail sidecars were excluded from immutable-original checks.
- Operator configuration checksum, ownership, permissions and size are unchanged;
  no credential values were loaded, displayed or changed.
- Running exact OpenAPI, loopback/public readiness, unauthenticated401/no-store
  boundaries, public web entry and every static asset hash passed. The new API
  was validated before web activation. No private authenticated routes, images,
  protected logs or paid provider probes were used.
- Post-release source/host prerequisites pass. API/web pointers match, the
  temporary graceful-stop guard is removed and build/audit/metadata scratch has
  been removed. Private database backup remains in its intended backup directory.

Deployment succeeded with the three reviewed feature groups. Four-view
preparation and corrections retain their prior flow. No automatic task archival,
journal action, unrelated cleanup or provider configuration change was performed.
