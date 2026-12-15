# Single-server host deployment

No Docker is used locally or in production. Local development keeps Vite's
HTTPS server and its `/api` proxy; see `apps/web/README.md` and
`apps/api/README.md`. Production uses the existing `www.firesoul.cn` HTTPS
Nginx server, one loopback-only Uvicorn process under systemd, and a private
SQLite file. Preserve unrelated existing routes and TLS configuration. Generated
images are privately retained until explicitly deleted under
`/var/lib/novelai/generation-images/` and survive process restarts. Tokens,
sessions, generation parameters and experiment metadata persist in SQLite;
PNG bytes never enter SQLite or the web root.

## Optional Colab GPU control

The ComfyUI GPU menu can request a paid **L4**, **A100**, or an explicitly
selected **H100** for the one operator named by `NAI_COMFY_COLAB_OWNER_ID`. Leave it
unset to disable the feature. Use the operator's canonical workspace user UUID
from their authenticated session, not a token, label or Colab identifier. The
operator supplies this value privately. No database changes are required.
The local drawing bridge on port `2302` remains reserved even when paid control
is disabled. Pasting an SSH command does not grant access. The only separate
path is the verified existing-rental handoff below. Neither path allows GPU
rclone, SFTP fallback or new website training on this bridge.

Follow [the SSH-only host and consent setup](colab/README.md) **before**
enabling the owner. The old bridge is incompatible even if prefetch is off.
The staged scripts, reviewed CLI version and optional root-owned consent policy
are checked before acquisition. When no consent policy file is present, Drive
authorization validates HTTPS `accounts.google.com` OAuth URLs (with Google
callbacks only); if a policy file is installed, invalid files fail closed. Stage
these host changes only during a separately approved idle window, never on
an active training bridge. Install the fixed path trigger below as part of
that setup. It cannot run a browser-supplied command, start another unit, or
allocate a GPU by itself. Keep `NoNewPrivileges=yes`; do not grant sudo access.

```sh
sudo install -m 0644 -o root -g root deploy/novelai-colab-nai2.path /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now novelai-colab-nai2.path
sudo systemctl is-active novelai-colab-nai2.path
```

Set the owner in `/etc/novelai/api.env` privately, then use the normal idle-gated
API-first release. Verify the GPU menu with that account without starting a paid
request. A running `novelai-grab-nai2.service` is read-only here. Do not launch
the separate CLI grabber while a website request is active. The single API
worker owns retries (12 attempts, 300 seconds apart); closing the tab does not
stop them. Do not restart the API during acquisition. A restart interrupts the
loop and never replays a paid request. Recheck Colab sessions and the bridge
before retrying. Cancelling stops future attempts, not a submitted assignment,
an existing bridge or a rental. A failed SSH check may still mean a paid session
exists. Release remains a separate operator action. To disable, wait for idle,
remove the owner setting at the next guarded release and disable the path unit;
leave the active bridge alone.

For a managed drawing session, verify the pinned `nai2` bridge, hardware and
native mount before explicitly connecting Anima. Only the owner can open a
pending Google challenge. Never record the consent URL, code, account, CLI
output or session endpoint, including in proxy or browser diagnostics. Only
a real mount with a readable `MyDrive/nai-colab/loras` directory counts. A
current provisioning job and healthy ComfyUI are required before drawing.
Check a synthetic mirror hit, a cache repeat and a blocked missing hash during
authorized acceptance. No GPU rclone, library prefetch or website SFTP fallback
is used on that target. Other hosts retain `NAI_COMFY_LORA_DRIVE` behavior.

### Reuse an existing external rental

An already running `novelai-grab-nai2.service` may be keeping an idle bridge
alive. Do not stop it or replace its files. The website offers reuse only to
the unique previous owner of a trusted, successfully probed
`root@127.0.0.1:2302` server with ComfyUI port `8188`, a matching local host
pin and no pending host-key change. A configured paid owner must also match.
An unset paid owner never grants allocation, bridge startup or Drive consent.

After independently confirming that training, final checks and the queue are
finished, choose **复用现有 GPU** and confirm. This checks the existing assignment,
website SSH login, GPU, occupancy and native Drive mount. A listening port or
working training login is not sufficient. If the website key is missing, the
operator must arrange the normal authorized bridge key export, preserving the
training login. Never accept a changed host key just to get past the check.
No key, bridge or mount is changed by reuse. Choose **连接 Anima** separately
to initialize. Occupancy is checked again before ComfyUI starts. **停止初始化**
cancels initialization, not the rental. On the same verified idle bridge,
choose **连接 Anima** again to retry. Reconfirm after an API restart or a
change of runtime; do not rent again to recover a stale offer.

The drawing list shows only ready servers. A missing entry does not establish
that Colab released the GPU. After successful verification, an inconclusive
assignment, SSH mount check or ComfyUI health check pauses new work for a
recheck window of up to 60 seconds. Only the same fully verified session may
resume. A confirmed change, lost mount, training conflict or expiry requires
fresh confirmation. Do not resubmit an uncertain item or replay a failed batch.

