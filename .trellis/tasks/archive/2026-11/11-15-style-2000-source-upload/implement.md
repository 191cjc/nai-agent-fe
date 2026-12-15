# Execution plan

- [x] Load project specs, inspect reviewed exporter/transfer code, connect with SSH.
- [x] Confirm exact sources using allowed metadata and record task scope.
- [x] Implement the standalone source-first exporter/downloader/transfer tool in
  private `/var/tmp` staging via trellis-implement. Main owns production access.
- [x] Check with synthetic SQLite/PNG fixtures and HTTP/SSH fakes: mark/owner
  selection, captions, expired/missing/corrupt URL fallback, bounded downloads,
  normalization, immutable readiness, exact pairs, resume and private diagnostics.
- [x] Run unittest, Ruff E/F/I/UP/B (py312, 100 columns), and compilation in private
  `/var/tmp` TMPDIR. No Python type checker is configured.
- [x] Independently review the source with trellis-check before real content.
- [x] Install new isolated source, export snapshot privately, bootstrap metadata.
- [x] Run real source benchmark covering both sets and synthetic SSH baseline;
  record success counts, sample bytes, throughput and sampling limitations.
- [x] Upload source-first with exact local fallback and independently verify all
  final pair hashes/readiness. Recheck active character metadata/GPU state.
- [x] Record final remote directories, counts, timing, source/fallback totals,
  source fingerprints and limitations. Update the operational contract if needed.
- [x] Remove disposable local/remote verification directories. Preserve unrelated
  dirty Trellis records and existing accepted character source/state.

## Authorized training extension

- [x] Record operator choice to merge both sources and previous successful style baseline.
- [x] Reuse reviewed training source in private staging via trellis-implement;
  add a remote-only pinned ready-snapshot merge preparer and minimal ops glue.
- [x] Independently check synthetic merge/privacy/immutability/predecessor/lock/
  acceptance regressions, Ruff and compilation with trellis-check.
- [x] Main waits for upload readiness, installs source only into the new root,
  privately prepares merged pairs and validates actual hashes/base/predecessor.
- [x] Start/reconcile one detached trainer. Verify actual PID/GPU use/inherited
  lock FDs and training progress; preserve all weights remote.
- [x] Record source fingerprints, launch identity, snapshot counts, final model
  path and completion-pending state; update contract and remove disposable staging.

Launch acceptance is complete; the training operation remains in progress. A
future completion check must validate true exit 0 and every fresh epoch/final
artifact through `ops.py verify-completion` before marking training completed.

Rollback points: nothing replaces an existing accepted operation. Stop before
promotion if synthetic checks fail; failed data remains unready. Never inspect
raw private logs to diagnose a real-data failure; use static codes and improve
synthetic checks or metadata diagnostics instead.
