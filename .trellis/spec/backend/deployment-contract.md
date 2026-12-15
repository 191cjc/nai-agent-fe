# Host Deployment Contract

## Scope / Trigger

Use this contract when changing `deploy/redeploy.sh`, `deploy/redeploy.py`,
`deploy/novelai-api.service`,
`deploy/nginx-novelai.conf.example`, `deploy/.env.api.example`, static release
instructions, or API environment wiring. The operator chose a single-server
deployment without Docker: Vite/FastAPI locally, host Nginx and one systemd
API process in production. Generated images remain in private disk storage until explicit deletion;
see [Image Retention](./image-retention-contract.md) and
[Durable Experiments](./durable-experiment-contract.md) (introduced schema3)
and [Prompt Sections](./prompt-sections-contract.md) (introduced schema4).
Captured provider requests use current schema5; see [Database](./database-guidelines.md).

## Signatures

- `ExecStartPre=/srv/novelai/current/apps/api/.venv/bin/novelai-admin migrate`
  must succeed before `uvicorn novelai_api.app:app` starts one worker on
  `127.0.0.1:18080`. Uvicorn accepts forwarded headers only from `127.0.0.1`.
- `NAI_SQLITE_PATH=/var/lib/novelai/novelai.sqlite3` is a local file path,
  never a database URL. `novelai-admin backup OUTPUT` creates a new, private,
  verified online snapshot; do not copy a live WAL database file.
- `NAI_PUBLIC_ORIGIN=https://www.firesoul.cn` is the exact HTTPS origin with
  no route path. `NAI_WEB_BASE_PATH=/novelai/` is a Vite build-time path, not
  an API secret or a production systemd setting.

## Contracts

- Experiment zero omission originally shipped at schema3 and introduced definition plan_version2.
  Publish its compatible API before the web and retain that API on web fallback.
  Once any v2 run definition has been accepted, the old schema3 API is also an
  unsafe fallback: it interprets zero as emphasis and ignores the new version.
  Before API validation, an emergency old-API fallback requires a read-only
  check proving no stored v2 definitions. Never restore the live database.
- The systemd unit uses `User=novelai`, `StateDirectory=novelai` with mode
  `0700`, `UMask=0077`, a root-owned mode-`0600` environment file at
  `/etc/novelai/api.env`, and a 65-second stop deadline. The API alone can
  write SQLite. The release under `/srv/novelai/current` is root-owned and
  readable, not writable, by the API user. The unit's private temporary
  directory supports isolated Codex turns.
- Stage only `apps/api` source and lockfiles; install locked Python and npm
  dependencies in that same directory. `codex_advice._cli_path()` resolves
  `apps/api/node_modules` beside `apps/api/src`, so a global CLI install or
  non-editable package layout is not equivalent. Stage web inputs separately
  without `.env*`, run the build with a clean process environment, and publish
  only `dist` plus nonsecret release metadata under `/srv/www/novelai`. Compare
  the exact web input file set (src files plus explicit root build inputs)
  across clean-build manifest, working tree and committed git tree before
  per-file SHA-256 checks. Checking
  only listed manifest hashes misses a newly added source file after a build.
- Both npm lockfiles and the `uv` lock must resolve package archives through
  HTTPS. The `uv` lock and `UV_DEFAULT_INDEX` use the Tencent Cloud
  intranet mirror `https://mirrors.tencentyun.com/pypi/simple` (switched
  2026-11-16: pypi.org was ~5 KB/s from the host and stalled a build); package
  versions and hashes are identical to PyPI. The pinned Tencent npm mirror uses HTTPS URLs with unchanged package
  versions and integrity hashes; `npm ci` verifies the downloaded content.
  Before staging, reject non-HTTPS `resolved` values, missing integrity hashes,
  or an HTTP npm/uv registry override. Do not weaken TLS or disable integrity
  verification to make an install pass.
- Host Nginx serves `/novelai/` from a versioned static release through a
  `current` symlink, and immutable `/novelai/assets/` files from a shared,
  retained directory. Publish new hashes before switching the symlink; keep
  old hashes through the browser-cache and rollback window. The more specific
  `/novelai/api/` location rewrites that prefix to backend `/api/`; returned
  authenticated image links remain backend `/api/*` paths that the web client
  prefixes. Preserve unrelated existing routes and TLS configuration.
