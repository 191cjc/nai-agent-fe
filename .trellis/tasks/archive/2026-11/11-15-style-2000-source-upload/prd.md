# 2000 style dataset upload and merged LoRA training

## Goal

Prepare the operator's two style datasets named `2000` on
`root@i-2.gpushare.com:50371`, test download speed, and prefer recorded upstream
image URLs to sending image bytes from the application host. The operator
subsequently authorized merging both sources into one style LoRA and starting it.

## Confirmed facts

Task creation and recording the plan were approved on 2026-11-15. Initial work
covered upload only. After asking whether training could start, the operator
explicitly chose one merged LoRA. The previous character trainer completed with
actual exit 0 and all six artifacts hash-verified before this extension.

Owner: `48fd7397-53cc-422a-8bac-69293871848c`.

| Source run | State | Successful images | Excluded | Retained | Original bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| `86bc9f42-b8ef-4ca7-84e1-09cf839f8ae7` | completed | 1999 | 295 purged | 1704 | 3064005267 |
| `35542603-94ae-41de-9dff-9d5e0cdca13c` | stopped | 321 | 43 discarded | 278 | 501166262 |

Both are NovelAI style datasets without reference-image jobs. All successful jobs
had recorded-link rows, but actual source downloads timed out; the measured local
fallback successfully staged all retained files. Full remote hash revalidation
returned ready for 1982 pairs. Initially the GPU was occupied and `/hy-tmp` had
approximately 41 GiB free. Local/remote Pillow versions differ, so image cleaning
ran entirely on the remote host. Final evidence lives in `operations.md` and
`research/upload-final-verification.json`.

## Requirements

- R1: Freeze exactly these sources, honoring owner scope, overrides, discards
  and pending/completed purges. Export only retained successes; do not continue
  the stopped run or regenerate failures.
- R2: Keep each source in a separate identifiable directory for later training.
  Export content-only captions without choosing a new training trigger.
- R3: Benchmark source downloads with bounded concurrency and compare against
  an incompressible synthetic SSH transfer. Report sample size, successful
  bytes, wall time and MiB/s, with limitations of sampling stated.
- R4: Prefer upstream images, verify original size/SHA-256, then sanitize PNG
  metadata/LSB carriers. Missing, expired, failed or changed URLs fall back to
  the original local file and the same remote normalization path.
- R5: Publish readiness only after complete image/caption pairing, sizes and
  hashes verify. Preserve completed files on resume and reject changed snapshot
  identities or writes to a ready snapshot.
- R6: All real content is consumed only by dedicated authorized transfer/export
  programs. Agent-visible output is restricted to metadata and static error
  codes. Signed URLs, captions, images, DB settings and raw logs stay private.
- R7: The upload operation remains upload-only and never acquires the GPU lock.
  Training uses a new independent root and preserves upload/character sources,
  accepted state, data and weights. Do not install or replace working dependencies.
- R8: Merge all 1982 retained clean pairs into one deterministic mixed style
  dataset after actual upload readiness/hash checks pass. Add the trigger
  `aoqistyle2000` and established NoobAI quality prefix inside a dedicated private
  program. Keep content tags/overrides; add no style tags and inspect no content.
- R9: Train independently from NoobAI-XL v1.1 using the previous successful style
  baseline: repeats 1, 1024 buckets, batch 4, 12 epochs, UNet-only rank 32/alpha 16,
  AdamW learning rate 1e-4/cosine, bf16, checkpoint every 2 epochs, cached latents, SDPA and
  gradient checkpointing. Keep every weight remote, no backup/download.
- R10: Validate prior character completion, source readiness and base hash before
  acceptance; use the existing inherited shared GPU lock and true trainer exit.
  Reconcile lost start replies and never reset/retrain uncertain accepted work.

## Acceptance criteria

- AC1 (R1-R2): Two verified remote datasets contain exactly 1704 and 278 PNG/TXT
  pairs, unless a new metadata check finds changed review marks before freezing.
- AC2 (R3-R4): Actual source-link success and throughput are recorded before
  full upload, alongside a synthetic local-to-remote SSH baseline. Fallback
  totals and all-source availability are reported without exposing URLs.
- AC3 (R4-R5): Corrupt downloads cannot become ready; every final pair is
  hash-verified and resumption preserves the snapshot.
- AC4 (R6-R7): Private permissions and metadata-only diagnostics are verified;
  existing character/upload fingerprints and ready source bytes stay unchanged.
- AC5 (R8-R10): One merged 1982-pair training snapshot is verified; actual trainer
  PID/start identity, inherited locks and GPU utilization/progress establish the
  requested start. Final completion remains separately pending until exit0 and
  final/checkpoint artifact hash verification. No second trainer is accepted.

## Out of scope

Model downloads (the verified base already exists), weights backups, app/API
changes, dataset generation, dependency replacement and production deployment.

