# Implementation plan

## Approval gate

- [x] Obtain task-creation/planning consent.
- [x] Inspect deployment, release cleanup, API admin/database, build and lifecycle contracts through source only.
- [x] Consolidate PRD and prepare design plus curated implementation/check context.
- [x] Present final summary and obtain explicit subsequent implementation approval (“开始新增”).
- [x] Only after approval: `python3 .trellis/scripts/task.py start .trellis/tasks/11-13-one-command-redeploy`.

## Execution

1. Load Phase 2 context and dispatch trellis-implement. Ownership: `deploy/redeploy.sh`, `deploy/redeploy.py`, focused synthetic deployment tests and deployment README changes. Preserve unrelated edits and existing cleanup behavior.
2. Implement the command parser, committed input snapshot and non-mutating prerequisite checks. Reuse the cleaner's hardened locking/layout conventions and freeze one source commit for both builds.
3. Implement sanitized builds, safe release ownership, immutable shared asset publication and private /var/tmp cleanup. No operator env file loading or copying into build context.
4. Implement aggregate-only active-work checks, safe graceful-stop handling, verified admin backup, atomic API-first activation, exact OpenAPI/health/static verification and phase-aware failures. Add Web-only path with no API/state mutations.
5. Replace repetitive top-level redeploy instructions in `deploy/README.md` with the one-command path and concise flags, prerequisites, busy/failure behavior and recovery guidance. Keep manual host bootstrap and historical compatibility information useful. Update the old mktemp example to comply with private /var/tmp scratch requirements.
6. Dispatch trellis-check for independent self-fixing review of the entire diff, privacy boundaries, lock reuse, source isolation and failure ordering. Do not run live host commands.
7. Record the final executable deployment contract in `.trellis/spec/backend/deployment-contract.md` using trellis-update-spec. Finish/journal according to workflow only after actual checks pass; preserve the other existing task.

## Verification

Create a mode-0700 temporary directory with `mktemp -d /var/tmp/novelai-redeploy-check.XXXXXX`, set TMPDIR for every check, and remove it when finished. Do not build/test under home or reduce disk reserves.

- `bash -n deploy/redeploy.sh`; check help/argument forwarding without sudo or host changes.
- `python3 -m unittest discover -s deploy/tests -v` with synthetic release trees, a synthetic Git repository and mocked subprocess/network/systemd operations. Cover prerequisite/build/backup/active-work failures before mutation, concurrent lock rejection, source/env exclusion, commit consistency, ownership/path restrictions, API-before-Web ordering, post-start forward-only failures, Web-only invariants and safe signal/scratch cleanup. Extend existing cleaner tests only for shared behavior that actually changes.
- Run Ruff with the project's selected rules on changed Python deployment/test files; do not suppress errors merely to pass.
- Verify locked dependency metadata without network/provider requests. If a real build is used, stage exact committed allowlisted inputs in private /var/tmp, use a sanitized environment and production Python 3.14. Keep all resulting artifacts disposable.
- No frontend/browser automated test suite is requested. Existing frontend `npm run build` supplies the TypeScript check. No API suite expansion is needed unless implementation reveals an actual API source change; if so load backend guidelines and run relevant existing regressions.
- Record actual results separately from deferred live acceptance. Do not execute redeploy against `/srv`, restart services, read /etc/novelai/api.env, inspect real record values or call paid providers.

## Rollback / review points

Review new code and synthetic failure tests before any host integration. Stop if implementation needs an API schema/response change or different deployment topology and revise planning. Code rollback is removal/reversion of this task's deployment/docs changes; there is no authorized live rollout or live data rollback in this task.

## Execution status

- Implemented the deployment entry point/orchestrator, synthetic regressions and README usage.
- Deployment/cleanup checks passed (40 synthetic tests), as did Ruff, Bash syntax/help, whitespace checks and the isolated committed-source Web build. Independent final review found no remaining deployment-scope defects.
- Updated the host deployment spec with command, source isolation, API-first/forward-only behavior, the service-user WAL sidecar constraint and signal-safe Web fallback found during review.
- Parallel API/frontend/test/spec edits belong to another task and remain outside this task's commit scope.
- The user approved the commit batch with “提交”; work commit `2ec594e` contains exactly the five deployment work files. Task archival and journal recording follow; live deployment remains outside scope.
