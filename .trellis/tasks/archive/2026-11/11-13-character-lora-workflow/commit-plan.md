# Proposed Commit Batch

Implementation approval is already recorded. This plan concerns local Git
commits only. The user additionally authorized deployment with “提交并且部署”
on 2026-11-13; this includes the required private backup, migration and service
switch. No push or new paid provider call is included.

## 1. Work commit

`feat: add saved character LoRA dataset workflow`

One integrated commit keeps the API/migration, browser, tests and executable
specs together. Include the following task-owned paths:

- `.trellis/spec/backend/api-contract.md`
- `.trellis/spec/backend/character-dataset-contract.md`
- `.trellis/spec/backend/character-workflow-contract.md`
- `.trellis/spec/backend/codex-advice-contract.md`
- `.trellis/spec/backend/database-guidelines.md`
- `.trellis/spec/backend/deployment-contract.md`
- `.trellis/spec/backend/image-retention-contract.md`
- `.trellis/spec/backend/index.md`
- `.trellis/spec/frontend/index.md`
- `.trellis/spec/frontend/workspace-contract.md`
- `apps/api/README.md`
- `apps/api/contracts/openapi.json`
- `apps/api/src/novelai_api/app.py`
- `apps/api/src/novelai_api/character_workflows.py`
- `apps/api/src/novelai_api/dataset_plan.py`
- `apps/api/src/novelai_api/db.py`
- `apps/api/src/novelai_api/generations.py`
- `apps/api/src/novelai_api/gpt_images.py`
- `apps/api/src/novelai_api/migrations/0016_character_workflows.sql`
- `apps/api/src/novelai_api/reference_images.py`
- `apps/api/src/novelai_api/style_experiments.py`
- `apps/api/src/novelai_api/workflow_references.py`
- `apps/api/src/novelai_api/workflow_routes.py`
- `apps/api/tests/test_api_contract.py`
- `apps/api/tests/test_auth.py`
- `apps/api/tests/test_character_workflows.py`
- `apps/api/tests/test_discards.py`
- `apps/api/tests/test_gpt_parallel.py`
- `apps/api/tests/test_prompt_comments.py`
- `apps/api/tests/test_prompt_snapshots.py`
- `apps/api/tests/test_provider_requests.py`
- `apps/api/tests/test_purged_images.py`
- `apps/api/tests/test_style_runs.py`
- `apps/web/README.md`
- `apps/web/src/App.tsx`
- `apps/web/src/CharacterDataset.tsx`
- `apps/web/src/CharacterWorkflow.tsx`
- `apps/web/src/DatasetRun.tsx`
- `apps/web/src/ReferencePreview.tsx`
- `apps/web/src/SavedResults.tsx`
- `apps/web/src/api.ts`
- `apps/web/src/character-workflow-store.ts`
- `apps/web/src/character-workflow-types.ts`
- `apps/web/src/dataset-lazy.ts`
- `apps/web/src/store.ts`
- `apps/web/src/styles.css` — **only the `.workflow-*` additions near `.sr-only`; exclude the unrelated `.recipe-tag` hunk**

## Preserved concurrent work — excluded

- `apps/web/src/RecipeEditor.tsx` — unrelated tag editing.
- `apps/web/src/styles.css` — unrelated `.recipe-tag` rules only.
- `apps/api/src/novelai_api/recipe_templates.py` — unrelated built-in recipe changes.
- `apps/api/tests/test_default_recipe.py` — concurrent recipe regression changes.
- `.trellis/spec/backend/dataset-recipe-contract.md` — concurrent recipe documentation.

Recheck the dirty file/hunk list immediately before staging. Do not include
additional unrecognized edits without resolving their ownership.

## 2. Normal Trellis bookkeeping after the work commit

- Archive this completed task using `task.py archive`; it commits only the
  task metadata/artifacts under `.trellis/tasks/`.
- Record the session with the work commit hash using `add_session.py`; it
  commits the Codex journal under `.trellis/workspace/`.
- Preserve concurrent source edits and do not push.

## Confirmation source

`.trellis/workflow.md`, Phase 3.4, step 5: **“Present the plan once, ask for
one-shot confirmation.”** All implementation and checks must finish before
asking for that commit confirmation.
