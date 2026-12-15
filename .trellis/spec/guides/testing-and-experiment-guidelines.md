# Testing, Privacy, and GPU Experiment Guidelines

> Authoritative cross-layer guide for data privacy, offline code testing (L1–L3),
> and non-production GPU image/training experiments & test gallery publishing (L4).
> Keep `AGENTS.md` (and `GEMINI.md`) as the concise always-loaded rule summary;
> keep detailed tables and procedures here to avoid drift.

---

## 1. Privacy & Data Access Matrix (Operator Rule, 2026-12-15)

SQLite is **not** off-limits as a whole. Access is governed by **content
sensitivity**, using **read-only, explicit-column** queries. The rules below apply
across **local, production, remote GPU, and Google Drive storage**, including all
copies, backups, staging directories, and export archives.

### Core Principles

1. **Three core RED (forbidden) targets:**
   - **Style/general training words and prompts** (character-related words and
     character LoRA workflows are allowed; see GREEN below).
   - **Style training-set images** and **images generated with a style LoRA**
     (including thumbnails, copies, exports, and **all corresponding image links**).
   - **Credentials, auth digests/sessions, and OAuth/Drive consent URLs.**
2. **Yellow warning (⚠️ ask before viewing):** Ordinary generated images that did
   **not** use a style LoRA (including direct NovelAI outputs) and pure 3D
   mannequin renders/masks **cannot be opened directly**. Emit a clear `⚠️` warning
   listing the exact files/paths and reason, and wait for the operator's explicit
   approval for that request.
3. **Unverified origin defaults to RED:** If you cannot prove whether an image used
   a style LoRA, or whether a `caption_overrides` / `image_caption_tags` /
   `dataset_review_*` row belongs to a character training set, treat it as **RED**.
   Never guess to downgrade access.
4. **No indirect access:** Never bypass these limits via scripts, tools, delegated
   subagents, browsers (including opening the test gallery), `curl`/fetch, API
   responses, unfiltered logs, OCR, or decoding image bytes. Never print protected
   text, payloads, or links in chat replies or logs.
5. **Automated tests stay strictly synthetic:** `pytest`, `node --test`, and
   `deploy/tests` always run against synthetic fixtures and disposable SQLite/temp
   directories — never production SQLite or real media.

### Access Tiers