An idle ComfyUI can retain GPU memory after drawing. On explicit reuse, the
website can recognize its own previously verified process only when it is the
sole compute process, owns the expected listener, has an empty queue and no
other website work is active. **连接 Anima** then verifies that process without
reinstalling models or restarting it. An unknown process or unreadable queue
still blocks reuse. Do not kill it to clear the warning.

## Optional LoRA recovery and publication

`NAI_COMFY_LORA_RETENTION=1` enrolls new website trainings only. Default `0`.
It grants no permission to train, import old runs or reconcile a live external
controller. Before enabling, independently verify the `novelai` user's backend
`/usr/local/bin/rclone`, existing private configuration and loopback proxy,
access to `gdrive:nai-colab/loras/` and private `train-retention/` staging,
and adequate local space for recovery, import and the storage reserve. Verify
with synthetic weights during a separately approved acceptance window.

Preserve `lora-retention/` beside SQLite together with the library, including
across rollbacks. Only managed backups rotate. Trainer-owned outputs, explicitly
kept versions, unrelated jobs and shared objects are never swept. Publication
requires the unnumbered final, a verified local import and SHA-256 readback of
the Drive mirror. The owner's **retry retention** action retries publication
or cleanup, never training. A library object without its matching metadata
(including after an interrupted import) requires separate operator review.
Never adopt or remove it based only on its digest filename. The private
recovery copy stays protected. Do not disable retention mid-job. On a rollback,
wait for idle and keep the journals for recovery with compatible code.

Future external controllers must explicitly enroll each new run and supply
completion and release evidence via `ExternalRetention`. No existing controller
is converted. See the [training contract](../.trellis/spec/backend/lora-training-contract.md)
for the exact source layout and cleanup conditions.

## One-command redeployment

After the one-time host setup below, run from the checkout (or invoke the
script by its absolute path from any directory):

```sh
./deploy/redeploy.sh
```

The script requests sudo for publication, builds from committed `HEAD`, stages
both releases before stopping the API, takes a verified private SQLite backup,
starts and verifies the new API, then activates and verifies the Web. A full
release has a short API outage. Run as the normal build operator, optionally
through sudo; dependency installation runs as that operator with a clean
process environment. Install `uv` in the operator's `~/.local/bin` or a system
PATH location. Python `/usr/bin/python3.14`, npm on the system PATH
(`/usr/local/bin:/usr/bin:/bin`), Git and the existing
systemd/Nginx host setup are prerequisites. This command upgrades an initialized
host; it does not bootstrap accounts, fill secrets or rewrite existing units,
Nginx routes or TLS configuration.

Useful variants:

```sh
./deploy/redeploy.sh --help
sudo ./deploy/redeploy.sh --check
./deploy/redeploy.sh --web-only
./deploy/redeploy.sh --ref <reviewed-commit-or-tag>
```

`--check` checks committed source, locked package metadata and existing host
metadata only. It does not install, build, open SQLite, create a lock or restart
anything, and does not automatically request sudo. Use the shown sudo invocation
to inspect metadata beneath private directories. Live idle status, backup and
HTTP health gates run during an actual deployment. `--web-only` requires a Web
change compatible with the running API: it checks the selected revision's exact
OpenAPI before activation and leaves API/current, service and SQLite untouched.
Neither mode pulls Git changes. Commit application edits before deploying;
unrelated Trellis/journal files and ignored local env files do not block it.
Both applications come from the same resolved commit, never a mixture of the
working tree and a prior build. Local `.env*` files and inherited secrets never
enter the build. Installer config is isolated with HTTPS registries and TLS
verification enabled. The script shares the existing release-cleanup lock,
retains old hashed assets and never prunes releases during deployment.

Before a full release, arrange an idle maintenance window without new user
submissions. Nonterminal generation jobs, durable runs and character workflow
operations cause an early refusal with aggregate counts only; do not stop or
recreate runs merely to make the check pass. Counts are checked again immediately
before shutdown, but they are not an admission lock. SQLite metadata checks use
the service identity so read-only WAL access cannot create root-owned sidecars.
A temporary runtime-only
systemd guard extends its stop deadline to 700 seconds and disables forced
SIGKILL while stopping; it does not alter the running Uvicorn's 60-second HTTP
graceful deadline or promise uninterrupted work submitted during the final race.
If a stop times out with a process remaining, the guard stays at
`/run/systemd/system/novelai-api.service.d/90-redeploy.conf`; no pointer is switched
and no migration is attempted. Let the process finish, review service state,
then remove that guard and run `sudo systemctl daemon-reload` before retrying.
Do not force-kill a paid call to finish a release.

Build/prerequisite failures leave the running release unchanged. Backup failure
before new startup attempts to restart the old compatible API only when idle.
Once **new API startup has been attempted**, the script retains its pointer and
state even if readiness fails: fix forward, and do not automatically start an
older API or restore SQLite. Failed Web verification restores only its previous
Web pointer while retaining the new API and shared assets. Review the reported
phase and release metadata before retrying. Child-command output and application
logs are suppressed so error reporting cannot expose private content. Failed
staged releases remain for diagnosis and the separate expiry policy; disposable
build scratch/cache under private `/var/tmp` directories is removed on exit.

