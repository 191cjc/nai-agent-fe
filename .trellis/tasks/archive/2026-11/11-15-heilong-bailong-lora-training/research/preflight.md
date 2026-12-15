# Planning evidence — 2026-11-15

All observations are source/spec reads, public upstream metadata or allowed
operational metadata. No real images, captions, protected DB fields, private
logs, credentials or model headers were inspected.

## New target

- `root@i-2.gpushare.com:50371`: key-based SSH succeeds; host fingerprint added
  via accept-new, with subsequent checks using strict host verification.
- Root/service-style SSH also passed using the fixed identity file,
  `IdentitiesOnly=yes`, `BatchMode=yes`, the explicit operator known-hosts file
  and `StrictHostKeyChecking=yes`. No key or authentication values were read.
- GPU RTX 4090; 49,140 MiB total and 48,508 MiB initially free; driver 580.173.02.
- CUDA available, one GPU, torch CUDA 12.8, bf16 supported.
- `/hy-tmp`: empty 50 GiB filesystem. Root filesystem: about 30 GiB available.
- Python 3.11.12; torch 2.9.1; torchvision 0.24.1; accelerate 1.15.0;
  diffusers 0.40.0; transformers 5.17.0; safetensors 0.8.0.
- `git` and `rsync` installed. `library` editable package references
  `file:///hy-tmp/sd-scripts`, but that source directory is absent and `library`
  and `networks` imports fail with ModuleNotFoundError.
- Both openai/clip-vit-large-patch14 and laion/CLIP-ViT-bigG-14-laion2B-39B-b160k
  cache directories exist. Actual offline loading is an execution gate.
- No `.safetensors` model file found under `/hy-tmp`, `/models` or `/opt`.
- Local `/var/tmp` disk has approximately 36 GiB available; use private disposable
  subdirectories there for verification, never home-directory temporary work.

## Source selection

Read-only SQL projected only experiment display names, owner/run IDs, run
status/count/lane/timestamps and job/image-count/reference metadata. Jobs were
identified through `experiment_membership`; no request/settings/definition JSON
or caption values were read. Discard/purge identities and file `stat` establish
retained counts and existence; see the final PRD for the authoritative table.

All four sources are completed GPT character datasets belonging to the same
operator. Heilong's two pools retain 49/43 files; Bailong's retain 42/54. Every
selected successful job has reference-presence metadata. No retained image is
missing or empty; no selected path is a symlink. No purge marks or override jobs
were present. Source image bytes total 384,863,775 before private export.

## Reusable reviewed source

Only `/home/ubuntu/lora-kit/aoqi_auto_1110_gpt/templates` remains locally from
the older operations. Do not rely on historical source paths still existing.

| File | SHA-256 |
| --- | --- |
| `common.py` | `b252554a3ff3addd9ffc13eea379d84afdb464124cf278ea61b5ba557af226b2` |
| `prepare.py` | `58330e288346b64592be6906c3857808c41be7378e8f98a6817863714348f08f` |
| `remote_train.py` | `b0320acb503d9c81f35210e67725f79712dcdfc25053df5e2b175298c6800b24` |
| `ops.py` | `d2e2eeb2c9cbf8ed6599d07b75f1ec2d4642bbb9c160f3ca30279268d0f10d08` |

The exporter supports multiple runs per role and deterministic pair mixing.
Its expected count is a retained-image expectation; freeze 49/43 and 42/54,
rather than the pre-discard successful counts. Existing marks remain authoritative.
All real content is consumed only inside the authorized exporter/trainer.

The controller already has ordered job iteration, true exit handling, private
trainer logs, fresh artifact publication, hash verification and inherited locks.
The new operation needs the unrelated fixed predecessor removed, new identity/
target constants, bounded per-job upload and metadata-only launch validation
so a ready Heilong can start with Bailong absent. Revalidate earlier successful
artifacts before advancing. Existing source/accepted work must remain unchanged.

## Public provisioning sources

Queried from the GPU server (local upstream requests timed out):

- Trainer repository `https://github.com/kohya-ss/sd-scripts`, inspected main
  revision `cb70b96858477e716a2096292ab8aab433277f38`.
- Base repository `Laxhar/noobai-XL-1.1`, revision
  `814a274af2b8097c0828819d561ec74c7d0c6cea`.
- Required single file `NoobAI-XL-v1.1.safetensors`, 7,105,349,958 bytes,
  upstream LFS SHA-256
  `6681e8e4b134c81f16533acedb0d406d7e5e366e1624b4105178c64d00b05d51`.
- GPU host successfully queried `https://hf-mirror.com/api/models/` for public
  metadata; base bytes are not downloaded during planning. Use this revision
  for a resumable download, then independently verify complete size/hash.

Trainer restoration, compatibility and offline tokenizer loading remain explicit
execution gates, as does the full 7.1 GB base download/hash. Public metadata
availability does not establish download completion or actual training startup.
The separate raw-GitHub requirements probe timed out; dependency installation
and a working public source transfer must be established during execution.

## Planning artifact validation

Both curated context manifests passed `task.py validate` (four real entries
each). `git diff --check` passed. The PRD was reread after convergence. No product
code was modified, production data exported or training launched during planning.