- Nginx preserves `Host` and browser `Origin`, replaces client-supplied
  forwarding IP headers with `$remote_addr`, sets HTTPS forwarding headers,
  and disables API buffering, caching and storage. A hostile host-local
  process could still spoof headers by calling the loopback port, so host-local
  workloads are part of the trust boundary. No SQLite, API source, env file,
  backup or generated image belongs under the web root.
- For recovery, restore an online snapshot into a new private directory and
  start a provider-free drill API on unused loopback port `18081`. Two test
  users need securely retained plaintext tokens and distinct history from
  before the backup: the DB stores only token hashes, and newly issued tokens
  cannot own old records. Stop the API before replacing the production state
  directory; never reuse old WAL/SHM files. Roll back API code only against a
  compatible schema and saved parameter format, otherwise restore its matching
  pre-upgrade snapshot after accepting newer-write loss. Native style-only
  records can fail an older API's positive-prompt validator despite the same
  SQLite version; see [Native Character Prompt Contract](./native-character-contract.md).
- Coordinate upgrades are API-first too: the earlier native API ignores x/y
  and hardcodes center. Verify the running additive OpenAPI before web
  activation, keep the new API during web fallback for already-open tabs,
  and preserve provider configuration. Back up privately and inspect active
  jobs before restarting; this additive change needs no DB restore/migration.
- Automatic-position upgrades also require API-first publication: an older API
  ignores auto_character_position and sends saved x/y as manual placement.
  Verify the additive strict-boolean/default-false OpenAPI before switching
  the web. Keep the new API on web fallback for already-open tabs and accepted
  automatic-mode history/run snapshots; never restore the live database.
- Prompt-section snapshot rollout requires explicit migration4 after a private
  verified online schema3 backup and idle/shutdown checks. Verify preserved
  existing rows/config/images and new-table readiness before API-first web
  publication. Schema3 API code rejects schema4 even with an empty library;
  retain the compatible API once migration4 commits, including web fallback.
  Never automatically restore the live DB or start schema3 code after commit.
  Check unauthenticated new snapshot routes return401 with no-store on both
  loopback and public paths. For image preservation evidence, capture private
  manifest/PNG SHA-256 inventory while the API is stopped, then verify exact
  bytes for every retained result after startup, preserving manifest metadata
  without applying the former seven-day expiry.
  Root-directory existence/permissions alone do not verify retained images.
- Captured provider-request rollout requires migration5 and API-first web
  publication. Preserve the same private backup, idle/shutdown, configuration
  and image checks. Verify old job/run/snapshot/session data and new-column
  readiness. After migration5 commits, retain the schema5-compatible API during
  web fallback; never start schema4-only code or restore the live database.
  Existing jobs have no captured request and remain explicitly unavailable.
- Individual tag comments require an API-first release at unchanged schema4.
  Old APIs ignore prompt_comments and may submit hidden style/negative source.
  Verify the strict optional boolean in exact running OpenAPI before web
  activation. Once the modern API has started, keep it during web fallback or
  use a forward fix: even pre-validation startup may have accepted flagged
  history/runs. SQLite schema compatibility alone cannot authorize a downgrade.
  Preserve idle/backup/config/image/expiry gates and never restore the live DB.
- Account-balance rollout adds a read-only authenticated route at existing
  schema4. Publish the API before web, preserving private state/config/images
  and idle/backup gates; no migration is needed. A configured adapter probe
  verifies only read-only get_subscription normalization, not authenticated
  browser-route success. Keep real-route401/no-store checks separate from
  fake authenticated-route tests; never create a token or paid probe just to
  verify a header balance. Cached fetched_at remains the original fetch time.
- Advice-instruction updates can require API-first publication despite an
  unchanged OpenAPI/schema: publish explanation-aware instructions before the
  section translation UI. Preserve idle/backup/configuration/image gates.
  Once modern API startup has been attempted, a failed readiness/schema/config
  or image verification must leave that process and release pointer intact
  for diagnosis and a forward fix. It may already have accepted new work;
  a recovery branch must not stop/restart it merely to retain the same code.
  Baseline API recovery is limited to failures before modern startup.
