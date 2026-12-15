# Test Suite Simplification Assessment

## Goal

Reduce duplicated test maintenance by implementing the approved D1–D4 proposal while retaining distinct behavior contracts.

## Background

- The user asked whether the project's tests are redundant and requested a simplification/deletion plan.
- The user approved creating this Trellis task and saving the proposal.
- After reviewing the saved proposal and summary, the user authorized implementation with “开始删除”.
- The audit baseline is commit `df5ad6c` on `feat/character-lora-workflow`; the working tree was clean before task creation.
- Inventory and evidence are in `research/audit.md`; exact deletion decisions and coverage ownership are in `design.md`.

## Authorized Scope

- Inspect tracked test source, production source, test configuration and relevant specs.
- Inventory tests, distinguish duplicated setup from duplicated behavior, and identify actionable candidates with replacement coverage.
- Save the assessment and execution/validation plan in this task directory.
- Implement only D1–D4 in `test_api_contract.py`, `test_auth.py` and `test_dataset_recipes.py`; verify the baseline, retained coverage and final suite.

## Constraints

- Never inspect real database or training-set contents; source and synthetic fixtures only.
- Any disposable verification directory must be private under `/var/tmp` and removed afterward.
- Preserve offline HTTP guards, security, privacy, storage, migration, concurrency and public API contracts.
- Do not infer redundancy from test names or file size alone.
- Do not create a frontend test project: there is no frontend test script, and `dataset-recipe-contract.md:217` calls for source review plus lint/build for this feature.
- Do not set an arbitrary percentage of tests to delete.

## Acceptance Criteria

- Report reproducible static inventory counts and identify the tested layers.
- Each recommended deletion names exact tests, retained coverage, and any assertion that must move first.
- Separate safe deletion candidates, consolidation opportunities, and tests that should remain.
- Include staged execution order, validation commands, rollback criteria and honest limits of the assessment.
- Only approved test source, relevant testing ownership specs and task/session documentation change; production, dependency and OpenAPI snapshot files remain unchanged.
- Actual collection removes exactly the approved nine cases/two functions, and the full offline suite, deployment tests, Ruff and lock check pass.

## Decisions

- Recommend a small first batch: remove duplicate schema maintenance and an overlapping format matrix, then reduce repeated API sample/queue workflows to two representatives.
- Preserve distinct security, compatibility, cleanup, provider and scheduler failure contracts.
- Defer helper extraction, broad parameter reduction and file reorganization; they do not establish behavior redundancy.
- D1–D4 implementation is authorized. Conditional follow-ups and broader reductions remain outside scope.