| Tier | Category | Scope | Rule |
|---|---|---|---|
| **RED (Forbidden)** | **Style/general prompts & training words** | Prompt/recipe/request/scene JSON columns listed in the SQLite table below (including `comfy_pose_presets.base_prompt` and `figures_json[*].action`); style training-set caption `.txt` and per-image tags; `review_tag_filters.patterns_json` and `dataset_review_requests.tag_filter_json`; non-character or unverified `caption_overrides` and `image_caption_tags`; style or unverified `dataset_review_requests` / `dataset_review_items` contents (`tags_json`, `applied_tags_json`, `reason`, `scores_json`, `title`, `thresholds_json`, `score_keys_json` — only `id`, `status`, `action`, and `COUNT(*)` may be inspected); model metadata headers (e.g. `.safetensors` headers containing training tag frequencies). | Never read, print, summarize, or export. |
| **RED (Forbidden)** | **Style training images & style-LoRA outputs** | Style LoRA training sets (e.g. `aoqistyle`, `kind='style'`) and thumbnails; all images generated with a style LoRA (test gallery `/srv/novelai-test/`, ComfyUI outputs `comfy-images/` and remote outputs, matching `generation-images/`, plus thumbnails); any generated image whose origin cannot be confirmed non-style-LoRA; exported ZIP/TAR archives and staging dirs of protected sets; `comfy-base-uploads/` (uploaded ComfyUI repaint base images & `.base.png.thumb.webp`). | Never open, view, decode, or preview. **Never open the test gallery in a browser.** |
| **RED (Forbidden)** | **Image links** | `provider_image_links.links_json` (upstream signed download links); any direct, signed, or preview URL pointing to style training images or style-LoRA-generated images. | Never read, print, fetch, or open. *(Sending the operator the gallery entry URL `https://www.firesoul.cn/novelai/test/#files/<exp>` for self-review is allowed, provided the assistant never opens or fetches it.)* |
| **RED (Forbidden)** | **Credentials, consent URLs & raw sensitive logs** | `.env` / `.env.local`, `/etc/novelai`, `access_tokens`, `browser_sessions`, API keys, OAuth secrets, SSH private keys, rclone configs; Google Drive `colab drivemount` consent URLs; unfiltered logs/tracebacks containing forbidden text, tokens, payloads, or URLs; browser-local comic lettering text. | Never read or print secrets/consent URLs. Filter/redact logs before viewing. |
| **YELLOW (⚠️ Ask first)** | **Non-style-LoRA ordinary generated images** | Generated images **confirmed not** to use a style LoRA (including direct NovelAI `generation-images/` and non-style-LoRA `comfy-images/`). | Do **not** view directly. Emit `⚠️` warning (files/paths + reason) and obtain explicit per-request operator approval first. |
| **YELLOW (⚠️ Ask first)** | **Pure 3D mannequins & masks** | Un-generated 3D mannequin renders and segmentation masks (e.g. `pose_4px.png`, `pose_0px.png`, `mask_*.png`, `vrm_v3_preview`, `comfy-pose-renders/`). | Do **not** view directly. Emit `⚠️` warning (files/paths + reason) and obtain explicit per-request operator approval first. |
| **YELLOW (Restricted pipeline)** | **Automated scoring / caption tagging** | Dedicated GPU-host candidate scorer (2026-11-18) and style caption supplementer (2026-11-20). | Scorer may read candidate images and return **only** file names, numeric scores, head counts, and probabilities of an explicit fixed tag list (no full tag dumps, captions, or descriptions). Style tagger may append missing tags excluding a fixed style/rendering list and return **only** aggregate counts (no per-image tags, captions, or images). |
| **GREEN (Allowed)** | **Character training sets & character words** | Character LoRA training-set images and caption `.txt` files (2026-11-19 / 2026-11-23: all character dataset runs across GPT, NovelAI, and Gemini branches, exports, staging copies, early Aoqi sets, and source manifests); `comfy_character_presets` (all columns, including `positive`/`negative`); `caption_overrides`, `image_caption_tags`, and `dataset_review_requests` (excluding `tag_filter_json`) / `dataset_review_items` **when confirmed via join/membership to belong to a character training set**. | Directly allowed. *(Unverified origin defaults to RED; `tag_filter_json` is always RED.)* |
| **GREEN (Allowed)** | **Character LoRA workflow data** | All 5 `character_workflow*` tables (`character_workflows`, `character_workflow_revisions`, `character_workflow_advice`, `character_workflow_launches`, `character_workflow_dependencies`) including all JSON fields; workflow view revision images (front/side/back/left/right, confirmed or not). | Directly allowed. |
| **GREEN (Allowed)** | **Reference-image library** | `reference-images/` (uploaded references and results set as references, 2026-11-23). | Directly allowed. |
| **GREEN (Allowed)** | **Names, metadata & code** | Dataset/collection/experiment/model/template/preset/workflow names, triggers; file names, counts, sizes, dimensions, SHA-256, timestamps, status, error codes, elapsed time, processes, permissions, schema/table/column names, row counts; source code, built-in prompt libraries, specs, SQL migrations, synthetic fixtures. | Directly allowed. |
| **GREEN (Redact output)** | **Operational config/logs/users** | `comfy_profiles.definition_json`, `comfy_provision_jobs.log_text`, `users`. | Allowed **only with redaction**: strip any embedded URL credentials/tokens/passwords, sensitive `label` values, private host paths, or secret fragments before printing. |

### SQLite Read-Only Query Guardrails (Verified against `migrations/0001–0034`)