Full releases retain verified SQLite snapshots under
`/var/lib/novelai/backups/<release-id>.sqlite3`, mode `0600`; the script prints
only the path. These snapshots exclude generation/reference images. Continue
private media/off-host backup and backup-retention operations separately. No
provider configuration changes or paid verification requests are made.

The manual staging and switching commands below document the underlying
procedure for operator recovery. Prefer the script for routine redeployment.

## Host setup

Install Python 3.12+, `uv`, Node/npm, Nginx and systemd. Keep the API/web
source checkout outside the web root. Create the service account and install
the unit and a private, operator-filled environment file:

```sh
sudo useradd --system --user-group --home-dir /var/lib/novelai --shell /usr/sbin/nologin novelai
sudo install -d -m 0700 -o root -g root /etc/novelai
if ! sudo test -e /etc/novelai/api.env && ! sudo test -L /etc/novelai/api.env; then
  sudo install -m 0600 -o root -g root deploy/.env.api.example /etc/novelai/api.env
fi
if ! systemctl cat novelai-api.service >/dev/null 2>&1 && \
   ! sudo test -e /etc/systemd/system/novelai-api.service && \
   ! sudo test -L /etc/systemd/system/novelai-api.service; then
  sudo install -m 0644 -o root -g root deploy/novelai-api.service /etc/systemd/system/novelai-api.service
  sudo systemctl daemon-reload
fi
```

Skip `useradd` if the account exists, but verify it has the `novelai` group.
The guarded copies are for first installation only. Never overwrite an
operator-owned `/etc/novelai/api.env`; edit it privately when settings change.
Inspect an existing unit with `systemctl cat novelai-api.service` and replace
it only as an intentional upgrade, followed by `systemctl daemon-reload`.
Fill `/etc/novelai/api.env` privately:
`NAI_PUBLIC_ORIGIN=https://www.firesoul.cn` (no path or trailing slash),
`NAI_SQLITE_PATH=/var/lib/novelai/novelai.sqlite3`, and credentials only for
enabled providers. Keep the file root-owned, mode `0600`. The app reads process
environment, not `.env.local`; never copy `.env.local` into a release or web
build. No credential belongs in Vite variables, tracked files, command-line
arguments or the static root. Treat environment and diagnostics as sensitive.
The unit creates `/var/lib/novelai` with `StateDirectory=novelai` and mode
`0700`; only `novelai` writes there. Keep backups and SQLite outside `/srv/www`.

## AI advice and translation configuration

Edit the NovelAI AI key privately with `sudoedit /etc/novelai/api.env`:

- `NAI_CODEX_API_KEY` enables advice and per-section translation. An absent key
  leaves these features unavailable; endpoint/model settings alone do not enable them.
- `NAI_CODEX_BASE_URL` optionally selects the HTTPS API base, including its API
  path such as `/v1` when required. It must be at most 2048 characters and contain
  a hostname, with no user information, query, fragment, backslash, whitespace
  or control characters. Explicit ports must be valid.
- `NAI_CODEX_MODEL` optionally selects a model identifier, at most 200 characters
  with no whitespace or control characters. Model availability depends on the
  selected provider; configuring a name does not verify it.

Leave the optional endpoint/model variables absent or empty for SDK defaults.
After editing, restart only when no generation jobs or style experiments are
active: `sudo systemctl restart novelai-api.service`. Readiness can be checked
with `curl --fail http://127.0.0.1:18080/api/health/ready`; this does not call an
AI provider or prove that credentials are valid. No frontend rebuild is needed.

Keep any configuration backup root-owned, mode `0600`; never print, paste or
pass keys as command arguments.

## Stage a release

Use a fresh, immutable release ID and a trusted, clean source checkout. Stage
only the API source and lockfiles so local env files and generated state cannot
enter a release. The staging operator needs write permission for the new
directory; the finished tree is root-owned, readable by `novelai`, and not
writable by the service. These commands assume `sudo`, `uv` and `npm` are on
the operator's `PATH`. Require HTTPS for npm and uv package sources; do not
use an HTTP registry, index, mirror, or an insecure-host override. Before
staging either release, review `apps/api/uv.lock` for HTTPS sources and run
this preflight from the checkout root. It rejects non-HTTPS tarball URLs in
both npm lockfiles and missing integrity hashes. The URL scheme change leaves
the pinned versions and integrity hashes unchanged; `npm ci` still verifies
downloaded archives against those hashes:

```sh
node <<'NODE'
const { execFileSync } = require('node:child_process');
const { readFileSync } = require('node:fs');

const registry = execFileSync('npm', ['config', 'get', 'registry'], { encoding: 'utf8' }).trim();
if (new URL(registry).protocol !== 'https:') throw new Error('npm registry must use HTTPS');

for (const path of ['apps/api/package-lock.json', 'apps/web/package-lock.json']) {
  const lock = JSON.parse(readFileSync(path, 'utf8'));
  for (const [name, entry] of Object.entries(lock.packages)) {
    if (!Object.hasOwn(entry, 'resolved')) continue;
    if (new URL(entry.resolved).protocol !== 'https:') {
      throw new Error(`${path}: ${name} has a non-HTTPS resolved URL`);
    }
    if (typeof entry.integrity !== 'string' || !entry.integrity) {
      throw new Error(`${path}: ${name} has no integrity hash`);
    }
  }
}
NODE
```

