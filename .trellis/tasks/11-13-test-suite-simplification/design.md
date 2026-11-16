# Test Deletion and Consolidation Proposal

## Assessment

There is local redundancy in schema assertions and recipe format tests. The evidence does not justify deleting entire modules or imposing a large test-count reduction. Most similarly named regressions guard different boundaries, old data versions or failure windows.

Give each detailed contract matrix one owner, and keep representative integration tests at each boundary. The source inventory and its limits are in `research/audit.md`.

## Recommended First Batch

### D1 — Remove the second hand-maintained OpenAPI description

Target: `apps/api/tests/test_api_contract.py:17`, especially the `expected_errors` map beginning at `:43` and ordinary field-shape/default/bound assertions later in the function.

Delete the hard-coded route/status inventory and ordinary schema literals already covered by full-document equality at `:34`. Remove the `DISCARD` constant if unused. Keep snapshot bytes unchanged.

Retain these independent checks:

- Schema generation creates neither a database file nor an image directory.
- Sentinel secrets, configured hosts, environment-variable names and admin routes do not appear.
- Every documented error references the shared `ApiError` model. Iterate actual documented errors rather than maintaining another route inventory.
- Account-balance fields remain a strict public allowlist; private provider-request data remains absent from history schemas. Keep concise policy assertions so an accidentally regenerated snapshot cannot silently permit private fields.
- Only the intended tag-search response documents `Retry-After`; retain the concise policy check without the full route inventory.
- Keep `test_documented_errors_match_offline_validation_origin_and_ownership` (`:208`) unchanged: it verifies actual runtime responses.

Coverage ownership: exact snapshot for route/status/schema data; concise invariants for privacy and schema-construction policy; the second test for actual error behavior.

Expected benefit: about 100–140 duplicate lines removed, with no function deleted. Risk: accidentally classifying a security/policy invariant as ordinary snapshot data; review retained checks explicitly.

### D2 — Delete the duplicate auth schema secrecy test

Delete `apps/api/tests/test_auth.py::test_openapi_never_exposes_server_credentials_or_admin_commands` (`:137`).

Retained coverage: `test_api_contract.py::test_openapi_contract_matches_snapshot_without_database_or_provider_calls` retains secret sentinels, the environment-name check and admin-path prohibition after D1. Its configuration covers MCP and tag secrets; the auth copy covers MCP only.

Prerequisite: D1 retains those checks. Keep `test_validation_does_not_echo_token`, cookie/revocation/Origin tests and every actual authentication behavior.

Expected benefit: one function/case and its disposable database setup removed; 12 function lines plus surrounding cleanup.

### D3 — Delete the duplicate positive normalization wrapper matrix

Delete `apps/api/tests/test_dataset_recipes.py::test_weighted_style_edits_are_accepted_and_normalized` (`:263`, four parametrized cases).

| Removed row | Surviving detailed coverage |
| --- | --- |
| Plain comma-separated additions | `test_recipe_style.py:26`: normalized atoms across `StyleEdits`, `Effects`, `DatasetItem` round-trip |
| Brace-wrapped additions | Same central test: nested brace/bracket preservation |
| Numeric weighted multi-tag additions | Same central test: weighted groups and atom normalization |
| Weighted removal selector | `test_recipe_style.py:39`: weight removal, selector matching and resolved-style removal |

The two full API representatives retained by D4 validate actual model binding and queue/provider behavior. `test_recipe_items_send_resolved_style_and_keep_captions_content_only` at `test_dataset_recipes.py:151` also remains.

Keep blank-style rejection (`:277`), character-mode exclusion (`:283`), draw validation, legacy serialization and style-pool rotation: they are dataset-specific contracts.

Expected benefit: one function/four cases removed and one authoritative format matrix. This is a semantic equivalence judgment across synthetic vocabulary; run the central matrix and integration tests before accepting it.

### D4 — Reduce six complete API prefix flows to two

