# Design: Remote ComfyUI Workflow Generation

## Architecture

```
Browser ──HTTPS──> Nginx ──> FastAPI (novelai user, this host, no GPU)
                               │  SQLite: servers, profiles, templates, runs, items
                               │  private disk: comfy-images/, comfy-keys/
                               │
                               └─ asyncssh connection per server (kept alive)
                                    ├─ exec: detect / provision / start ComfyUI
                                    ├─ SFTP: upload small local files (own LoRAs)
                                    └─ direct-tcpip channel -> remote 127.0.0.1:8188
                                         ComfyUI HTTP: /prompt /history /view
                                         /object_info /system_stats /queue /interrupt
Rented GPU host: ComfyUI bound to 127.0.0.1 only, models downloaded by the host
```

This host owns every durable fact (templates, parameters, run state, images).
A rented host is reconstructible from a profile at any time.

## Backend Modules (`apps/api/src/novelai_api/comfy/`)

| Module | Responsibility |
| --- | --- |
| `ssh.py` | `RemoteSession` over asyncssh: connect with project key, TOFU host-key pinning, `run(argv)` with `shlex.join` quoting, SFTP put, `http(method, path, body)` through a direct-tcpip channel using an httpx transport bound to the tunnel. Fakeable `RemoteConnector` protocol for tests. |
| `credentials.py` | Imported private keys under `<state>/comfy-keys/<key_id>` (dir 0700, file 0600, owned by `novelai`). `novelai-admin comfy-import-key PATH [--name N]` (run via sudo) validates an unencrypted OpenSSH ed25519/RSA key and copies it atomically; the API lists only key id, name and public fingerprint. |
| `servers.py` | Server store + service: CRUD, status probe (`nvidia-smi`, `python3 -V`, `df`, ComfyUI health), connection pool with idle timeout. |
| `profiles.py` | Environment profiles (JSON-validated): ComfyUI git ref, pip index/HF endpoint mirrors, custom nodes, models, local uploads. Built-in presets: NoobAI-XL eps v1.1 (default) and V-pred 1.0 (adds `ModelSamplingDiscrete` v_prediction+zsnr to its reference workflow); exact repo/file names confirmed in M0. |
| `provision.py` | Provisioning job state machine: `detect → base (git clone ComfyUI, venv, torch matching CUDA) → nodes → models → uploads → start → verify`. Each step is an idempotent remote script with explicit checks; downloads use `curl -C -`/`aria2c` to `*.part` then verify size/SHA-256 then rename. Live sanitized log lines (bounded ring buffer + persisted tail). |
| `templates.py` | Workflow templates + immutable revisions. API-format validation (dict of `{id: {class_type, inputs}}`); UI format (`nodes`/`links` keys) rejected with `comfy_workflow_ui_format`. Binding auto-detection: follow KSampler `positive`/`negative` links to CLIPTextEncode `text`; KSampler `seed/steps/cfg/sampler_name/scheduler/denoise`; EmptyLatentImage `width/height/batch_size`; CheckpointLoaderSimple `ckpt_name`; LoraLoader `lora_name/strength_*`. Also lists required model files and node class types. |
| `runs.py` | Durable runs/items and the scheduler (one worker per server). |
| `results.py` | Private image store `<state>/comfy-images/<run_id>/<item>-<n>.png` reusing DiskResultStore conventions (atomic publish, modes, capacity reserve, thumbnail sidecars via `ThumbnailCache`). |
| `routes.py` | `APIRouter` mounted under `/api/comfy`, authenticated/owner-scoped/Origin-checked like existing routes. |

New dependency: `asyncssh` (pure Python; added to `pyproject.toml` and frozen
`uv.lock`). Rationale over the system `ssh` binary: programmatic port channels, SFTP,
keep-alive connection reuse, and clean fakes for tests.

## Data Model (migration `0021_comfy.sql`)

- `comfy_servers(id, user_id, name, host, port, username, host_key_fingerprint,
  host_key_pinned_at, key_id, install_dir, profile_id, status, last_probe_json,
  created_at, updated_at)` — no secrets in SQLite; key lives on disk.
- `comfy_profiles(id, user_id, name, definition_json, created_at, updated_at)`.
- `comfy_templates(id, user_id, name, current_revision, created_at, updated_at)`
- `comfy_template_revisions(template_id, revision, workflow_json,
  bindings_json, requirements_json, created_at)` — immutable.
- `comfy_provision_jobs(id, server_id, status, step, log_tail, error_code, …)`.
- `comfy_runs(id, user_id, server_id, template_id, revision, params_json,
  count, seed_mode, status, counts…, created_at, updated_at)`.