- API/database readiness does not prove AI advice is configured. Before
  reporting advice/translation enabled, verify the running API has its selected
  `NAI_CODEX_API_KEY` and optional endpoint/model, and validate runner wiring
  without starting a turn. Treat real upstream success as separate acceptance.
  Keep `/etc/novelai/api.env` root-owned, mode `0600`, and its backups private;
  preserve unrelated settings. Never print secrets or pass them in command
  arguments. Rotate settings with `sudoedit /etc/novelai/api.env` and an idle
  API restart. Recover original configuration automatically only before modern
  startup is attempted.

- Retained images live under /var/lib/novelai/generation-images/, service-owned
  with 0700 directories/0600 files, outside the immutable release/web trees.
  Keep this private directory during code switches; no new Nginx alias or unit
  writable path is needed. API-first retention rollout verifies its private
  root and OpenAPI before web. Keep the retention API during web fallback.
  SQLite online backup excludes images; separate private image backup is
  required for host recovery. Old seven-day manifests remain valid without expiry
  enforcement; do not rewrite stored images/manifests during release switches.
  The no-expiry release writes null-expiry manifests that the former seven-day
  API cannot read; retain the new API if reverting only web assets. When the
  operator requests no interruption, wait for zero active jobs and runs before
  restarting; do not stop/drain their runs to force an idle deployment window.

- Durable experiments require migration3. Verify a private online v2 backup,
  zero active jobs/runs, stop API, run the staged service-user migration and
  verify schema3/integrity/auth+job counts before API readiness and web switch.
  After schema3 commit retain the new API even if the web falls back. Do not
  restore the live DB or start the older schema2 API as rollout recovery.
  In a disposable recovery drill, disable/stop copied runs before application
  lifespan; a restored scheduler must never reach real configured providers.

- Remote ComfyUI (schema 21, migration `0021_comfy.sql`) is additive: API-first
  publication, no change to existing routes. The service needs outbound TCP
  (the unit sets no address restrictions) and writes only inside
  `/var/lib/novelai` (`comfy-keys/`, `comfy-images/`). After deployment the
  operator imports the rented-host key once:
  `sudo /srv/novelai/current/apps/api/.venv/bin/novelai-admin comfy-import-key
  /home/ubuntu/.ssh/gpushare_ed25519 --name gpushare --state-dir /var/lib/novelai`.
  The command prints only id/name/fingerprint. `deploy/redeploy.py` accepts live
  schemas 3..21 (now 3..22) and counts unfinished `comfy_runs` and running
  `comfy_provision_jobs` as busy work. Back up `comfy-images/` with the
  other private image directories. See [Remote ComfyUI](./remote-comfyui-contract.md).
- Training-set collections (schema 22, migration `0022_dataset_collections.sql`) add
  no busy-status table; `deploy/redeploy.py` accepts live schemas 3..22. Raise this
  bound in the same commit as every new migration, otherwise the next redeploy after
  the migrating release refuses with "Unsupported live schema".
- ComfyUI scene builder (schema 23, migration `0023_comfy_scenes.sql`) adds preset
  tables, the per-owner `comfy_scene_drafts` table and nullable/defaulted run/image
  columns only (the scene web needs `/api/comfy/scene-draft`, so publish API with web); `comfy_runs` stays the busy
  table and `deploy/redeploy.py` accepts live schemas 3..23.
- LoRA trainings (schema 24, migration `0024_comfy_trainings.sql`) add
  `comfy_trainings`; its `preparing|uploading|importing` rows are busy (local stages
  cannot resume), while `training` rows survive a restart (the remote trainer keeps
  running and is re-monitored). `deploy/redeploy.py` accepts live schemas 3..24.
- Style presets (schema 25, `0025_style_presets.sql`) add no status table;
  `deploy/redeploy.py` accepts live schemas 3..25.
