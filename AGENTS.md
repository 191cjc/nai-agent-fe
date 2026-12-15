<!-- TRELLIS:START -->
# Trellis Instructions

These instructions are for AI assistants working in this project.

This project is managed by Trellis. The working knowledge you need lives under `.trellis/`:

- `.trellis/workflow.md` — development phases, when to create tasks, skill routing
- `.trellis/spec/` — package- and layer-scoped coding guidelines (read before writing code in a given layer)
- `.trellis/workspace/` — per-developer journals and session traces
- `.trellis/tasks/` — active and archived tasks (PRDs, research, jsonl context)

If a Trellis command is available on your platform (e.g. `/trellis:finish-work`, `/trellis:continue`), prefer it over manual steps. Not every platform exposes every command.

If you're using Codex or another agent-capable tool, additional project-scoped helpers may live in:
- `.agents/skills/` — reusable Trellis skills
- `.codex/agents/` — optional custom subagents

Managed by Trellis. Edits outside this block are preserved; edits inside may be overwritten by a future `trellis update`.

<!-- TRELLIS:END -->

# Data privacy and access policy (operator rule, updated 2026-12-15)

Access is governed by **content sensitivity** rather than a blanket ban on SQLite.
These rules apply across **local, production, remote GPU, and Google Drive
storage**, including all copies, backups, staging directories, and exports. For the
full table/column matrix (verified against `migrations/0001–0033`) and log
redaction checklist, see `.trellis/spec/guides/testing-and-experiment-guidelines.md`.

- **RED — Strictly forbidden** (never read, open, view, decode, print, summarize,
  upload, fetch, or access indirectly via scripts, subagents, browsers, OCR, or
  unfiltered logs):
  - **Style/general prompts and training words:** stored prompts, snapshots, recipe
    values, style presets, upstream `provider_request_json`, ComfyUI run/scene/
    template/plan prompt JSONs, `comfy_pose_presets.base_prompt` and
    `figures_json[*].action`; style training-set caption `.txt` files and per-image
    tags; `review_tag_filters.patterns_json` and
    `dataset_review_requests.tag_filter_json`; non-character or unverified
    `caption_overrides` and `image_caption_tags`; style or unverified
    `dataset_review_requests` / `dataset_review_items` contents (only `id`,
    `status`, `action`, and `COUNT(*)` may be queried); model metadata headers
    (e.g. `.safetensors` headers).
  - **Style training images & style-LoRA outputs:** style LoRA training sets (e.g.
    `aoqistyle`, `kind='style'`) and thumbnails; all images generated with a style
    LoRA (test gallery `/srv/novelai-test/`, ComfyUI outputs `comfy-images/` and
    remote outputs, matching `generation-images/`, plus thumbnails); any generated
    image whose origin cannot be confirmed non-style-LoRA; exported ZIP/TAR
    archives of protected sets; `comfy-base-uploads/` (uploaded repaint base images
    and thumbnails). **Never open the test gallery in a browser.**
  - **Image links:** `provider_image_links.links_json` (upstream signed download
    links) and any direct, signed, or preview URL pointing to style training images
    or style-LoRA-generated images. *(Sharing the gallery entry URL
    `https://www.firesoul.cn/novelai/test/#files/<exp>` with the operator for
    self-review is allowed; never open or fetch it.)*
  - **Credentials, consent URLs & raw sensitive logs:** `.env` / `.env.local`,
    `/etc/novelai`, `access_tokens`, `browser_sessions`, API keys, OAuth secrets,
    SSH private keys, rclone configs, Google Drive `colab drivemount` consent URLs,
    unfiltered logs/tracebacks containing forbidden content, and browser-local
    comic lettering text.
