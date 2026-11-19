# Implementation plan

1. Backend schema: add `0022_dataset_collections.sql`, register in `db.py`
   (`SCHEMA_VERSION`, migration list, readiness probe if tables are probed);
   membership cleanup in `JobStore.delete_experiment`.
2. Backend store `collections.py`: create/update/delete/list/summary/detail rows,
   validation, limits.
3. Backend routes in `app.py`: CRUD, detail (decorate via `GenerationManager.views`
   like set detail), cleanup (factor existing set cleanup into a helper first).
4. Backend tests `tests/test_dataset_collections.py` with synthetic data only:
   migration, CRUD/validation/owner isolation, ordering across members,
   aggregated summary + cover, discard shared with source set, cleanup across
   members, set delete removes membership.
   Gate: `cd apps/api && TMPDIR=<private /var/tmp dir> pytest -q`.
5. Frontend API client + types; store changes in `saved-results.ts`.
6. `ReviewGrid` source prop, per-source caption saves, re-run hidden for collections,
   source-set label.
7. `SavedResults.tsx` collection section + merge-bar actions + export.
8. Web tests for store/grid changes (existing vitest patterns).
   Gate: web typecheck, tests and build per `apps/web/package.json`.
9. Spec: update `dataset-review-contract.md` (collections section) and
   `database-guidelines.md` migration range; add API to `api-contract.md` if it
   lists routes.
10. Review diff, commit on a new branch (ask before pushing / PR).

Rollback points: after step 4 (backend only, unused by UI); after step 8.
