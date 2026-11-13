# Deployment evidence

This investigation read source, configuration examples and specs only. No real SQLite records, environment secrets, training images, caption files or application logs were accessed.

- `deploy/README.md:13`: first installation creates the service account and guarded unit/env copies; existing operator config must not be overwritten.
- `deploy/README.md:71`: staged API has only explicit source/manifests with frozen uv and pinned npm CLI dependencies. The current process is stopped only after both releases are ready.
- `deploy/README.md:140`: existing Web build already excludes env inputs and sanitizes its environment, but its generic mktemp example needs private /var/tmp alignment.
- `deploy/README.md:163`: fixed Nginx host/prefix and loopback routes, atomic API current first, readiness, then Web current.
- `deploy/README.md:204`: frontend-only deployment is supported when API contracts remain compatible and must not restart/migrate API.
- `deploy/README.md:276` and `deploy/prune_releases.py:246`: the publisher must share the cleanup lock; reuse cleanup_lock rather than adding an independent lock.
- `deploy/prune_releases.py`: recognized release names are timestamp plus optional lowercase Git hex; roots/current/runtime validation and unknown-entry retention are existing contracts.
- `apps/api/src/novelai_api/admin.py:15`: admin provides migrate and verified backup, but no global deploy-status command. A deployment-private stdlib aggregate metadata helper avoids a browser API change or token requirement.
- `apps/api/src/novelai_api/db.py:14`: schema16. `Database.backup` exclusively creates a 0600 snapshot and verifies integrity using SQLite backup. Never copy a live main database file.
- Generation migration: queued/running are nonterminal. Durable-run migration: running/stopping are nonterminal; schema10 tracks in-flight entries. Schema16 workflow revision/advice operations use queued/claimed statuses. Inspect aggregate counts only.
- `apps/api/src/novelai_api/app.py:219`: shutdown awaits workflow service, run scheduler and generation manager. `GenerationManager.stop` waits for executors; `WorkflowService.stop` cancels advice tasks. Thus no-active-work is necessary before a routine release.
- `deploy/novelai-api.service`: 65-second stop deadline; Uvicorn has a 60-second graceful deadline. `apps/api/src/novelai_api/gpt_images.py:119` defaults to 600-second provider timeout. A safety implementation must not force-kill an accepted image call or claim that a pre-stop count closes the admission race.
- `.trellis/spec/backend/quality-guidelines.md`: production interpreter is Python3.14 because OpenAPI reason phrases depend on interpreter version. Tests/build scratch belongs privately in /var/tmp.
- `.trellis/spec/backend/deployment-contract.md:218` and `:234`: schema16 and newer recipe formats require API-first publication, exact committed OpenAPI verification and retaining the new API once startup is attempted; no automatic DB restore or old-API restart beyond that boundary.

## Chosen scope

One host-side re-deploy command with explicit check/Web-only flags, committed-source isolation, existing topology and metadata-only verification. Initial machine provisioning, implicit git pull, CI/CD and automatic API/database downgrades remain outside scope. A final user approval is still required before implementation.