Then stage the release:

```sh
release_id=20260924T120000
api_release="/srv/novelai/releases/$release_id/apps/api"
sudo install -d -m 0755 -o "$(id -un)" -g "$(id -gn)" "$api_release"
install -m 0644 apps/api/{pyproject.toml,uv.lock,package.json,package-lock.json} "$api_release/"
cp -a apps/api/src "$api_release/"
(cd "$api_release" && uv sync --frozen --no-dev && npm ci --omit=dev)
"$api_release/.venv/bin/python" -c 'from novelai_api.codex_advice import _cli_path; print(_cli_path())'
sudo chmod -R a+rX "/srv/novelai/releases/$release_id"
sudo chown -R root:root "/srv/novelai/releases/$release_id"
```

Keep `apps/api/node_modules` beside `apps/api/src` in the same release:
`codex_advice._cli_path()` resolves the pinned native Codex binary from that
layout. Do not use a global npm install. The version probe makes no paid
request. Release directories must remain traversable by `novelai`. The
unit's `ExecStartPre` runs `novelai-admin migrate` before one Uvicorn worker
starts; API startup itself never creates the schema.

Build web from the same reviewed source revision. Vite reads `.env*` files in
its working directory and exposes `VITE_*` values to browser code. Stage only
the listed web inputs in a fresh temporary directory: this excludes every
`apps/web/.env*`, including the operator-owned `.env.local`. Run the build
with a clean process environment so no inherited secret can enter the bundle.
Vite needs dev dependencies for the build, so use `npm ci` there (the API
runtime install uses `--omit=dev`). Publish immutable hashed files **before**
switching `current`, so older open tabs can still load their assets:

```sh
web_stage="$(mktemp -d /var/tmp/novelai-web-build.XXXXXX)"
install -m 0644 apps/web/{package.json,package-lock.json,index.html,tsconfig.json,vite.config.ts} "$web_stage/"
cp -a apps/web/src "$web_stage/"
test -z "$(find "$web_stage" -name '.env*' -print -quit)"
(cd "$web_stage" && env -i PATH="$PATH" HOME="$web_stage" TMPDIR="$web_stage" npm ci && \
  env -i PATH="$PATH" HOME="$web_stage" TMPDIR="$web_stage" NAI_WEB_BASE_PATH=/novelai/ npm run build)
web_release="/srv/www/novelai/releases/$release_id"
sudo install -d -m 0755 -o "$(id -un)" -g "$(id -gn)" "$web_release"
cp -a "$web_stage/dist/." "$web_release/"
sudo chmod -R a+rX "$web_release"
sudo chown -R root:root "$web_release"
sudo install -d -m 0755 -o root -g root /srv/www/novelai/assets
sudo cp -an "$web_release/assets/." /srv/www/novelai/assets/
rm -r -- "$web_stage"
```

Inspect the published files and ensure Nginx can read the release and shared
asset directories. Never publish `apps/web` source, API code, env files,
SQLite, backups or generated images. Keep shared assets for at least the
one-year immutable cache lifetime and any longer open-tab/rollback window;
do not prune them during a release switch. If migrating an existing layout,
copy its still-referenced hashed assets into the shared directory first.

## Start and switch

Add `deploy/nginx-novelai.conf.example` inside the existing HTTPS server block
and check it with `sudo nginx -t` before `sudo systemctl reload nginx`.
`/novelai/` serves the current web release; `/novelai/assets/` serves shared
hashed assets; `/novelai/api/*` proxies to `127.0.0.1:18080/api/*` with the
query string preserved. Exact `/novelai/api` returns 404, and `/novelai`
redirects to `/novelai/`. Do not expose Uvicorn or `/var/lib/novelai` publicly.
`NAI_WEB_BASE_PATH=/novelai/` is required for same-origin API/image URLs.

Nginx preserves the browser `Origin`, replaces client-supplied forwarding IP
headers with `$remote_addr`, and sets the HTTPS forwarding scheme. Uvicorn
trusts forwarded headers only from `127.0.0.1`, because Nginx is its loopback
peer. A hostile process on the same host could also call that port and spoof
those headers; protect host-local access and service accounts. If Nginx is
behind a CDN, configure its trusted `real_ip` sources so login rate limits
see the client address. Proxy buffering, caching and storage are disabled for
transient image responses.

For first start, atomically set the API symlink, start the unit, check local
readiness, then atomically set the web symlink. The release ID must not be
reused; use a new temporary symlink name for each switch:

```sh
sudo ln -s "/srv/novelai/releases/$release_id" "/srv/novelai/.current-$release_id"
sudo mv -Tf "/srv/novelai/.current-$release_id" /srv/novelai/current
sudo systemctl enable --now novelai-api
curl --retry 10 --retry-delay 1 --retry-connrefused --fail http://127.0.0.1:18080/api/health/ready
sudo ln -s "$web_release" "/srv/www/novelai/.current-$release_id"
sudo mv -Tf "/srv/www/novelai/.current-$release_id" /srv/www/novelai/current
curl --fail https://www.firesoul.cn/novelai/api/health/ready
curl --fail https://www.firesoul.cn/novelai/
```

