# Execution Plan for a Later Approved Simplification

Status: **approved for D1–D4 implementation**. The user reviewed the proposal and authorized deletion with “开始删除”. Conditional follow-ups remain out of scope.

## Ordered Checklist

1. [ ] Recheck the current diff/baseline and update anchors for intervening changes. Load quality/API/recipe/advice/HTTP specs from the curated context manifests.
2. [ ] Create a private `/var/tmp` verification root. Establish actual collected IDs, full baseline results and durations with synthetic/offline tests. Report existing failures separately before changing the suite.
3. [ ] Apply D1/D2 together, preserving exact snapshot bytes and policy invariants. Run schema/auth tests; review the deletion-to-retained-coverage mapping.
4. [ ] Apply D3/D4 together, retaining the central format matrix and two API representatives. Run recipe and dataset-run tests.
5. [ ] Run full collection, full pytest, Ruff and offline lock check. Run deployment tests in the final pass. Compare removed IDs with the approved list: expected backend delta is nine cases/two functions.
6. [ ] Review the diff: only intended tests and unused imports/constants change. Record actual line/duration differences; reduced counts do not prove adequate coverage.
7. [ ] Update backend quality/API/recipe ownership notes where descriptions changed. Complete the Trellis implementation/check sub-agent review and record actual results. Do not expand into conditional follow-ups.

## Verification Commands

For later implementation; **not executed during this proposal**. Run from the repository root. Use one private root for baseline/changed runs and separate pytest base directories.

```sh
verification_dir="$(mktemp -d /var/tmp/nai-test-simplification.XXXXXX)"
chmod 700 "$verification_dir"
trap 'rm -rf -- "$verification_dir"' EXIT
mkdir -m 700 "$verification_dir/tmp"
export TMPDIR="$verification_dir/tmp"
export UV_PROJECT_ENVIRONMENT="$verification_dir/venv"
export UV_CACHE_DIR="$verification_dir/uv-cache"
export PYTHONDONTWRITEBYTECODE=1
export NAI_SQLITE_PATH="$verification_dir/unconfigured.sqlite3"
unset NAI_NOVELAI_MCP_TOKEN NAI_CODEX_API_KEY NAI_DANBOORU_SEARCH_API_KEY
unset NAI_GPT_IMAGE_API_KEY OPENAI_API_KEY CODEX_API_KEY

uv sync --project apps/api --frozen --python /usr/bin/python3.14 --extra test --extra lint

# Baseline before editing.
uv run --project apps/api --frozen --extra test --extra lint python -m pytest \
  apps/api/tests --collect-only -q -p no:cacheprovider \
  > "$verification_dir/before-collection.txt"
uv run --project apps/api --frozen --extra test --extra lint python -m pytest \
  apps/api/tests -q --durations=20 -p no:cacheprovider \
  --basetemp "$verification_dir/baseline"

# After D1/D2.
uv run --project apps/api --frozen --extra test --extra lint python -m pytest \
  apps/api/tests/test_api_contract.py apps/api/tests/test_auth.py \
  -q -p no:cacheprovider --basetemp "$verification_dir/schema-auth"

# After D3/D4.
uv run --project apps/api --frozen --extra test --extra lint python -m pytest \
  apps/api/tests/test_recipe_engine.py apps/api/tests/test_recipe_style.py \
  apps/api/tests/test_default_recipe.py apps/api/tests/test_recipe_attributes.py \
  apps/api/tests/test_dataset_recipes.py apps/api/tests/test_dataset_runs.py \
  -q -p no:cacheprovider --basetemp "$verification_dir/recipes"

# Final collection and checks.
uv run --project apps/api --frozen --extra test --extra lint python -m pytest \
  apps/api/tests --collect-only -q -p no:cacheprovider \
  > "$verification_dir/after-collection.txt"
diff -u "$verification_dir/before-collection.txt" "$verification_dir/after-collection.txt"
uv run --project apps/api --frozen --extra test --extra lint python -m pytest \
  apps/api/tests -q --durations=20 -p no:cacheprovider \
  --basetemp "$verification_dir/final"
uv run --project apps/api --frozen --extra lint ruff check apps/api/src apps/api/tests
uv lock --project apps/api --check --offline
python3 -m unittest discover -s deploy/tests -p 'test_*.py'
git diff --check
```

The expected collection diff exits with status 1 because cases intentionally disappear; inspect it explicitly. Terminal count summaries will also change. Collection files contain synthetic test IDs only. Record results before the cleanup trap removes the private verification root.

No web build or frontend tests are necessary for a test-only change. No Python type checker is configured. Python 3.14 is required for the interpreter-sensitive OpenAPI snapshot. Dependency downloads during setup are separate from offline provider execution.

## Acceptance and Rollback Gates

- Every deleted assertion has a named surviving owner, including retained schema policy invariants.
- Removed collected IDs match D2/D3 and the four D4 rows; cross-test imports cause no accidental collection loss.
- Full suite/checks pass with disposable synthetic state; snapshot bytes remain unchanged.
- Keep a candidate if it proves distinct coverage; do not weaken assertions, update a snapshot to conceal failure or change product behavior.
- Conditional follow-ups need their own evidence and scope update.
