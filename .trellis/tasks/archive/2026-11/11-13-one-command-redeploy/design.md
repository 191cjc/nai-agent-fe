# Redeployment design

## Boundary and command contract

Add an executable Bash entry point `deploy/redeploy.sh` backed by a stdlib Python orchestrator `deploy/redeploy.py`. The wrapper locates the repository independently of the caller's working directory, forwards arguments literally and coordinates privilege escalation for publication. Help and `--check` must not mutate host state or invoke sudo unnecessarily. Full mode is the default; support `--web-only`, `--check` and optional `--ref <committed-ref>`. Do not add production-root override flags; injectable layouts/runners are available to synthetic tests only.

The target is the documented existing host: `/srv/novelai/releases`, `/srv/www/novelai/releases`, `/srv/www/novelai/assets`, service `novelai-api.service`, state `/var/lib/novelai`, origin `https://www.firesoul.cn`, UI prefix `/novelai/`, loopback port 18080. Validate the expected unit/layout rather than silently replacing operator configuration. Resolve all executables explicitly; Python 3.14 is the production/API-contract interpreter. npm/uv installation runs as the invoking build operator with a clean, minimal environment, not with API secrets. Handle uv's operator-local installation without inheriting arbitrary environment values into subprocesses.

## Source and build

1. Resolve HEAD or the explicit ref once to a commit. Check relevant tracked/untracked source changes so a default deploy cannot silently omit application edits; allow unrelated Trellis planning/journal changes. Read build inputs from Git's committed tree rather than copying the workspace wholesale.
2. Validate HTTPS npm lock archives and integrity hashes, HTTPS uv sources, selected package registries and TLS settings. Avoid disclosing credentials embedded in diagnostic configuration. Reject symlinked/unexpected build inputs and path escapes.
3. Acquire the existing hardened `cleanup_lock(LOCK)` from `deploy/prune_releases.py` before creating release directories; hold it until publication and verification end. Reuse existing release/current validation where applicable; preserve the cleaner's recognized timestamp-plus-commit naming contract and refuse reused IDs.
4. Stage only API pyproject/uv.lock/package manifests plus src. Create its venv at the final release path because executable shebangs are path-dependent. Install frozen Python runtime and pinned npm runtime, verify the local Codex binary without a turn, then finalize root ownership and service readability.
5. Stage Web's explicit build files and committed src in a new private `/var/tmp` tree, with no `.env*`. Use a sanitized process environment, `NAI_WEB_BASE_PATH=/novelai/`, locked npm install and type-check/build. Keep public dist only, finalize ownership and retain a complete per-release assets directory.
6. Publish shared hashed assets without overwriting differing existing bytes; retain old hashes and never invoke cleanup from deployment. A minimal nonsecret release manifest records commit, file inventory/digests and phase results. Check exact staged input sets against the committed source, not merely a subset of hashes.

Only new unactivated scratch/staging paths owned by this invocation may be removed automatically. Never follow arbitrary symlinks during cleanup, delete prior releases or remove a release that current or a running process references.

## Full activation

- Inspect only SQLite schema/table names, permitted status fields and aggregate counts through explicit read-only queries; never select definitions, prompts, captions, secrets or payload columns. Account for generation_jobs queued/running, style_experiment_runs running/stopping, style_experiment_inflight, and schema16 workflow revision/advice queued/claimed operations. Unknown schemas/inspection failures refuse deployment. Do not instantiate the application lifespan against a backup or staging database.
- Check active work before expensive full deployment and again just before stop. A detected busy state exits without touching links or stopping the service. No `--force` escape hatch is part of this change. An operator must avoid new submissions during the restart window; counts alone are not an admission lock.
- Verify/ensure graceful shutdown can drain accepted requests without a forced process kill. Existing 65-second systemd and 60-second Uvicorn deadlines are shorter than the 600-second GPT provider timeout. Implement only a narrowly scoped, reversible runtime stop guard if needed; preserve operator configuration, restore/remove only this invocation's override, and fail safely if the guard cannot be applied. Do not claim a race-free busy check or zero interruption guarantee. If post-stop metadata indicates unfinished work, stop before migration and report an actionable recovery state.
- Take the final verified private SQLite backup after the old API has stopped and before switching/migrating. Use the existing admin online-backup command as novelai with the explicit known state path; keep the destination private and uniquely named. If failure occurs before new startup is attempted, the old compatible API may be restarted to recover the original service.
- Atomically switch the API current link, start systemd and allow its ExecStartPre to migrate. Mark the forward-only boundary before invoking the start command, because even a failed command might have run migration/startup.
- Verify systemd's running release identity, loopback readiness and exact OpenAPI against the committed snapshot before Web activation. Check unauthenticated protected routes for 401/no-store without requesting any private result or reference route. Verify the public API proxy with bounded requests; discard unexpected response bodies.
- Atomically switch Web only after all API gates pass. Check the public entry page and referenced immutable assets against the staged build (status and digests) and recheck API health. Output only safe deployment metadata.

## Web-only mode

Build and publish Web through the same source isolation, lock and asset ordering. Check API readiness/OpenAPI compatibility before activation. Do not stop/start API, migrate, back up SQLite or alter API current. On Web verification failure, restore only the previous Web link and retain shared assets. The operator chooses Web-only only when the change is compatible with the installed API.

## Failure and recovery model

- Before service stop: abort, keep the old service and links; clean only owned disposable paths.
- After stop but before new startup attempt: keep/recover the previous API pointer and start that old compatible service when safe; do not conceal a failed recovery.
- After new startup attempt: preserve the selected new API pointer and process state, leave Web on its old release unless Web activation already occurred, report diagnosis/forward-repair instructions. Never automatically restore SQLite, downgrade API or restart it just to retain the same release.
- After Web activation failure: restore only the saved Web pointer; keep API and all shared assets. Preserve release/backup metadata required for diagnosis.
- Signals/errors run phase-aware cleanup and release the lock; cleanup errors must not replace the primary error or delete selected/running releases.

## Compatibility and limitations

No API request/response, database schema or frontend feature changes are planned. No paid probes, real-data restore drill or live deployment is part of implementation validation. Brief downtime remains for a full release. Existing env/unit/TLS configuration is never automatically upgraded. SQLite-only backups leave media backup to the existing operator process. Public-host/systemd integration remains an operator-executed acceptance check after code review.
