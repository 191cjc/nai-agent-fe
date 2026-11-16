# Proposed Work Commit

Status: implementation, independent source review and all final verification complete; awaiting user confirmation before staging or committing.

One coherent work commit:

`feat: add reversible dataset image mirroring`

Includes the API/schema20, web controls and sanitized exports, synthetic regressions, executable specs and this task's planning/verification artifacts. No push or deployment. Archive/journal bookkeeping follows only after an approved work commit.

## Task-owned files

- `.trellis/spec/backend/api-contract.md`
- `.trellis/spec/backend/database-guidelines.md`
- `.trellis/spec/backend/dataset-image-edit-contract.md`
- `.trellis/spec/backend/dataset-review-contract.md`
- `.trellis/spec/frontend/index.md`
- `.trellis/spec/frontend/viewer-cache-contract.md`
- `.trellis/tasks/11-15-dataset-image-flip/check.jsonl`
- `.trellis/tasks/11-15-dataset-image-flip/design.md`
- `.trellis/tasks/11-15-dataset-image-flip/implement.jsonl`
- `.trellis/tasks/11-15-dataset-image-flip/implement.md`
- `.trellis/tasks/11-15-dataset-image-flip/prd.md`
- `.trellis/tasks/11-15-dataset-image-flip/research/source-map.md`
- `.trellis/tasks/11-15-dataset-image-flip/task.json`
- `apps/api/contracts/openapi.json`
- `apps/api/src/novelai_api/app.py`
- `apps/api/src/novelai_api/db.py`
- `apps/api/src/novelai_api/generations.py`
- `apps/api/src/novelai_api/migrations/0020_mirrored_images.sql`
- `apps/api/tests/test_auth.py`
- `apps/api/tests/test_character_workflows.py`
- `apps/api/tests/test_discards.py`
- `apps/api/tests/test_experiment_membership.py`
- `apps/api/tests/test_four_view_workflows.py`
- `apps/api/tests/test_gpt_parallel.py`
- `apps/api/tests/test_image_retention.py`
- `apps/api/tests/test_mirrored_images.py`
- `apps/api/tests/test_prompt_comments.py`
- `apps/api/tests/test_prompt_snapshots.py`
- `apps/api/tests/test_provider_requests.py`
- `apps/api/tests/test_purged_images.py`
- `apps/api/tests/test_style_runs.py`
- `apps/web/src/App.tsx`
- `apps/web/src/ImageActions.tsx`
- `apps/web/src/ReviewGrid.tsx`
- `apps/web/src/SavedResults.tsx`
- `apps/web/src/api.ts`
- `apps/web/src/dataset-export.ts`
- `apps/web/src/png-export.ts`
- `apps/web/src/result-images.ts`
- `apps/web/src/saved-results.ts`
- `apps/web/src/store.ts`
- `apps/web/src/styles.css`
- `.trellis/tasks/11-15-dataset-image-flip/verification.md`
- `.trellis/tasks/11-15-dataset-image-flip/commit-plan.md`

## Unrelated changes excluded

- `.trellis/spec/backend/index.md`
- `.trellis/spec/backend/lora-training-contract.md`
- `.trellis/spec/backend/source-first-dataset-upload-contract.md`
- `.trellis/tasks/11-13-test-suite-simplification/check.jsonl`
- `.trellis/tasks/11-13-test-suite-simplification/design.md`
- `.trellis/tasks/11-13-test-suite-simplification/execution-results.md`
- `.trellis/tasks/11-13-test-suite-simplification/implement.jsonl`
- `.trellis/tasks/11-13-test-suite-simplification/implement.md`
- `.trellis/tasks/11-13-test-suite-simplification/prd.md`
- `.trellis/tasks/11-13-test-suite-simplification/research/audit.md`
- `.trellis/tasks/11-13-test-suite-simplification/task.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/check.jsonl`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/design.md`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/implement.jsonl`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/implement.md`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/operations.md`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/prd.md`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/bojiaqiu-preparation.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/bojiaqiu-runtime-latest.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/bojiaqiu-runtime.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/bojiaqiu-source-manifest.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/bojiaqiu-source-metadata.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/environment-verified.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/launcher-lock-review.md`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/operation-source-manifest.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/original-completion.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/preflight.md`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/preparation-result.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/runtime-latest.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/runtime-overlap.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/research/source-selection.json`
- `.trellis/tasks/11-15-heilong-bailong-lora-training/task.json`
- `.trellis/tasks/11-15-style-2000-source-upload/check.jsonl`
- `.trellis/tasks/11-15-style-2000-source-upload/design.md`
- `.trellis/tasks/11-15-style-2000-source-upload/implement.jsonl`
- `.trellis/tasks/11-15-style-2000-source-upload/implement.md`
- `.trellis/tasks/11-15-style-2000-source-upload/operations.md`
- `.trellis/tasks/11-15-style-2000-source-upload/prd.md`
- `.trellis/tasks/11-15-style-2000-source-upload/research/check-report.md`
- `.trellis/tasks/11-15-style-2000-source-upload/research/first-source-benchmark.json`
- `.trellis/tasks/11-15-style-2000-source-upload/research/isolated-source-benchmark.json`
- `.trellis/tasks/11-15-style-2000-source-upload/research/isolated-ssh-benchmark.json`
- `.trellis/tasks/11-15-style-2000-source-upload/research/source-evidence.md`
- `.trellis/tasks/11-15-style-2000-source-upload/research/source-fingerprints.json`
- `.trellis/tasks/11-15-style-2000-source-upload/research/synthetic-parallel-ssh-benchmark.json`
- `.trellis/tasks/11-15-style-2000-source-upload/research/synthetic-ssh-benchmark.json`
- `.trellis/tasks/11-15-style-2000-source-upload/research/upload-progress-handoff.json`
- `.trellis/tasks/11-15-style-2000-source-upload/research/upload-progress-latest.json`
- `.trellis/tasks/11-15-style-2000-source-upload/task.json`
- `.trellis/workspace/codex/index.md`
- `.trellis/workspace/codex/journal-1.md`

These paths were already dirty from parallel work and will not be staged in this task.
