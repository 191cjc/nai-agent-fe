# Backend Quality Guidelines

## Scope / Trigger

Use these checks for `apps/api` changes, including request models, provider
adapters, SQLite migrations, the advice runner and dependency updates. The
configuration is in `apps/api/pyproject.toml`; browser compatibility is captured
in `apps/api/contracts/openapi.json`.

## Commands

Run from `apps/api` with `uv` on **Python 3.14**, the production interpreter
(`/usr/bin/python3.14`). `pyproject.toml` still allows 3.12+, but the OpenAPI
snapshot embeds interpreter-specific HTTP reason phrases (3.14: "Unprocessable
Content", "Content Too Large"), so regenerate and verify it on 3.14. If the
project `.venv` was created with another interpreter, recreate it with
`uv sync --frozen --python /usr/bin/python3.14 --extra test --extra lint`, or
point `UV_PROJECT_ENVIRONMENT` at a separate 3.14 environment:

```sh
uv sync --frozen --extra test --extra lint
env -u NAI_NOVELAI_MCP_TOKEN -u NAI_CODEX_API_KEY -u NAI_DANBOORU_SEARCH_API_KEY -u NAI_GPT_IMAGE_API_KEY -u NAI_GEMINI_RELAY_TOKEN -u OPENAI_API_KEY -u CODEX_API_KEY uv run --frozen --extra test --extra lint python -m pytest -q
uv run --frozen --extra lint ruff check src tests
uv lock --check --offline
```

Prefer the unified low-priority gate from the repository root (`nice -n 15`,
`ionice -c 2 -n 7`, scrubs all `NAI_*`, `OPENAI_API_KEY` and `CODEX_API_KEY`):

```sh
./scripts/check.sh fast      # ruff + unit/contract pytest + deploy tests + web test/typecheck
./scripts/check.sh security  # security/migration pytest
./scripts/check.sh changed   # gates scoped to git status paths
./scripts/check.sh full      # full suite (add --parallel only when host is idle)
```

The `[project.optional-dependencies].test` extra includes `pytest-xdist` (used by `./scripts/check.sh full --parallel` with `-n 2`) and `pytest-cov` (reporting only, e.g. `--cov=novelai_api --cov-report=term:skip-covered`; no hard coverage percentage gate). Production installs use `uv sync --frozen --no-dev`, so test extras never enter `/srv/novelai/releases`.

`tests/conftest.py` enforces strict offline guards (`httpx`, `urllib.request`,
`asyncssh`, non-loopback sockets plus reserved Colab bridge ports `2302` and
`2400-2410`, and `subprocess` unless marked `@pytest.mark.allow_subprocess`;
loopback SSH tests require `@pytest.mark.allow_loopback_ssh`). Standard
`database` fixtures clone a session-scoped pre-migrated SQLite template via
`tests/support/db.py::clone_migrated_db`; explicit migration, upgrade, umask,
symlink and permission tests must still call `Database.migrate()` directly.

Disk-store tests exercise the real 3 GiB free-space reserve. Create private
disposable test, build and release-verification directories under `/var/tmp`,
never under the operator's home directory, and remove them after use. Set
`TMPDIR` to that disk-backed test directory when `/tmp` is a smaller tmpfs;
do not weaken the storage reserve to pass tests. `tests/conftest.py` does this automatically: unless
`TMPDIR` is already set, each pytest session runs in a private
`/var/tmp/novelai-api-tests-*` directory that is removed when the session ends.

Ruff checks `E`, `F`, `I`, `UP` and `B`, targets Python 3.12 and uses a
100-character line limit. No Python type checker is configured; do not report
type checking as passed. Install the declared lint extra when Ruff is missing;
an unavailable local wheel cache is not a successful lint result. Dependency
downloads are separate from the tests' offline provider behavior.

## Contracts

- Tests use disposable SQLite paths and injected providers, `httpx.MockTransport`
  or fake SDK event streams. Never load `.env.local`, inherit provider credentials
  for a model turn, or contact a paid endpoint from an automated check.
- Use `create_app(settings, database, image_provider=..., tag_search=...,
  advice_runner=...)` for explicit test dependencies. Fixtures use fake HTTPS
  origins so the Secure cookie and mutation `Origin` checks remain exercised.
- Keep the checked-in OpenAPI snapshot deterministic and credential-free.
  A public request/response change requires intentional snapshot review and a
  check of `apps/web/src/api.ts`; never regenerate a snapshot merely to hide
  an unexplained test failure.
- Before releasing from a shared dirty workspace, verify the snapshot against
  an isolated export of the exact commit, not only the mutable working tree.
  A concurrent feature can leak a different validation bound into a regenerated
  snapshot even when its runtime source is excluded from the commit. Compare
  schemas structurally, correct only the evidenced mismatch, and verify the
  release source file set and checksums against the final Git tree.
- Apply local lint fixes without changing behavior. Public interfaces, runtime
  isolation guarantees and deployment topology require a task/design decision.
- Express route dependencies as `Annotated[UserInfo, Depends(require_user)]`
  rather than a `Depends(...)` default value. This satisfies Ruff `B008`
  without global suppression; the OpenAPI snapshot guards the public contract.
- Keep prompts, access tokens, sessions and upstream errors out of diagnostic
  output. Assertions may use sentinel credentials to prove their absence.

## Validation & Error Matrix

| Check | Required result |
| --- | --- |
| Existing suite and behavior regressions | All tests pass against fakes and disposable data |
| Ruff over `src tests` | No violations; do not skip tests from lint scope |
| Frozen dependency install / lock check | Declared dependencies and lock agree |
| OpenAPI regression | Exact reviewed snapshot match, typed errors, no configured secrets |
| Missing lint tool | Install declared extra or record an incomplete quality gate |
| No configured Python type checker | Record not configured, not passed |
| Actual NovelAI/Codex behavior | Separate runtime integration gate; fake tests do not establish it |

## Good / Base / Bad Cases

- Good: change pagination bounds and add API tests for valid boundaries,
  rejected queries and owner-scoped page contents; then review the snapshot.
- Base: `test_openapi_contract_matches_snapshot_without_database_or_provider_calls`
  builds the schema with sentinel settings and verifies it creates no SQLite
  file and exposes no credentials.
- Bad: replace a fake with a configured paid provider to make a test pass,
  suppress a Ruff rule globally for a local fix, or claim a successful real
  model turn based on mocked events.

## Tests Required

Add regressions for a changed contract or a concrete behavior bug; use the
existing suite for mechanical fixes instead of adding implementation-mirroring
tests. Shared helpers live under `tests/support/` (`db.py`, `core.py`, `runs.py`, `comfy.py`), and `database` / `private_key` fixtures live in `tests/conftest.py`. The suite now spans 70+ modules grouped by pytest layer markers (`unit`, `contract`, `security`, `migration`, `integration`, `slow`); the table below highlights core boundary owners (not an exhaustive module list):

| Module | Assertion points |
| --- | --- |
| `tests/test_auth.py` | Token digests, cookie flags, revocation, origin checks, private DB/backup modes |
| `tests/test_generations.py` | Owner isolation, seed resolution, pagination, deletion, bounded jobs, injected memory cache, restart/backup |
| `tests/test_image_retention.py` | Private durable images, expiry, capacity reservations, owners and filesystem safety |
| `tests/test_purged_images.py` | Stable per-image memory/disk removal, pending retry, owner/current-set scope, restore/render races and schema13 restart |
| `tests/test_style_plan.py` | Exact tokenizer/decimal/Cartesian parity, neutral weights, Unicode and plan limits |
| `tests/test_style_runs.py` | Durable claim/Stop/recovery, failed continuation, seed, idempotency, fairness and migration3 |
| `tests/test_prompt_sections.py` | Strict hidden editor metadata, effective projection, history/backup/restart, frozen run metadata and legacy omission |
| `tests/test_prompt_snapshots.py` | Private immutable snapshot CRUD, owner/Origin/no-store, pagination/idempotency, schema4 migration and backup/restart |
| `tests/test_mcp_images.py` | Schema compatibility, PNG validation, safe errors and no retry of uncertain paid outcomes |
| `tests/test_provider_requests.py` | Exact pre-call arguments, owner isolation, unavailable legacy records, schema5 migration and backup/restart |
| `tests/test_account_balance.py` | Strict Anlas allowlist, read-only MCP/deadline/caps, cache singleflight/cancellation and authenticated no-store route |
| `tests/test_tags.py` | NSFW normalization, deadlines, decoded-size caps, concurrency and validated upstream `Retry-After` |
| `tests/test_advice.py` | Explicit input only, structured output, observed tool rejection and child cleanup |
| `tests/test_api_contract.py` | Deterministic snapshot, documented errors and secret-free schema |
| `tests/test_recipe_style.py` | Shared style-edit normalization, weighted selectors and normalized count/length limits across recipe effects and dataset items |
| `tests/test_dataset_recipes.py` | Recipe CRUD, sample-to-queue integration, content-only captions and dataset-specific style exclusions |

Keep detailed syntax matrices in `test_recipe_style.py`; sample-to-queue tests
retain representative weighted multi-tag and nested-weight cases. OpenAPI's exact
snapshot owns route/status/field literals; retain separate privacy/policy invariants
and runtime error checks in `test_api_contract.py`. Before deleting an overlapping
case, identify its surviving assertion and compare collected IDs so cross-test
imports cannot silently remove unrelated coverage.

## Wrong vs Correct

- Wrong: leave Ruff unchecked because an offline cache is empty, then mark the
  quality gate complete because pytest passed previously.
- Correct: install `--extra lint`, run Ruff on source and tests, rerun relevant
  checks after fixes, and record exact commands and unresolved runtime gates.
- Wrong: describe `read-only` advice sandboxing as proof that no tool can run.
- Correct: preserve the accepted restriction and observed-event rejection
  contract in [Codex Advice Runtime](./codex-advice-contract.md).
