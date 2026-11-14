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
