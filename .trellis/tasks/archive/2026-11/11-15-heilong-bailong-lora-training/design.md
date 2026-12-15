# Design

## Boundaries and ownership

This is an external private training operation, with no application feature,
schema migration or deployment. Create a new operation at
`/home/ubuntu/lora-kit/aoqi_training_1115_heilong_bailong`; its remote root is
`/hy-tmp/aoqi_training_1115_heilong_bailong` on
`root@i-2.gpushare.com:50371` only.

Main owns planning records, source metadata queries, SSH, provisioning, private
export, transfer, acceptance and runtime observations. After execution approval,
the Trellis implement/check agents own only new operation source, documentation
and synthetic verification. They must never inspect production datasets,
database contents, raw diagnostics, SSH credentials or model headers. Existing
automation sources/operations/timers and accepted runtime state are preserved.

## Reuse and fixed identities

Clone source files from the reviewed template directory listed in
`research/preflight.md`. Preserve the dedicated private exporter, file-pair
manifests, hash checks, receiver/readiness locks, detached controller, inherited
operation/GPU locks and actual subprocess exit handling. Adapt only the new
fixed operation, two-role selection, new target and necessary multi-job flow.

The old template requires a completed Huangjin predecessor on a different host.
Remove that unrelated dependency from the NEW operation's source and plan;
do not fabricate predecessor success or touch the old operation. Both new jobs
train independently from the same base, not from one another's LoRA.

Freeze the PRD's four source run IDs into two ordered jobs:

| Job | Trigger / final | Sources' retained expectations |
| --- | --- | --- |
| `char_heilong_gpt_1115` | `aoqiheilong` / `aoqiheilong.safetensors` | 49, 43 |
| `char_bailong_gpt_1115` | `aoqibailong` / `aoqibailong.safetensors` | 42, 54 |

Use owner `48fd7397-53cc-422a-8bac-69293871848c`. The source counts are frozen
after authoritative metadata recheck; marks remain authoritative and a material
selection change requires review before acceptance. Keep the established quality
prefix and caption construction inside the exporter without displaying captions.

## Environment provisioning

Restore `/hy-tmp/sd-scripts` from public upstream commit
`cb70b96858477e716a2096292ab8aab433277f38`, as inspected from the new GPU host.
Keep working installed torch/CUDA packages pinned and install only dependencies
needed for that trainer. Validate imports and `sdxl_train_network.py --help`
without accessing real datasets. Check the two SDXL tokenizer caches by loading
only the public tokenizers offline; their directories alone are insufficient.

Download the single NoobAI-XL v1.1 base into
`/hy-tmp/models/NoobAI-XL-v1.1.safetensors`, from the public pinned repository
revision in `research/preflight.md`. Validate size 7,105,349,958 bytes and SHA-256
`6681e8e4b134c81f16533acedb0d406d7e5e366e1624b4105178c64d00b05d51`
before any trainer launch. Use resumable private transfer diagnostics; never
inspect model headers. The empty 50 GiB volume has room for base, datasets,
latent cache and both jobs' six expected epoch/final saves. Check actual free
space before export, download and launch; no reserve check is weakened.

## Preparation and data flow

1. Reviewed source and synthetic tests establish the new fixed plan and baseline.
2. Main invokes the dedicated exporter with read-only private DB and image paths.
   It merges/shuffles each role's two pools, honors overrides/discards/purges,
   sanitizes image metadata and produces private image/caption pairs. Agents see
   only returned counts, static error codes, filenames, sizes and checksums.
3. Bootstrap immutable plan/prepared/source and manifest metadata. Add a bounded
   per-job upload selection to the new operation so only Heilong uploads first.
   Verify its complete paired files under the receiver/readiness lock.
4. After environment/base preflight, launch the detached controller once.
   Metadata-only launch verification must not require Bailong's data to exist.
   Recheck Heilong's readiness and actual files before acceptance/training.
5. Upload and verify Bailong while Heilong trains. Keep uploads independent of
   the GPU lock. The controller waits for Bailong readiness if necessary.
6. Advance only after Heilong exits 0 and its fresh nonempty epoch/final artifacts
   pass checksum checks. Revalidate completed-stage artifacts before the next
   trainer. Failed, corrupt, changed or uncertain accepted work stops the queue.

The fixed ordered runtime queue cannot be reordered, shortened or duplicated.
Use the established literal shared GPU lock
`/hy-tmp/.aoqi_training_1109_v3.gpu.lock` on this server, acquired before acceptance
and inherited into the detached controller and surviving trainer children.
Controller and dataset locks remain separate. Metadata bootstrap cannot replace
accepted code, manifests or plan; ready datasets are immutable.

Installed Accelerate 1.15.0 source inspection established that its simple launcher
starts the actual trainer with `subprocess.Popen(cmd, env=current_env)` and does
not forward inherited lock descriptors. Invoke the fixed single-GPU trainer
directly through `sys.executable`, preserve all training arguments and equivalent
Accelerate precision/CPU-thread/dynamo environment, and pass lock descriptors
into the actual trainer. This changes process wiring to fulfill the approved
lock contract; it does not change training hyperparameters. See
`research/launcher-lock-review.md` for the public-source evidence.

## Recovery, output and compatibility

Retain PID/start-time identity and structured acceptance. After a lost launch
reply, reconcile existing remote state before any further submission. A failed
SSH probe does not establish absence. Accepted dead/failed/uncertain state is
never automatically reset or retrained. Repeated ready uploads are skipped.

Final paths are the remote operation's
`jobs/char_heilong_gpt_1115/output/aoqiheilong.safetensors` and
`jobs/char_bailong_gpt_1115/output/aoqibailong.safetensors`.
All model weights stay remote; the new CLI has no backup/watch/download action.
Status exposes operation/job states, process identities, checkpoint filename
progress and artifact sizes/hashes only; never parse or tail raw private logs.

Rollback before acceptance touches only the new unaccepted operation or its
source-only staging area. After acceptance preserve its source/state/data and
report failure metadata; stopping or restarting a failed trainer requires a
new concrete operator decision. Do not delete old resources or release the host.

## Authorized Bojiaqiu upload extension

Use a separate persistent operation
`/home/ubuntu/lora-kit/aoqi_training_1115_bojiaqiu` and remote root
`/hy-tmp/aoqi_training_1115_bojiaqiu`. Job `char_bojiaqiu_gpt_1115` merges the two
new PRD sources with expectations 55 and 69; trigger/output stem `aoqibojiaqiu`.
Clone only reviewed source into a private `/var/tmp` source staging directory;
never rewrite the accepted two-job operation. Retain the same independent base,
training baseline and GPU lock if subsequent automatic training is authorized.

Bailong upload returned `staged` with both original readiness markers before any
Bojiaqiu upload. New source metadata and original plan/prepared hashes are in
`research/bojiaqiu-source-metadata.json`. Main owns private export and transfer;
agents own new source and synthetic checks only. The operator explicitly approved
automatic successor training with the same parameters. Pin original root,
operation, plan/prepared hashes and both ordered job/trigger/final names in the
new plan. Revalidate original completion, true exits and every artifact's actual
size/hash before launch and independently at controller/trainer creation. A
running predecessor is a waiting result, never a success inferred from idle GPU.
Uploads and waiting do not hold GPU locks. Main remains active until the tail's
actual launch, polling the reviewed gate as needed; a small reviewed detached
waiter is optional if needed for an unattended handoff.
