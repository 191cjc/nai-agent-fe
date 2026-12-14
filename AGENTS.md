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

# Database and training-set privacy (operator rule)

Real database contents and generated training-set contents are the operator's
private data. AI assistants must **never read, open, view, decode, print,
summarise or upload their concrete content or images**. This applies to local,
production and remote storage, including copies, backups and exports.

- Protected database content includes stored prompts, captions, prompt
  snapshots, run definitions, recipe values, generation settings, provider
  request payloads and authentication data. Do not inspect actual record
  values or raw SQLite, WAL/SHM, backup or dump contents.
- Protected training-set content includes generated images (PNG/JPEG and
  thumbnails), reference images, caption `.txt` files, exported dataset zips
  and their contents, including files in `generation-images/`,
  `reference-images/` and training/export staging directories.
- Do not access this content indirectly through scripts, tools, delegated
  agents, browser previews, API responses or logs. Do not dump tables, sample
  real records, extract archives, preview images, perform OCR or decode image
  data to understand the data format.
- Allowed: file names, counts, sizes, checksums, timestamps, schema/table/column
  names, status fields and other non-content metadata only. Any inspection
  must exclude private text, payloads and image bytes.
- **Understand formats through code**: read SQL migrations, models, type
  definitions, serializers, export code and specs instead of real records or
  generated datasets.
- Debug and verify with synthetic fixtures, disposable test databases populated
  only with synthetic data, or the mock-based test suite, never with real sets
  or database records. If a task truly needs content inspection, stop and ask
  the operator to check it themselves.
- Source code, built-in prompt libraries in the repo, specs and synthetic test
  fixtures are not private training-set content.
- Automated scoring (operator authorization, 2026-11-18): a dedicated scoring
  program may read generated candidate images on the GPU host to filter
  training candidates, using models such as a head/person detector, the WD14
  tagger, CCIP character similarity and an anime aesthetic scorer. It may
  return only file names, numeric scores, head counts and probabilities of an
  explicit, fixed list of tags. Assistants must not view the images or request
  full tag dumps, captions or any other image-derived description.
- Character training sets (operator authorization, 2026-11-19): assistants
  may view the images and caption files of **character** LoRA training sets
  (including the earliest sets used to train the Aoqi character LoRAs and
  their source manifests) to work out character features and prompts.
  Still forbidden: **style** LoRA training sets (e.g. the aoqistyle set) and
  final generated output images (test galleries, ComfyUI outputs,
  `generation-images/` content not listed in a character training-set
  manifest). Database records remain off-limits.
- Automated caption supplementation (operator authorization, 2026-11-20): a
  dedicated program on the GPU host may run an open-source tagger (e.g. WD14)
  on style training images and append missing tags to the training captions,
  excluding a fixed list of style/rendering tags. Assistants may see only
  aggregate counts (e.g. average tags added), never per-image tags, captions or
  images.
- Reference images (operator authorization, 2026-11-23): assistants may view
  the images in the owner reference-image library (`reference-images/`, i.e.
  uploaded references and results set as references) to diagnose character
  features and prompts.
- Character training sets and workflow views (operator authorization,
  2026-11-23, extends the 2026-11-19 rule): assistants may view
  - all **character** training-set content in the project: images and caption
    files produced by character dataset runs (character LoRA workflow launches
    and character dataset runs, GPT and NovelAI branches), their exports and
    staging copies, whether or not they are listed in a manifest;
  - the view images of character LoRA workflows (front, side, back and
    left/right view revisions, confirmed or not).
  Still forbidden: **style** training sets (e.g. the aoqistyle set) and their
  captions, non-character generated outputs (test galleries, ComfyUI scene
  outputs, style experiments), and database records (traits, design notes,
  prompts and other stored text).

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
  workflow's preset action to carry over the original name and traits without
  inspecting database records. Check the actual training trigger separately;
  renaming a file or display label does not change the trigger used in training.

# Colab character LoRA training (startup verified 2026-12-13)

- Only after explicit GPU and training authorization, use the approved Colab
  runtime and its SSH bridge (`nai2`: pinned port `2302`). For this workflow
  keep rclone on the website backend. Use an SSH-only bridge without GPU-side
  rclone, its configuration or LoRA prefetch. This does not change upload rules.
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

# Production GPU connection (operator rule, 2026-12-12)

Use SSH bridge port `2302` for every production drawing GPU session.
Connect from the website backend with `ssh -p 2302 root@127.0.0.1`.
For an authorized handoff from training to drawing, retain the bridge login
and include the website's public key via the normal bridge export. Verify the
pinned host and an actual login with the website connector and its own key.
A listening port or a successful training login is insufficient. Report
ComfyUI readiness separately; never bypass host verification.

# GPU for ComfyUI tests (operator rule, 2026-12-05)

Run ComfyUI image tests on a GPU **better than a T4** (e.g. L4, A100, G4 on
Google Colab, or a 4090-class rented host). A T4 is too slow for the project's
repaint scenes (about 15 minutes per image for a two-figure upload repaint
with 1.5x AI upscale and face detailing). If no better GPU is available, tell
the operator and ask before falling back to a T4; do not silently start one.
