# Remote ComfyUI Contract

## Scope / Trigger

Use when changing `apps/api/src/novelai_api/comfy/`, migration `0021_comfy.sql`,
the `/api/comfy/*` routes, `novelai-admin comfy-*` commands, or the web files
`comfy-api.ts`, `comfy-store.ts` and `ComfyWorkspace.tsx`. The operator rents
GPU hosts that start nearly empty; this host (no GPU) owns every durable fact
and a rented host is a disposable worker reached over SSH (2026-11-16).

## Signatures

- Keys: `novelai-admin comfy-import-key PATH [--name N] [--state-dir DIR]`,
  `comfy-list-keys`, `comfy-remove-key ID`. Files live in
  `<state>/comfy-keys/<uuid>.key|.json` (dir 0700, files 0600, chowned to the
  state-directory owner when run as root). `GET /api/comfy/keys` returns only
  id, name, algorithm, SHA256 fingerprint and created_at.
- Servers: `GET|POST /api/comfy/servers`, `GET|PUT|DELETE /api/comfy/servers/{id}`,
  `POST .../host-key/scan`, `POST .../host-key/trust {fingerprint}`,
  `POST .../probe`, `POST .../comfyui/stop`, `POST .../check`.
- Profiles: `GET /api/comfy/profile-presets`, `GET|POST /api/comfy/profiles`,
  `GET|PUT|DELETE /api/comfy/profiles/{id}`.
- Provisioning: `POST /api/comfy/servers/{id}/provision {mode: full|start,
  profile_id}` -> 202; `GET .../provision-jobs/latest`,
  `GET /api/comfy/provision-jobs/{id}`, `POST .../stop`.
- Templates: `POST /api/comfy/templates/analyze`, `GET|POST /api/comfy/templates`,
  `GET|PUT|DELETE /api/comfy/templates/{id}` (`?revision=`), `GET .../revisions`.
- Runs: `POST /api/comfy/runs {id, server_id, template_id, revision?, values,
  count 1..500, seed_mode random|increment|fixed}` -> 202; `GET /api/comfy/runs`,
  `GET|DELETE /api/comfy/runs/{id}`, `POST .../stop`.
- Images: `GET /api/comfy/images/{id}` (PNG/JPEG/WebP original),
  `GET .../thumbnail` (WebP via `ThumbnailCache`), `DELETE /api/comfy/images/{id}`.
- LoRA library: `novelai-admin comfy-import-lora PATH [--name F.safetensors]`,
  `comfy-list-loras`, `comfy-remove-lora SHA`; files in
  `<state>/comfy-loras/<sha256>.safetensors|.json` (0700/0600, service-owned).
  `GET /api/comfy/loras`, `DELETE /api/comfy/loras/{sha256}`. Profiles list
  `library_loras` (SHA-256 ids). Nginx caps bodies at 32 MiB, so there is no
  browser upload; imports are CLI/automation only.
- All API models carry a `Comfy` prefix. A plain `RunCreate` collided with the
  style-experiment schema and silently renamed it in OpenAPI.

## Contracts

- Transport goes through `RemoteConnector`/`RemoteSession` (`ssh.py`). Production
  uses asyncssh with `config=None`, `agent_path=None`, publickey only and the
  pinned host key as the sole trusted key. ComfyUI stays bound to remote
  `127.0.0.1`; HTTP uses a loopback-only local forward per session.
- Host keys are trust-on-first-use with explicit confirmation: scanning uses
  `get_server_host_key` (no authentication); trust requires the scanned
  fingerprint; a mismatch is `409 ssh_host_key_mismatch` until rescan + trust.
  Changing host/port clears the pin; changing pin/install dir clears the probe.
- Remote commands are argv lists joined with `shlex.join`; scripts are static
  strings in `scripts.py` fed to `bash -s --` with values as positional args.
  Host, user, install dir, node names, refs, model names and URLs are validated
  (https only, no credentials, plain file names, no `..`).
- Provisioning is idempotent: probe -> base (git clone, venv with system site
  packages, torch only if CUDA torch is missing, requirements keyed by hash) ->
  nodes -> models (curl resume into `.part`, verify size/SHA-256, atomic rename,
  `.<file>.sha256` marker) -> start (setsid, pid file) -> verify `/system_stats`.
  One running job per server (partial unique index). Restart marks running
  jobs `interrupted`; stop cancels the SSH channel. Logs are bounded (1500 lines,
  128 KiB) and flushed about once a second.
