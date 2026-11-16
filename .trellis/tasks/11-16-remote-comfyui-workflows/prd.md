# Remote ComfyUI Workflow Generation

## Goal

Let the operator run locally-kept ComfyUI workflows on rented GPU servers from
anywhere, with this server acting as the single source of truth ("brain") and
each rented GPU server acting as a disposable compute worker. Results are
downloaded to this server's private storage and browsed on a dedicated page of
this project's web UI.

## Background and Confirmed Decisions (2026-11-16)

- This server has no GPU; all ComfyUI execution happens on rented servers.
  True split execution (local nodes + remote GPU nodes) was discussed and
  rejected: model weights and intermediate tensors must live on the GPU host,
  and upload bandwidth to rented hosts is only ~0.5–1 MB/s.
- Connection: **SSH tunnel**. ComfyUI on the remote stays bound to
  `127.0.0.1`; it is never exposed publicly.
- Server management: **in the web UI** (add/remove/test/provision), stored in
  this project.
- Auth: existing key `~/.ssh/gpushare_ed25519` is already authorized on rented
  hosts; no password bootstrap. API-format workflows only; one in-flight image
  item per server; milestone split M0–M6 accepted (2026-11-16).
- Default model: **NoobAI-XL eps v1.1** (operator's LoRAs are trained on it);
  NoobAI-XL V-pred 1.0 is an optional second preset.
- New rented servers are typically **empty except Python/CUDA basics**. The
  project must detect what exists and install what is missing: ComfyUI itself,
  custom nodes, model files, and anything the workflows need.
- Model: **NoobAI (SDXL-based)**. It is not present on this server. Large
  models must be downloaded by the remote server itself, not uploaded from here.
- Workflows are authored locally and kept in this project; they must not need
  manual copying to each new server.
- Prompts must be **editable in the web page** before each run.
- Display: a **separate, dedicated page** (not mixed into NovelAI results or
  datasets).

## Requirements

- R1 Servers: add a server with host, port, user and a selected imported
  private key (no password). Test connectivity, show host-key fingerprint for
  confirmation, GPU name/VRAM, disk free, Python/CUDA availability, and
  ComfyUI status. Remove a server. Server list survives restart.
- R2 Credentials: the operator adds this host's existing public key to rented
  servers themselves. The private key is imported once by an admin command
  into the API's private state (the service runs as `novelai` with
  `ProtectHome=yes` and cannot read `/home/ubuntu/.ssh`). No passwords are
  accepted or stored. Keys and host pins are never returned to the browser
  and never logged.
- R3 Environment profiles: a named, editable list of what a server needs —
  ComfyUI version, custom nodes (git URL + optional pinned commit), model files
  (download URL, target folder, file name, optional SHA-256), and optional
  small local files (e.g. own LoRAs) to upload. A NoobAI preset is offered.
- R4 Provisioning: one action detects the remote state, then installs only
  what is missing (ComfyUI, Python env, custom nodes, models), and starts
  ComfyUI in the background on remote loopback. Progress and a sanitized log
  are visible live in the page. Re-running is idempotent and resumes partial
  downloads. A configurable package/model mirror is supported (rented hosts
  are in mainland China).
- R5 Workflows: upload ComfyUI **API-format** JSON as a named template stored
  here. The project auto-detects common editable inputs (positive/negative
  prompt, seed, steps, CFG, sampler, width/height, batch size, checkpoint/LoRA
  names) and the operator can adjust which node inputs are exposed. Templates
  are revisioned; runs freeze the revision used. A UI-format (non-API) upload
  is rejected with a clear hint.
- R6 Runs: on the dedicated page, pick a server and a workflow, edit prompts
  and other exposed parameters, choose a count, and submit. Runs execute on
  the server in the background independent of the browser, with queue,
  progress, stop and failure continuation. Before submitting, the project
  checks the workflow's required models/nodes exist on that server and offers
  provisioning if not.
- R7 Results: output images are downloaded over the tunnel into this server's
  private storage, shown in a grid with thumbnails and a full viewer with the
  frozen parameters, and can be downloaded or deleted. Results remain after the
  rented server is gone.
- R8 Resilience: restarting this API never resubmits a run item that may
  already have executed; it reconnects and collects its outputs if the remote
  still has them, otherwise marks it `outcome_unknown`. A server that
  disappears (rental ended) makes its runs fail cleanly, without affecting
  saved results.
- R9 Privacy and safety: all routes are authenticated, owner-scoped and
  Origin-checked. No remote shell input is built from unescaped user text.
  Verification uses fake SSH/fake ComfyUI and synthetic fixtures only; no real
  database content or generated images are inspected.

## Out of Scope (v1)

- Converting UI-format workflows to API format.
- Editing workflow graphs in this project (use ComfyUI itself for that).
- Renting/starting/stopping the rented machine via the provider's API.
- Distributing one run across several servers in parallel (one run = one
  server; several runs may target different servers).
- Mixing ComfyUI results into NovelAI history or LoRA datasets.

## Acceptance Criteria

- AC1 (R1, R2): After one admin key import, adding a server with that key
  connects without a password; key material is absent from the DB, API
  responses and logs; a changed host key is refused until explicitly reset.
- AC2 (R3, R4): Against an empty (fake) server, provisioning installs
  ComfyUI, the profile's nodes and models and reports ComfyUI ready; running it
  again changes nothing; an interrupted model download resumes.
- AC3 (R5): An API-format workflow uploads and exposes detected prompt/seed/
  size fields; a UI-format file is rejected with a hint; editing bindings
  creates a new revision while old runs keep their frozen revision.
- AC4 (R6, R7): Submitting N images with an edited prompt produces N retained
  images visible in the page grid after closing and reopening the browser,
  with exact parameters shown.
- AC5 (R8): API restart during a running item does not resubmit it; outputs
  are collected if available, otherwise `outcome_unknown`.
- AC6 (R9): Synthetic tests cover owner isolation, Origin checks, shell
  quoting, credential non-disclosure, migration/backup, and fake-remote
  lifecycle. Real-server verification is a separate operator-attended step.
