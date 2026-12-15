# Dataset Provider Choice: Independent Quality Review

Date: 2026-11-14. Reviewed the approved final dataset-stage provider choice
together with the existing uncommitted image-browsing/snapshot changes. Code and
synthetic local verification only; no deployment, service operation, real-state
migration, commit, archival/journal action, paid call or private-data access.

## Findings (fixed)

None. No reviewer product-code changes were necessary.

## Findings (not fixed)

No unresolved in-scope defects or product decisions remain. Existing dependency
deprecation warnings and Vite main-chunk advice remain outside this feature.
Interactive acceptance and production latency/provider behavior were not tested.

## Source and Contract Review

- `WorkflowDraft.dataset_mode` defaults to `both` and omits that default from
  canonical serialization. Browser POST/PUT and uncertain-save comparison share
  the same omission. Saved single modes survive reload, and mode switching
  preserves both provider configurations, full editor entries and trait review.
- Only the final dataset stage contains the selector. Preparation/correction
  provider gates, prompts, frozen reference projection and scheduler remain
  unchanged. Selected editors, launch errors and service-capability gates use
  the selected mode; one-provider mode does not require the inactive service or
  executable configuration. Existing structural draft validation remains.
- The existing save loop flushes and acknowledges the saved mode before creating
  the unchanged `{operation_id, expected_version}` launch body. Pending identity,
  version and body are retained after uncertain outcomes; no automatic paid retry
  or new request identity was introduced.
- Backend admission derives selected branches from the saved draft, retains
  common coherent-view/review/reference/owner checks, and creates all selected
  frozen runs, dependencies and launch in one write transaction. One branch uses
  one unfinished-run slot; the existing pair still needs two and fully rolls back
  when the second cannot fit. Lane/reference definitions reuse existing builders.
- Original operation replay precedes current draft version/provider/configuration
  validation, both before and within the write transaction. Mode/config edits,
  provider removal, restart and deletion cannot replace accepted branch ids or
  create replacement runs.
- Required nullable launch ids encode historical selection independently of the
  current draft. Null ids hide unrequested branches; nonnull ids with null run
  state retain the deleted message and no recreation. Shared browser validation
  covers launch POST, single GET and paged history, rejecting missing/invalid ids,
  both-null ids and runs without matching ids. Existing branch Stop/review/caption/
  export behavior remains intact.
- Migration19 preserves explicit launch rowids, every existing column (including
  request/snapshot text), owner/workflow FK and composite PK. Its nullable columns
  and at-least-one-id CHECK publish with version19 in one transaction. The source
  preflight supports19 and refuses unsupported20; no real migration was run.
- Synthetic tests cover both single-provider modes, inactive absent/nonexecutable
  configs, selected failures, last-slot admission, queue refusal, original replay
  after edits/provider loss/restart/deletion, and full migration preservation,
  failed rebuild rollback, repeat migration, constraints and online backup. Existing
  pair/four-view/auth/Origin/owner regression coverage remains in the full gate.
- Reviewed OpenAPI declares optional/default-both `dataset_mode` and required
  nullable run ids. Backend API schema equality passes in the final full suite.
  Current frontend source hashes independently match all56 final build inputs.

## Verification

Backend commands used the existing frozen environment on **Python3.14.4**. A
private mode0700 `TemporaryDirectory` under `/var/tmp/nai-provider-check-*`
supplied `TMPDIR` and `UV_CACHE_DIR`. The subprocess environment contained only
explicit PATH/locale, private scratch/cache, offline/no-download uv controls and
`PYTHONDONTWRITEBYTECODE=1`; provider credentials and `.env` were not inherited.
Tests used disposable synthetic databases/files and injected fake providers.

From `apps/api`:

```sh
uv run --frozen --no-sync --extra test --extra lint python -m pytest -q -p no:cacheprovider --basetemp="$TMPDIR/pytest"
uv run --frozen --no-sync --extra lint ruff check src tests --no-cache
uv lock --check --offline
```

From the repository root:

```sh
apps/api/.venv/bin/python -m unittest discover -s deploy/tests -q
git diff --check
```

- Full backend pytest: **1381 passed**, 222.69 seconds. Two existing
  Starlette/httpx and AnyIO deprecation warnings remain.
- Full backend Ruff: **passed**.
- Offline frozen lock: **passed**, 26 packages resolved in8ms.
- Deployment-source unittest: **42 passed**, 1.640 seconds; synthetic/mocked only.
- Backend Python type checking: **not configured**, not reported as passed.
- Independent frontend source review and `npm run lint` (ESLint and TypeScript
  no-emit): **passed**, with a separate private `/var/tmp/nai-provider-web-check-*`
  TMPDIR/npm cache/config and an explicit credential-free environment.
- Final fresh env-free locked `/novelai/` production build: **passed**, per
  `frontend-implementation.md`; independently confirmed all **56** current input
  SHA-256 hashes match `frontend-build-inputs.sha256`. The reviewer made no web
  edits after the staged build. No frontend/helper/browser automated tests ran.
- `git diff --check`: **passed**.

Both reviewer temporary trees were removed by Python context-manager cleanup;
the implementer's final build report confirms its separate stage/cache/config
cleanup. No storage-reserve threshold was weakened. These checks establish source
and synthetic behavior, not production latency or private interactive acceptance.