- **Never** run `SELECT *` or `sqlite3 .dump`, and **never** read or `strings`/`grep` raw `.db`, `-wal`, `-shm`, or backup files.
- **Check `migrations/*.sql` first** to verify exact column names.
- Open **read-only** (`file:<path>?mode=ro` with `uri=True`, or `PRAGMA query_only = ON`) and `SELECT` only explicitly allowed columns. Never modify production SQLite without explicit operator authorization.
- For JSON columns with mixed contents (e.g. `comfy_pose_presets.figures_json`), extract only allowed keys via `json_extract` or filter in code before printing.

| Access | Tables / Columns |
|---|---|
| **Full-table GREEN** (explicit columns still preferred) | `experiment_names`, `dataset_collections`, `dataset_collection_members`, `experiment_membership`, `discarded_images`, `purged_images`, `mirrored_images`, `reference_images`, `comfy_base_uploads` *(metadata only; image files are RED)*, `comfy_training_sets`, `comfy_trainings` *(including `params_json`, verified `extra="forbid"` numeric hyperparameters only)*, `comfy_templates`, `comfy_images` *(metadata only)*, `comfy_run_items`, `comfy_servers` *(including `probe_json`, hardware/env probe only; no private keys)*, `comfy_character_seeds`, `comfy_character_presets` *(all columns)*, `character_workflows`, `character_workflow_revisions`, `character_workflow_advice`, `character_workflow_launches`, `character_workflow_dependencies`. |
| **GREEN with redaction** | `comfy_profiles` (`definition_json`), `comfy_provision_jobs` (`log_text`), `users` (`id`, `label`, `created_at`). Redact URL credentials/tokens, sensitive `label`, and host secrets before output. |
| **Mixed tables** (ID/name/status/count/time GREEN; listed columns RED) | `generation_jobs` (RED: `positive_prompt`, `negative_prompt`, `provider_request_json`, `settings_json`); `style_experiment_runs` (RED: `definition_json`); `prompt_snapshots` (RED: `entries_json`); `dataset_recipes` (RED: `recipe_json`); `style_presets` (RED: `settings_json`); `comfy_runs` (RED: `workflow_json`, `bindings_json`, `values_json`, `definition_json`, `scene_json`, `compiled_json`, `recipe_snapshots_json`); `comfy_run_item_plans` (RED: `override_json`, `draws_json`, `recipe_json`); `comfy_template_revisions` (RED: `workflow_json`, `bindings_json`); `comfy_scene_drafts` (RED: `scene_json`, `actions_json`); `comfy_pose_presets` (RED: `base_prompt`, `figures_json[*].action`; GREEN: geometry `joints`/`region` and metadata). |
| **Dataset-scoped tables** | `caption_overrides`, `image_caption_tags`, `dataset_review_requests` *(excluding `tag_filter_json`, always RED)*, `dataset_review_items`: **GREEN** only when verified via join/membership to belong to a **character** training set; **RED** for **style** training sets or unverified origin (for style/unverified review requests, only `id`, `status`, `action`, and `COUNT(*)` may be queried). |
| **Full-table RED** | `review_tag_filters`, `tag_glossary`, `provider_image_links`, `access_tokens`, `browser_sessions`. |

### Log & Command Redaction Checklist

- Before reading or quoting `run.log`, `comfyui.log`, `comfy_provision_jobs.log_text`, or `colab.sh` output, filter out prompts, captions, tokens, API keys, cookies, OAuth URLs, `accounts.google.com` consent links, signed image URLs, and raw upstream error bodies/tracebacks.
- Keep `run_meta.json` free of private prompts (store only `boot_id`, `status`, `bytes`, `sha256`, `seconds`, and relative file paths).
- Never place prompts, tokens, or OAuth URLs in `scripts/gpu-test/port_lease.py --note`.

---

## 2. Testing Methods (L1–L4)

Every layer proves **only its own boundary**. Passing L1–L3 never proves real GPU
compatibility, VRAM headroom, runtime, or visual quality.

