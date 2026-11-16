# Authorized merged style training

The operator answered "合并训练一个" after asking whether training could begin.
This authorizes the merged training extension; do not ask another process approval.
Main announced the previous successful NoobAI-XL v1.1 baseline and default
trigger/output stem `aoqistyle2000`.

## Boundary and identities

- New local/remote training roots:
  `/home/ubuntu/lora-kit/aoqi_style_2000_train_1115` and
  `/hy-tmp/aoqi_style_2000_train_1115`.
- One fixed job: `style_2000_merged_1115`, mode style, repeats1,
  trigger/output stem `aoqistyle2000`, exact source expectations1704+278.
- Source upload root `/hy-tmp/aoqi_style_2000_upload_1115`; manifest SHA-256
  `123fe021ab00c6664beb3654b31139fef7292f3458f4281edf00cbf271274fa2`.
  Source code/manifest/count details are in the PRD and earlier research.
- Full actual upload hash revalidation passed: ready1982pairs, inventory SHA
  `f70cac7bd53eb4c927431811a55334ba3c2f7b19bb4ee7300922dd2023d307b0`.
  Pin this inventory too. Clean PNG bytes2449351897; upload service exited0.
- Upload finalized source directories: `datasets/2000_86bc9f42` and
  `datasets/2000_35542603`. Never train/cache latents inside them: their readiness
  checks require the exact PNG/TXT inventory. Copy into the NEW training root.
- Private development/verification staging `/var/tmp/style-2000-train.UewxS2`.
  Only main accesses actual remote/private data, SSH and acceptance. Agents own
  source-only implementation and synthetic fixtures/tests.

## Minimum data flow

Reuse reviewed single-job/tail training sources and contracts. A new dedicated
remote preparer validates the pinned upload manifest and actual ready inventory,
then deterministically mixes/copies sanitized PNGs into the new job directory.
Read/prefix captions only inside that private preparer; add the trigger and
reviewed quality prefix, preserving normalized content. Publish paired manifests,
plan/prepared/incremental/job readiness compatible with the reviewed controller.
Do not read the application DB or re-export/retransmit image bytes.

Use a reviewed COPY of upload core as `upload_core.py` if useful; pin the source
manifest hash before trusting its metadata. Avoid importing arbitrary live source
from another operation or module-name collisions. Preserve accepted character
operations; source-only reference copies are provided under staging/reference.

Main may bootstrap source manually using an absent/unaccepted-root guard. Keep
the local ops layer minimal: use strict SSH, private diagnostics and metadata-only
actions. If local acceptance/snapshot validation needs plan/prepared/manifest,
fetch those metadata-only files from remote after private preparation, never
images/captions. No need for another dataset upload framework.

## Gates and baseline

Existing base `/hy-tmp/models/NoobAI-XL-v1.1.safetensors`, bytes7105349958,
SHA-256 `6681e8e4b134c81f16533acedb0d406d7e5e366e1624b4105178c64d00b05d51`.
Trainer `/hy-tmp/sd-scripts/sdxl_train_network.py` already successfully trained the
characters on this GPU; preserve all working packages/toolchain.
Single-GPU direct Python child (Accelerate wrapper loses FDs), same equivalent
bf16/OMP/dynamo environment, and inherited operation/controller and shared GPU
locks. Shared lock `/hy-tmp/.aoqi_training_1109_v3.gpu.lock`.
Baseline: repeats1,1024 buckets,batch4,12epochs,save2,rank32/alpha16,UNet-only,
AdamW1e-4,cosine,bf16,cache latents/disk,SDPA,gradient checkpointing.

Pin completed Bojiaqiu as predecessor if reusing tail guards:

- Root `/hy-tmp/aoqi_training_1115_bojiaqiu`, operation
  `aoqi_training_1115_bojiaqiu`.
- Plan SHA `5c4810ddffad9f46410b84f9d0a4b731c7c494d51dd871a1de83e6f381c0c2f8`.
- Prepared SHA `6b6839fc0b072c35df582d74ff19f36e61041938e9799c0dd358d5a374f9579f`.
- Ordered job `char_bojiaqiu_gpt_1115`, trigger `aoqibojiaqiu`, final
  `aoqibojiaqiu.safetensors`; final bytes170548212 and SHA
  `acbc0c4ce51853433010ba2e5adbccc29fbe2e174f938db716ae80ef53d8dff5`.
- Actual previous exit0 and all six epoch/final hashes were verified by main.
  Reuse generic predecessor/verify_success helpers, do not inspect model headers.

Tests must prove exact two-source merge/caption prefix using synthetic sentinel
text, source immutability, not-ready/corrupt upload refusal, deterministic pairs,
resume/fail-stop preparation, original/output/manifest hashes, predecessor/base
gates, single acceptance/lost replies, actual direct fake trainer inheriting both
locks and no reachable model backup. Run unittest, Ruff E/F/I/UP/B py312 line100,
compilation, private /var/tmp TMPDIR; no type checker configured.
