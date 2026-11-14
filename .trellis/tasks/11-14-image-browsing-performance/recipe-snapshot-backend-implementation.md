# Future Recipe Snapshot Backend Implementation

Date: 2026-11-14. Code and synthetic local verification only; no deployment,
real-database migration/backfill, service change or commit.

## Delivered

- `dataset_recipe_snapshots.py`: strict full `DatasetRecipeSnapshot` records,
  canonical UUID identities and serialization, a 1,048,576-character per-recipe
  limit and 4 MiB canonical UTF-8 aggregate budget.
- `dataset_plan.py`: optional maximum-16 snapshot list, unique/resolved/source-id
  reference checks, normal draw/rule/slot membership validation, unused-snapshot
  rejection and canonical ordering in the immutable run definition. Empty legacy
  definitions remain unchanged. No saved recipe row is required and no SQL
  migration is added.
- `generations.py`: compact optional `RecipeRef.snapshot_id`, additive optional
  detail catalog, and owner/run-primary-key snapshot-field projection. Job
  parameters retain compact references rather than full recipes.
- `style_experiments.py`: snapshots hydrate as already-validated raw private
  metadata, omitted from recurring public queue responses. Continuation copies
  only the versions referenced by its remaining items. Changed full snapshot
  content participates in existing retry-conflict identity; list order does not.
- `app.py`: only experiment detail offset zero extracts/returns snapshots, after
  the existing owner visibility check. Later pages perform no catalog query.
- `recipe_engine.py`: remove silent 128-record truncation; sampler and dataset
  item models share the 1024 trace ceiling, above current structural maxima,
  with display label lengths retained. This prevents future catalog counts from
  silently missing late rule/option records.
- `contracts/openapi.json`: intentionally adds the snapshot model, create/detail
  fields and compact reference; raises the published draw bound to 1024. Existing
  performance changes, including `member_count`, remain intact.

## Verification

All commands used Python 3.14.4 via the existing frozen environment, offline
fake-backed tests, `PYTHONDONTWRITEBYTECODE=1`, no pytest/Ruff caches, and private
`/var/tmp/nai-recipe-snapshot-backend.*` directories with `TMPDIR` and
`UV_CACHE_DIR` pointing inside. Provider credentials were removed from the child
environment. Disposable directories were deleted by `TemporaryDirectory` after
each verification run. No real record/image/caption/export/log/API content was
accessed, and no paid provider was contacted.

From `apps/api`:

```sh
uv run --frozen --no-sync --extra lint ruff check src tests/test_dataset_recipe_snapshots.py --no-cache
uv run --frozen --no-sync --extra test python -m pytest -q tests/test_dataset_recipe_snapshots.py tests/test_dataset_runs.py tests/test_dataset_recipes.py tests/test_recipe_engine.py tests/test_api_contract.py -p no:cacheprovider --basetemp="$TMPDIR/pytest"
```

Result: Ruff passed; **124 tests passed**, including **17 new snapshot cases**.
Two existing Starlette/httpx and AnyIO deprecation warnings remain. The exact
OpenAPI snapshot test passed after intentional generation using explicit sentinel
settings; schema generation created no SQLite file.

The new tests establish snapshot independence after mutable recipe change/delete
and database-object restart, compact item/rerun references, private queue state,
mixed-version retry neutrality/content conflict, rejected invalid/oversized
catalogs, UTF-8 aggregate accounting, self-contained continuation subsets and
foreign-owner rejection. A synthetic 4,000-item run's first one-job detail page
validates exactly one returned generation request without `RunStore.get`; the
second page validates one further request and performs no catalog read. A
140-record sample preserves all late rule hits and roundtrips into a new run.

## Remaining Review

The independent reviewer still owns the final full backend pytest/Ruff/lock gate
and cross-layer frontend handoff check. There is no configured Python type
checker. Snapshot projection incurs one SQLite JSON field scan at page zero,
but no Python whole-run item/model hydration on the review route. Historical
templates cannot be recovered for pre-feature sets, per approved future-only
scope. Real browser acceptance and deployment remain operator work.