| Layer | Scope | Primary Command | Data & Isolation | Detail Spec |
|---|---|---|---|---|
| **L1 Backend** | `apps/api` unit/contract/security/migration tests, Ruff, `uv.lock`, OpenAPI snapshot | `./scripts/check.sh fast` or `full` (Python 3.14 + `uv`; `--parallel` uses `-n 2` only when host is idle); `./scripts/check.sh security` for `security or migration` | Synthetic fixtures + disposable SQLite under `/var/tmp/novelai-api-tests-*` (auto-removed); `tests/conftest.py` blocks external network, reserved ports `2302` & `2400–2410`, and unmarked `subprocess`. No Python type checker is configured (never report passed). | [Backend Quality Guidelines](../backend/quality-guidelines.md) |
| **L2 Frontend** | `apps/web` `src/**/*.test.ts`, ESLint, `tsc --noEmit`, Vite build | `npm test` (`node --test`, Node 24+ native TS stripping), `npm run typecheck`, `npm run lint`, `npm run build` (`NAI_WEB_BASE_PATH=/novelai/` for prod); also run by `./scripts/check.sh` | Synthetic data & shared JSON vectors in `src/test-fixtures/`. No DOM or browser E2E runner is installed on the host. | [Frontend Quality Guidelines](../frontend/quality-guidelines.md) |
| **L3 Deploy & Ops** | `deploy/tests/test_*.py` (redeploy, prune releases, prune test outputs, GPU port lease) | `python3 -B -m unittest discover -s deploy/tests -p 'test_*.py'` (also run by `./scripts/check.sh`) | Synthetic Git/release/SQLite trees, mocked systemd/subprocess/HTTP, private `/var/tmp` `TMPDIR`. | [Host Deployment Contract](../backend/deployment-contract.md) |
| **L4 Real GPU** | Image generation ablations, LoRA evaluation, large-canvas/multi-character tests, external LoRA training | Dedicated `/var/tmp/<exp>/` scripts + `/var/lib/novelai/colab-cli/colab.sh` + pinned SSH-only bridge (`2400–2410`) + test gallery | Authorized models/LoRAs, synthetic inputs / authorized character sets / 3D mannequins (⚠️ yellow warning if viewed). **Operator reviews generated gallery images.** | Section 3 below & [Remote ComfyUI](../backend/remote-comfyui-contract.md) |

### Unified Local Gate (`scripts/check.sh`)

```sh
./scripts/check.sh fast              # ruff, fast pytest (unit/contract, not slow), deploy unittest, web test + typecheck
./scripts/check.sh changed           # targeted subset for local git status changes
./scripts/check.sh security          # pytest -m "security or migration"
./scripts/check.sh full              # ruff, full pytest, deploy unittest, web test + lint, uv lock --check --offline
./scripts/check.sh full --parallel   # adds pytest -n 2; only when host is idle
```

`scripts/check.sh` runs with low priority (`nice -n 15`, `ionice -c 2 -n 7`) and
scrubs `NAI_*`, `OPENAI_API_KEY`, and `CODEX_API_KEY` automatically. Note that
`.github/workflows/ci.yml` mirrors CI checks, and `scripts/check.sh` is an offline
gate — it does not prove live provider behavior or production service startup.

### GPU Experiment Design Principles (L4)

- **Controlled ablation matrix:** Vary only 1–2 factors per round (e.g. LoRA slice,
  negative style weight, architecture, resolution, sampler). Include a baseline
  column and a `0_*` input reference column for side-by-side gallery comparison.
- **Two-phase approach (divergent vs. convergent):**
  - *Divergent exploration:* Start small (few poses, 1–2 seeds) and run a
    **1-image smoke test** for any new resolution, node, sampler, or architecture.
    **Never stretch unmeasured estimates** — clearly separate measured numbers from
    unmeasured items awaiting a smoke test.
  - *Convergent validation:* Expand only the top 1–3 winning recipes to multiple
    seeds (e.g. 5 seeds) to check consistency and failure rate. Reuse already
    verified seed outputs instead of re-generating duplicates.