These health checks make no paid provider calls. Readiness verifies the schema
and writable SQLite. To issue a token, run `sudo -u novelai
env NAI_SQLITE_PATH=/var/lib/novelai/novelai.sqlite3
/srv/novelai/current/apps/api/.venv/bin/novelai-admin create --label alice`.
The token is shown once; distribute it privately. `novelai-admin list` and
`novelai-admin revoke TOKEN_ID` use the same environment and binary.

For a web-only change with an unchanged API contract, build a fresh web
release from the explicit, env-free inputs above. Publish its hashed assets
first, then atomically switch only `/srv/www/novelai/current` to the new web
release. Verify the public page, its referenced assets and API readiness;
retain the previous web release for rollback. Do not restart the API
or migrate SQLite for this case.

For an upgrade, stage both new releases and take a verified pre-upgrade
backup. Review API/web and schema compatibility first. During a maintenance
window, stop the service, atomically switch `/srv/novelai/current`, then
start it and verify readiness **before** switching the web symlink. A brief
API outage is expected; keep traffic closed if the schema change is not
backward compatible. `sudo systemctl stop novelai-api` waits up to 65 seconds
for graceful shutdown; then use `sudo systemctl start novelai-api`. One API
process is required by SQLite and generation admission ownership. Completed
disk images survive restart; older memory-only releases lose their
transient images. A restart leaves uncertain paid jobs for the user to review
in history; do not automatically retry them. Inspect failures with
`systemctl status novelai-api` and `journalctl -u novelai-api`.

## Expired build releases

`deploy/prune_releases.py` manages only immutable API releases under
`/srv/novelai/releases`, web releases under `/srv/www/novelai/releases`, and
hashed public files under `/srv/www/novelai/assets`. It never visits SQLite,
generated images, reference images, dataset exports, backups, local build
directories or dependency caches.

The fixed default policy protects each `current` target and the newest three
recognized releases in each release tree. The API process's actual working
directory is protected too, including the interval between changing `current`
and restarting the service. Other recognized release directories become
eligible only after 30 days; their age uses the later of the UTC release name
and directory mtime/ctime, so recently copied old versions get a new grace
period. Unknown entries and release symlinks are retained. Missing or unsafe
roots/current pointers, an unreadable API process state, and changing protected
pointers cause the command to refuse deletion.

Shared hashed assets are eligible only after 365 days since their latest
mtime/ctime, and only when absent from every retained web release's `assets`
inventory, including lazy-loaded chunks. An incomplete or ambiguous retained
inventory skips all shared-asset deletion. Keep a complete `assets` directory
inside every published web release. Unknown shared files and directories are
retained. This preserves the one-year immutable cache window; a web fallback
still requires its compatible API and does not restore the database.

Install the root-owned script independently of the prunable releases, preview
the complete plan, then enable the daily 05:00 timer (with up to 30 minutes of
random delay):

```sh
sudo install -d -m 0755 -o root -g root /usr/local/lib/novelai
sudo install -m 0644 -o root -g root deploy/prune_releases.py /usr/local/lib/novelai/prune_releases.py
sudo /usr/bin/python3 /usr/local/lib/novelai/prune_releases.py
sudo install -m 0644 -o root -g root deploy/novelai-release-cleanup.service /etc/systemd/system/novelai-release-cleanup.service
sudo install -m 0644 -o root -g root deploy/novelai-release-cleanup.timer /etc/systemd/system/novelai-release-cleanup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now novelai-release-cleanup.timer
systemctl list-timers novelai-release-cleanup.timer
```

Without `--apply` the command only prints a JSON plan. For a manual application
after reviewing it, run:

```sh
sudo /usr/bin/python3 /usr/local/lib/novelai/prune_releases.py --apply
```

It recomputes eligibility and protected pointers before each deletion. Inspect executions with
`journalctl -u novelai-release-cleanup.service`. Disable future automatic runs
with `sudo systemctl disable --now novelai-release-cleanup.timer`.

Cleanup holds an exclusive `/run/lock/novelai-release-cleanup.lock`. Release
publishers must hold the same lock from before creating a release directory
until API readiness and the web switch complete. Run a deployment script with:

```sh
sudo flock --exclusive /run/lock/novelai-release-cleanup.lock /path/to/publish-script
```

Do not stage a release in another shell while that script runs. The lock must
be root-owned, singly linked, and not group/other writable. The cleanup timer
neither restarts nor stops the API. Its sandbox
has write access only to the three build trees and its lock directory, and no
access to `/var/lib/novelai` or `/etc/novelai`.

The destructive behavior is covered with disposable synthetic trees only:

```sh
python3 -m unittest discover -s deploy/tests -v
systemd-analyze verify deploy/novelai-release-cleanup.service deploy/novelai-release-cleanup.timer
```

## Backup and restore

Monitor free space and inodes for `/var/lib/novelai`, the backup target and
logs. Reserve space for SQLite WAL growth and at least one full snapshot.
For an initial policy, keep encrypted off-host daily backups for 7 days and
weekly backups for 4 weeks; adjust to recovery and privacy requirements.
Active parameter history is not age-purged. A backup can retain deleted
prompts and token digests until retention expires, but has no image bytes.

