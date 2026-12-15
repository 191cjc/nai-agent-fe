# Implementation plan — Gemini image provider

Branch `feat/gemini-image-provider` from `main`. Tests run under
`TMPDIR=/var/tmp/<private dir>` with synthetic fixtures only.

1. Backend config + provider
   - `config.py` Gemini settings + validation; `gemini_images.py` provider.
   - `tests/test_gemini_images.py`: MockTransport — request shape (parts,
     imageConfig, auth header, n sequential calls), JPEG→PNG, snapshot has no
     bytes/token, error/safety mapping, connect vs uncertain failures.
2. Generation model + lanes
   - `generations.py` mode/sizes/sampler/preparation provider; manager lane
     table, `gemini_provider`, `gemini_image_unavailable`.
   - Migration `0030_gemini_lane.sql`, `db.py` SCHEMA_VERSION 30 + list.
   - `style_experiments.py` lane mapping, continuation models, parallelism.
   - `app.py` wiring, error checks, capabilities; `admin.py`.
   - Tests: lane dispatch (Gemini runs while GPT/NovelAI busy), migration
     preservation, capabilities, continuation model, parallelism endpoint.
3. Dataset runs + workflows
   - `dataset_plan.py` gemini mode; `character_workflows.py` dataset_mode
     gemini + preparation provider; `workflow_routes.py`.
   - Extend parametrized workflow tests with `"gemini"`; preparation via Gemini.
4. OpenAPI snapshot regenerate; `ruff`, full `pytest`.
5. Frontend changes per design; `npm run lint`, `tsc`, env-free build, unit
   tests.
6. Specs: update character-dataset, character-workflow, durable-experiment,
   dataset-run, api, database contracts; deploy/README + apps READMEs; deploy
   unit `EnvironmentFile=-/etc/novelai/gemini-relay.env`.
7. Review gate: self-review of diff (`code-review` medium), then commit.
8. Deploy only after operator OK: merge to main, `deploy/redeploy.sh`, then
   one synthetic Gemini dataset item via UI/API? — **no**: verification on prod
   limited to `/api/capabilities` showing `gemini_image: true`; operator runs
   the first real Gemini set.

Rollback points: each numbered step is a separate commit; deploy backup by
redeploy script.
