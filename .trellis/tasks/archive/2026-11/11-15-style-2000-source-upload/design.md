# Design

## Boundary

This is a standalone operational integration. Install reviewed source into
`/home/ubuntu/lora-kit/aoqi_style_2000_upload_1115` and stage only its new remote
root `/hy-tmp/aoqi_style_2000_upload_1115`. Existing accepted character roots and
the application source/database are unchanged. Development and all disposable
verification live privately under `/var/tmp/style-2000-tools.5f1p1m`.

## Data flow

1. A dedicated exporter opens read-only SQLite with a transaction. It validates
   the fixed owner and completed/stopped sources; queries indexed membership,
   successes, overrides, discards/purges and recorded URLs privately. It derives
   captions from frozen content only, using the existing reviewed export logic.
2. Freeze a manifest with source identity, sequential stems, original PNG
   size/hash, caption size/hash and counts. URLs belong in a separate 0600
   private file. Captions are private files. No images are decoded locally.
3. Transfer source code, manifest, captions and private URLs over strict SSH.
   Bootstrap refuses an incompatible existing snapshot or source replacement
   after readiness. Names, sizes, hashes and statuses are safe to report.
4. Benchmark a small sample covering both runs at one and four workers. Use
   HTTPS downloads with connect and whole-request deadlines, response-size caps,
   private errors and original-hash validation. Remove scratch samples. Compare
   a bounded random-byte synthetic SSH transfer; do not forward private images
   merely to measure the baseline.
5. Prefer remote upstream download with bounded concurrency (initially four).
   Each original must match its frozen size/hash before remote-only PNG
   sanitization. Invalid links queue exact source filenames for local rsync.
   Fallback originals pass the identical verification/normalization path.
6. Publish per-file receipts and final readiness bound to the manifest hash only
   after all actual image/caption files, sizes, hashes and exact pair inventory
   verify. Keep only clean final pairs; remove raw temporary originals and URLs
   after success where resumption no longer needs them.

## Contracts and trade-offs

The stopped run is explicitly selected and stable; export its already successful
retained files without invoking continuation. Source review marks are frozen at
export. Separate source directories avoid choosing a merge/training policy.
Captions are content-only; triggers and quality prefixes can be added by a later
authorized training operation. Use the established RGB/LSB normalization helper.
Local and remote Pillow differ, so pin original hashes and normalize all routes
remotely; final normalized hashes are recorded and independently revalidated.

Use a dedicated transfer lock and remote dataset lock; receive and readiness
share the latter. Never use the shared GPU lock. Resume skips verified clean
outputs, but changed manifest/source identities block and ready data is immutable.
Use fixed key, known-hosts file, strict host checking and private subprocess logs.
Downloads never create paid provider jobs. Do not weaken storage reserves.

## Authorized merged training extension

The operator chose one merged LoRA. New training code/data/state live only in
`aoqi_style_2000_train_1115`; preserve the upload root and prior accepted character
operations. See `research/merged-training-extension.md` for exact identities,
baseline and reuse points. Main owns private preparation, SSH and launch; agents
own source-only code and synthetic verification in private `/var/tmp` staging.

A dedicated remote preparer validates the pinned upload ready state and every
source pair, deterministically mixes/copies all 1982 clean images and derives
prefixed private captions in a separate job directory. This protects the strict
upload inventory from trainer latent caches. Freeze the resulting dataset and
reuse the accepted-plan, readiness, predecessor, GPU/controller FD locks, true
exit/fresh artifacts and lost-reply reconciliation of the reviewed trainer.
Use strict SSH and metadata-only status. No app/DB reads, image retransfers,
package changes or weight downloads. The final output stem is `aoqistyle2000`.

## Operations and rollback

No existing operation is modified. Failed/incomplete work stays unready and may
resume under the same snapshot. A content/hash mismatch triggers fallback, not
acceptance. If even the local source no longer matches, stop with a static error.
Successful readiness does not launch a trainer. Leave persistent source,
manifest, sanitized datasets and metadata evidence; remove disposable benchmark,
test and source-staging directories after promotion and completion.
