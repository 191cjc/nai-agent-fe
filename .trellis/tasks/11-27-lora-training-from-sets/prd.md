# LoRA training from saved training sets

## Goal

Start LoRA training (character or style) on a rented GPU server from the website,
using saved training sets/collections, instead of the manual export + rsync +
sd-scripts kit.

## Decisions (operator, 2026-11-27)

- Source: saved training sets and collections (the export panel's selection);
  discarded images never train. No zip upload.
- Results: the final weights are imported into the local LoRA library
  automatically (character LoRAs also get a character preset with the trigger);
  intermediate epoch saves are listed and imported on demand; the copies on the GPU
  host stay until the rental ends.

## Requirements

- Export panel → 「发送到 GPU 服务器训练」: server (ready), kind, trigger (from the
  export trigger field), display name, output file name, training params (defaults =
  the v1 character recipe), stop-ComfyUI option. Captions identical to the zip export.
- API packs owner images (mirror marks, metadata stripped), uploads one tar, starts a
  detached sd-scripts trainer, polls numbers only, imports results; survives API
  restarts while the trainer runs; stop kills the remote process group.
- ComfyUI page gets a 「LoRA 训练」 tab with progress, errors, stop and per-epoch import.

## Acceptance Criteria

- [x] Schema 24 `comfy_trainings`; routes; service with fake-connector tests
  (packing, discard/mirror, trigger first, monitor, import, preset, stop, restart,
  trainer missing, failed exit, owner isolation, status script output).
- [x] OpenAPI snapshot reviewed (new paths/schemas only).
- [x] Web: launcher in export panel, training tab; lint/tests/build pass.
- [x] Remote PREPARE/STATUS scripts smoke-tested on the AutoDL host (no training run).
- [ ] First real training run on a GPU host (operator).
