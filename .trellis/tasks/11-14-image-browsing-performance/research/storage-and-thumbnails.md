# Research: Retained Storage and Thumbnail Costs

- Query: Which retained-file and thumbnail operations scale with bulk output,
  and which changes preserve the existing private image lifecycle?
- Scope: internal source and isolated synthetic measurements
- Date: 2026-11-14

## Findings

1. `apps/api/src/novelai_api/thumbnails.py:9-16` defines 384 px / quality-80
   WebP previews, a 32 MiB process-local LRU, two render slots and a 20-second
   slot wait. `:23-38` decodes the PNG, applies orientation, downsamples and
   strips metadata on a miss. Restart and LRU eviction discard all rendered
   work. The cache has no persistent sidecar.
2. `apps/api/src/novelai_api/app.py:1064-1082` checks current job ownership,
   original availability and purge state before serving a preview; a miss
   reads the original through the result store before obtaining a render slot.
   Concurrent misses can therefore read the same source repeatedly. The final
   purge recheck is intentional and must survive optimization.
3. `apps/api/src/novelai_api/image_results.py:277-323` validates a small manifest
   and stats original siblings before a read, then reads and checksums the
   selected PNG. These paths are bounded by one result (up to eight originals),
   not the entire retained directory, and reads do not take the storage lock.
   Do not describe the store-wide sweep as a direct lock on all image reads.
4. `apps/api/src/novelai_api/image_results.py:121-148` scans the whole retained
   store during every admission reservation. `:194-207` scans again during
   publication when an explicit byte budget is configured; the default budget
   is absent, so the short circuit avoids that publication scan. `:109-118`
   also sweeps periodically. `:430-467` opens and stats every retained result
   directory and its children. Work scales with all retained files, even
   though no-expiry retention only reclaims abandoned managed temporary files.
   It may contend for filesystem/CPU resources while bulk generation runs;
   it is secondary to the confirmed metadata query problem.
5. `deploy/novelai-api.service:19` runs one API worker. The application also owns
   run scheduling and recovery, so multiplying Uvicorn workers is not a safe
   general performance setting. `deploy/nginx-novelai.conf.example:23-25`
   disables API buffering, proxy caching and proxy storage.
6. HTTP `no-store`, a memory-only browser cache and private server paths are
   explicit contracts in image-retention, viewer-cache and deployment specs.
   Preserve HTTP behavior in the proposed optimization. A private server-side
   derivative cache needs a deliberate image-retention contract update.

## Synthetic Measurement

Executed using the existing Python 3.14 virtual environment and source imports,
with `PYTHONDONTWRITEBYTECODE=1`. `tempfile.TemporaryDirectory` created a 0700
directory with prefix `nai-image-perf-` under `/var/tmp`; `TMPDIR` pointed into
it. The directory was removed at command completion. No real application
storage, database, images, references, logs or providers were accessed.

- Sweep fixture: 100, then 1,000, then 4,000 UUID result directories, each with
  two tiny synthetic files. Call the actual `DiskResultStore._sweep` five times
  per size and record the median on a warm local filesystem.
- Render fixture: deterministic `random.Random(7).randbytes` RGB pixels at
  1024×1536, encoded once as PNG with Pillow; call the actual
  `render_thumbnail` five times. No output image was opened for visual review.

| Fixture | Median time |
| --- | ---: |
| Sweep 100 synthetic results | 1.734 ms |
| Sweep 1,000 synthetic results | 13.479 ms |
| Sweep 4,000 synthetic results | 56.499 ms |
| Render one synthetic PNG preview | 57.032 ms |

The synthetic PNG was 4,726,818 bytes and the WebP was 30,886 bytes. These
measurements demonstrate mechanisms on this host; they are not production
latency or image compression estimates. Synthetic noise is intentionally not a
model of the operator's images.

## Recommended Order

1. Fix repeated experiment metadata validation and first-page loading before
   changing storage, concurrency or proxy behavior.
2. Add a reusable private server-side generated-preview cache: bound its bytes,
   version its renderer identity, use atomic 0600 writes/0700 directories and
   no-follow paths, validate current owner/original/purge state on every hit,
   and deduplicate same-key render misses. Legacy images are rendered lazily;
   no bulk dataset scan or assistant-run backfill.
3. Preserve bounded render concurrency and retryable busy responses. Disk-cache
   failure should degrade to a valid in-memory response, not fail a paid job.
   Cache derivatives must be included in capacity accounting and removed on
   selected-image purge and whole-result deletion; missing original means no
   cached response.
4. Consider changing admission accounting only after measurements show it is
   still material. Free-space reserve and explicit total budgets must remain
   exact; do not replace a correct capacity gate with a stale size estimate.

## Related Specs

- `.trellis/spec/backend/image-retention-contract.md`
- `.trellis/spec/backend/dataset-review-contract.md`
- `.trellis/spec/frontend/viewer-cache-contract.md`
- `.trellis/spec/backend/deployment-contract.md`
- `.trellis/spec/backend/quality-guidelines.md`

## Caveats / Not Found

- Production TTFB, bandwidth, active load, filesystem cache state and request
  traces were not measured. The operator can validate runtime interaction after
  an approved release; source evidence cannot establish a precise speedup.
- Existing reference/workflow thumbnails also load source bytes before checking
  the render cache (`app.py:1382` and `workflow_routes.py:238`), but those
  lower-cardinality paths are outside the initial generated-dataset optimization.
