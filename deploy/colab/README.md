# Fixed `nai2` drawing bridge

These artifacts are for a separately authorized idle installation. The web
release does not install them. Leave `NAI_COMFY_COLAB_OWNER_ID` unset until the
host and consent policy have been approved. No default OAuth client, callback
or scope is trusted. The installed CLI source does not establish the actual
Drive challenge shape, and synthetic tests do not validate Google's live flow.

## Prerequisites

1. Wait for no rental, acquisition, pending consent, external controller,
   bridge, provisioning, rendering or training work. Preserve the existing
   private installation for rollback. Never restart or replace a running
   bridge as part of these steps.
2. Verify that `novelai-colab-bridge@nai2.service` runs as `novelai`, invokes
   `/var/lib/novelai/colab-bridge/bridge.sh nai2` and has the existing pinned
   host and login keys, `export_keys.py`, `proxy.py` and `nai2-monitor.py`.
   The new scripts support **only** `nai2`. If any other instance shares
   `bridge.sh` or `remote-setup.sh`, isolate its original entry points before
   installation or stop the rollout. Keep the existing `nai2.port` at `2302`
   and the fixed path unit documented in the parent deployment guide.
3. From the same reviewed revision as the API, install `bridge.sh` (0750),
   `remote-setup.sh` and `mount-drive.py` (0640) as regular files owned by
   `root:novelai` in `/var/lib/novelai/colab-bridge/`. Keep that directory
   private. Do not use symlinks, extra hard links or local script edits.
   The API verifies the SHA-256 of all three artifacts before acquisition.
   After a reviewed change, update the corresponding `_STAGED` pins in
   `colab_host.py` and rerun the synthetic tests before release.
4. Retain the website's existing CLI virtual environment, keyring and proxy.
   Do not transfer rclone, its configuration, manifests or model files to the
   GPU. The bootstrap uses the authenticated Colab proxy to reach its ephemeral
   SSH endpoint. The website connects only to `root@127.0.0.1:2302` with the
   pinned host key. ComfyUI installation is a separate explicit action.

## Optional strict consent policy

By default, Drive authorization validates that the returned consent link is an
HTTPS `accounts.google.com` OAuth URL whose `redirect_uri` / `continue` targets
remain on `https://*.google.com`, without requiring a pre-installed policy file.

If you additionally want exact `client_id` / `redirect_uri` pinning, install
`/etc/novelai-colab/drive-consent.json` as `root:novelai` mode `0640`
under a dedicated `root:novelai` mode `0750` directory. Do not change the
permissions of `/etc/novelai`. The policy is a single ASCII JSON object of at
most 2048 bytes with exactly these four string keys and no duplicates:

| Key | One exact independently approved value |
| --- | --- |
| `auth_path` | `/o/oauth2/v2/auth` or `/o/oauth2/auth` on `https://accounts.google.com` |
| `client_id` | Full numeric-prefix Google OAuth application ID ending in `.apps.googleusercontent.com` |
| `redirect_uri` | HTTPS on exactly `colab.research.google.com`, with a nonempty fixed path of alphanumeric, underscore or hyphen segments; no port, query or fragment |
| `scope` | `https://www.googleapis.com/auth/drive` or `https://www.googleapis.com/auth/drive.file` |

Never include credentials, state, codes or consent URLs in this file. The
challenge must match all four fields, use `response_type=code`, and contain
one opaque `state` value (1 to 2048 ASCII letters, digits, `_`, `~` or `-`).
No additional or duplicate query parameters are allowed. A different provider
shape requires an explicit contract and security review, not a looser matcher.

## Verification and rollback

`controller_ready()` checks the policy, fixed path trigger, port, script hashes
and the helper's isolated `--check` before allowing acquisition. That check
verifies the reviewed CLI Python 3.12 source hashes and local proxy shape;
it does not execute a CLI command, check credentials or contact Google. Review
any CLI upgrade before changing `_SOURCES` in the helper and its API hash.
Keep the CLI installation trusted and do not upgrade it during a request.

The helper bypasses CLI startup logging, disables history persistence, local
credential writes and browser launch, and exchanges at most one challenge over
private pipes. Do not run it manually or capture its output. An authorized
live check must verify personal consent and the actual native mount, including
the readable `MyDrive/nai-colab/loras` directory. A successful child exit or
HTTP status alone cannot establish drawing readiness.

For rollback, disable new requests, invalidate pending consent and wait for
idle before removing the owner setting or reverting the matched host artifacts
and API. Never release a rental, change credentials, or stop a live bridge as
a rollback shortcut.
