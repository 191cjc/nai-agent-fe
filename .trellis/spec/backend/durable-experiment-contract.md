# Durable Style Experiment Scheduler

## Scope / Trigger

Use for batch creation, progress, Stop, API lifecycle, generation admission or
schema changes affecting server-owned style experiments. The operator requires
failure continuation and background execution independent of browser lifetime.
This replaces earlier browser-only/no-continuation contracts.
Fixed-style dataset runs are a second run kind sharing this lifecycle; see
[Dataset Runs and Export](./dataset-run-contract.md).

Whole-line per-tag comments and raw/effective projections follow
[Individual Hidden Tags](./prompt-comments-contract.md). Syntax is opt-in per frozen request;
absent/false preserves the legacy contracts below.

## Signatures

- POST /api/style-experiment-runs: `{id: UUID, parameters: GenerationRequest,
  ranges: [{tag_index, min, max, step}]}` -> 202 RunState.
- GET /api/style-experiment-runs/active -> `{run: RunState|null}`.
- GET /api/style-experiment-runs/{id} -> RunState.
- POST /api/style-experiment-runs/{id}/stop -> RunState (idempotent).
- RunState: id, status, total, next_ordinal, processed_count, succeeded_count,
  failed_count, current_ordinal, current_job_id, seed, sample_count, parameters,
  ranges, created_at, updated_at, error_code. Counts/ordinals use exact decimal
  strings; nullable current fields; safe latest error diagnostic.
- Migration 0003_style_experiments.sql introduced the run table at schema3.
  Current SCHEMA_VERSION=4 also includes the private prompt snapshot library;
  see [Prompt Sections](./prompt-sections-contract.md). Images remain separate
  private files; see [Image Retention](./image-retention-contract.md).

## Contracts

- One running/stopping run per owner, transaction/index enforced. Same
  owner/id/definition returns the existing state; changed definition or reused
  metadata-only id conflicts. Parameters exclude nested experiment metadata.
  Authentication, mutation Origin checks, no-store and owner 404 apply.
- Freeze the entire request/coordinates and compact source-order range plan.
  Parse occurrence indexes server-side; never trust browser UTF-16 spans.
  Match escaped/balanced prompt syntax and exact scaled-integer decimal math.
  Last source occurrence varies fastest; include only grid points <=max.
  Neutral 1.0 removes the outer numeric wrapper; preserve remaining source.
  New definitions use internal plan_version2: exact zero removes the selected
  parsed occurrence and its neighboring separators, while ExperimentWeight
  retains the original tag index/label and `0.0`. No string-wide removal of
  duplicate labels. Source-span removal follows the frontend experiment
  contract, with Python offsets parsed independently from browser UTF-16.
  Validate all metadata/prompt limits before acceptance, without allocating
  combinations or imposing a hidden product truncation.
- Keep persisted version1 plans on their original numeric-zero rendering and
  validation after restart. Carry the definition version internally; it is
  not a public RunState/OpenAPI field or schema migration. Same-owner/id with
  matching normalized parameters/ranges still returns its legacy definition;
  version alone does not create a conflict. Never rewrite or replay old groups.
- New plans reject reachable all-zero style combinations when shared prompt
  is blank before any run is accepted. Use exact grid divisibility, not product
  enumeration or a check of only the first group. All removed style is empty;
  with shared content its base has no extra comma. Zero-only dimensions shrink
  the conservative rendered bound; preserve raw/trimmed field limits.
- Persist one effective seed at run creation (random once if blank) and use
  it even when the first or a later group fails. Never read later draft edits.
- Freeze auto_character_position alongside coordinates and other settings.
  Old saved definitions omit it and retain the new request model's manual
  false default. Canonical same-id comparison may supply only that missing
  false mode for compatibility; do not rewrite raw definitions, drop unknown
  keys or equate a changed true mode. Preserve plan_version1/2 semantics.
- Freeze optional prompt_sections metadata with all hidden text/state and source
  axes. Absent None is excluded from model_dump/model_dump_json so old same-ID
  definitions require no new normalization. Effective fields must match the
  metadata; style-only group overrides preserve it. Changed hidden metadata
  still conflicts even if effective prompts match. See prompt-sections-contract.md.
