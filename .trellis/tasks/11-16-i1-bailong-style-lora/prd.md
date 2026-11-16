# Bailong character + 800-image style LoRA on i-1 (RTX 4090 24G)

## Confirmed decisions (2026-11-16)

- Target: `root@i-1.gpushare.com:45386`, key `~/.ssh/gpushare_ed25519`, host key
  ED25519 `SHA256:B5ywu97VUf28XtXsmAiKElynIQCNzmV3SH0Zy2dSyIY`. RTX 4090 24564 MiB,
  driver 595.91.07, CUDA 13.2, Python 3.11.12, torch 2.9.1+cu128 (CUDA ok),
  96 CPUs, 188 GB RAM, `/hy-tmp` 50 GB empty data disk.
- Order: upload Bailong -> train Bailong immediately; upload style while Bailong
  trains; auto-start style only after Bailong exits 0 and artifacts verify.
  Any failure/uncertainty stops the queue; no automatic retraining.
- Transfer: local SSH upload of original files (measured 0.56 MiB/s). Source-link
  downloads from the US image host were measured at ~0.09 MiB/s and abandoned.
- Base: NoobAI-XL v1.1, repo `Laxhar/noobai-XL-1.1` revision
  `814a274af2b8097c0828819d561ec74c7d0c6cea`, 7,105,349,958 bytes, SHA-256
  `6681e8e4...0b05d51`, downloaded by the host from hf-mirror (~5 MB/s).
- Trainer: kohya-ss/sd-scripts commit `cb70b96858477e716a2096292ab8aab433277f38`
  (same as the 11-15 operation), keeping the host's torch/CUDA.
- ComfyUI e2e test is paused; it runs in the gap after Bailong and before style.
  Because style auto-starts, the gap test must take the shared GPU lock.

## Jobs

| Job | Source | Trigger | Data |
| --- | --- | --- | --- |
| `char_bailong_i1_1116` | runs `7e2a1435...` (42) + `bd0df792...` (54) | `aoqibailong` | 96 pairs, repeats 3 |
| `style_aoqi_800_i1_1116` | run `86bc9f42...` (2000good, 1704 retained) | `aoqistyle` | seeded random 800, repeats 1 |

Counts are rechecked from metadata before freezing; marks stay authoritative.
The 800 subset uses a fixed recorded seed over the ordered retained list.

## Parameters (operator chose the enhanced sets)

Common: NoobAI-XL v1.1 base, 1024 buckets 512-2048 no upscale, AdamW, cosine,
min-SNR 5, bf16 train / fp16 save, SDPA, cached latents to disk, gradient
checkpointing on (24 GB), seed 42, save every 2 epochs, keep_tokens 1, shuffle.

| | Bailong | Style |
| --- | --- | --- |
| rank / alpha | 48 / 24 | 64 / 32 |
| modules | UNet 1e-4 + text encoders 5e-5 | UNet only 1.5e-4 |
| batch | 4 | 8 |
| epochs | 12 | 12 |
| warmup steps | 70 | 60 |
| approx steps | 96x3/4x12 = 864 | 800/8x12 = 1200 |

Training text encoders disables latent-only caching of text embeddings; no
`--cache_text_encoder_outputs` for Bailong.

## Constraints

- Never read images, captions, DB content, raw logs or model headers; only the
  authorized exporter/transfer/trainer consume data. Output metadata only.
- Weights stay on the GPU host; no local backup.
- Disposable verification under `/var/tmp`, removed afterwards.
- Existing 11-15 operations, their sources, plans and remote state are untouched.

## Acceptance

- AC1: frozen plan pins source ids, counts (96 / 800), seed and triggers.
- AC2: base size/SHA-256 verified; trainer imports/CLI ok before launch.
- AC3: Bailong trainer accepted once; exit 0 with 6 epoch saves + final verified.
- AC4: style starts only after AC3; same verification on completion.
- AC5: no private content in any visible output.

## Runtime result (2026-11-16)

- Trainer kohya-ss/sd-scripts `cb70b96` fetched as a codeload tarball (git fetch
  timed out from the host) plus lycoris-lora; imports/CLI/CUDA verified. Base
  SHA-256 verified. 4 parallel SSH streams gave no speedup (0.55 MiB/s total).
- Export: Bailong 96 (42+54), style 1704 retained -> seeded 800.
- Bailong: exit 0, ~25 min, 6 artifacts verified; final 342,474,836 bytes.
- Style LoCon: exit 0, 6 artifacts verified; final 371,081,184 bytes.
- `verify-completion`: verified_completed. Finals downloaded and hash-checked
  to this host, then moved into the project LoRA library.
- Upload-only operation `aoqi_upload_1116_i1_rest`: remaining 904 style
  (exact complement of the 800) and Heilong 92 (49+43), both ready; not trained.
- ComfyUI e2e on the 4090 (test API, synthetic prompt with both triggers,
  Bailong 1.0 + style 0.8): 10/10 succeeded, 832x1216, ~8 s each after warmup.
  Images were not viewed.