- Repaint base uploads (schema 26, `0026_comfy_base_uploads.sql`) add no busy-status
  table. Uploaded training sets (schema 27, `0027_comfy_training_sets.sql`) add
  `comfy_training_sets`, whose `processing` rows count as busy work. Dataset review
  requests (schema 28, `0028_dataset_review_requests.sql`) add no busy-status table.
  Review tag filters (schema 29, `0029_review_tag_filters.sql`) add no busy-status table;
  `deploy/redeploy.py` accepts live schemas 3..29.

## One-command Redeployment

### Scope / Trigger

Use `deploy/redeploy.sh` for repeat deployments on the already initialized
documented host. Initial accounts, secrets, systemd/Nginx installation and TLS
remain operator setup steps. The Bash wrapper invokes the adjacent stdlib
Python orchestrator independently of the caller's working directory.

### Signatures

```sh
./deploy/redeploy.sh                  # full release; requests sudo
sudo ./deploy/redeploy.sh --check     # read-only source/host metadata preflight
./deploy/redeploy.sh --web-only       # compatible Web release; no API restart
./deploy/redeploy.sh --ref <commit>   # select one committed revision
```

`--check` never installs dependencies, builds, opens SQLite, creates a lock or
scratch directory, or changes services. It does not prove live idle state,
backup success or HTTP routing. Explicit sudo can be needed for protected
configuration metadata; help/check do not escalate automatically.

### Contracts

- Resolve HEAD/the explicit ref once, then export only committed allowlisted
  API/Web build inputs. Reject dirty application inputs, unsafe source links
  and missing required files; unrelated Trellis changes do not block release.
  Both builds and the expected OpenAPI come from the same commit.
- Build with a clean environment, pinned HTTPS dependencies and no local env
  files. Build as the invoking operator, finalize releases as root-owned and
  service-readable, and use production Python 3.14 for the API. Scratch and
  caches are private under `/var/tmp` and removed after use.
  Resolve npm from the fixed system PATH, including `/usr/local/bin`; do not
  assume `/usr/bin/npm` exists or inherit PATH overrides. npm user/global
  config paths must be distinct: using `/dev/null` for both makes npm reject
  configuration loading before installation. Keep the user config disabled
  and the global config at an unused private scratch path.
- Use the cleaner's hardened `cleanup_lock(LOCK)` throughout publication.
  Recognized unique release IDs include the UTC timestamp and Git prefix.
  Publish complete shared assets before Web activation, explicitly preserve
  public file modes and reject differing bytes at an existing immutable name.
- Full deployment checks aggregate nonterminal job/run/workflow counts before
  building and immediately before stop. Queries may select schema names,
  versions and counts only; never load stored definitions or payloads. Busy
  or unsupported state refuses release. No force option or paid retry exists.
  Run SQLite inspection with the service account's effective credentials:
  even a read-only connection to a WAL database can create `-wal`/`-shm`
  sidecars, and root-owned sidecars can break the subsequent service-user
  backup/startup. Close the connection and restore credentials on failure.
- Require an idle maintenance window without new submissions. A temporary
  runtime systemd stop guard can prevent a forced kill but cannot change the
  already running Uvicorn HTTP deadline or close the admission race. Preserve
  a required no-kill guard if the old process remains alive after failed stop;
  never switch the API pointer in that state.
- After a clean stop and final idle check, run the existing service-user admin
  verified backup to a unique private SQLite path. Switch API, start systemd
  (including its pre-start migration), and verify the actual running release,
  loopback/public readiness and committed OpenAPI before switching Web.
- Unauthenticated API probes inspect status and no-store headers without
  reading response bodies. Static Web verification uses bounded responses and
  compares the entry/assets to the staged public build. No paid provider,
  private result/reference route or application-log dump is a deployment probe.
- Treat the attempt to start the new API as the forward-only boundary. Retain
  that pointer/process state after failure; use a forward fix. Earlier safe
  recovery may restart the old API. A failed Web activation restores only the
  previous Web pointer, retaining the new API and shared assets. Record the Web
  switch attempt before replacing its pointer so signal interruption also
  follows this recovery path. Never reset
  recipes, restore live SQLite or remove private media/configuration.