- Provisioning uploads selected library LoRAs after models: `LORA_CHECK`
  (exit 0 present+verified, 10 upload needed) -> SFTP to `<file>.part` ->
  `LORA_FINALIZE` (size/SHA-256, atomic rename, `.sha256` marker). A missing
  library entry fails the job with `provision_lora_missing`.
- Host keys: scans and connections prefer ED25519 (then ECDSA, RSA) so the
  fingerprint matches what `ssh`/`ssh-keyscan` show; connections negotiate only
  the pinned key's algorithm.
- Base venv: when `python3 -m venv` lacks ensurepip (common rental images), build
  `--without-pip` and reuse the system pip. Default pip index is the host's
  own config (Tsinghua measured ~35x slower than the host's Aliyun mirror).
- Templates accept only ComfyUI API format; UI format (`nodes` + `links`) is
  `422 comfy_workflow_ui_format`. Revisions are immutable; renaming alone does
  not create one. Bindings target literal inputs only.
- Runs freeze workflow, bindings and coerced values. One worker per server,
  runs oldest first, one item in flight. `prompt_id` and `client_id` are stored
  before `POST /prompt`; recovery looks the id up in `/history` and `/queue` and
  never resubmits (unknown -> `outcome_unknown`). Item failures continue.
  SSH/HTTP loss pauses the server lane with 15 s -> 2 min backoff and surfaces
  `server_error`; a stopping run settles even while offline. Requirements
  (`/object_info/{class}` combo lists) are checked before the first item.
- Images are validated (PNG/JPEG/WebP, <= 64 MiB, <= 16384 px), stored under
  `<state>/comfy-images/<run_id>/` with 0700/0600 and atomic rename, keep the
  3 GiB free-disk reserve and are inserted idempotently by
  `(run_id, ordinal, image_index)`. SQLite stores metadata only.
- Servers cannot be deleted while provisioning or with unfinished runs;
  deletion keeps runs (`server_id` set NULL) and images. Template deletion keeps
  runs, which own their frozen copy.

## Multi-character workflows (verified 2026-11-16 on RTX 4090, ComfyUI-ppm 4826dfd)

- Works: `AttentionCouplePPM` with `LatentToMaskBB` regions (global 0.6, left/right
  0.4, 10% overlap); character LoRAs loaded model-wide (0.7) and their text-encoder
  parts per region via `CreateHookLora(strength_model=0)` + `SetClipHooks`.
- Fails: area conditioning with hook LoRAs that patch the model
  (`strength_model > 0`) -> `mat1 and mat2 must have the same dtype (Half vs
  BFloat16)` in KSampler. Do not ship that variant.
- GitHub custom nodes install from codeload tarballs pinned to a commit.

## Validation & Error Matrix

| Condition | Result |
| --- | --- |
| No/unknown imported key | 422 `ssh_key_missing` |
| Host key not yet trusted | 409 `ssh_host_key_unpinned` |
| Host key changed | 409 `ssh_host_key_mismatch` |
| SSH refused / timeout | 502 `ssh_unreachable` / 504 `remote_timeout` (retryable) |
| Second provision on a server | 409 `comfy_provision_active` |
| UI-format workflow | 422 `comfy_workflow_ui_format` |
| Unknown/invalid run value | 422 `comfy_value_invalid` |
| Same run id, other definition | 409 `comfy_run_conflict` |
| 20 unfinished runs | 409 `comfy_run_queue_full` |
| Missing nodes/models | run `failed`, `comfy_requirements_missing` |
| `/prompt` 400 / execution error | item `comfy_prompt_rejected` / `comfy_execution_failed` |
| Storage below reserve | item `result_storage_unavailable`, no retry |

## Tests Required

Offline only (`test_comfy_*.py`): fake connectors and an in-memory fake ComfyUI,
a loopback asyncssh server for the real connector, real bash scripts against PATH
shims (git/curl/python), synthetic Pillow images. Cover key privacy, host-key
pinning, quoting, owner/Origin isolation, provisioning order/failure/stop/
restart, script idempotency/resume/verification, template detection/revisions,
run rendering, recovery without resubmission, lost connections, stop, storage
refusal and backup. Never contact a real rented host in automated tests.

## Wrong vs Correct

- Wrong: retry `POST /prompt` after a lost response. Correct: look up the stored
  `prompt_id`, otherwise `outcome_unknown`.
- Wrong: upload a 7 GB checkpoint from this host. Correct: the rented host
  downloads it (hf-mirror) and verifies SHA-256.
- Wrong: accept any host key or read the operator's `~/.ssh` from the service.
  Correct: imported key in private state plus explicitly trusted host key.
