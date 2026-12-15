# Backend Directory Structure

## Top-Level Layout (`apps/api`)

- `pyproject.toml` / `uv.lock` — Python package metadata (`requires-python >= 3.12`;
  production runs on `/usr/bin/python3.14`), Ruff rules, pytest config and
  optional `test` / `lint` extras.
- `package.json` / `package-lock.json` — Pinned `@openai/codex` native CLI used
  by `codex_advice.py`. Keep `node_modules` beside `src`.
- `contracts/openapi.json` — Checked-in, deterministic, credential-free OpenAPI
  snapshot generated on Python 3.14 and verified by `tests/test_api_contract.py`
  and `deploy/redeploy.py`.
- `src/novelai_api/` — Application package.
- `tests/` — Offline pytest suite (`conftest.py`, `support/`, `fixtures/`,
  `test_*.py`).

## Package Organization (`src/novelai_api`)

| Area | Modules |
| --- | --- |
| Entrypoint & config | `app.py` (`create_app`), `config.py` (`Settings`), `admin.py` (`novelai-admin` CLI) |
| Persistence & auth | `db.py` (`SCHEMA_VERSION`, `Database`), `migrations/0001_*.sql`…`0033_*.sql`, `auth.py`, `security.py` |
| Generation & lanes | `generations.py`, `image_results.py`, `thumbnails.py`, `lane_health.py`, `reruns.py`, `mcp_images.py`, `mcp_account.py`, `account_balance.py`, `gpt_images.py`, `gemini_images.py` |
| Prompts, tags & advice | `prompt_comments.py`, `prompt_sections.py`, `prompt_snapshots.py`, `prompt_weights.py`, `tags.py`, `tag_filter.py`, `advice.py`, `codex_advice.py` |
| Recipes & experiments | `style_experiments.py`, `style_plan.py`, `dataset_plan.py`, `dataset_recipes.py`, `dataset_recipe_snapshots.py`, `dataset_collections.py`, `dataset_review.py`, `recipe_engine.py`, `recipe_templates.py`, `recipe_style.py`, `recipe_adapter.py` |
| Character workflows | `character_workflows.py`, `workflow_routes.py`, `workflow_references.py`, `reference_images.py` |
| Remote ComfyUI & Colab | `comfy/` (`routes.py`, `scene.py`, `runs.py`, `servers.py`, `connect.py`, `ssh.py`, `keys.py`, `colab.py`, `colab_host.py`, `colab_mount.py`, `provision.py`, `profiles.py`, `templates.py`, `scripts.py`, `importer.py`, `loras.py`, `lora_slice.py`, `training.py`, `training_sets.py`, `retention*.py`, `presets.py`, `pose3d_presets.py`, `pose_renders.py`, `drafts.py`, `auto_base.py`, `base_uploads.py`, `feature_conflicts.py`, `style_presets.py`, `images.py`, `builtin_poses*.json`) |

## Test Support (`tests/`)

- `conftest.py` — Private `/var/tmp` `TMPDIR`, strict offline guards (`httpx`,
  `urllib`, non-loopback/reserved-port `socket` and `asyncssh`, `subprocess`),
  ambient `NAI_*` scrubbing, default `integration` marker, and shared `database`
  / `private_key` fixtures.
- `support/` — Shared offline helpers (`db.py`, `core.py`, `runs.py`, `comfy.py`).
  Put new reusable fixtures/fakes here instead of importing across `test_*.py`.

## Rules

- Do not create database files or contact providers during module import or
  `create_app().openapi()` schema generation.
- Keep route modules separated from storage/domain services as `app.py` and
  `comfy/routes.py` are incrementally decomposed into `APIRouter`s.