Target: `apps/api/tests/test_dataset_recipes.py::test_sampled_clothing_style_prefix_can_enter_the_queue` (`:186`).

Keep exactly the existing rows for:

1. `3::artist:synthetic, gouache::` — weighted multi-tag normalization through sampling, queue and provider.
2. `3:: 2::artist:synthetic, gouache::::` — nested weighted normalization through the same boundary.

Remove the four API rows for plain single tags, weighted single tags, brace single tags and a long single prefix. Equivalent syntax/length behavior remains in central model tests (`test_recipe_style.py:26`, `:48`). Keep provider-style, content-only-prompt and frozen-item assertions in the integration function.

Prerequisite: preserve the central vectors and boundary tests. If a removed row exposes a distinct API-path failure, keep it and record the difference instead of forcing the reduction.

Expected benefit: four complete app/database/login/sample/queue/wait flows removed. Runtime improvement is unmeasured.

## Expected First-Batch Result

| Metric | Baseline | Planned result |
| --- | ---: | ---: |
| Backend test modules | 39 | 39 |
| Backend test functions | 479 | 477 |
| AST-estimated backend cases | 1,260 | 1,251 |
| Actual collected backend cases | 1,263 | 1,254 |
| Duplicate source removed | — | Approximately 120–180 lines net, depending on retained invariants |

The main benefit is less duplicated maintenance. Actual baseline collection corrected the initial AST estimate: a starred comprehension contributes three additional cases. Verify the final collection delta after implementation. Deployment tests remain unchanged.

## Conditional Follow-Ups

These are outside the first batch:

| Candidate | Prerequisite | Recommendation |
| --- | --- | --- |
| Invalid style matrix, `test_dataset_recipes.py:272` | Map all eight rows to direct model coverage; keep unknown keys, syntax and length/count limits, plus integration rejection | Consolidate only if the net result is smaller; do not simply delete it. |
| Default-template smoke, `test_recipe_engine.py:441` | Preserve seeds 1/2/3, conflict checks and crop/footwear cleanliness in the default-template owner | Moving ownership saves no behavior checks; leave unchanged initially. |
| Cross-test imports | Identify fixture lifetime/owner differences; update importers before removing their defining module | Optional maintenance, not evidence for deleting behavior. Avoid a universal app/provider fixture. |
| Identical `legacy_run` helpers | Shared placement must keep imports straightforward | Ten duplicated lines do not justify infrastructure refactoring. |

## Explicit Retention List

- `conftest.py::no_live_http`, credential redaction and advice isolation/cleanup.
- Owner isolation, Origin, cookie flags, revocation, private modes and symlink defenses.
- Durable images, the 3 GiB reserve, reservation release and failure after paid work.
- Purge/discard current-set scope, stable indexes, partial failures, retry and restore/render races.
- Migrations, old serialized definitions, restart reconciliation, backup semantics and uncertain paid outcomes.
- Stop/claim races, fairness, lane isolation and GPT in-flight accounting.
- Provider-specific protocol validation, deadlines, decoded-size caps and no retry of uncertain paid calls. Shared transport code does not make adapter contracts identical.
- Default quotas, costume/pose combinations, weighted cleanup and constrained color/template rules. Configuration can regress while the generic engine still works.
- The 4,000-item accepted / 4,001-item rejected sample-to-queue boundary (`test_dataset_recipes.py:120`). This is a real limit.
- Deployment release-path, symlink and cleanup-failure protections in `deploy/tests/test_prune_releases.py`.

Do not cut these to meet a quota, mock the behavior being tested, or lower reserves/limits to shorten checks.

## Compatibility and Rollback

No production, schema, dependency or API snapshot change is part of this proposal. D1/D2 and D3/D4 should be independently reviewable batches with retained coverage documented.

Revert only the affected simplification batch if a contract loses its surviving assertion, a removed row proves a distinct API path, an unexpected test disappears, snapshot bytes change or verification fails. Avoid resetting unrelated workspace changes.