- Single lifecycle scheduler on GenerationManager's per-lane executors: lane
  `novelai` (NovelAI provider, ordinary generation, style and non-GPT dataset
  runs) and lane `gpt` (GPT image character groups), so one provider never
  waits behind the other. NovelAI: one worker, 3-slot admission. GPT:
  `NAI_GPT_IMAGE_CONCURRENCY` workers (default 8, 1..16; 15 concurrent relay
  calls verified 2026-11-05) with workers+2 admission slots. Lane `gemini`
  (schema 30, Gemini image character groups and Gemini workflow views):
  `NAI_GEMINI_IMAGE_CONCURRENCY` workers (default 4) with workers+2 slots, no
  health probe. Per-run concurrency (`gpt_concurrency` on create, the
  parallelism endpoint) applies to both `gpt` and `gemini` runs and is capped
  by that lane's maximum; NovelAI runs answer `parallelism_unsupported`.
  A run's lane is frozen at create (`style_experiment_runs.lane`, schema 9).
- In-flight groups (schema 10): `style_experiment_inflight(user_id, run_id,
  job_id, ordinal)` holds every claimed, not-yet-counted group. A run on lane L
  keeps up to `GenerationManager.parallelism(L)` groups in flight (NovelAI 1,
  GPT = concurrency); claims stay strictly sequential by ordinal. Reconcile
  counts each terminal row once (ordinal order) and deletes it. Stop with
  groups in flight → `stopping` until all settle, then `stopped`.
  `current_ordinal/current_job_id` mirror the lowest in-flight group;
  `RunState.in_flight_count` (additive) reports the count. Orphans (admission
  ended, job still queued/running) fail as `outcome_unknown`, never resubmit.
- Run queue (schema 9): an owner may hold up to 10 unfinished runs
  (`MAX_ACTIVE_RUNS`, else 409 `experiment_run_queue_full`). Within one
  owner's lane only the oldest unfinished run (ORDER BY created_at, rowid)
  claims groups; later runs wait with no claim, history or paid call.
  `queue_position` (0 executing, N waiting behind N) is reported by run reads
  and `GET /api/style-experiment-runs/queue` (oldest first, with names).
  Stopping a waiting run settles it immediately as stopped. `GET .../active`
  remains and returns the oldest unfinished run. At most `parallelism(lane)` groups per run in flight. Queue
  contention waits without consuming a group. Rotate the starting owner across
  bounded scheduler ticks so earlier continuously active owners cannot starve
  later runs. Definite admission failures may
  create internal failed placeholders; ordinary POST refusal stays side-effect
  free. Refusal-only progression uses a bounded cadence, approximately 1s.
- Persist current group identity/cursor before provider work, with transactional
  claim+job creation or equally strong recoverable uniqueness. Stop serializes
  with claim; current accepted group may finish, later groups cannot start.
- Count each terminal group once, advance after success/failure, never auto
  retry a group (including outcome_unknown). On restart reconcile interrupted
  jobs and proceed to a new ordinal. While a worker is still live it owns its
  outcome; if terminal persistence failed and its admission has ended, reconcile
  the orphan current as outcome_unknown once the DB returns, never resubmit it. Browser close, logout and disconnect only
  detach observers. Shut scheduler down before executor shutdown.
- Block deletion of active-run groups until the durable run settles. Counters
  are durable; do not reconstruct progress from deletable history counts.
- Construction/schema probes create neither DB nor state. Explicit migration
  runs as service user after verified backup and stopped old API. After v3
  migration never restore live DB or start the old schema2-only API; web fallback
  retains new compatible API and private images.

## Validation & Error Matrix

| Condition | Behavior |
| --- | --- |
| Invalid plan/settings/nested metadata | 422 before paid work |
| New all-zero-reachable style and blank shared | 422 before run creation |
| New selected zero weight | Omitted from provider style; retained in metadata |
| Stored v1 zero group after restart | Original numeric-zero semantics |
| Existing same owner/id/definition | Return existing run; no duplicate work |
| Same id with changed definition | 409 experiment_run_conflict |
| Owner already holds `MAX_ACTIVE_RUNS` (50) unfinished runs | 409 experiment_run_queue_full |
| Earlier unfinished run in the same owner lane | 202; new run waits (queue_position > 0) |
| Foreign/missing run | 404 |
| Group provider/storage/outcome failure | Failed history + counter, continue next ordinal |
| Pre-payment outage (`provider_unavailable`/`provider_rate_limited`) | That group fails (no retry); lane pauses new claims with backoff, then resumes |
| Queue temporarily full | Wait without consuming ordinal |
| Explicit Stop | Persist stopping/stopped; no new claim |
| Browser closed/poll disconnected | Server keeps running; later GET reconnects |
| Service interrupted during paid group | Never resubmit that ordinal; reconcile once |

