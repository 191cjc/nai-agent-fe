# Corrected Two-content Provider Release

The operator explicitly authorized deployment after reviewing the corrected
two-training-set implementation: “可以部署了”. A fresh metadata-only status
check found zero active jobs, runs, preparation and advice operations. No running
task was stopped or rewritten by the assistant.

## Source and Gates

- Source: `787f7725f8870da5ae594895f20aac0a4872c9db`.
- Published API/web release: `20261114T102556Z-787f7725f887`.
- The correction retains both original content pools in all modes and routes
  both through GPT, both through NovelAI, or their original separate providers.
  Four-view preparation/corrections and accepted historical work are preserved.
- Final integrated gates: 1397 backend tests, Ruff/offline lock, 42 synthetic
  deployment tests, frontend source/ESLint/TypeScript and fresh locked build.
  All 56 exact frontend input hashes/set match. Independent committed-source
  OpenAPI/source audit and host preflight passed. No product changes since.
- No new SQL migration; database stays schema19.

## Preservation Baseline

Private /var/tmp metadata verification captured schema19, all20 table counts,
integrity/foreign-key status, configuration checksum/ownership/mode/size, and
**23141** original/reference/manifest file sizes and SHA-256 values covering
**19919889689 bytes**. Derived thumbnail sidecars are excluded. No media was
decoded/viewed, no private record/text/payload/env values or protected logs were
inspected, and no paid verification request was issued.

The documented redeployer builds from the fixed commit with clean locked
dependencies, checks idle state again, stops with its graceful no-kill guard,
takes a private verified backup, starts/verifies API before web activation,
and verifies public entry/static hashes plus readiness and401/no-store boundaries.

## Result

**Successful**, final preservation verification completed by 2026-11-14 10:41 UTC.

- The documented redeployer completed clean locked builds, repeated idle gates,
  guarded shutdown, private backup, API-first validation and web activation.
- Verified private mode0600 database backup:
  `/var/lib/novelai/backups/20261114T102556Z-787f7725f887.sqlite3`.
  Backup/live schema19, every original table count, integrity and foreign-key
  metadata match the baseline. Active status counts were zero at verification.
- Every baseline protected file matches its original size/SHA-256: all 23141
  files and 19919889689 bytes passed. Configuration checksum, size, ownership
  and permissions are unchanged; no credential values were inspected or changed.
- Exact running OpenAPI, loopback/public readiness, unauthenticated401/no-store
  and public web entry/every static asset hash passed. Both current pointers
  select the published release; post-release host/source prerequisites pass.
- The temporary graceful-stop guard is gone. Build/audit/metadata scratch was
  removed; the intended private database backup remains. No paid probe, media
  decode/view, protected log or private authenticated API inspection was used.
- No running task was stopped/recreated, no schema20/new migration or provider
  configuration change occurred, and no remote Git push, unrelated cleanup,
  automatic task archive or journal operation ran.

The corrected two-content behavior is now live. Four-view preparation/corrections,
earlier browsing/template-hit improvements and existing accepted runs remain intact.