- **GPU tier positioning** (strictly better than T4 unless explicitly approved;
  never hardcode CU/hr rates in specs — read live `colab.sh usage`):
  - **L4 (23 GB, lower rate):** Suitable only for already-converged, ~1.0 MP,
    low-VRAM batch runs (e.g. `RS_TokenLoRA`). Not suitable for divergent
    exploration, untested large canvases, heavy multi-stage detailers/upscalers,
    or rapid trial-and-error cycles.
  - **A100 (mid/high rate):** Preferred for divergent exploration, larger canvases,
    complex node graphs/multi-character tests, and LoRA training.
  - **H100 (80 GB, high rate):** Use only when the plan and scripts are fully
    prepared for short, high-throughput continuous runs; never leave idle.
- **Offline pre-validation:** Before spending GPU time, run an offline check
  (e.g. `test_offline.py`) validating workflow JSON structure, node links, seeds,
  zero-overlap masks, and input SHA-256 digests.
- **Independent lifecycle per test (default):** Each test/experiment independently
  manages its own GPU rental, session name (`nai3`, `nai4`, …), bridge port
  (`2400–2410`), `/var/tmp/<exp>/` directory, and release. Never reuse, wait on,
  modify, or stop another active session's GPU or delete its `/var/tmp` directories.

---

## 3. Testing Workflows (SOP)

### A. Code-Change Testing Workflow (L1–L3)

1. **Before editing:** Read the relevant `In use` contracts from
   `.trellis/spec/{backend,frontend}/index.md` and this guide. Preserve unrelated
   uncommitted changes (check `git status -sb` first in shared workspaces).
2. **Run scoped checks:** Run `./scripts/check.sh fast` (or `changed` / `security`
   / `full` matching the blast radius). If a required tool is missing or skipped,
   report it as **unchecked**, never as passed.
3. **Verify contracts & hygiene:** For public API changes, verify the OpenAPI
   snapshot on Python 3.14 and check `apps/web/src/api.ts`. Ensure no credentials
   or forbidden content enter tests or snapshots. Before releasing from a dirty
   workspace, validate against an isolated export of the exact commit.
4. **Wrap up:** Remove only your own temporary `/var/tmp` directories. Report exact
   commands, results, and remaining runtime/production gates. Do not deploy,
   migrate production SQLite, or run `git commit` unless explicitly requested.

### B. GPU Experiment & Test Gallery Workflow (L4, 6 Stages)

#### Stage 1: Proposal & Pre-Run Authorization Gate
1. Present the experiment matrix (columns, poses/inputs, seeds, total vs. newly
   generated count, reused items) and runtime/CU estimate grounded in measured data
   (flag unmeasured items explicitly).
2. Check live balance/sessions (`colab.sh usage` and `colab.sh sessions`) and
   passive port status (`./scripts/gpu-test/port_lease.py status`).
3. **Obtain explicit operator confirmation on all 3 items before grabbing or
   running a GPU:**
   - **Task scope** (exact matrix/tier and whether a smoke test precedes batch).
   - **GPU tier** (L4 / A100 / H100; reuse an existing idle GPU of this test or
     allocate a new runtime).
   - **Post-run release policy** (`release` after verification vs. `keep` online).
4. *(Note: Dataset preparation or uploading datasets to Google Drive requires
   **no GPU** — never grab, probe, SSH into, or release a GPU for upload-only
   requests.)*

#### Stage 2: Isolated Workspace & Connection
1. Create a private server directory `/var/tmp/<exp>/` (`0700`). Never overwrite a
   prior round and never create temp dirs under `/home/ubuntu`.
2. Reserve a free loopback port in `2400–2410`:
   ```sh
   ./scripts/gpu-test/port_lease.py pick --session <session> --gpu <tier> --release-policy <release|keep>
   ```
   (Never pass prompts, tokens, or OAuth URLs in `--note`.)