Before a backup intended for an owner-scope restore drill, issue two dedicated
test tokens, retain their one-time plaintext values securely, and ensure each
account already has distinct saved parameter history from approved activity.
The DB stores only token hashes: a token issued after restore is a new owner
and cannot verify access to the earlier owners' history. Do not trigger a paid
generation solely for a deployment drill.

Never copy only a live SQLite file: WAL may hold uncheckpointed writes. The
admin backup command uses SQLite's online backup API, creates an exclusive
mode-`0600` destination, and verifies integrity. Use a new timestamped name
for each run, then move a private copy off-host:

```sh
backup_id=20260924T120000
sudo install -d -m 0700 -o novelai -g novelai /var/lib/novelai/backups
sudo -u novelai env NAI_SQLITE_PATH=/var/lib/novelai/novelai.sqlite3 \
  /srv/novelai/current/apps/api/.venv/bin/novelai-admin backup \
  "/var/lib/novelai/backups/$backup_id.sqlite3"
sudo install -d -m 0700 -o root -g root /private/backups
sudo test ! -e "/private/backups/$backup_id.sqlite3"
sudo install -m 0600 -o root -g root "/var/lib/novelai/backups/$backup_id.sqlite3" \
  "/private/backups/$backup_id.sqlite3"
sudo rm "/var/lib/novelai/backups/$backup_id.sqlite3"
```

Drill restoration on a **new, empty** private directory and an unused
loopback port (18081 below), not on the production file. Choose the API
release compatible with that snapshot; an old snapshot may require the old
API. The drill runs without provider keys and is never added to Nginx:

```sh
drill_id=20260924T130000
drill_dir="/var/lib/novelai-drill-$drill_id"
api_dir=/srv/novelai/current/apps/api
sudo test ! -e "$drill_dir"
sudo install -d -m 0700 -o novelai -g novelai "$drill_dir"
sudo install -m 0600 -o novelai -g novelai "/private/backups/$backup_id.sqlite3" "$drill_dir/novelai.sqlite3"
sudo -u novelai env NAI_SQLITE_PATH="$drill_dir/novelai.sqlite3" \
  "$api_dir/.venv/bin/novelai-admin" migrate
sudo systemd-run --unit="novelai-drill-$drill_id" --property=User=novelai \
  --property=Group=novelai --property="WorkingDirectory=$api_dir" \
  --property=PrivateTmp=yes --property=ProtectSystem=strict \
  --property=ProtectHome=yes --property="ReadWritePaths=$drill_dir" \
  --property=NoNewPrivileges=yes --property=UMask=0077 \
  --setenv="NAI_SQLITE_PATH=$drill_dir/novelai.sqlite3" \
  --setenv=NAI_PUBLIC_ORIGIN=https://www.firesoul.cn \
  "$api_dir/.venv/bin/uvicorn" novelai_api.app:app \
  --host 127.0.0.1 --port 18081 --workers 1
curl --retry 10 --retry-delay 1 --retry-connrefused --fail http://127.0.0.1:18081/api/health/ready
```

Use the pre-backup test tokens to log in through curl's loopback `localhost`
cookie exception for Secure cookies. Run this in a private interactive shell;
the token values go through stdin, not command arguments. Compare both
history responses with the known pre-backup records, then use one Alice job ID
to confirm Bob receives 404. No generation or paid provider call is needed:

```sh
drill_cookies="$(mktemp -d)"
read -rsp 'Alice test token: ' alice_token; printf '\n'
printf '{"token":"%s"}' "$alice_token" | curl --noproxy '*' --fail --silent --show-error \
  -H 'Content-Type: application/json' -H 'Origin: https://www.firesoul.cn' \
  --data-binary @- --cookie-jar "$drill_cookies/alice" http://localhost:18081/api/auth/session
unset alice_token
read -rsp 'Bob test token: ' bob_token; printf '\n'
printf '{"token":"%s"}' "$bob_token" | curl --noproxy '*' --fail --silent --show-error \
  -H 'Content-Type: application/json' -H 'Origin: https://www.firesoul.cn' \
  --data-binary @- --cookie-jar "$drill_cookies/bob" http://localhost:18081/api/auth/session
unset bob_token
curl --noproxy '*' --fail --silent --show-error --cookie "$drill_cookies/alice" \
  http://localhost:18081/api/generations
curl --noproxy '*' --fail --silent --show-error --cookie "$drill_cookies/bob" \
  http://localhost:18081/api/generations
alice_job_id=REPLACE_WITH_AN_ALICE_HISTORY_ID
curl --noproxy '*' --silent --show-error --output /dev/null --write-out '%{http_code}\n' \
  --cookie "$drill_cookies/bob" "http://localhost:18081/api/generations/$alice_job_id"
rm -r -- "$drill_cookies"
```

Do not log token text or send test requests through public Nginx. For a
disposable drill, stop the transient unit, confirm port 18081 is no longer
listening, then remove only that drill directory:

```sh
sudo systemctl stop "novelai-drill-$drill_id.service"
sudo ss -ltn '( sport = :18081 )'
sudo rm -r -- "$drill_dir"
```

Do not reuse a directory containing SQLite WAL/SHM files.

