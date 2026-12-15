# Heilong, Bailong and Bojiaqiu character LoRA training

## Goal

Prepare the operator-selected GPU server and train the existing Heilong (黑龙)
character dataset, followed by Bailong (白龙), as independent character LoRAs.
The operator approved the final concrete training summary with “开始”, then
emphasized that the first uploaded dataset must start training immediately.
Heilong uploads first and starts as soon as its data/environment are verified;
the later Bailong upload must not delay it.
The operator subsequently added Bojiaqiu (薄伽丘), to upload after Bailong's
upload completes, and explicitly confirmed “上传后接着训练”: use the same
parameters and automatically train it after verified Bailong completion.

## Confirmed facts

- SSH target: `root@i-2.gpushare.com:50371`; key-based access works.
- GPU: NVIDIA GeForce RTX 4090, 49,140 MiB total, initially 48,508 MiB free.
- Python 3.11.12, torch 2.9.1, accelerate 1.15.0, diffusers 0.40.0 and
  transformers 5.17.0 are installed. CUDA 12.8 and bf16 checks passed. The installed
  editable trainer package points at missing `/hy-tmp/sd-scripts`.
- `/hy-tmp` is an initially empty 50 GiB data volume. The root filesystem has
  approximately 30 GiB available.
- Reviewed external operation templates exist in
  `/home/ubuntu/lora-kit/aoqi_auto_1110_gpt/templates/`.
- Both roles have two completed GPT content pools owned by
  `48fd7397-53cc-422a-8bac-69293871848c`. Metadata-only selection found:

| Role / pool | Source run | Successful | Discarded | Retained |
| --- | --- | ---: | ---: | ---: |
| Heilong / 1 | `9d036051-3f86-49d7-9f5c-6b57280455a9` | 56 | 7 | 49 |
| Heilong / 2 | `7acf1594-f04a-465a-9044-f162fe8caed0` | 64 | 21 | 43 |
| Bailong / 1 | `7e2a1435-6c5d-4419-91c1-9c61f3af0002` | 47 | 5 | 42 |
| Bailong / 2 | `bd0df792-7da3-4d2a-acfa-b3178f3cc04a` | 70 | 16 | 54 |

There are no purge marks, caption overrides or missing retained files at planning
inspection. Selected file sizes total 202,256,345 bytes for Heilong and
182,607,430 bytes for Bailong. These are source sizes, before private export.

## Requirements

- R1: Merge each role's two content pools from the table into its own character
  dataset: 92 Heilong pairs followed by 96 Bailong pairs at planning inspection.
  Pin the four source identities and preserve the order Heilong → Bailong.
- R2: Honor current caption overrides, discard and purge marks through the
  dedicated private exporter. Never regenerate failed generation groups or
  alter source datasets.
- R3: Train independently from NoobAI-XL v1.1: 1024 buckets (512–2048), repeats 3,
  batch 4, 12 epochs, save every 2, UNet-only rank 32/alpha 16, AdamW 1e-4,
  cosine scheduler, warmup 70, min-SNR 5, bf16 training/fp16 saving, training seed
  42 and pair-mixing seed 20261110. Use triggers/output stems `aoqiheilong` and
  `aoqibailong`. Freeze manifests and accepted runtime identity; use detached
  execution and one GPU trainer at a time. Heilong starts as soon as its data
  and environment are verified; Bailong's upload may continue during training.
- R4: Advance to Bailong only after Heilong exits successfully and its fresh
  final/checkpoint artifacts pass size and checksum verification. Failed or
  uncertain accepted training stops the queue; reconnects must not duplicate it.
- R5: Preserve the existing remote-only weights policy unless the operator
  explicitly changes it. Do not invoke legacy local backup workflows.
- R6: Assistants inspect source/specs and permitted metadata only. Never read
  images, captions, protected DB content, private raw logs or model headers.
  Authorized dedicated exporter/transfer/trainer programs consume data privately.
- R7: Disposable verification directories belong privately under `/var/tmp`,
  with `TMPDIR` set when needed, and are removed after verification.
- R8: After Bailong upload is verified complete, prepare/upload a separate
  Bojiaqiu snapshot from completed same-owner GPT runs
  `afe5eb6a-2638-4a05-8a70-523f6aa1703f` (55 retained) and
  `071cf856-204d-452e-a22a-c36aa3b4862a` (69 retained). Preserve the accepted
  Heilong/Bailong source, plan, queue, snapshots and processes. No regeneration.
- R9: After both original jobs finish with verified successful exits/artifacts,
  automatically train Bojiaqiu from the same independent base and baseline,
  trigger/output `aoqibojiaqiu`. Upload while Bailong trains. A fixed predecessor
  gate pins the original plan/prepared hashes and ordered job/final identities;
  missing, failed, changed or uncertain predecessors block the tail. Waiting
  must never hold the shared GPU lock.

## Acceptance criteria

- AC1 (R1–R2): The final plan pins exact source IDs, retained file counts,
  order, triggers and output filenames; selection is unambiguous.
- AC2 (R3, R6–R7): Synthetic checks establish immutable preparation, order,
  GPU exclusion, actual exit handling, fail-stop and reconnect behavior. Live
  preflight confirms compatible CUDA/trainer/tokenizers and verified base hash.
- AC3 (R1, R3–R4): Metadata establishes one accepted detached Heilong trainer;
  Bailong waits for verified successful Heilong completion.
- AC4 (R4–R5): Completion is claimed only for exit 0 and verified fresh artifacts;
  weights stay on the selected server and no local weight backup is launched.
- AC5 (R6): User-visible output and task evidence contain no private content.
- AC6 (R8): A distinct Bojiaqiu operation contains 124 verified pairs at current
  inspection, and its upload starts only after Bailong upload is ready. The
  original accepted operation's immutable identities and trainer survive.
- AC7 (R9): Exactly one accepted Bojiaqiu trainer starts only after the original
  controller and both actual zero-exit stage artifacts pass the pinned gate.
  Transport recovery and repeated observations never duplicate training.

## Out of scope

Application features or deployment, unselected roles or style training, new image
generation, modifying captions, deleting old resources, or releasing the server.

## Deferred execution gates

Public upstream metadata accessed from the GPU server identifies the pinned
trainer commit and exact established base SHA; see `research/preflight.md`.
Provisioning, the full base download/hash, trainer CLI imports and actual offline
tokenizer loading remain execution checks. Directory presence alone does not
establish usable tokenizer caches. Any failed preflight blocks training.

## Planning status

Requirements have converged with no blocking scope question. `design.md`,
`implement.md` and curated context manifests record the proposed execution.
The final summary was presented and explicitly approved in a subsequent message.
Execution is authorized; the upload/start overlap requirement was reaffirmed.

## Runtime result

Heilong and Bailong completed with actual exit 0; all twelve recorded remote
epoch/final artifacts passed independent size/SHA-256 verification. Bojiaqiu's
124 pairs uploaded after Bailong upload completed, and its separate detached
trainer started only after the pinned predecessor gate passed. Actual trainer
PID 8346 held both inherited locks and GPU device descriptors; GPU utilization
was 100% at observation. The original source/plan/prepared hashes are unchanged.

See `research/original-completion.json`, `research/runtime-overlap.json` and
`research/bojiaqiu-runtime.json`. Bojiaqiu's final completion remains outstanding;
keep the task in progress. All weights remain remote; no local backup ran.
