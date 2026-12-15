# Independent source-first upload review

Reviewed the standalone source under `/var/tmp/style-2000-tools.5f1p1m/src`.
The reviewer inspected only source, task/spec documents and disposable synthetic
fixtures. No production data, signed URLs, private logs, images, captions,
model files, SSH session or existing character-operation runtime was accessed.

## Findings resolved

- `core.entry_paths` originally validated only the dataset directory. A final
  caption symlink could be followed by `shutil.copyfile` before later integrity
  checks. The implementer changed the complete final PNG/TXT paths and temporary
  PNG path to use `safe_path`. A synthetic regression verifies that both caption
  and temporary-image symlinks are refused before writing outside the snapshot.
- `probe.download` originally let malformed URLs raise from `urlsplit`, aborting
  the pass rather than queuing fallback. The implementer added a `ValueError`
  guard and malformed-URL regression.
- The initial receiver test exercised only refusal branches. The implementer
  added an actual synthetic rsync transfer, using a local fake SSH executable
  to exercise the production receiver argument parsing and nested files-from
  paths, then proved another actual rsync write is rejected after readiness.
- An additional controlled rsync-child test kills the receiver while its child
  survives and proves the child retains the dataset lock until termination.
- HTTP 200 response headers with curl exit 28 no longer count as an HTTP-success
  download. The regression verifies timeout classification and partial-byte
  metadata. Only full expected-size and SHA-256 matches count as verified bytes.

These implementation edits were made by the implementer after review feedback;
the reviewer did not concurrently modify implementation files.

## Verification

- Tests: **20 passed** in 1.403 seconds using the application Python interpreter,
  `unittest discover -s /var/tmp/style-2000-tools.5f1p1m/src -p 'test_*.py' -v`.
  The review runner used a private disposable `/var/tmp/style-upload-review-*`
  TMPDIR, removed afterward, with provider credential variables removed.
- Lint: **passed** using
  `/home/ubuntu/nai-agent-fe/apps/api/.venv/bin/ruff check --select E,F,I,UP,B --target-version py312 --line-length 100 .`
  from `/var/tmp/style-2000-tools.5f1p1m/src`. Run in this standalone source
  directory: Ruff's inferred first-party import grouping changes when invoked
  from the unrelated application repository directory.
- Compilation: **passed** with the application Python interpreter and
  `-m compileall -q /var/tmp/style-2000-tools.5f1p1m/src`.
- Type checking: **not configured** for this operational integration.

The suite covers owner and successful-job selection; completed/stopped versus
active source behavior; caption overrides and content-only derivation; discard
and purge exclusions; private diagnostics and URL transport; source/hash mismatch,
expired/missing links and local-only fallback; remote PNG metadata/LSB cleanup;
incomplete/corrupt fallback refusal; exact image/caption inventories; source
fingerprints; verified resume without rewriting completed pairs; and immutable
ready-data verification.

## Remaining live gates

No blocking source findings remain. Main may promote the reviewed standalone
source and run the authorized exporter/bootstrap/upload. Synthetic checks do not
establish actual source availability, throughput, transfer completion or complete
remote readiness; those require separate metadata-only live evidence. Main owns
recording the final CLI contract in the operational spec. Remote finalization
removes its copied signed links; main should also remove the generated local
`links.private.json` copy once successful readiness no longer needs it.

## Addendum: transport diagnostics

Independently reviewed the subsequent `ops.py` diagnostic update. Transport
failures now expose an allowlisted phase and numeric subprocess exit status
(`transport_bootstrap_probe_exit_2`, for example), or a phase-specific timeout.
Unknown categories use the fixed `command` phase. Raw stdout/stderr, exception
text, command arguments and private URLs do not enter those generated codes.
The bootstrap script's temporary `actual` hash assignment is equivalent to its
previous manifest-hash check; dataset selection, transfer and readiness behavior
are unchanged. The frozen remote source set is unaffected by this update.

The final independent check passed **22 tests in 1.505 seconds**, including
fixed-phase timeout and unknown-category privacy assertions, plus the complete
previous pipeline suite. Ruff E/F/I/UP/B (py312, 100 columns) and compilation
passed again. The test runner used a private disposable
`/var/tmp/style-upload-diagnostics-review-*` TMPDIR and removed it afterward.
No implementation edits or production/runtime access were performed by the
reviewer. There are no new blocking findings; live transfer verification remains
owned by the main session.
