# One-command redeployment

## Goal

Let an operator redeploy the existing single-server application with one command, with clear progress and failure results instead of repeating manual release instructions.

## Background

- The user requested a simpler deployment flow, preferably a single redeployment script, and approved task creation and planning.
- The existing host uses systemd, loopback Uvicorn and Nginx; API and Web have separate immutable releases and current links (`deploy/README.md:13`, `deploy/README.md:71`, `deploy/README.md:163`).
- The API owns private SQLite state and retained media independently of release directories. The current schema is 16 (`apps/api/src/novelai_api/db.py:14`).
- The working tree contains a separate test-suite planning task; this task must preserve unrelated changes.

## Requirements

### R1: A predictable entry point

Provide `./deploy/redeploy.sh` for full redeployment on an already configured host, `--check` for read-only prerequisite checks, and `--web-only` for a compatible frontend-only release. Default source is the current committed HEAD, with an optional explicit committed ref. Deploy API and Web from the same immutable source snapshot, excluding local environment and runtime files. Do not implicitly pull Git changes, commit files, or deploy uncommitted application changes. Unrelated task/journal changes do not block redeployment.

### R2: Preserve live data and configuration

Preserve the operator-owned environment file, systemd/Nginx configuration, SQLite, generation/reference directories, saved recipes and authentication. A full deployment makes a private verified SQLite backup before migration. A SQLite backup is not a media backup. Neither successful deployment nor failure deletes private application data or restores an older database.

### R3: Minimize disruption

Build and install dependencies before stopping the old API. Refuse a full deployment when nonterminal generations, durable runs or character workflow operations exist, reporting only aggregate counts. Perform the final status check immediately before a graceful stop. Require an idle maintenance window without new submissions; this is a brief restart deployment, not a zero-downtime guarantee. Do not stop/recreate runs, retry paid work or force-kill workers. A frontend-only release does not stop or migrate the API (`deploy/README.md:204`).

### R4: Activate and verify in a safe order

Serialize publication with release cleanup using the existing shared lock (`.trellis/spec/backend/deployment-contract.md:182`). Use unique release IDs, preserve old shared hashed assets, verify the new API before switching Web, and report the source commit, release identifiers, backup path and verification result. Verify health, committed OpenAPI, public static routing and unauthenticated access boundaries without paid/provider calls.

### R5: Explain failures

A failed prerequisite check, dependency installation or build leaves current links and the running API unchanged. Once new API startup has been attempted, retain that API release pointer for diagnosis/forward repair instead of automatically starting old code. A Web fallback may restore its previous pointer while retaining the new API and shared assets. Errors must identify the failed phase and useful recovery steps without dumping environment values, application logs or private response bodies.

### R6: Verify without private content

Follow AGENTS.md: inspect real state only through permitted metadata, never actual stored prompts, payloads, auth records, captions or images. Implementation validation uses synthetic fixtures and mocked system commands/providers only. Create private test/build scratch directories under `/var/tmp`, set TMPDIR and remove scratch after use. Do not weaken storage reserves.

## Acceptance Criteria

- AC1 / R1: An operator can copy one documented full-redeployment command on the initialized host; help explains check, Web-only, source revision and privilege behavior.
- AC2 / R1, R2: A source snapshot includes only allowed committed build/runtime inputs; dirty relevant source is rejected, ignored local env files never enter a release or frontend bundle, and unrelated workspace changes remain untouched.
- AC3 / R2, R3, R5: Build/install/backup failure or detected active work exits nonzero before switching a live release; no force-kill, paid retry, state reset or automatic database restore is performed.
- AC4 / R2, R4: A successful full release records a private verified pre-migration backup, starts the staged API through systemd and verifies it before activating Web.
- AC5 / R3, R4: Web-only activation leaves API service, API link and SQLite untouched, publishes immutable assets before changing the Web link and requires compatibility with the running API.
- AC6 / R4, R5: A competing cleanup/deployment cannot overlap publication; failure after new API startup does not roll its pointer back; post-activation Web failure follows the documented Web-only recovery rule.
- AC7 / R6: Synthetic tests cover failure ordering and privacy boundaries; no live restart, live database inspection or paid request is required to validate the implementation.

## Out of Scope

- First-time OS/dependency installation, account creation, credential entry or automatic rewriting of existing systemd/Nginx/TLS configuration.
- Docker, remote SSH deployment, CI/CD, automatic Git pulls, zero-downtime architecture or automatic API/database downgrade.
- Deleting releases as part of redeployment; existing cleanup remains separate.
- Full media/off-host backup automation, real dataset inspection or a production redeployment in this task.

## Review Status

Requirements were consolidated against repository evidence and the user approved implementation with “开始新增”. Delivery and independent verification are complete: 40 synthetic tests, Ruff, Bash syntax/help and the isolated committed-source Web build passed. The user approved the scoped commit batch with “提交”; work commit `2ec594e` contains the five deployment files. Production deployment remains outside scope.