- **YELLOW — Controlled access:**
  - **⚠️ Yellow warning (ask before viewing):** (1) Ordinary generated images
    **confirmed not** to use a style LoRA (including direct NovelAI
    `generation-images/` and non-style-LoRA `comfy-images/`); (2) pure 3D
    mannequin renders and masks (e.g. `pose_4px.png`, `mask_*.png`,
    `vrm_v3_preview`, `comfy-pose-renders/`). Never view directly: emit a `⚠️`
    warning with exact files/paths and reason, and wait for explicit per-request
    operator approval.
  - **Restricted automated GPU pipelines:** (1) Candidate scoring (2026-11-18) may
    read candidate images and return only file names, numeric scores, head counts,
    and probabilities of an explicit fixed tag list (no full tag dumps, captions,
    or image descriptions); (2) style caption supplementation (2026-11-20) may run
    an open-source tagger on style images excluding a fixed style/rendering list
    and return only aggregate counts (no per-image tags, captions, or images).
- **GREEN — Directly allowed:**
  - **Character training sets & character words** (2026-11-19 / 2026-11-23): images
    and caption `.txt` files of all character LoRA training sets (GPT, NovelAI, and
    Gemini branches, exports, staging copies, early Aoqi sets, and source
    manifests); `comfy_character_presets` (all columns, including `positive`/
    `negative`); `caption_overrides`, `image_caption_tags`, and
    `dataset_review_requests` (excluding `tag_filter_json`) /
    `dataset_review_items` **when confirmed to belong to a character training set**.
  - **Character LoRA workflow data:** all 5 `character_workflow*` tables (full
    contents including JSON fields) and workflow view revision images (front/side/
    back/left/right, confirmed or not).
  - **Reference-image library** (2026-11-23): `reference-images/` (uploaded
    references and results set as references).
  - **Names, metadata & code:** dataset/collection/experiment/model/template/preset
    /workflow names, triggers; file names, counts, sizes, dimensions, SHA-256,
    timestamps, status, error codes, elapsed time, processes, permissions,
    schema/table/column names, row counts; source code, built-in prompt libraries,
    specs, SQL migrations, and synthetic fixtures.
  - **GREEN with redaction:** `comfy_profiles.definition_json`,
    `comfy_provision_jobs.log_text`, and `users` — redact any embedded URL
    credentials/tokens, sensitive `label` values, or secret host fragments before
    printing.
- **Unverified origin defaults to RED.** If you cannot prove an image or row is
  outside RED scope, treat it as RED.
- **SQLite read-only guardrails:** Never run `SELECT *` or `sqlite3 .dump`, and
  never read or scan raw `.db`, `-wal`, `-shm`, or backup files. Check
  `migrations/*.sql` first, open read-only (`mode=ro` or `PRAGMA query_only = ON`),
  and `SELECT` only explicitly allowed columns. Never write production SQLite
  without explicit authorization.
- **Automated tests stay synthetic:** `pytest`, `node --test`, and `deploy/tests`
  must always use synthetic fixtures and disposable SQLite/temp directories — never
  production SQLite or real media.

# Temporary verification directories (operator rule)

Create disposable test, build and release-verification directories privately
under `/var/tmp`, and remove them when the work is finished. Do not create
these directories under the operator's home directory (`~` or `/home/ubuntu`).
Set `TMPDIR` to the disposable directory when tests need disk space; never
weaken storage-reserve checks to fit a small tmpfs.

# LoRA dataset uploads go to Google Drive (operator rule, 2026-12-12)

- **Upload and training are separate operations.** For “上传训练集”, “先上传，不训练”
  or “准备训练”, use the website backend and Google Drive. Preparation alone
  does not authorize a transfer. When upload is requested, stop after verifying
  the Drive copy. Never submit, queue, schedule or start training implicitly.
- **No GPU is needed for staging.** Do not rent, claim, probe, SSH into, use or
  release a GPU, even if a session or bridge is already available. GPU rental
  and training each require explicit operator authorization. The drawing SSH
  rule below specifies how to connect when authorized, not permission to do so.