- Web-only checks the running API contract before switching Web and never
  stops/migrates/backs up SQLite or changes the API pointer. Release manifests
  and operator messages contain source hashes, paths and phase metadata only.

### Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Dirty app input, unsafe source or missing prerequisite | Refuse before building or stopping |
| Dependency/build failure or active work | Keep existing service and current pointers |
| Lock held by cleanup/another deployment | Refuse overlapping publication |
| Stop fails with an old process remaining | No pointer switch/migration or forced kill; retain needed guard |
| Backup failure before new startup | Preserve private state; recover old compatible service only when safe |
| Failure after new startup attempt | Keep new API; no automatic API/SQLite downgrade |
| Public Web verification failure | Restore only previous Web pointer; retain assets |

### Good / Base / Bad Cases

- Good: both builds succeed before a brief idle-window restart; API gates pass
  before the Web switch, and already-open tabs retain their hashed assets.
- Base: `--check` reports source/host prerequisites without touching state;
  actual busy/backup/network gates still run during full deployment.
- Bad: copy the dirty workspace or env files, restart during a batch, publish
  a Web bundle before its API, or downgrade API automatically after migration.

### Tests Required

Use `deploy/tests` with synthetic Git/release/SQLite fixtures and mocked
systemd, subprocess and HTTP behavior. Assert failure ordering, source/env
exclusion, shared locking, restrictive-umask asset readability, metadata-only
queries/probes, service-owned WAL sidecars and credential restoration after
query failure, forward-only API recovery and Web-only invariants. Signal
interruption tests must verify Web fallback after an atomic switch. Use private
`/var/tmp` TMPDIR and remove it. Bash syntax/help, deployment Python lint and an
isolated explicit-input Web build complement these tests; they do not prove
production service startup or real provider availability.

### Wrong vs Correct

- Wrong: `git pull` implicitly, copy an existing local build, or restart old
  API after a failed new start without checking persisted-format compatibility.
- Correct: deploy one committed snapshot, build in an env-free context, then
  apply phase-aware API-first publication and forward repair after startup.

## Build Release Expiry

- `deploy/prune_releases.py` is a stdlib-only maintenance command installed as
  root-owned `/usr/local/lib/novelai/prune_releases.py`, outside any release.
  CLI roots are fixed to `/srv/novelai/releases`, `/srv/www/novelai/releases`
  and `/srv/www/novelai/assets`; no application-data, backup, local-build or
  dependency-cache path is part of cleanup.
- Preview is the default. Only `--apply` deletes. Protect both `current`
  targets, the newest five recognized release directories per tree, and the
  live API's actual `/proc/MainPID/cwd` release. Refuse relative/traversing or
  symlinked roots, invalid current targets, unavailable runtime inspection and
  changes to protected pointers. Unknown entries and release symlinks stay.
- A recognized release uses `YYYYMMDDTHHMMSS[Z][-<7..40 lowercase hex>]`.
  Eligible directories must be older than 7 days by the later of that UTC
  timestamp and their directory mtime/ctime. Newly copied old releases receive
  a new grace period. Descriptor-relative `rmtree` must be resistant to
  symlink attacks; embedded links are unlinked, never followed.
- Only recognized hashed regular shared assets become eligible after 365 days
  by their later mtime/ctime. Every retained web release's complete `assets`
  inventory protects initial and lazy chunks. Missing, unreadable, symlinked or
  ambiguous inventories skip shared-asset deletion; unknown shared entries
  remain. Never reduce this below the one-year immutable cache lifetime.
- Cleanup holds `/run/lock/novelai-release-cleanup.lock`. Publishers must hold
  this same exclusive lock before staging and through shared-asset publication,
  API readiness and web activation. Cleanup rechecks protection, eligibility
  and filesystem identity before each deletion, in addition to the lock. The
  lock must be a regular file owned by the effective user (root in production),
  with one hard link and no group/other write permission; reject symlinks or
  precreated foreign lock files in the sticky `/run/lock` directory.