3. Allocate the Colab runtime under the independent session name and launch a
   standalone SSH-only bridge wrapper under `/var/tmp/<session>-bridge-svc/`
   (`novelai`-owned `0700`) forwarding `127.0.0.1:<port>` → remote `2223`.
   - **Never occupy `127.0.0.1:2302`** (reserved for production online drawing).
   - **Never modify `/var/lib/novelai/colab-bridge/{bridge.sh,remote-setup.sh,mount-drive.py}`**
     — they are SHA-256-pinned by `colab_host.py` and reserved for `nai2`.
   - Use pinned host-key SSH (`StrictHostKeyChecking=yes`, `UserKnownHostsFile=/dev/null`,
     `KnownHostsCommand` reading `/var/lib/novelai/colab-bridge/host_ed25519.pub`).
     Never install rclone, rclone config, credentials, or bulk LoRA prefetches on
     the GPU.
4. For native Drive mount, run `colab.sh drivemount -s <session> /content/drive`.
   If browser consent is required, let the operator complete it and **never log or
   print the consent URL**. Verify with `mountpoint -q /content/drive` **and**
   presence of expected files under `/content/drive/MyDrive/nai-colab/` (exit code
   `0` alone is not proof).
5. Copy only needed models/LoRAs to local GPU disk and verify SHA-256.

#### Stage 3: Offline Check → Preflight → Smoke Test → Detached Execution
1. Run offline validation (e.g. `test_offline.py`). If inspecting pure 3D mannequin
   renders or masks, issue a **⚠️ yellow warning** and wait for approval first.
2. On the GPU, run `preflight` against live ComfyUI `/object_info` schemas and
   choices. For any **new resolution, node, sampler, or architecture**, run a
   **1-image smoke test** first and verify peak VRAM, runtime, and zero
   `fallback/OOM/error` before starting the full batch.
3. Launch the runner detached from SSH (`setsid -f` so `PPID=1`).
4. Write outputs atomically (`*.tmp.png` → final `.png`) and update `run_meta.json`
   incrementally (`boot_id`, `status`, `bytes`, `sha256`, `seconds`; no private
   prompts). Re-runs must skip already verified `ok` items.
5. On disconnect, reconcile the live assignment, process, and `run_meta.json`
   before resuming. Never duplicate an in-flight job or silently rent a new GPU.

#### Stage 4: Verification & Test Gallery Publication
1. **GPU-side check:** Confirm the runner exited cleanly, `run.log` summary shows
   `failed=0`, `run_meta.json` has all expected `ok` entries with unique SHA-256
   digests, and zero `*.tmp*` files remain. Check filtered `comfyui.log` for
   `fallback|oom|out of memory|traceback|error|exception|\bfail|warn|\bnan\b|cuda error`
   (never printing prompts or secrets).
2. **Incremental verified sync:** Sync into `/srv/novelai-test/files/<exp>/`
   (gallery URL: `https://www.firesoul.cn/novelai/test/#files/<exp>`).
   - Prefer **incremental per-file or small-batch sync** that skips files whose
     local size and SHA-256 already match, writes downloads to a temporary file,
     verifies exact byte size and SHA-256, and then replaces the target. Avoid
     relying solely on a single multi-tens-of-MB `tar` stream that can leave a
     truncated file if the Colab tunnel resets.
   - For large batches, optional mid-run incremental syncs (excluding `*.tmp.png`)
     are allowed so the operator can monitor progress.
3. **Gallery naming & layout:**
   - Directory name: `expMMDD_<short_topic>` (lowercase letters, digits,
     underscores; never overwrite an existing gallery directory).
   - Structure: `0_<inputs>/` (e.g. `0_3D姿势输入/`) + numbered column subdirs
     (`1_.../`, `2_.../`) + `README.md` (goal, fixed params, column table,
     recommended review order; **no forbidden prompts or secrets**).
4. **Ownership & permissions (mandatory):**
   ```sh
   sudo -n chown -R ubuntu:www-data -- /srv/novelai-test/files/<exp>
   sudo -n find /srv/novelai-test/files/<exp> -type d -exec chmod 2750 {} +
   sudo -n find /srv/novelai-test/files/<exp> -type f -exec chmod 0640 {} +
   ```
   (`2750` preserves the setgid bit so `www-data` group inheritance holds.)
