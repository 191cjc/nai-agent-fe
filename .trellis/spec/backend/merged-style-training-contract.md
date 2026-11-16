# Merged style LoRA from an accepted upload

## 1. Scope / Trigger

Use `/home/ubuntu/lora-kit/aoqi_style_2000_train_1115` and remote
`/hy-tmp/aoqi_style_2000_train_1115` on `root@i-2.gpushare.com:50371` for the
operator-authorized single merged `aoqistyle2000` LoRA. It consumes the two ready
sources staged by [Source-first Dataset Staging](./source-first-dataset-upload-contract.md).
Existing accepted upload/character operations remain unchanged.

## 2. Signatures

- Guarded source install: transfer only the seven reviewed runtime `.py` files
  under the new root's inherited controller lock; reject existing plan, prepared,
  jobs, partial preparation or accepted status/launch before replacing source.
- `ops.py prepare`: invoke the dedicated remote preparer, then fetch only
  `plan.json`, `prepared.json`, `incremental.json`, the job manifest and readiness
  JSON. Never fetch images, caption text, logs or model files.
- `ops.py source` / `predecessor`: actual pinned source/previous-artifact checks.
- `ops.py start` / `acceptance` / `status` / `verify-completion`: reconciled
  single acceptance and metadata-only observation/completion verification.
- `prepare.py --root ROOT`: private remote snapshot copy/prefix/manifest producer.
- All three entry points `ops.py`, `prepare.py`, `remote_train.py` support isolated
  `python -I`; insert their script directory before importing sibling modules.

## 3. Contracts

- Fixed job `style_2000_merged_1115`, trigger/output stem `aoqistyle2000`, style
  repeats 1. Merge exactly 1704 + 278 retained pairs, preserving the uploaded
  content captions/overrides, with deterministic mixing and sequential filenames.
- Pin upload manifest SHA
  `123fe021ab00c6664beb3654b31139fef7292f3458f4281edf00cbf271274fa2` and clean
  inventory SHA `f70cac7bd53eb4c927431811a55334ba3c2f7b19bb4ee7300922dd2023d307b0`.
  Validate source code/manifest identity, ready metadata, receipts and every actual
  source file hash under the upload dataset lock before trusting the snapshot.
- Use the reviewed `upload_core.py` copy for validation. Do not dynamically
  execute arbitrary source from the source operation, read the application DB,
  re-export generation settings or retransmit image bytes.
- Copy clean PNGs into the NEW training directory. Read/prefix captions only
  inside the private preparer: trigger, established NoobAI quality prefix, then
  de-duplicated content tags. Never add style/artist tags or print captions.
- Never train or cache latents in the immutable upload directories: their exact
  inventory permits only accepted PNG/TXT files. New training snapshot manifests
  retain actual PNG/TXT hashes while allowing the trainer's separate latent cache.
- Preparation holds new prepare/controller and source-dataset locks. Changed,
  accepted or partial preparation fails closed; a fully matching existing
  snapshot can be verified/resumed without changing its bytes.
- Pin completed Bojiaqiu root, operation, plan/prepared hashes, ordered job and
  final identity. Require actual previous exit 0 and fresh nonempty artifacts with
  matching recorded sizes/hashes; an idle GPU alone is insufficient.
- Base is existing NoobAI-XL v1.1, 7105349958 bytes, SHA
  `6681e8e4b134c81f16533acedb0d406d7e5e366e1624b4105178c64d00b05d51`.
  Preserve working trainer/dependencies. Baseline: 1024 buckets, batch 4,
  12 epochs, save every 2, UNet-only rank32/alpha16, AdamW1e-4/cosine, bf16,
  gradient checkpointing, SDPA and latent caching.
- Check source/predecessor/base/readiness before acceptance and recheck source
  at locked launch, controller entry and immediately before the actual trainer.
  Use literal shared GPU lock `/hy-tmp/.aoqi_training_1109_v3.gpu.lock` and pass
  controller/GPU lock FDs into the actual direct Python trainer child. Preserve
  the equivalent established Accelerate bf16/OMP/dynamo environment.
- Reconcile acceptance before every start. Remember local acceptance and persist
  `launch_uncertain.json` after a lost start transport; unresolved uncertainty or
  disappearing accepted state cannot become a fresh automatic submission. Do not
  reset/retrain failed or uncertain accepted stages.
- Use strict SSH with fixed identity and explicit known-hosts file. Private
  helper logs are explicitly `0600`, independent of caller umask; only safe
  status/count/size/hash/process metadata and static codes reach the assistant.
- Every final/epoch model stays remote. The CLI has no backup/model-download
  action. True child exit and revalidated fresh epoch/final artifacts establish
  completion; accepted/running state only establishes startup.

## 4. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Upload missing readiness or changed manifest/inventory/file | Refuse preparation or trainer |
| Partial merged snapshot exists | Fail closed for review; do not overwrite |
| Existing accepted operation | Preserve source/data/state; no re-preparation |
| Local fetched metadata differs from frozen snapshot | `local_frozen_metadata_changed` |
| Prior role is incomplete/failed/artifact hash changed | Block style launch |
| Shared GPU/controller lock busy | No new accepted overlapping trainer |
| Start reply lost | Persist uncertainty and reconcile remote acceptance |
| Previously observed acceptance vanishes | `accepted_state_missing_no_auto_retry` |
| Unresolved earlier start uncertainty | `previous_launch_uncertain_no_auto_retry` |
| Actual trainer survives controller death | Trainer retains both inherited locks |
| Actual trainer exits nonzero or final/checkpoints invalid | Fail; no automatic retraining |

## 5. Good / Base / Bad Cases

- Good: revalidate the ready upload, copy/mix into a new snapshot, privately add
  the common trigger and train once after completed-role/base checks.
- Base: preparation reply is lost; verify the matching finished snapshot and
  synchronize only its immutable metadata before reconciling launch.
- Bad: write latent caches into upload directories, rerun the DB exporter,
  replace accepted code, infer success from GPU idleness or download weights.

## 6. Tests Required

Use synthetic uploaded PNG/caption fixtures and fake trainers only. Assert both
pins, exact two-source counts, deterministic pair mixing/caption order, source
immutability, copy hashes and not-ready/corrupt source refusal. Cover matching
preparation resume and partial/accepted refusal, immutable metadata-only fetch,
predecessor/final corruption, true child exits/fresh artifacts, durable lost-reply
uncertainty and no duplicate acceptance. Kill the fake controller and prove the
actual trainer retains both locks through the production command path. Check
isolated `-I --help`, secret-free errors and explicit0600 diagnostics with a
permissive umask. Run unittest, Ruff E/F/I/UP/B (py312, line100) and compilation
using private disposable `/var/tmp` directories. No type checker is configured.
Verify remote Python3.11 compile/CLI compatibility and live PID/GPU/FD state
separately; synthetic tests do not establish actual training completion.

## 7. Wrong vs Correct

- Wrong: reuse an accepted upload as a writable trainer directory or assume
  Accelerate's immediate child retains descriptors in the actual GPU process.
- Correct: preserve accepted data, build an independent training snapshot, run
  the direct single-GPU Python child and inspect its inherited lock FDs.
