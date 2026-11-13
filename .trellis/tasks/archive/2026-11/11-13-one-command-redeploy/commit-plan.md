# Proposed commit batch

## Work commit

`feat: add one-command host redeployment`

- `deploy/redeploy.sh`
- `deploy/redeploy.py`
- `deploy/tests/test_redeploy.py`
- `deploy/README.md`
- `.trellis/spec/backend/deployment-contract.md`

Validation: 40 synthetic deployment/cleanup tests, Ruff, Bash syntax/help and whitespace checks passed; isolated committed-source TypeScript/Vite build passed. No live deployment.

## Bookkeeping after work commit

- Archive only the active one-command-redeploy task (Trellis archive commit).
- Record this session with the work commit hash (Trellis journal commit).
- Do not push or amend.

## Parallel changes excluded from all commits

- `.trellis/spec/backend/api-contract.md`
- `.trellis/spec/backend/dataset-recipe-contract.md`
- `.trellis/spec/backend/quality-guidelines.md`
- `apps/api/contracts/openapi.json`
- `apps/api/src/novelai_api/character_workflows.py`
- `apps/api/src/novelai_api/dataset_plan.py`
- `apps/api/src/novelai_api/generations.py`
- `apps/api/src/novelai_api/recipe_engine.py`
- `apps/api/tests/test_api_contract.py`
- `apps/api/tests/test_auth.py`
- `apps/api/tests/test_character_workflows.py`
- `apps/api/tests/test_dataset_recipes.py`
- `apps/web/src/CharacterWorkflow.tsx`
- `apps/web/src/DatasetRun.tsx`
- `apps/web/src/RecipeEditor.tsx`
- `apps/web/src/SavedResults.tsx`
- `apps/web/src/StyleExperiment.tsx`
- `apps/web/src/api.ts`
- `apps/web/src/character-workflow-types.ts`
- `apps/web/src/dataset-run.ts`
- `apps/web/src/recipe-partitions.ts`
- `apps/web/src/recipe.ts`
- `apps/web/src/store.ts`
- `.trellis/tasks/11-13-test-suite-simplification/`
- `apps/api/tests/test_recipe_negative.py`

These paths were not authored by this deployment task. Preserve them and do not stage them with the work or bookkeeping commits.

## Approval

The user confirmed this batch with “提交”. Work commit `2ec594e` contains exactly the five listed files; parallel changes remain excluded. Scoped task archival and journal recording follow this work commit.
