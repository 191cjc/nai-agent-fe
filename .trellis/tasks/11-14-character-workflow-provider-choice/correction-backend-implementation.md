# Both Content Pools: Backend Correction

Implemented the operator's clarified requirement: every new workflow launch
creates the two original content runs. `dataset_mode` now controls execution
provider only. All-GPT runs both content pools through GPT; all-NovelAI runs
both through Precise; missing/default both keeps the original mixed behavior.

## Changes

- `apps/api/src/novelai_api/character_workflows.py`: removed content-slot filtering.
  Each source config supplies its own items and full ordered style pool. The
  selected provider's config supplies execution parameters, sample count, seed,
  quality, concurrency or Precise settings. The converted pool synchronizes the
  execution style prompt to its own first style. Same-provider validation and
  definitions, including default mixed display names, remain unchanged.
- Cross-provider items retain all supported fields (ids, prompt, draws, recipe
  metadata) and only explicit canvases map by existing portrait/square/landscape
  orientation to target dimensions. Missing canvases remain absent; native custom
  canvases remain untouched. Neither saved config/editor state is modified.
- Only actual execution-service availability/settings are required, while both
  content pools must be valid. Every mode consumes two queue slots. Both runs,
  dependencies and launch still use the same rollback-capable write transaction.
  New launches populate both ids. Same-provider output names distinguish content
  pools and actual provider; mixed/default names retain their original form.
- Canonical mode omission, existing nullable history fields and original-operation
  replay remain unchanged. Already-accepted single launches stay single forever
  on replay, including after edits, provider loss, restart and deleted runs. No
  SQL migration, schema version, OpenAPI or scheduler change was needed.
- `apps/api/tests/test_character_workflows.py`: replaced mistaken single-content
  acceptance tests with all-mode two-content assertions and preserved historical
  single compatibility using synthetic pre-correction launch fixtures.

Supported metadata remains subject to existing character-plan validation:
per-item style/negative edits are rejected rather than silently discarded. This
correction does not add missing workflow recipe-snapshot catalogs or increase its
editor metadata limits. `RunState.lane` remains the authoritative actual provider;
existing `RunStore.get` omits the display name, so name assertions use the existing
`RunStore.name` lookup (the correct stored name is present in the queue/name table).

## Verification

Used the existing frozen Python3.14 environment, injected fake providers and
disposable synthetic databases. Each subprocess inherited only explicit PATH,
private TMPDIR/uv cache, offline/no-download controls and
PYTHONDONTWRITEBYTECODE=1; no credential/environment file was inherited or loaded.
Python TemporaryDirectory contexts created private scratch under /var/tmp and
removed it afterward. Final metadata-only scratch counts were zero.

From apps/api with those controls:

```sh
uv run --frozen --no-sync --extra test --extra lint python -m pytest -q -p no:cacheprovider tests/test_character_workflows.py tests/test_four_view_workflows.py tests/test_api_contract.py --basetemp="$TMPDIR/tests"
uv run --frozen --no-sync --extra lint ruff check --no-cache src tests
uv lock --check --offline
```

- Final focused workflow/four-view/exact OpenAPI suite: **63 passed**, 24.27s.
- Full source/test Ruff: passed. Offline lock: passed (26 packages).
- git diff --check: passed. Backend Python type checker: not configured.
- Distinct synthetic prompts/styles prove both source libraries survive every
  mode; per-source draw/value/recipe traces and all three explicit orientations
  plus omitted canvases survive projection. Native custom canvases stay unchanged.
- All-one modes accept with the inactive service absent and its execution-only
  settings invalid; missing/invalid content in either source still rejects.
  Selected execution/model/concurrency/version failures create zero partial work.
- One available slot rolls back every mode; exactly two slots accept both. Both
  same-provider fake execution lanes retain frozen traits/references/style rotation
  after draft edits. Original single/pair ids reconcile after mutable changes,
  restart and deletion without new counterpart work.

The independent checker owns the final integrated full suite. No real database,
media, caption, export, auth/environment content, protected log or live private
API was inspected. No paid call, frontend/helper/browser test, deployment,
service operation, commit, archive or journal action ran in this implementer.