## Good / Base / Bad Cases

- Good: group 2 fails, groups 3..9 continue with the same seed while the browser
  is closed. Re-entry reads server progress and compares retained images.
- Base: one-value run completes once; repeated create/Stop calls are harmless.
- Bad: reconnect POSTs the same combination, a failed first group picks another
  seed, or Stop races a nontransactional next-group insertion.

## Tests Required

Disposable SQLite/fake providers only: exact parser/decimal golden cases and
limits, first-failure seed reuse, frozen coordinates/settings, failure
continuation, idempotency/concurrent active creation, owner isolation/Origin,
Stop/claim race, admission/capacity release, failed placeholders, restart at
claim/paid/completion windows with no duplicate calls, active deletion guard,
v2->v3 upgrade preserving auth/jobs and private backup. Full backend quality
gate and OpenAPI review; frontend static/source checks only, no paid probes.
Zero-omission regressions must assert exact prompts/metadata at the fake
provider and saved history, separator/Unicode/duplicate/nested syntax cases,
empty and near-limit bounds, signed/precise zero grids and legacy v1 restart
and idempotency. Do not regenerate OpenAPI for this internal-only change.

## Wrong vs Correct

- Wrong: a browser unload handler keeps a loop alive, or a lost response causes
  an automatic paid retry.
- Correct: the server persists run/cursor and the browser only observes GET
  state; failures advance to a new ordinal, never repeat the uncertain one.

## Owner-adjustable GPT concurrency (schema 11)

- `style_experiment_runs.parallelism` (1..16 or NULL = server maximum) is
  stored beside, never inside, the frozen definition, so a create retry with a
  different value returns the original run unchanged.
- `POST /api/dataset-runs` accepts optional `gpt_concurrency` (GPT character
  runs only, else 422; above `NAI_GPT_IMAGE_CONCURRENCY` → 422
  `gpt_concurrency_too_high`). `PUT /api/style-experiment-runs/{id}/parallelism`
  `{parallelism}` changes it while running/stopping (404 foreign/missing, 422
  `parallelism_unsupported` on NovelAI runs, 409 `experiment_run_finished`).
- Scheduler limit = `min(run.parallelism ?? lane max, lane max)`; lowering it
  never cancels in-flight groups, it only delays new claims.
- `RunState.parallelism` and `Capabilities.gpt_concurrency_max` are additive.
  Web: 「同时生成条数」 in GPT settings and an 「调整」 control on unfinished GPT
  runs in the queue.

## Provider outage pause (2026-11-06)

- Incident: the NovelAI MCP host refused connections 01:47–02:51; the scheduler
  kept claiming one group per ~6 s and burned ~400 queued items as failures.
- `lane_health.LaneHealth` per lane on `GenerationManager.health`. A group
  failing with `provider_unavailable` or `provider_rate_limited` (both raised only
  before any paid call) pauses that lane: 15 s doubling to 2 min (cap lowered from 10 min: upstream auto-restarts recover within minutes). Any succeeded
  group on the lane clears it. Other failure codes never pause.
- `StyleExperimentService._advance` checks `manager.lane_ready(lane)` after the
  queue check; while paused it claims nothing and consumes no ordinal (same as
  queue contention). The failed group stays failed: never auto-retry.
- When the pause expires the NovelAI lane runs `NovelAiMcpProvider.probe()` — one
  unpaid MCP `initialize`, 5 s connect / 10 s total, HTTP 200 = healthy. Failure
  extends the backoff without claiming. GPT has no probe: it goes half-open.
- Ordinary single generations and re-runs are not gated.
- `RunState.provider_paused_until` (additive, epoch seconds | null) is filled for
  running runs on a paused lane; web shows 「上游暂不可用 · 等待恢复（HH:MM:SS 后重试）」.
- Logging: `Generation group failed on lane L: code (ExceptionClass)` and lane
  pause/probe/recover lines at WARNING. Never log prompts, tokens or bodies.
- Pause state is in memory; a restart clears it (first claim acts as the probe).