For a real restore, accept the backup's recovery point or stop writes and
take a fresh snapshot first. While the API is stopped, copy the verified
snapshot into a **new** mode-`0700` directory under `/var/lib`, owned by
`novelai`, with only `novelai.sqlite3` mode `0600`. Move the entire old
`/var/lib/novelai` directory aside, then move the fresh directory to
`/var/lib/novelai` on the same filesystem. Never overwrite a live DB or
carry old `-wal`/`-shm` files into the restored directory. Select the
compatible API release before restarting; its migration runs before
readiness. Verify owner-scoped history and sessions before reopening traffic.
Keep the old state directory, API release, web release and pre-upgrade backup
for a bounded rollback window. Rollback by switching the API and web
symlinks to a compatible pair while the service is stopped, then restart and
verify. An API-only rollback is valid only if intervening DB migrations and
saved parameter formats are backward compatible; otherwise restore its matching pre-upgrade snapshot
into a fresh state directory and accept loss of newer parameter writes. Do
not merge SQLite directories. SQLite snapshots contain no image bytes. To
restore images too, retain/restore their separate private generation-images
directory with its original modes and manifests; missing or expired image
files cannot be recovered from the parameter database.

For native-character prompt releases, deploy the new API before the new web
assets. A style-only generation can save an empty `positive_prompt` with
nonempty `style_prompt`; the pre-feature API rejects that saved input while
reading history even though SQLite remains version 2. Prefer a forward fix
or retain the new API if reverting only the frontend. Keep generation
unavailable while the older frontend cannot preserve style/character fields.
Before downgrading the API, verify all saved requests against its old model,
or deliberately restore a compatible snapshot with the recovery-point tradeoff
above. See `../.trellis/spec/backend/native-character-contract.md`.

Draggable character positions also require an API-first paired release. The
previous native API ignores x/y and hardcodes all characters to center. The
coordinate API defaults omitted axes to 0.5 and validates explicit finite
numbers within 0.1–0.9, using existing settings_json without a migration.
Verify the running OpenAPI coordinate fields before publishing the web. If
reverting the web afterwards, retain this API so already-open pages keep
their positions. Take the verified private online backup and check for active
jobs before the restart; images from older memory-only releases are lost. No provider
configuration change or paid generation is needed to deploy this addition.


## Private image retention until explicit deletion

New successful results are stored beside SQLite in generation-images/, under
service ownership, directories 0700/files 0600. Completed images no longer
expire automatically. Existing seven-day manifests remain readable without
rewriting files; new manifests and API result expiry use null. Startup,
periodic and admission cleanup remove only abandoned managed temporary and
reservation artifacts; parameter/experiment metadata lasts until deleted.
Existing authenticated API image routes serve these bytes; never add an Nginx
alias for this directory. Browser history can reopen ordinary images or saved
experiment comparisons without submitting a paid request.

The default store has no fixed size budget; it refuses new work when free disk
would drop below 3 GiB. Pending
accepted jobs reserve their maximum bounded image output before provider work.
Full/unwritable storage refuses new generation safely; it does not evict
saved results. Monitor filesystem space/inodes and plan capacity
for image storage, logs, SQLite/WAL, backups and release directories together.

Database.backup remains SQLite-only. It does not back up generation-images/.
A separate private image backup is needed for host/disk recovery; retain the
stored manifests without imposing the former expiry policy on restored images.
Do not expose, print or include images in source/control or public releases.
Provider-free restore drills use a separate state/image root, never the live
store. Keep generation-images/ unchanged during API/web release switches.

Deploy API first, verify its exact OpenAPI/private store/readiness, then web.
The combined background-experiment release needs migration3; no provider
configuration or paid probe is needed. After verified private online backup
and zero active jobs/runs, stop API, migrate with the staged service-user CLI,
verify schema3/integrity and preserved auth/history counts, then start and
verify the new API before web. Keep the new API during web fallback: old APIs
are incompatible with schema3 and cannot serve these saved files. Never restore
the live DB as rollout recovery. Images lost before this release cannot be
reconstructed without another generation.

## Durable background experiments

Explicit Start creates one persisted compact plan. One server scheduler uses
the existing single-worker paid executor; each failed group is recorded and
followed by the next distinct combination. It never automatically retries an
uncertain/failed group. Stop persists the boundary; the current accepted group
may finish. Closing/reloading/logging out only detaches observation; reentry
reads the same active run. Restart reconciles old interrupted jobs once and
continues at the next ordinal with the original seed/settings.

SQLite snapshots include active definitions/cursors. For a disposable recovery
drill, disable copied active runs before starting any application lifespan,
keep all image/advice providers unconfigured and use a separate state/image
root. Do not let a backup clone resume work against live paid credentials.
Private image files require their own backup and remain until explicit deletion.

## Character reference images (schema 6)

Character dataset runs keep owner-uploaded and history-picked reference
images under `/var/lib/novelai/reference-images/<user>/<id>` (directories
0700, files 0600, service-owned), with metadata in SQLite. They have no
seven-day expiry: they stay until the owner deletes them (max 20 images /
128 MiB per owner). `novelai-admin backup` copies only SQLite, so back up this
directory privately alongside `generation-images/` if references must
survive disk loss; a restored database without its files makes the affected
run groups fail with `reference_unavailable` instead of using other bytes.
Never expose this directory through Nginx.

