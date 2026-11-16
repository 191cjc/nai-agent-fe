# Source-first private dataset staging

## 1. Scope / Trigger

Use for the standalone upload-only integration
`/home/ubuntu/lora-kit/aoqi_style_2000_upload_1115`, targeting
`root@i-2.gpushare.com:50371` and its separate
`/hy-tmp/aoqi_style_2000_upload_1115` root. It stages the two explicitly selected
style runs named `2000`; it never starts trainers or changes accepted character
operations. The general privacy/operation contract remains
[Private LoRA Training Operations](./lora-training-contract.md).

## 2. Signatures

- `prepare.py [--root ROOT]`: read-only owner-scoped private snapshot/export;
  prints counts, status, original byte total and manifest hash only.
- `probe.py --output-root ROOT [--workers 1 4] [--per-run 4]`: select retained
  samples from both sources, verify downloaded original hashes remotely, emit
  aggregate verified and partially received bytes, wall time and MiB/s.
- `ops.py bootstrap`: locked metadata/source/caption/private-link publication.
- `ops.py upload [--workers 4] [--local-only]`: upstream-first staging with exact
  original-file rsync fallback, identical remote normalization, then readiness.
- `ops.py status`: revalidate ready file inventory and hashes; report metadata.
- `remote.py receive --root ROOT -- <rsync arguments>`: inherited dataset-lock
  receiver restricted to the exact `.incoming/` destination; refuses ready data.

## 3. Contracts

- The fixed owner and run IDs are code-pinned. Stable `completed` and explicitly
  selected `stopped` sources may export existing successes; queued/running member
  jobs block freezing. Never continue runs or regenerate images to stage them.
- Query indexed membership for selection; only the authorized exporter consumes
  frozen settings, caption overrides and signed link values. Honor discards and
  both pending/completed purge intent. Count changes fail before publication.
- Keep sources in separate `datasets/2000_<run-prefix>/` directories. Captions
  are normalized, de-duplicated content tags with owner overrides and per-person
  scene tags. Do not choose a trigger, quality prefix, merge policy or style tags
  during an upload-only operation.
- Manifest pins source image size/SHA-256, caption size/SHA-256, source identity,
  counts and remote code hashes. Signed URLs are separate private 0600 data;
  never display them or pass them in process arguments. SSH uses the fixed key,
  explicit operator known-hosts file, strict checking, BatchMode and IdentitiesOnly.
- Downloads use HTTPS-only curl with redirect protocol restriction, connect and
  whole-request deadlines, original-size cap and private stderr. Supply URLs via
  curl config stdin. Missing, malformed, failed, expired or changed downloads
  become fallback; original hashes remain authoritative.
- A successful HTTP status is not a completed transfer. Curl exit 28 is timeout
  even with HTTP 200 headers. Report partially received bytes separately from
  verified originals; never use incomplete response bytes as successful throughput.
- Benchmark a bounded sample before full staging. Compare a random-byte synthetic
  SSH transfer separately; competing transfers invalidate the comparison. If real
  source samples cannot complete within bounds, `--local-only` skips thousands of
  repeated upstream deadlines. This is an observed transport fallback, not image
  regeneration or signed-link refresh.
- Both routes verify original bytes/hash before remote-only RGB/LSB PNG cleaning.
  Local/remote Pillow versions may differ, so do not compare independent local
  recompression bytes. Record clean-output hashes in receipts and revalidate all
  final PNG/TXT pairs, exact inventory and identity before publishing `ready.json`.
- Use a dedicated transfer lock and shared remote receive/readiness lock, passed
  into surviving rsync children. Do not acquire the GPU lock. Limit normalization
  to two concurrent tasks; network downloads may use four workers with nice 10.
- Resume preserves verified clean outputs; changed snapshot/source identities or
  corrupt receipts fail closed. Ready snapshots are immutable. Remove temporary
  originals and remote signed-link data after success; remove the generated local
  signed-link copy once resumption no longer needs it. Preserve DB/source images.
- All temporary export, benchmark and verification trees live privately under
  `/var/tmp` and are removed. Diagnostic exceptions remain private; assistant
  outputs are names, counts, sizes, timings, hashes, statuses and static codes.

## 4. Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Run active or selected member job queued/running | `source_not_stable` / `source_jobs_active` |
| Review count changed before freeze | `source_review_counts_changed` |
| Changed frozen code or manifest identity | `frozen_source_changed` / `snapshot_identity_mismatch` |
| URL missing, malformed, expired or incomplete | Pending local fallback; no clean receipt from it |
| HTTP 200 but curl whole-request timeout | `timeout`; partial bytes remain separate |
| Download/original size or hash differs | No receipt/readiness; verified local fallback only |
| Output/temp path is a symlink | `symlink_path` |
| Receiver targets another path or ready data | Refuse writes under dataset lock |
| Missing pair, extra file or modified clean file | `dataset_incomplete`, `dataset_pairing_mismatch` or `file_integrity_mismatch` |
| All final pairs and hashes verified | Publish manifest-bound immutable ready metadata |

## 5. Good / Base / Bad Cases

- Good: benchmark recorded links without displaying them; use verified source
  downloads where usable, then transfer only failed original files from the host.
- Base: source transport is too slow; a measured `--local-only` transfer uses the
  same original hashes and remote cleaning, preserving the exact selected set.
- Bad: treat HTTP 200 as complete, accept a hash mismatch, repeatedly wait for
  every unusable URL, expose signed URLs in curl argv, or start a style trainer.

## 6. Tests Required

Use disposable synthetic SQLite/PNG fixtures, fake HTTPS and actual nested rsync
through the production receiver. Assert owner/mark/override selection and content
captions; missing/malformed/expired/hash-mismatched URL fallback; deadlines and
caps; HTTP200 partial timeout classification; metadata/LSB cleaning; corrupt or
partial pairs never ready; exact inventory, immutable resume and final/temp
symlink rejection. Verify actual receiver destination/readiness refusal and
orphan receiver children retaining the dataset lock. Check private diagnostics
and URL absence from argv/stdout. Run unittest, compilation and Ruff E/F/I/UP/B
(py312, 100 columns) from the standalone source directory; no type checker is
configured. Synthetic checks do not establish live speed or upload completion.

## 7. Wrong vs Correct

- Wrong: stream raw source images straight into ready training directories, or
  use two Pillow versions' independently encoded PNG hashes as original identity.
- Correct: pin trusted original hashes, normalize both routes on the target,
  record/recheck clean hashes and publish readiness after every actual pair passes.
