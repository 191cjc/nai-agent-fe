# Upload operation

## Fixed roots and identity

- Local: `/home/ubuntu/lora-kit/aoqi_style_2000_upload_1115`.
- Remote: `/hy-tmp/aoqi_style_2000_upload_1115` on
  `root@i-2.gpushare.com:50371`.
- Frozen manifest SHA-256:
  `123fe021ab00c6664beb3654b31139fef7292f3458f4281edf00cbf271274fa2`.
- Preparation passed: 1982 pairs, 3565171529 original bytes; exact source counts
  remain 1704 and 278. No source DB/image/review state was modified.
- Bootstrap initialized the remote snapshot. One initial transport failed; a
  metadata-preserving retry completed. Local diagnostics now include fixed
  command phase and numeric exit without revealing raw output.

## Measured transport decision

- Initial synthetic SSH baseline: 16 MiB random bytes, 37.749 s,
  0.424 MiB/s including SSH setup.
- Initial source probe: 4 retained samples from each run, sequential then four
  workers. Neither round completed any of 8 originals within 45 s per request;
  HTTP 200 headers did not establish a complete transfer. The original probe
  mislabeled curl timeouts as HTTP200; the corrected classifier is covered by a
  regression. Its successful-byte metric was correctly zero.
- A synthetic parallel SSH attempt overlapped part of the sequential source
  probe and failed; it is not a valid throughput comparison. A later isolated
  4 MiB SSH attempt also failed. Do not extrapolate a stable ETA from one burst.
- Isolated corrected source probe: one sample from each source, four-worker cap,
  408348 partial bytes received in 45.017 s (0.009 MiB/s), two timeouts, zero
  complete/hash-verified originals. No other benchmark transfer ran concurrently.
- Chosen runtime route: `ops.py upload --local-only`. This skips repeated
  source timeouts for the 1982 originals and retains original-hash verification
  and identical remote PNG normalization. Source-first mode remains supported
  for future uploads; no image generation or signed-link refresh is attempted.

## Background upload

Transient unit: `aoqi-style-2000-upload-1115.service`, invocation
`37fcddd712d54802a536898fca53f3f6`. It uses root, UMask0077, nice10,
restart-on-failure after 30 s and at most ten starts in fifteen minutes. It
executes only the upload action, never a trainer. Metadata stdout and raw private
stderr go to separate private files in the local operation root.

Initial observation at Unix 1794732205: the service was running without restarts;
64 incoming files (including any rsync partial) totaled114002601bytes. Readiness
was false. Relative to the earlier26279690byte observation at1794731865, received
throughput was approximately0.246MiB/s. This is a live transfer sample, not a
completion claim or stable ETA. The upload/normalization/hash-verification
pipeline continues in the background; this task remains `in_progress`.

Follow-up at Unix 1794740936: rsync finished transferring the originals and the
remote program entered normalization/verification. It had published 55 verified
clean pairs, with 1927 originals remaining for processing; no readiness marker
existed yet. There were two automatic transport restarts (safe metadata codes
`transport_fallback_exit_255` and `transport_fallback_exit_10`), preserving earlier
received files. The GPU was idle. The operator asked about starting training;
the merge-versus-two-separate-LoRAs decision was requested and remains pending.
Do not launch a trainer before both readiness and this operator decision.

All ten previously pinned character source/plan/prepared fingerprints remained
unchanged. Local source staging and test directories were removed after all eight
promoted files matched their reviewed hashes. The generated local link copy was
removed after successful bootstrap because resumed upload uses the remote copy;
remote finalization removes that copy on success. One stale synthetic benchmark
directory was cleaned, and the source-only Python cache directory was tightened
to0700. Private images, captions, payloads and logs were never inspected.

Safe observation:

```sh
sudo -n systemctl show aoqi-style-2000-upload-1115.service \
  -p ActiveState -p SubState -p MainPID -p ExecMainStatus -p NRestarts
sudo -n /home/ubuntu/nai-agent-fe/apps/api/.venv/bin/python -I \
  /home/ubuntu/lora-kit/aoqi_style_2000_upload_1115/ops.py status
```

Only inspect status/count/size/hash metadata; never open private raw logs,
images/captions, generated link files, DB payloads or model headers. The two
eventual final directories are `datasets/2000_86bc9f42` and
`datasets/2000_35542603`. A prepared/initialized state is not readiness.

## Upload completion

The upload service exited successfully. At Unix 1794741757.285648 it published
readiness for both source datasets; main independently rechecked every actual
PNG/TXT hash via `ops.py status`, which returned `state: ready`, 1982 pairs and
inventory SHA `f70cac7bd53eb4c927431811a55334ba3c2f7b19bb4ee7300922dd2023d307b0`.
The two clean PNG byte totals are2104847159 and344504738. All1982 originals used
the measured local fallback; source_downloads0. See
`research/upload-final-verification.json` for the final safe metadata.

