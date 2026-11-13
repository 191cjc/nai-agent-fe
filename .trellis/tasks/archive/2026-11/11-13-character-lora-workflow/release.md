# Production Release

## Authorization and Source

On 2026-11-13, the operator explicitly requested “提交并且部署”. This extended
the initial implementation scope to include local commits, private backup,
schema migration and coordinated API/web deployment. It did not request a
remote push or new paid provider calls.

- Feature commit: `3412dae7860922d32e76ebaf68119c2bf9ec728f`.
- Final deployed source: `78c6b93cfd0c303706a06d0095b0f99d2eed1264`.
- Release id: `20261113T081510Z-78c6b93`.
- Public URL: `https://www.firesoul.cn/novelai/`.
- API: `/srv/novelai/releases/20261113T081510Z-78c6b93/apps/api`.
- Web: `/srv/www/novelai/releases/20261113T081510Z-78c6b93`.

Concurrent recipe/editor source, tests, documentation and the unrelated
`.recipe-tag` CSS hunk remain uncommitted and were excluded from publication.
Both release trees were staged from an isolated export of committed source.

## Exact-Commit Verification

The isolated source contained 150 tracked API/web files, each compared with
the final Git tree by file set, Git blob, SHA-256 and size. Frontend lint,
TypeScript and a clean `/novelai/` production build passed. The build produced
11 files; frontend inputs are identical between the two work commits.

The pristine initial commit's complete offline API suite had 1158 passes and
one snapshot failure: the snapshot described a style-removal limit of 160,
while the committed runtime's existing limit is 128. A concurrent snapshot
change had entered the snapshot without its corresponding unrelated runtime
change. The follow-up commit corrects only that snapshot value. Final focused
workflow/API checks passed all 17 tests; runtime/test code did not change after
the full run. Ruff and offline dependency-lock checks passed.

Proof artifacts remain at
`/home/ubuntu/character-workflow-release-3412dae-rucbfz8d/`, including source
and distribution manifests and `verification-summary.json`.

## Production Operations and Results

- Held the shared release-cleanup lock throughout successful staging and
  publication. Earlier installer staging retries did not stop or change live
  application state. Locked dependency installation ultimately used the local
  offline cache, with copy mode for Python packages and verified npm integrity.
- Installed the pinned API dependencies beside its source; the actual native
  Codex CLI reported version 0.152.1. Published new immutable web assets while
  retaining existing hashed assets and previous releases.
- Confirmed zero queued/running jobs and running/stopping runs before stopping
  the API. A temporary runtime-only stop deadline protected a possible racing
  request; it was removed after success and the normal 65-second deadline restored.
- Created a private, verified SQLite online backup at
  `/var/lib/novelai/backups/20261113T081510Z-78c6b93/pre-schema16.sqlite3`
  (service-owned, mode 0600). SQLite backup excludes image bytes.
- Applied additive schema15 -> schema16 migration. All pre-existing table
  counts remained identical; five new workflow tables were present and empty;
  SQLite integrity check passed. No database restore or downgrade occurred.
- Started the new API before activating the web. Local/public readiness passed;
  running OpenAPI exactly matched the final committed snapshot. Workflow/detail/
  thumbnail boundaries returned unauthenticated 401 with `Cache-Control: no-store`
  on loopback and public paths, without reading real authenticated content.
- Verified unchanged checksums for all **18799** retained generation/reference
  files. Only names, sizes, timestamps, checksums and other non-content metadata
  were inspected. Operator environment-file checksum and root-owned mode0600
  remained unchanged.
- Activated the new web, verified public HTML and every built asset against
  the 11-file artifact manifest, and verified the service process's actual
  working directory matches the new release. Final service status: active/running.

The private deployment report and media/count inventories are beside the backup
in `deployment.json`, `media-inventory.json`, `before-metadata.json` and
`after-metadata.json`. No actual prompts, payloads, credentials, image content,
captions or exports were inspected. No browser/paid probe was performed;
visual interaction and generated-image quality remain operator acceptance.