5. **Final audit:**
   - `bad_dir_mode=0`, `bad_file_mode=0`, `bad_owner=0`, and `stray_dotfiles=0`
     (no macOS `._*` or `*.tmp*`).
   - Run as `www-data` from `cwd="/"` to confirm `readable_by_www_data` equals the
     exact expected file count and 0 unreadable files/dirs exist.
   - Verify SHA-256 matches for all generated outputs (`unique_sha256` = expected),
     all `0_*` input files against `/var/tmp/<exp>/prepared_inputs/`, and
     `README.md`.
6. **Back up logs:** Copy `run_meta.json` and `run.log` to `/var/tmp/<exp>/` before
   releasing the GPU.

#### Stage 5: Reporting & Release / Handoff
1. **Metadata-only report:** Report verified counts, per-column timings (avg/min/
   max/sum), filtered anomaly check, gallery URL, active instance status, and live
   `colab.sh usage`. **Never open the gallery or view style outputs.**
2. **If release policy is `keep`:** Leave the `2400–2410` bridge active, state the
   current `CU/hr` rate and balance to prevent accidental idle burn, and **never**
   rebind `2302` without explicit operator approval.
3. **If release policy is `release` (or on operator stop command):**
   - Confirm all verified artifacts and logs are saved on the server.
   - Stop the session's bridge service and verify its `2400–2410` port is closed.
   - Run `sudo -n -u novelai /var/lib/novelai/colab-cli/colab.sh stop -s <session>`
     — **NEVER run `colab.sh stop --all`**.
   - Run `colab.sh sessions` **twice consecutively** to confirm the session is gone,
     plus `colab.sh usage` to verify the updated burn rate and balance.
   - Release the local port lease:
     `./scripts/gpu-test/port_lease.py release --session <session>`.
   - Confirm unrelated sessions/services and port `2302` remain untouched.
4. **If handing off to production `2302`:** Follow the explicit handoff procedure
   in [Remote ComfyUI](../backend/remote-comfyui-contract.md) (never stop/recreate
   the runtime; verify login using the website connector and its own key).

#### Stage 6: Cleanup & Cross-Session Handoff
- Remove your own `/var/tmp/<exp>/` and `/var/tmp/<session>-bridge-svc/` once the
  experiment series is finished and artifacts are verified. **Never delete another
  session's `/var/tmp` directories.**
- Never delete `/srv/novelai-test/files/` without explicit operator authorization.
  When pruning expired legacy test outputs, use the metadata-only helper
  `./scripts/prune-test-outputs.py` (dry-run by default; pass `--apply` only when
  authorized; `--html-dir /srv/novelai-test` scans top-level `*.html` only and
  protects `index.html`).
- **Cross-session handoff checklist:** timestamp (with timezone), active instance
  (session, GPU, bridge port, `boot_id`, live balance/rate), **confirmed release
  policy**, progress & verified gallery counts/URL, uncommitted repo changes,
  key paths, and the next session's exact first step.

---

## 4. Wrong vs. Correct

- **Wrong:** Run `SELECT * FROM generation_jobs LIMIT 1` to check a job status.
  **Correct:** Check `migrations/*.sql`, open SQLite `mode=ro`, and `SELECT id, status, updated_at, error_code`.
- **Wrong:** Assume an unlabelled PNG in `comfy-images/` did not use a style LoRA
  and ask to view it under YELLOW. **Correct:** Unverified origin defaults to RED.
- **Wrong:** Extrapolate 1.0 MP L4 timings linearly to 1.6 MP without a smoke test.
  **Correct:** Report 1.0 MP as measured, mark 1.6 MP as unmeasured, and run a
  1-image smoke test before committing a batch.
- **Wrong:** Edit `/var/lib/novelai/colab-bridge/bridge.sh` for a `nai3` test.
  **Correct:** Write a standalone `novelai`-owned `0700` wrapper in
  `/var/tmp/nai3-bridge-svc/` and lease a port via `scripts/gpu-test/port_lease.py`.
- **Wrong:** Run `colab.sh stop --all` or skip the second `colab.sh sessions` check.
  **Correct:** Run `colab.sh stop -s <session>`, verify twice with `sessions`, and
  check `usage`.