This release migrates schema 5 → 6 at `ExecStartPre`. Take the verified
private online backup and confirm no active jobs/runs before the restart;
deploy the API before the web release. Rolling the API back below schema 6
requires restoring the pre-upgrade backup. Trait advice sends the selected
reference images to the configured advice provider only on an explicit click.

## GPT image character mode

Optional. Add `NAI_GPT_IMAGE_API_KEY` (and, only if different from the
advice relay, `NAI_GPT_IMAGE_BASE_URL` / `NAI_GPT_IMAGE_MODEL`) privately with
`sudoedit /etc/novelai/api.env`, then restart when idle. Without the key the
web hides the mode and dataset-run creation returns 503. Reference images and
prompts are sent to that relay only for runs the owner starts; each item is a
paid call of roughly 1–2 minutes.

## Gemini image mode and lane (schema 30)

Optional. Gemini image generation goes through the operator's relay (nginx
`/gemini/` on the Tokyo host, which holds the Google API key). Put
`NAI_GEMINI_RELAY_URL` (e.g. `https://<relay host>/gemini`) and
`NAI_GEMINI_RELAY_TOKEN` privately in `/etc/novelai/gemini-relay.env`
(root 0600; the unit loads it with `EnvironmentFile=-`, so it may be absent).
Optional `NAI_GEMINI_IMAGE_MODEL` (default `gemini-3.1-flash-image`) and
`NAI_GEMINI_IMAGE_CONCURRENCY` (default 4, 1..16). Without URL and token the
web disables the Gemini options and Gemini creation returns 503
`gemini_image_unavailable`. Each Gemini image is one paid call (~10 s).

This release migrates schema 29 → 30 at `ExecStartPre`: it rebuilds
`style_experiment_runs` so `lane` accepts `gemini` (all columns, rowids, the
queue index and every `style_experiment_inflight` row are preserved). Take the
verified private online backup and confirm no active jobs/runs before the
restart; deploy the API before the web release. Install the updated unit file
(`systemctl daemon-reload`) before restarting. Rolling the API back below
schema 30 requires restoring the pre-upgrade backup.

## Review discard marks (schema 7)

This release migrates schema 6 → 7 at `ExecStartPre` (adds the
`discarded_images` table only). Take the verified private online backup and
confirm no active jobs/runs before the restart; deploy the API before the web
release. Rolling the API back below schema 7 requires restoring the
pre-upgrade backup.

## Training-set names (schema 8)

This release migrates schema 7 → 8 at `ExecStartPre` (adds the
`experiment_names` table only) and removes the fixed 2 GiB image budget: new
work is refused only when free disk would drop below 3 GiB. Take the verified
private online backup and confirm no active jobs/runs before the restart;
deploy the API before the web release. Rolling the API back below schema 8
requires restoring the pre-upgrade backup.

## Run queue and provider lanes (schema 9)

This release migrates schema 8 → 9 at `ExecStartPre`: it adds
`style_experiment_runs.lane` (back-filled `gpt` for GPT image character runs),
drops the one-active-run-per-owner unique index and adds a queue index. Owners
may then queue up to 10 runs; NovelAI and GPT image work run on separate
single-worker executors. Take the verified private online backup and confirm
no active jobs/runs before the restart (a restart marks an in-flight group
`outcome_unknown`; the run then continues with its next group). Deploy the API
before the web release — the new web reads `GET /api/style-experiment-runs/queue`.
Rolling the API back below schema 9 requires restoring the pre-upgrade backup,
because older code cannot hold several unfinished runs per owner.

## Concurrent GPT image groups (schema 10)

This release migrates schema 9 → 10 at `ExecStartPre`: it adds
`style_experiment_inflight` and moves any current group of an unfinished run
into it. A GPT image run now keeps up to `NAI_GPT_IMAGE_CONCURRENCY` groups in
flight (default 8, allowed 1..16; set privately in `/etc/novelai/api.env`).
NovelAI work stays one call at a time. Take the verified private online backup
and confirm no active jobs/runs before the restart. Deploy the API before the
web release (the web shows `in_flight_count` when present and ignores its
absence). Rolling the API back below schema 10 requires restoring the
pre-upgrade backup.

## Adjustable GPT concurrency (schema 11)

This release migrates schema 10 → 11 at `ExecStartPre` (adds the nullable
`style_experiment_runs.parallelism` column only). Owners choose a GPT run's
concurrency in the web and may change it while it runs; the server never
exceeds `NAI_GPT_IMAGE_CONCURRENCY`. Same backup / idle-restart / API-before-web
rules as above; rolling back below schema 11 requires the pre-upgrade backup.

## Consistent four-view character preparation (schema17)

Publish this API before its matching Web bundle. The pre-start migration extends
workflow revision views to explicit left/right while retaining all legacy side
revisions, immutable jobs and histories. Existing three-view workflows remain
legacy mode until explicitly upgraded. New four-view workflows require a
confirmed front and unified design notes before dependent views are submitted.
Back up privately and preserve the existing idle/configuration/count/media
checks. After schema17 startup has been attempted, retain the compatible API
and fix forward; do not automatically downgrade API or restore the database.
