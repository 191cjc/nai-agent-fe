# Verified operational handoff

## Current result

- Target: `root@i-2.gpushare.com:50371`, RTX 4090 49,140 MiB.
- Heilong: 92 pairs; actual exit 0; final `aoqiheilong.safetensors`, 170,546,780
  bytes, SHA-256 `6522e57f74d1c540c664e9e15cdf66a8198ff927006254a5e09a82be3b825b39`.
- Bailong: 96 pairs; actual exit 0; final `aoqibailong.safetensors`, 170,547,596
  bytes, SHA-256 `a70fcac0379197072033787a42a086216e81ed164abd44a72e9993bcb8f25500`.
- Original `verify-completion` passed for all twelve epoch/final artifacts.
- Bojiaqiu: 124 pairs; remote readiness verified, separate controller PID 8343
  and actual trainer PID 8346/start ticks 589430437. Training started at Unix
  1794729084.3876207. Observation at 1794729186.9518254 established training,
  GPU utilization 100%, memory 13,826/49,140 MiB and actual trainer FD 3/4 holding
  operation/shared GPU locks. Its final completion remains pending.

Heilong checkpoint epochs 2 and 4 existed while Bailong still lacked readiness
(100 received files/59,116,389 bytes in the saved overlap snapshot). This proves
real first-ready training during later upload. Bailong automatically started
after Heilong succeeded. The Bojiaqiu upload followed completed Bailong upload;
its launch passed the pinned full original-queue artifact gate. Original source,
plan and prepared fingerprints were rechecked unchanged after tail acceptance.

One initial SSH start transport timed out. An authoritative acceptance query
returned not_started; the subsequent reconciled start accepted only one original
controller. No failed/uncertain accepted stage was reset or retrained.

## Reviewed sources and validation

- First operation: `/home/ubuntu/lora-kit/aoqi_training_1115_heilong_bailong`;
  independent review passed 38 synthetic tests, Ruff and compilation.
- Tail: `/home/ubuntu/lora-kit/aoqi_training_1115_bojiaqiu`; independent default
  discovery passed 17 synthetic tests, Ruff and compilation.
- Type checker is not configured. Synthetic checks and actual GPU/runtime
  evidence are recorded separately. The actual Accelerate launcher FD gap and
  post-readiness prior-artifact validation were fixed and documented in specs.
- Public trainer, offline tokenizers, CUDA/bf16 and full base hash passed.
- Disposable local source/verification directories under `/var/tmp` were removed;
  the public trainer archive scratch directory was automatically removed remotely.

## Next observation

```sh
sudo -n /home/ubuntu/nai-agent-fe/apps/api/.venv/bin/python -I /home/ubuntu/lora-kit/aoqi_training_1115_bojiaqiu/ops.py status
sudo -n /home/ubuntu/nai-agent-fe/apps/api/.venv/bin/python -I /home/ubuntu/lora-kit/aoqi_training_1115_bojiaqiu/ops.py verify-completion
```

Use the second command only after completed status. Never inspect private raw
logs, actual images/captions, database prompt/settings values or model headers.
Keep all weights remote. Do not bootstrap or rewrite accepted source/plan/data,
run backup/watch workflows, reset accepted state or release the server.

The task remains in progress until Bojiaqiu's actual zero exit and artifact hashes
are verified. Work records/specs are uncommitted; unrelated pre-existing
`.trellis/tasks/11-13-test-suite-simplification/` is preserved.
