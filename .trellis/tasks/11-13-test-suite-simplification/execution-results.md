# D1–D4 Execution Results

## Change Boundary

- Behavior gap: detailed schema and style-format expectations are maintained twice; four redundant format variants repeat a complete API workflow.
- Ownership: edit only `apps/api/tests/test_api_contract.py`, `test_auth.py` and `test_dataset_recipes.py` for D1–D4. The parent owns testing specs and task/session records.
- Preserve full snapshot equality, schema construction without storage side effects, secret/admin-path exclusions, typed errors, balance/history privacy allowlists and the intended `Retry-After` response boundary.
- Preserve central format/limit tests, two weighted API representatives, dataset-specific validation, all security/migration/storage/concurrency tests, production files and dependency/snapshot bytes.
- No helper refactor, frontend work or conditional follow-up is included. Compare actual collection IDs and protected-source checksums, then run targeted and full regressions.

## Verification Environment

- Baseline commit: `df5ad6cf3e5d16dbf119d5657d18bd7352b51121`.
- Python: `/usr/bin/python3.14`, version 3.14.4.
- Private verification root: `/var/tmp/nai-test-simplification.U5bLeP` (mode 0700).
- Its `run` wrapper sets private `TMPDIR`, `UV_PROJECT_ENVIRONMENT`, `UV_CACHE_DIR`, `PYTHONDONTWRITEBYTECODE=1` and a disposable `NAI_SQLITE_PATH`, and unsets MCP, advice, tag-search, GPT-image, OpenAI and Codex credential variables.
- 109 tracked production/API-contract/dependency/web/deployment source checksums captured before edits. The parent will remove the verification root after review.
- Initial fresh `uv sync --project apps/api --frozen --python /usr/bin/python3.14 --extra test --extra lint` was interrupted after slow wheel downloads. The existing Python 3.14.4 environment was copied read-only into the private root, then `uv sync --project apps/api --frozen --offline --python /usr/bin/python3.14 --extra test --extra lint` passed (25 packages checked). The original environment was not modified. Tests use the private environment's Python directly, avoiding copied console-script shebangs.
- Actual initial collection is 1,263 cases. The earlier 1,260 AST estimate counted a starred four-row whitespace list comprehension at `test_advice.py:1065` as one row. The approved delta remains nine cases; actual final target is 1,254.

## Isolation From Concurrent Work

The initial full baseline passed before the workspace changed. The first D1/D2 targeted run then failed its retained exact snapshot assertion: another task added `negative_edits` to API models without yet updating the public snapshot. It reported 1 failure and 58 passes. No snapshot was regenerated and no concurrent changes were reverted.

Subsequent checks use `/var/tmp/nai-test-simplification.U5bLeP/source`, an allowlisted export of exact commit `df5ad6c`: tracked API Python/SQL source, tests, public contracts and package/config/lock files, plus `deploy/prune_releases.py` and its existing test. No data, images, captions, private archives or runtime logs were exported. The only overlays are our three edited test files.

The `run-isolated` wrapper sets `PYTHONPATH` to the exported API source before invoking the credential-scrubbed `run` wrapper. The API import path was explicitly checked. The existing pinned Node runtime directory was initially linked for read-only use, then physically copied into the private export after a CLI path-identity test exposed the outer symlink (details below). An exact-commit comparison of all 98 exported tracked files found differences only in our three approved tests; the exported public snapshot remains byte-identical to the commit (SHA-256 `0add1f54b53e6a9a299a286ec181aa0fd12bc24608a3274868a6085c1c628daf`).

The first isolated full run reported 1,253 passes and one failure in `test_cli_lookup_checks_pin_without_credentials`: `_cli_path()` returns a resolved path, so the outer runtime symlink made its result differ from the mocked un-resolved command path. The symlink was replaced with `cp -a --reflink=auto` of the installed runtime into the private export; no test/product source changed. The full advice module then passed all 82 cases. A complete final retry uses the corrected environment.

## Results

