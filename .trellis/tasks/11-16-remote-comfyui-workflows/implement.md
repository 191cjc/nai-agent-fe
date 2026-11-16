# Implementation Plan

Each milestone ends with offline pytest + Ruff + lock check (backend) and
`npm run lint && npm run build` (web) in a private `/var/tmp` dir, then review.

## M0 Research (before code)
- [x] Confirm exact NoobAI HF repo/file names/sizes (eps v1.1 default, v-pred 1.0 optional) and a
      minimal reference API-format workflow for the preset.
- [x] Confirm asyncssh version compatible with Python 3.14 and uv lock mirror.
- [x] Check systemd unit hardening allows outbound SSH.

## M1 Connection layer (done 2026-11-16; 1408 tests, ruff, lock ok)
- [x] Add `asyncssh` dependency, update `uv.lock`.
- [x] `comfy/ssh.py`, `comfy/keys.py` (named keys, not credentials) with `RemoteConnector` protocol.
- [x] Migration 0021 (servers table so far; later tables appended before release), `SCHEMA_VERSION` 21.
- [x] Explicit backup test covering comfy tables (added in M4).
- [x] `novelai-admin comfy-import-key`; server CRUD + probe + host-key pin/reset routes.
- [x] Tests with fake connector: no secret persisted/logged, host-key change
      refused, owner/Origin checks, shell quoting.

## M2 Profiles and provisioning (done 2026-11-16; 1414 tests, ruff, lock ok)
- [x] Profile store/validation + NoobAI preset.
- [x] Provision state machine, idempotent remote scripts, resumable verified
      downloads, start/stop ComfyUI, live log route.
- [x] Fake-remote tests: empty server → ready; rerun no-op; interrupted
      download resumes; failure step reported.

- [ ] Deferred: upload small local files (own LoRAs) from browser -> private
      store -> SFTP during provisioning (R3). Planned after M4.
- Note: provisioning stop cancels the SSH channel; a remote curl may keep running
  until SIGHUP; the next run resumes the .part file either way.

## M3 Templates (done 2026-11-16)
- [x] API-format validation, UI-format rejection, binding auto-detect,
      requirements extraction, immutable revisions.
- [x] Golden tests with synthetic workflow JSON fixtures.

## M4 Runs and results (done 2026-11-16; 1425 tests, ruff, lock ok)
- [x] Run/items store, per-server scheduler, render/submit/poll/download,
      stop/interrupt, lane pause, restart recovery (no resubmit).
- [x] Private comfy image store + thumbnails + delete.
- [x] Fake ComfyUI HTTP tests incl. restart windows and capacity refusal.
- [x] OpenAPI snapshot regenerate and review.

Notes from M4:
- All comfy API models carry a `Comfy` prefix: a plain `RunCreate` collided with the
  style-experiment schema and silently renamed it in OpenAPI.
- Thumbnails reuse `ThumbnailCache`/`render_thumbnail` (<= 2048x2048 source pixels);
  larger outputs (e.g. 4x upscales) show no preview but open in full.
- `/prompt` is sent with our own `prompt_id`; an engine that ignores it is adopted from
  the response, but such an item cannot be recovered after a crash before the reply.

## M5 Frontend page (done 2026-11-16; eslint, tsc, isolated vite build ok)
- [x] `api.ts` types, `comfy-store.ts`, lazy `ComfyWorkspace.tsx` with five
      tabs, rail entry, styles.
- [x] Lint/build, source review of async lifecycle (logout/close/late responses).

## M6 Finish
- [x] New spec `.trellis/spec/backend/remote-comfyui-contract.md`, index
      updates, deployment notes.
- [x] `deploy/redeploy.py`: live schema 3..21 and comfy busy-work counts (42 deploy tests ok).
- [ ] Not done: browser walkthrough of the page (no browser in this session).
- [ ] Operator-attended real-server check (separate gate): add a rented
      server, provision NoobAI, run one image.

Rollback points: after M1–M4 each milestone is additive and can ship hidden
(no UI) behind the absent page; M5 is web-only.
