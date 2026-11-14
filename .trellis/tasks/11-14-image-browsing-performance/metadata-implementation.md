# Metadata Implementation Evidence

## Implemented Boundary

- Schema 18 adds `experiment_membership`, an owner/job-linked scalar projection.
  Its explicit administrative migration validates historical contexts using the
  former validator, preserves raw SQL-extracted legacy identities and original
  rowids, and atomically commits schema, streaming backfill and version marker.
  An interrupted backfill rolls back and can be retried; lifespan does not migrate.
- Job creation inserts membership in its transaction. Shared experiment queries,
  claims, conflicts, captions, cleanup membership and deletion use this projection;
  current status/count/name/discard/purge values remain live.
- Exact decimal ordering, original rowid tie-breakers, kind/reference semantics,
  historical image counts, reruns and distinct legacy total groups are retained.
- `ExperimentSummary.member_count` counts all matching experiment members across
  total groups, including reruns, using a grouped window sum. Other count semantics
  are unchanged. The reviewed OpenAPI delta contains only this integer property
  and its required-field declaration.
- `JobStore.image_metadata(user_id, job_id)` loads only owned status/image count.
  `own_image_job` gates PNG/WebP routes without full request deserialization;
  existing original availability and final purge gates remain. The root session
  owns the separately integrated lazy-thumbnail route cache calls.
- Source-only redeploy schema support accepts version 18; no deployment command,
  production migration, live state/service operation or commit was performed.

## Synthetic Verification

All pytest invocations used Python 3.14 with `PYTHONDONTWRITEBYTECODE=1`, provider
keys removed (including `NAI_GPT_IMAGE_API_KEY`), `-p no:cacheprovider`, and private
`tempfile.TemporaryDirectory` roots under `/var/tmp` removed on completion.

1. Focused generation/run/auth/name/delete/discard/rerun/caption/projection run:
   228 passed and one newly added image-route fixture failed because it declared
   two samples but returned one synthetic image. The fixture was corrected to
   one sample and explicitly asserts successful fake generation.
2. Projection/API snapshot/provider request/comments/snapshots/GPT/four-view run:
   **142 passed**. This rerun includes the corrected asset-route regression.
3. After refining member_count for inconsistent-total legacy histories, the fresh
   projection module passed **7 tests**, including 1,000/10,000-owner-history
   cases, atomic migration failure/retry, exact summaries/order and byte routes.
4. `deploy/tests/test_redeploy.py`: **21 passed, 6 subtests passed**. These tests
   use invented SQLite/Git trees and mocked host commands only.
5. Ruff from `apps/api` with `--no-cache` passed changed backend modules/tests and
   source redeploy files using the package configuration. `git diff --check`
   passed. The root session owns the final full-scope quality gate.

The new suite is `apps/api/tests/test_experiment_membership.py`. Its page-read
regression forbids read-time legacy context validation, counts full request
deserialization (one returned model for limit 1 despite 10,000 history rows), and
checks indexed exact ordering without a temporary page-sort tree. Measurements
are deterministic work/plan checks, not a claim of production wall-clock speed.

## Remaining Integration

The root session must finish full-suite/lint/lock checks and whole-change review.
Production schema migration/backfill and real interactive acceptance remain
unperformed under the operator's explicit code-only/no-deployment instruction.
