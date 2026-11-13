# Character LoRA Workflow Implementation Plan

Status: implementation approved on 2026-11-13; task started on
`feat/character-lora-workflow` from baseline `61845df`.

## Delivery Shape and Ownership

Keep one integrated task: all three stages share the saved workflow, reference
provenance and launch snapshot. Stage-specific checks below provide checkpoints;
they do not represent independently approved product tasks.

Use the project's Trellis implement/check sub-agents in Phase 2. Every dispatch
starts with `Active task: .trellis/tasks/11-13-character-lora-workflow`. Load the
channel skill before live multi-agent work. The main session owns coordination,
product decisions, final specs and integration review. Tell every worker it
shares the workspace and must preserve other agents' and the user's changes.

- Backend ownership: new workflow/reference-source modules, migration, generation
  and scheduler integration, API routes/OpenAPI, backend tests.
- Frontend ownership, after the backend contract is stable: workflow component
  and store, API types/client, focused App/character-panel integration and CSS.
- Review ownership: Trellis check agent reviews the complete change against the
  PRD/design, fixes in-scope defects and runs the required checks. Avoid simultaneous
  mutation of shared API/contracts files by multiple workers.

Concurrent workspace changes observed during implementation: `RecipeEditor.tsx`
tag editing and the matching `.recipe-tag` CSS are outside this task and must
be preserved/excluded from its commit. Frontend implementer confirmed these
were not its edits. `apps/api/src/novelai_api/recipe_templates.py` also appeared
as concurrent unrelated work; the checker confirmed it did not edit that file.
Recheck any other unrecognized hunks before staging.

## Before Dispatch

- [x] Verify latest user approval covers `prd.md` and `design.md`; no blocking
  product questions remain.
- [x] Validate both context manifests and all referenced files.
- [x] Recheck git status and schema number. Source research observed schema 15;
  choose the next migration without overwriting another session's work.
- [x] Record existing concurrent changes; preserve them throughout.
- [x] Run `task.py start` only after approval, then load Phase 2 context and
  relevant before-dev instructions. No product edits in planning.

## 1. Persistence and Reference Contract

- [x] Add typed workflow/draft/revision/advice/launch models with existing item,
  style, source-image and provider-setting bounds; owner-scope every lookup.
- [x] Add the additive migration, readiness checks and synthetic upgrade tests.
- [x] Implement optimistic draft saves, operation-id comparison, paginated
  histories and complete restore of current selections/settings.
- [x] Implement typed library/workflow pinned reference origins and one shared
  resolver; omit default origins from legacy serialized definitions.
- [x] Retain historical preparation bytes in existing job results, not in
  quota-consuming duplicate library entries. Preserve bounded storage admission.
- [x] Protect workflow dependencies in generic reference/job deletion and purge
  paths; do not add an unrequested workflow deletion mechanism.

Checkpoint: synthetic save/restore, origin/digest ownership and migration tests
pass; legacy frozen-definition comparisons remain unchanged.

## 2. Durable Three-View Preparation

- [x] Add the server-owned preparation purpose and reject it from ordinary
  generation, standalone dataset and style-run creation inputs.
- [x] Add the original-style-preserving per-view prompt builder and correction
  inputs; reuse the GPT adapter's transport, caps, capture and safe errors.
- [x] Atomically accept one or three revision operations and admit them through
  the existing GPT executor with transactional job-link claims.
- [x] Bound pending scans and one unfinished revision per workflow/view; reuse
  storage/capacity/lane-health handling, including cancellation release.
- [x] Reconcile successful metadata and interrupted/uncertain claims without
  replaying paid work. Retain sibling successes and selectable older versions.
- [x] Exclude preparation from manual entry restore; history opens its workflow
  and cannot import neutral GPT settings into ordinary NovelAI generation.
- [x] Add authenticated image/thumbnail routes and dependency-aware cache checks.

Checkpoint: fake provider captures the correct per-view/source-style instructions;
single-view edits, same-id retry, restart and missing media behave as designed.

## 3. Saved Advice and Atomic Dataset Pair

- [x] Add persisted explicit workflow advice operations using the current
  image-capable runner and bilingual validator; general advice stays stateless.