- `novelai-release-cleanup.timer` runs the hardened root oneshot daily at 05:00
  with up to 30 minutes jitter and persistent catch-up. It cannot access
  `/var/lib/novelai` or `/etc/novelai`, never reads credentials and never
  restarts the API. Preview and review before enabling; keep cleanup status
  separate from application readiness.
- Validate deletion, age/count/current/runtime protection, dry-run behavior,
  pointer changes, unknown entries, symlink/root escapes and locking using
  disposable synthetic trees only. Never test cleanup against private datasets.

## Dataset Purge Rollout (Schema 13)

- Publish the schema-13-compatible API before the matching web bundle. Back up
  SQLite privately and preserve result/reference storage; verify only allowed
  metadata (schema, counts, statuses, sizes and checksums), never training content.
- If paid jobs are active, stage first and let graceful shutdown stop new claims
  and drain accepted workers. Temporarily extend the systemd stop deadline beyond
  the provider deadline; the normal 65-second timeout can kill a long image call.
  Preserve durable run status/cursor so unfinished runs resume after startup.
  Do not stop/recreate runs, retry paid jobs, or use a forced process kill as a
  deployment shortcut. Verify zero nonterminal jobs before migrating.
- Take the final verified private backup after the drain. Migration 13 is
  additive; after it commits, retain the compatible API during any web fallback.
  Never restore the live database or start an older API that ignores purge intent.
- Deployment verification may inspect health/OpenAPI/401/static assets and
  private non-content metadata. Do not invoke cleanup or image/reference routes
  against real datasets to test a release.

## Saved Character Workflow Rollout (Schema 16)

- Publish the schema16 API before the workflow web. Preserve the private
  verified online backup, idle/shutdown checks, existing table counts and
  generation/reference file inventories. Migration16 only adds owner-private
  workflow/revision/advice/launch/dependency tables; it does not rewrite old
  definitions or move image bytes. Verify those tables and schema16 readiness
  using metadata only, and verify exact running OpenAPI against the committed
  snapshot before activating web assets.
- After migration16 commits, retain its compatible API during web fallback;
  never restore the live database or restart schema15-only code as automatic
  recovery. Check authenticated boundaries with unauthenticated 401/no-store
  probes, not real reference/image/dataset reads or paid actions. Existing
  provider configuration stays unchanged. Stage from the reviewed commit so
  concurrent recipe/editor changes cannot enter the release.

## Recipe Attributes and Style Templates Rollout (Schema 16)

- Publish the API supporting `Option.attributes`, `Option.style_add_templates`
  and the 192-item style-removal bound before the matching web. SQLite stays
  at schema16; preserve saved recipes and frozen datasets without resetting or
  clearing recipe rows. Once new API startup is attempted, retain it during
  web fallback because accepted recipe values and frozen edits may require it.
- Build and verify the combined reviewed source in private `/var/tmp` scratch
  directories, never in the operator's home directory. Verify exact running
  OpenAPI against the committed snapshot, preserve configuration and retained
  file checksums, and remove disposable validation directories after release.

## Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Missing or malformed `/etc/novelai/api.env` | Service fails before serving; never replace an existing operator-owned env file with the template |
| Missing release binary, unwritable SQLite, or unsupported schema | Pre-start migration or readiness fails; keep public traffic closed |
| Missing NovelAI or Codex credential | Explicit feature returns safe `503`; no paid check is required |
| HTTP package source or missing lockfile integrity | Refuse release staging; use an HTTPS source with verified pinned archives |
| Web base path and Nginx prefix differ | Treat as a release-blocking same-origin route defect |
| Old hashed assets removed during switch | Existing tabs can fail; retain them for the cache/rollback window |
| API restart during generation | No automatic paid retry; completed disk images survive; wait until jobs/runs are idle when the operator requires it |
| Web fallback after durable schema3 migration | Retain compatible new API/private state; never start schema2-only API or restore live DB |

## Good / Base / Bad Cases

- Good: `https://www.firesoul.cn/novelai/api/auth/session` reaches
  `127.0.0.1:18080/api/auth/session`; only the `novelai` user can read the
  SQLite file, and old tabs still load hashed assets after a release switch.
- Base: without paid credentials, local Vite and FastAPI still serve the UI,
  readiness, login and parameter history; generation/advice report unavailable.