- `comfy_run_items(run_id, ordinal, status, remote_prompt_id, seed,
  submitted_at, finished_at, error_code, image_count)`.

## Run Lifecycle

1. Create run: freeze revision + parameter values; validate values against
   bindings (types/limits) → 202.
2. Scheduler per server, items strictly by ordinal, one item submitted at a
   time (ComfyUI executes serially anyway; keeps stop responsive):
   - Persist `submitting` + generated `client_id` **before** `POST /prompt`.
   - Render workflow: deep-copy revision JSON, set each bound input; seed per
     item = base seed + ordinal (or random-per-item, frozen at claim).
   - Store returned `prompt_id`; status `running`; poll `/history/{id}`
     (2 s, plus `/queue` for position; websocket progress is a later add-on).
   - On completion download each output via `/view?filename&subfolder&type`
     with a size cap, validate PNG, publish atomically, then mark succeeded.
3. Failure of one item → item failed, continue next. Server unreachable →
   pause the server lane with backoff (same pattern as `lane_health`), do not
   consume items; operator can stop.
4. Stop → `stopping`; current remote prompt receives `/interrupt` (only if it
   is ours) or is deleted from the remote queue; then `stopped`.
5. Restart recovery: `submitting` with no `prompt_id` → check remote
   `/history` and `/queue` for our `client_id`; found → adopt; absent →
   `outcome_unknown`. `running` → resume polling/collection. Never resubmit.

## Provisioning Details

- Install dir default: `/hy-tmp/comfyui-nai` if `/hy-tmp` exists (gpushare data
  disk), else `~/comfyui-nai`; overridable per server.
- Torch: detect CUDA via `nvidia-smi`; install the matching torch wheel index
  (e.g. cu128 for RTX 50-series) only if `import torch; torch.cuda.is_available()`
  fails in the venv.
- ComfyUI start: `setsid nohup python main.py --listen 127.0.0.1 --port 8188`
  with pid file and log in install dir; health = `GET /system_stats` via tunnel.
- Mirrors: profile fields `pip_index_url`, `hf_endpoint` (e.g. hf-mirror),
  `github_proxy` optional; all values validated as https URLs.
- Requirement check before a run: compare template requirements with remote
  `/object_info` (node classes, available ckpt/lora names). Missing → 409
  `comfy_requirements_missing` with the list; UI offers provisioning.

## Frontend

- Header button 「ComfyUI 作图」 (shows unfinished run count) opening a lazily loaded full-screen page
  `ComfyWorkspace.tsx` (same pattern as `CharacterWorkflow`), store
  `comfy-store.ts`, typed client `comfy-api.ts` over two path-restricted
  `WorkspaceApi` helpers (`comfy`, `comfyImage`).
- Tabs: 作图 (server + workflow pickers, prompt editors for bound text fields,
  other bound fields, count, submit, current queue) · 图库 (run list → thumbnail
  grid → viewer with frozen params, download, delete) · 服务器 (list, add dialog
  with imported-key picker, probe, provision with live log, start/stop ComfyUI,
  reset host key) · 工作流 (upload JSON, binding editor, revisions) · 环境配置
  (profile editor, NoobAI preset).
- Polling only (no websockets) consistent with existing run views.

## Security

- SSH keys/host pins under the private state dir; never returned by the API.
- Remote commands built from argv lists via `shlex.join`; profile URLs/paths
  validated (https, safe relative model paths, no `..`).
- Downloaded images: bounded size, PNG/JPEG/WebP magic check, Pillow bounds
  as for thumbnails. ComfyUI PNG metadata (embedded workflow/prompt) is kept in
  the private original; thumbnails are re-encoded without metadata.
- Logs record server id, step and error codes only — no prompts, commands with
  secrets or remote output that may contain tokens (provision output is
  sanitized and kept only in the owner-visible bounded log).

## Compatibility / Rollout

- Additive schema migration (0021) + additive routes; API-first deployment per
  deployment contract; new private dirs created in lifespan, not at import.
- systemd unit already has a private state dir; outbound SSH needs no new
  unit permission. Verify `ProtectSystem`/network settings allow outbound TCP.
- Rollback: web-only fallback hides the page; the additive API stays.

## Tradeoffs

- One item in flight per server: simpler stop/recovery; ComfyUI is serial
  per GPU anyway, so throughput loss is only the ~1 s handoff.
- Polling `/history` vs websocket progress: polling first; step progress can be
  added later without schema change.
- Templates require API-format JSON to avoid depending on remote node
  definitions for conversion.
