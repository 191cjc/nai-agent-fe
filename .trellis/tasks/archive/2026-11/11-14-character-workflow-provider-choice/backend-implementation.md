# Backend Implementation

Implemented final dataset-stage selection only. `WorkflowDraft.dataset_mode`
defaults to `both` and omits that default in canonical storage, preserving old
create/save identities. Launch derives branch selection from the acknowledged
saved version, requires only selected providers/executable settings, creates one
or two existing dataset runs and their launch atomically, and stores null for an
unrequested branch. Original operation replay remains before current draft,
version, provider, media or executable-config validation; deleted requested runs
retain their original ids and are not recreated. Preparation, correction and
the existing execution lanes are unchanged.

`WorkflowLaunch` requires nullable branch-id fields and rejects both-null ids.
Projection skips absent branches while retaining existing deleted-run behavior.
The OpenAPI review changed exactly `WorkflowDraft` (optional enum/default) and
`WorkflowLaunch` (required nullable ids); prior performance/snapshot schemas are
preserved.

Schema19 explicitly rebuilds only `character_workflow_launches`, preserving its
column order, explicit rowid, every stored value, composite primary key and
owner/workflow foreign key. The schema adds nullable branch ids and an at-least-
one-id CHECK. The table replacement/version publication commit together. Latest
schema expectations and source-only deployment status preflight now accept19;
the migration18 interrupted-backfill assertion still expects17, and the new
migration19 rollback test correctly expects18. No operator database was opened
or migrated.

## Files

- `apps/api/src/novelai_api/character_workflows.py`
- `apps/api/src/novelai_api/db.py`
- `apps/api/src/novelai_api/migrations/0019_workflow_dataset_modes.sql`
- `apps/api/contracts/openapi.json`
- `apps/api/tests/test_character_workflows.py` (18 new parameterized cases)
- Latest-version-only assertions in auth, discards, experiment membership,
  four-view workflows, GPT parallelism, prompt comments/snapshots, provider
  requests and style runs.
- `deploy/redeploy.py`, `deploy/tests/test_redeploy.py` (one new synthetic case)

## Validation

Used the existing Python3.14 environment with frozen/offline dependencies.
Each check ran in an environment containing only PATH, private TMPDIR/uv cache,
PYTHONDONTWRITEBYTECODE=1 and UV_NO_PROGRESS. Provider credentials and `.env`
were never inherited/read. Python-managed private `/var/tmp/nai-provider-backend-*`
directories were removed after every command; final metadata count was zero.

- `uv run --frozen --offline --extra test --extra lint python -m pytest -q
  -p no:cacheprovider tests/test_character_workflows.py
  tests/test_four_view_workflows.py`: **45 passed**, existing dependency
  deprecation warnings only.
- `uv run --frozen --offline --extra test python -m pytest -q
  -p no:cacheprovider tests/test_api_contract.py ../../deploy/tests/test_redeploy.py`:
  **24 passed, 6 subtests passed**, existing dependency deprecation warnings only.
- `uv run --frozen --offline --extra lint ruff check --no-cache src tests`:
  passed.
- `uv lock --check --offline`: passed.
- `git diff --check`: passed.

New meaningful boundaries: canonical legacy omission and config/review-preserving
mode saves; each single provider with missing or inexecutable inactive config;
selected provider/config/items/styles/version rejection without partial state;
last queue slot succeeds for either single while full queue rejects; immutable
replay after mode edit/provider removal/reopen/deleted selected run; changed
operation input conflicts. Existing paired rollback and both-lane execution
tests still pass.

Synthetic18->19 testing first interrupts SQL after table rename and verifies
rollback of version, original launch values/rowids and NOT NULL constraints.
Successful/repeated migration compares every rowid/value in workflows, revisions,
dependencies, launches, runs and jobs; checks PK/FK/history order and original
operation replay; permits each nullable single and refuses both-null, duplicate
and foreign-workflow inserts. Online backup preserves all resulting launch rows
and readiness. Deployment tests accept19 and reject20 without live commands.

The full integrated backend gate belongs to the independent checker. No Python
type checker is configured. No frontend/helper/browser tests, real providers,
production data, deployment, services, commit, archive or journal actions were
used. Existing dirty performance/snapshot work and concurrent frontend edits
were preserved.