| Check | Outcome |
| --- | --- |
| Initial actual collection | 1,263 cases |
| Full pre-edit baseline | 1,263 passed, 2 dependency deprecation warnings; 181.91 s pytest time |
| D1/D2 shared-workspace targeted check | Concurrent schema drift: 1 failed, 58 passed; retained snapshot assertion caught it |
| D1/D2 isolated schema/auth check | 59 passed, same 2 warnings; 5.17 s |
| D3/D4 isolated recipe/dataset check | 252 passed, same 2 warnings; 59.10 s |
| Final isolated collection | 1,254 cases |
| Isolated Ruff over API source/tests | Passed |
| Isolated frozen lock check | Passed, 26 packages resolved offline |
| Existing deployment cleanup unittest | 20 passed |
| Scoped `git diff --check` | Passed |
| First isolated full suite | 1,253 passed, 1 CLI path-identity failure caused by the runtime symlink; 286.17 s |
| Advice module after physical runtime copy | 82 passed, same 2 warnings; 4.90 s |
| Final isolated full retry | **1,254 passed**, same 2 warnings; 195.32 s pytest time (197.46 s wall time) |

No configured Python type checker exists; no web tests/build or paid-provider verification were run for this test-only change.

## Collection and Source Delta

- Exactly 9 semantic cases removed: 1 duplicate auth/schema case, 4 positive normalization cases and 4 full API prefix variants. No new behavior cases were added.
- Raw node-ID sets show 11 removals and 2 additions because pytest renumbers the two retained prefix rows' generated list IDs from `expected4`/`expected5` to `expected0`/`expected1`. Matching those two unchanged prefix values yields exactly the approved nine removals. The private `collection-delta.json` records raw IDs, the two explicit survivor mappings and the normalized comparison.
- Exactly two test functions were removed: `test_openapi_never_exposes_server_credentials_or_admin_commands` and `test_weighted_style_edits_are_accepted_and_normalized`.
- The three test files have 9 added lines and 174 deleted lines: **165 lines removed net**. Production, dependency and snapshot changes in the shared checkout belong to concurrent work and were not edited for D1–D4.
- AST comparison confirms that only D1's schema-test body and D4's parameter rows changed; exactly D2/D3 functions were removed. Every other test/helper function in those three files is unchanged.

## Commands Executed

Environment setup commands are recorded above. After copying the environment, tests invoke its Python directly. Baseline commands ran in the repository root; subsequent attributable checks ran in the isolated source root.

```sh
verification_root=/var/tmp/nai-test-simplification.U5bLeP
test_python="$verification_root/venv/bin/python"

# Before edits, in /home/ubuntu/nai-agent-fe:
"$verification_root/run" "$test_python" -m pytest apps/api/tests --collect-only -q -p no:cacheprovider
"$verification_root/run" "$test_python" -m pytest apps/api/tests -q --durations=20 -p no:cacheprovider --basetemp "$verification_root/baseline"

# First shared-workspace targeted run exposed concurrent schema drift:
"$verification_root/run" "$test_python" -m pytest apps/api/tests/test_api_contract.py apps/api/tests/test_auth.py -q -p no:cacheprovider --basetemp "$verification_root/schema-auth"

# In /var/tmp/nai-test-simplification.U5bLeP/source:
"$verification_root/run-isolated" "$test_python" -m pytest apps/api/tests/test_api_contract.py apps/api/tests/test_auth.py -q -p no:cacheprovider --basetemp "$verification_root/schema-auth-isolated"
"$verification_root/run-isolated" "$test_python" -m pytest apps/api/tests/test_recipe_engine.py apps/api/tests/test_recipe_style.py apps/api/tests/test_default_recipe.py apps/api/tests/test_recipe_attributes.py apps/api/tests/test_dataset_recipes.py apps/api/tests/test_dataset_runs.py -q -p no:cacheprovider --basetemp "$verification_root/recipes-isolated"
"$verification_root/run-isolated" "$test_python" -m pytest apps/api/tests --collect-only -q -p no:cacheprovider
"$verification_root/run-isolated" "$test_python" -m pytest apps/api/tests -q --durations=20 -p no:cacheprovider --basetemp "$verification_root/final-isolated"
"$verification_root/run-isolated" "$test_python" -m pytest apps/api/tests/test_advice.py -q -p no:cacheprovider --basetemp "$verification_root/advice-runtime-isolated"
"$verification_root/run-isolated" "$test_python" -m pytest apps/api/tests -q --durations=20 -p no:cacheprovider --basetemp "$verification_root/final-isolated-retry"
"$verification_root/run-isolated" "$test_python" -m ruff check apps/api/src apps/api/tests
"$verification_root/run-isolated" uv lock --project apps/api --check --offline
"$verification_root/run-isolated" "$test_python" -m unittest discover -s deploy/tests -p 'test_*.py'
```

Each command's exact argument vector, elapsed wall time, exit status and synthetic output is saved under the private verification root by `record-check.py`. Results above will remain in task records after the parent removes that root. Single-run baseline/final timings are observations, not a benchmark or broad performance claim.