The operator explicitly chose to merge both sources into one LoRA. Training
preparation is now a separate new operation; details are in
`research/merged-training-extension.md`. The upload snapshot remains immutable.

## Character operation observation

The existing Bojiaqiu trainer naturally completed during this session with actual
exit code 0 after 1420 seconds. Dedicated `ops.py verify-completion` revalidated all six
epoch/final artifact sizes/hashes and returned `verified_completed`. Final
`aoqibojiaqiu.safetensors` is 170548212 bytes, SHA-256
`acbc0c4ce51853433010ba2e5adbccc29fbe2e174f938db716ae80ef53d8dff5`.
No model was downloaded locally, no existing accepted code/plan was replaced,
and no style trainer was launched.

## Source fingerprints at promotion

| File | SHA-256 |
| --- | --- |
| `core.py` | `b37b43ac73a48c533024b174cf2c96c596c7e3a74987bd67e16d864d2d4f7cb4` |
| `prepare.py` | `3ea9c493615dc0daf2b96d5c9223ce2b0fac214008c42591bc665d4a0ddc0c5f` |
| `remote.py` | `84f5f589b6daedbbd1fd2661e5d25470b76bfc98e289e4a48e74941196cd2341` |
| `probe.py` | `0deeb4ef99ff6d01c7ef5868035b4db876c786f6625f3134d3c93b3870a28d04` |

`ops.py` changed only to improve metadata-safe transport diagnostics after the
first bootstrap attempt; it is not part of remote frozen source inventory.
Final hash: `69fcacd9c6121edc8c950040c34612d97a389cbfc8e1a25f57e14f622bc18a93`.
All eight promoted source/test/doc hashes are in `research/source-fingerprints.json`.

## Merged style training started

The authorized merged operation was accepted at 2026-11-15 19:58:27 Asia/Shanghai.
Its actual trainer started at 19:58:42. The two uploaded sources were copied and
deterministically mixed into a separate verified snapshot containing 1982 PNG/TXT
pairs (1704 + 278); latent caches are written only in this new training root.
The dedicated source gate revalidated every original pair and both pinned upload
hashes. The predecessor gate revalidated successful character artifacts, and the
launcher/controller checked the pinned base hash before running.

- Local root: `/home/ubuntu/lora-kit/aoqi_style_2000_train_1115`.
- Remote root: `/hy-tmp/aoqi_style_2000_train_1115`.
- Job: `style_2000_merged_1115`; trigger/output stem: `aoqistyle2000`.
- Plan SHA-256:
  `3154ebc3bb11e3684d865b29086b795954e18e29af9a43a3535a7742bf314a44`.
- Controller PID/start ticks: `12762` / `590912779`.
- Actual trainer PID/start ticks: `12765` / `590914211`.
- Both process identities matched `/proc`; remote acceptance returned `live`.
- Actual trainer FD 3 retained the operation FLOCK WRITE lock and FD 4 retained
  the shared GPU FLOCK WRITE lock. Trainer NVIDIA device handles were present.
- At Unix 1794744025, latent cache count was 234; at 1794744106 it increased to
  462. The latter GPU memory observation was 2404 / 49140 MiB on the RTX 4090;
  instantaneous GPU utilization was 0% during these cache-phase samples.
  `nvidia-smi` reports a host-namespace compute PID; do not equate that number to
  the trainer PID inside the container. CUDA handles and increasing cache files
  independently establish activity by the actual accepted trainer.
- No epoch checkpoint existed at the final observation. This establishes launch
  and continuing latent preparation, not completed epochs or successful training.

Configuration: existing NoobAI-XL v1.1, repeats 1, 1024 buckets, batch 4,
12 epochs, UNet-only rank32/alpha16, AdamW1e-4/cosine, bf16, gradient
checkpointing, SDPA and disk latent caching; save every 2 epochs. Final target:
`/hy-tmp/aoqi_style_2000_train_1115/jobs/style_2000_merged_1115/output/aoqistyle2000.safetensors`.
Every weight remains remote; no checkpoint backup or download was performed.

All 19 synthetic tests, lint, compilation and independent source review passed
before installation. Remote Python3.11 compilation and isolated CLI checks also
passed. Runtime fingerprints are in
`research/merged-training-source-fingerprints.json`; safe preparation, source,
predecessor, launch, acceptance and live-progress JSON evidence is in `research/`.
The disposable source/reference directory `/var/tmp/style-2000-train.UewxS2` was
removed after promotion and live launch checks. Existing accepted character and
upload source/data/state were preserved; no unrelated dirty repo changes were
reverted or committed.

Training remains `in_progress`. Observe with the metadata-only `ops.py status`
action. A future `ops.py verify-completion` must confirm actual exit 0 and
revalidate every final/epoch artifact size/hash before completion is claimed.
Never reset accepted state or automatically retrain after uncertainty/failure.