- Use the backend's existing `novelai` service account, rclone remote and proxy
  to upload directly to `gdrive:nai-colab/datasets/`. Keep characters separate;
  follow the existing `shards_<key><MMDD>/` layout with `<key>.tar` and
  `<key>.sha256`. `loras/` is for weights and `train*/` for training runs.
  Do not stage in Colab `/content`, use the training API as an uploader, or
  fall back to a GPU if Drive is unavailable. Stop and report the blocker.
- Follow the privacy rules above. Use the dedicated exporter for the requested
  sources only. Respect review edits and exclusions, verify image/caption pairs
  and checksums locally, then compare Drive file names, sizes and hashes. Never
  overwrite existing shards or expose credentials, private content or public
  links. Report paths, counts and verification status; distinguish incomplete
  transfers from verified uploads.

# Character and style LoRA weight retention (operator rule, 2026-12-13)

- Intermediate weights are temporary loss protection, not library releases.
  Keep only the latest verified recovery copy per run. Verify its replacement
  before retiring the previous copy. Never remove files a running trainer or
  its final verification still needs. Weights alone do not guarantee exact resume.
- Keep the final LoRA in the website's local library and in Google Drive.
  Require successful training and matching sizes and SHA-256 on both copies
  before cleaning up that run's temporary weights. On failure, interruption or
  uncertain verification, preserve the last good recovery copy. Never prune
  unrelated runs, shared library objects or explicitly retained versions.

# Character LoRA identity and drawing presets

- Before training, verify each character's display name, intended trigger and
  source mapping. Never derive a trigger from a timestamp, run ID or shard key.
  If the authorized sources omit the name or trigger, ask before training.
- Character training images and captions may be checked under the exceptions
  above. A caption can omit the shared appearance traits by design. Use the
  workflow's preset action to carry over the original name and traits instead of
  manually copying from the database (follow the privacy policy above for any
  read-only SQLite lookup). Check the actual training trigger separately;
  renaming a file or display label does not change the trigger used in training.

# GPU tests, experiments and non-production tasks (operator rule, 2026-12-15)

- **Independent GPU lifecycle per test (default).** Separate tests and
  experiments are independent of one another. Unless the operator explicitly
  specifies otherwise, each test manages its own GPU rental, session name,
  temporary bridge port (`127.0.0.1:2400`–`2410`), and post-task release
  independently — do not reuse, wait on, share, modify or release another
  running test/training session's GPU (e.g. if `nai2` is busy, allocate a
  separate session such as `nai3` on another free port in `2400`–`2410` and
  only release that own session when done).
- **Ask release policy BEFORE grabbing or running.** Before grabbing/renting a
  GPU or executing any GPU task (ComfyUI image tests, experiments, or LoRA
  training), explicitly ask the operator **whether to release the GPU after the
  task finishes** (and confirm GPU tier and task scope). Never grab, keep or
  release a GPU silently.
- **Bridge port isolation (`2400`–`2410`).** Reserve an available loopback port
  in **`127.0.0.1:2400`–`2410`** via `./scripts/gpu-test/port_lease.py` (never
  `2302`), and run a standalone SSH-only bridge wrapper in a private
  `novelai`-owned `0700` dir under `/var/tmp` with pinned host-key verification
  and without GPU-side rclone, its configuration or LoRA prefetch. Never modify
  the SHA-256-pinned scripts in `/var/lib/novelai/colab-bridge/` (`bridge.sh`,
  `remote-setup.sh`, `mount-drive.py`), and do not touch port `2302` or disturb
  an active production drawing bridge.
- **GPU tier for ComfyUI tests.** Run ComfyUI image tests on a GPU **better
  than a T4** (e.g. L4, A100, H100, G4 on Google Colab, or a 4090-class rented
  host). A T4 is too slow for the project's repaint scenes (about 15 minutes
  per image for a two-figure upload repaint with 1.5x AI upscale and face
  detailing). If no better GPU is available, tell the operator and ask before
  falling back to a T4; do not silently start one. Match GPU tier to the task
  without stretching unmeasured estimates (L4 23 GB suits converged ~1.0 MP
  low-VRAM batch runs only; use A100/H100 for divergent exploration, larger
  canvases, or heavy graphs; run a 1-image smoke test for unmeasured configs).
