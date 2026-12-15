# Backend Deprecation & Sidecar Inventory

Tracks surfaces retired from the UI or superseded by Anima v1.0 (as of
2026-12-15). **Default policy**: preserve historical SQLite tables and read-only
compatibility so saved experiments, gallery images, and training records remain
accessible; remove code only under an explicit follow-up task.

| Surface / Area | Current Status | Policy |
| --- | --- | --- |
| Non-Colab manual SSH server creation & manual profiles (`comfy_servers`, `comfy_profiles`) | Hidden in web UI (`12-14-frontend-ia-colab-cleanup`) | Read-only compatibility for existing records; new UI flows route exclusively through the `nai2` Colab bridge (`127.0.0.1:2302`). |
| Legacy web LoRA training launcher (`comfy/training.py`, `comfy_trainings`) | Hidden from active launcher; `训练归档` remains viewable | Keep historical archive queries intact; active LoRA training follows `AGENTS.md` (Drive staging + isolated `2400–2410` Colab runs). |
| Character mode inside batch dataset runs (`DatasetRun.tsx`) | Retired in web UI in favor of saved four-view `角色工作流` | Keep backend compatibility for historical runs and exports. |
| Legacy three-view (`side`) character workflow schema (`character_workflows`) | Superseded by four-view (`front/left/back/right`, schema 17) | Keep existing three-view rows usable until explicitly upgraded. |
| SDXL / NoobAI scene compilation & `apps/api/tests/fixtures/comfy_scene/verified_*_t4.json` | Superseded as primary studio model by Anima v1.0 (`f8975a5`) | Keep parity fixtures while legacy drafts remain viewable/convertible; split SDXL out of `comfy/scene.py` before considering removal. |
| Durable 3D pose sidecar JSON (`comfy-character-bodies/`, `comfy-pose3d-presets/`) | Active (`e575307`, `e5b3a96`) | Back up with `novelai-admin backup-sidecars <dest.tar.gz>` (outside SQLite `backup()`); optionally migrate into SQLite in a future schema bump. |