- Bad: bind Uvicorn publicly, bake secrets into Vite assets, put SQLite under
  Nginx's root, overwrite the operator's env file, or copy only a live main
  SQLite file while WAL is active.

## Tests Required

- Static checks may validate the unit, Nginx syntax, shell examples and a
  `/novelai/` web build. Validate both npm lockfiles' URL schemes and integrity
  fields, and the `uv` lock's package URLs, before installing. Offline frontend unit
  tests (`npm test`, `node --test`) are allowed; do not run browser-based
  automated deployment checks or call a paid provider.
- Before production release, the operator must install the actual release,
  verify systemd startup/readiness and Nginx HTTPS routing, check login and
  owner-scoped history, and rehearse backup/restore in a disposable directory
  on a separate loopback port. Unit verification against absent release paths
  and local Vite startup do not prove production startup.

## Wrong vs Correct

- Wrong: require Compose/Caddy or a Docker image; proxy all `/novelai/` paths
  to the API; install the Codex CLI globally; fetch pinned packages over HTTP;
  copy a live WAL database file.
- Correct: host Nginx serves only built web assets and proxies API paths to
  a loopback systemd service; keep the pinned CLI beside API source; use
  `novelai-admin backup` and a fresh private restore directory.

## Consistent Four-view Workflow Rollout (Schema17)

- Publish the schema17-compatible API before the four-view browser. Migration17
  preserves workflow revisions and history while allowing explicit left/right
  views. Keep old three-mode workflows and frozen datasets usable.
- The redeployer accepts schema17 status metadata with the same owner/status-only
  idle gates. Preserve private backup, configuration, row-count and retained-media
  checksum checks. Do not inspect private prompts, payloads or images.
- After new API startup/migration is attempted, retain its pointer/state and use
  a forward fix even if Web validation fails; no automatic API downgrade or
  database restore. Four-view notes/anchors must never be silently discarded by
  falling back to a three-view API.

## Indexed Image Browsing Rollout (Schema18)

- Schema18 adds the validated `experiment_membership` projection and indexes.
  Its explicit migration creates schema, validates historical membership and
  publishes user_version atomically; never run a SQL-only version bump or an
  application-lifespan backfill. Preserve frozen job/run/reference/provider data.
- Publish the compatible API before the web that consumes additive
  `ExperimentSummary.member_count`. It counts all saved members including reruns;
  group_count retains its original-only meaning. No routes or existing fields
  are removed. The redeployer accepts schema18 for metadata-only status gates.
- Retain private generated-image directories and the service account's writable
  state; lazy 0600 WebP sidecars live there, outside releases and the web root.
  Existing originals/manifests remain valid and no eager private-image decode is
  a deployment or startup check.
- Preserve idle/backup/no-kill and API-first gates. Keep the schema18-compatible
  API on web fallback; prior writers do not maintain the membership projection.
  Use forward fixes, never restore the live database to undo performance work.
  Source verification is not deployment authorization: an operator code-only
  instruction prohibits service changes, real migrations and release publication.

## Workflow Dataset Provider Choice Rollout (Schema19)

- Schema19 transactionally rebuilds launch records with nullable provider ids
  and at least one branch required; preserve all prior values and explicit rowids.
  It does not rewrite workflow/run definitions or touch private media. The
  redeployer accepts schema19 in its metadata-only preflight and rejects future
  unsupported versions. Verify migration/preflight with synthetic fixtures only.
- For a separately authorized future release, publish the schema19-compatible API
  before the web with single-provider launch selection. Preserve private backup,
  status/idle and retained-media metadata gates. After migration/startup retain
  compatible API code during web fallback; no automatic database restore or old
  API restart. Source/test changes do not authorize deployment or real migration.

- The corrected provider-choice release retains both original content pools in
  all modes; provider choice routes their execution rather than discarding one.
  It stays at schema19 with historical nullable single-launch compatibility.
  Preserve exact operation replay and existing accepted runs. Publish corrected
  API before the matching web under the operator's deployment authorization;
  existing backup/idle/metadata-only/static/forward-recovery gates still apply.