- [x] Keep old advice in history and reject stale apply requests; retain manual
  text after reference changes and support explicit review acknowledgement.
- [x] Refactor run creation into a transaction-aware primitive while preserving
  standalone idempotency, reference rechecks, names, seeds and queue limits.
- [x] Validate both saved dataset definitions and provider availability; atomically
  create both run rows plus a launch snapshot, or create none.
- [x] Reconcile launch retries by original operation identity/version, including
  lost responses, later draft edits and deleted completed branches.
- [x] Add truthful capability flags and reviewed OpenAPI changes.

Checkpoint: synthetic boundary tests prove there is never a half-accepted pair,
no duplicate run after retry and no changed frozen definition after later edits.

## 4. Frontend Workflow and Shared Components

- [x] Implement a dedicated MobX workflow store with save serialization, expected
  versions, operation reconciliation, bounded polling and session epochs.
- [x] Add the lazy full-workspace dialog, named saved list, step navigation,
  three independent view cards and version selection/correction controls.
- [x] Reuse reference upload/history selection, thumbnail/enlargement and
  bilingual trait presentation with safe stale-result handling.
- [x] Reuse content pickers and style factories; persist separate GPT/Precise
  selections, parameters and pools. Defaults remain four styles and 64/86 items.
- [x] Add paired-launch counts/availability, two run progress sections and
  existing Stop/review/export integration. Await saved drafts before paid actions.
- [x] Integrate AppStore cleanup and safe image-path prefixes for both web bases;
  preserve the ordinary canvas/draft and standalone creation path.
- [x] Review keyboard/focus, narrow layouts, click/enlarge versus selection,
  dialog close, logout, stale callbacks and object URL revocation from source.

## 5. Quality Gate and Specs

Use Python 3.14 for the API contract snapshot and project commands. All tests
use synthetic fixtures and injected fakes; never read `.env.local` or use a
configured production database/provider.

From `apps/api`:

```sh
uv sync --frozen --python /usr/bin/python3.14 --extra test --extra lint
env -u NAI_SQLITE_PATH -u NAI_NOVELAI_MCP_TOKEN -u NAI_GPT_IMAGE_API_KEY -u NAI_CODEX_API_KEY -u NAI_DANBOORU_SEARCH_API_KEY -u OPENAI_API_KEY -u CODEX_API_KEY uv run --frozen --extra test --extra lint python -m pytest -q
uv run --frozen --extra lint ruff check src tests
uv lock --check --offline
```

Run focused new backend regressions during the relevant stage, then the required
complete offline suite once integrated. If `/tmp` lacks the documented free-space
reserve, use a private disposable test directory on an adequate filesystem.

From `apps/web`, run `npm run lint`. Build from a fresh staging directory
containing only the intended `src/`, index, package/lock, TypeScript, ESLint and
Vite configuration; provide dependencies without copying environment files or
private data. Use a clean environment and production `/novelai/` base. Review
root `/` prefix compatibility in the shared client. No frontend/browser/helper
automated tests or live private-image previews.

- [x] Review OpenAPI errors and optional metadata intentionally; schema creation
  must not create a database/store or invoke any provider.
- [x] Review all new tests as behavior checks rather than implementation mirrors.
- [x] Run the Trellis check agent against curated spec/research context.
- [x] Update character/workflow, reference, durable-run, database/API and frontend
  specs; explicitly document the workflow-only advice-persistence exception.
- [x] Run `git diff --check`; review final task-scope diff and report actual
  results without claiming live image quality or a configured Python type check.
- [x] Main session completes the normal finish-work process after implementation.

## Rollback and Follow-up

Keep new request metadata optional and legacy output omitted defaults stable.
Retain the schema-compatible backend after any later web fallback; never remove
workflow data to roll back a UI change. Migration execution, service restart,
deployment, paid output checks and GPU training are outside this task's current
authorization. Record real image quality as pending operator acceptance.

## Deployment Completion

The user subsequently authorized commit and deployment. Release
`20261113T081510Z-78c6b93` is live; see `release.md` for source proof,
private backup/schema16 migration, metadata preservation and public checks.