- **Testing & gallery SOP.** For code checks use `./scripts/check.sh`. For GPU
  experiments, incremental verified sync, and `/srv/novelai-test/files/<exp>/`
  gallery publishing (`ubuntu:www-data`, `2750` dirs, `0640` files, `www-data`
  read check), follow `.trellis/spec/guides/testing-and-experiment-guidelines.md`.
- **Post-task handling and optional handoff to `2302`.**
  - If the operator chose **release after completion**: once outputs/weights
    are verified on the server, tear down the `2400`–`2410` bridge, run
    `colab.sh stop -s <session>` (**never `colab.sh stop --all`**), verify
    twice consecutively with `colab.sh sessions` plus `colab.sh usage`, and run
    `./scripts/gpu-test/port_lease.py release --session <session>`.
  - If the operator chose **keep for later use**: leave the runtime on its
    `2400`–`2410` bridge. Switch the bridge onto production port **`2302`**
    **only** when the operator explicitly asks to make that GPU available for
    online website drawing (following the Production GPU connection rule below).

# Colab character LoRA training (startup verified 2026-12-13; updated 2026-12-15)

- Only after explicit GPU authorization, training authorization, and explicit
  operator confirmation of **whether to release the GPU after completion**,
  acquire the approved Colab runtime and expose its SSH-only bridge on a free
  local port in **`127.0.0.1:2400`–`2410`** (NOT `2302`; keep `2302` reserved
  for online drawing until an explicit post-training handoff). If `nai2` is
  idle and the operator may later hand the GPU off to online drawing, allocate
  under session `nai2` while still binding the local bridge to `2400`–`2410`;
  if `nai2` is already in use for production drawing, use a separate test/train
  session name and never disturb `2302`. Keep rclone on the website backend;
  use an SSH-only bridge without GPU-side rclone, its configuration or LoRA
  prefetch. This does not change upload rules.
- Reuse a working native Drive mount across jobs on the same runtime. For a
  new runtime, run `colab drivemount -s <session> /content/drive` through the
  backend's existing Colab CLI. Google may require the account owner's browser
  consent. Wait for confirmation before continuing; never log consent URLs or
  credentials. Backend rclone access does not authorize the runtime mount.
- Check `mountpoint -q /content/drive` and the expected files under
  `/content/drive/MyDrive/nai-colab/`. Neither CLI exit zero nor credential
  propagation proves a mount. If consent succeeded but the mount is absent,
  retry mounting once on the same runtime before asking for consent again.
- Copy and verify the selected tools, character shards and models locally on
  the GPU before training. Run characters serially on one GPU. Confirm a live
  trainer and GPU activity before reporting startup. Verify saved weights in
  Drive before reporting completion. On disconnect, reconcile the assignment
  and job state before retrying; never duplicate a job or silently rent again.

# Production GPU connection (operator rule, updated 2026-12-15)

Local SSH bridge port **`2302`** (`ssh -p 2302 root@127.0.0.1`, session `nai2`)
is reserved exclusively for production online drawing. Non-production tests,
experiments and training runs must stay on `127.0.0.1:2400`–`2410`.
Only when the operator explicitly requests handing off a retained test/training
GPU to online website drawing:
1. Confirm the prior job has finished, artifacts are verified, GPU compute is
   idle, and port `2302` is unoccupied.
2. Rebind the SSH-only bridge of that same existing runtime from `2400`–`2410`
   to `127.0.0.1:2302` (tearing down the temporary `2400`–`2410` forward
   without stopping or recreating the Colab runtime), retaining the bridge
   login, pinned `host_ed25519` host key, and website public keys via the
   normal bridge export (still without GPU-side rclone or LoRA prefetch).
3. Verify the pinned host fingerprint and an actual login with the website
   connector and its own key on `127.0.0.1:2302`. A listening port or a
   successful training/test login is insufficient. Report ComfyUI readiness
   separately; never bypass host verification.
