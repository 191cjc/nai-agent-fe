# Character Workflow Dataset Provider Choice

## Goal

Let the last stage of a character LoRA workflow create only a GPT training set,
only a NovelAI training set, or the existing pair. The operator explicitly
excluded view preparation and correction after reviewing the scope alternatives.
This clarified alternative is approved for implementation. Continue code/local
verification only: no deployment, production migration, services, commit,
automatic task archive or journal commit.

## Background

- `CharacterWorkflow.tsx:310` always validates/displays both configs and requires
  both providers; backend `character_workflows.py:791` always creates two runs.
- `WorkflowDraft` has no dataset mode. `WorkflowLaunch` requires both run ids;
  schema16 launch columns are NOT NULL (`0016_character_workflows.sql`).
- Existing launch is atomic/idempotent and returns its original accepted pair
  before today's provider/draft checks. Deleted selected runs retain their ids
  with null run state. These invariants must extend to single-provider launch.
- Source-only evidence is in `research/source-scope.md`. No real private data was
  inspected. Prior image browsing/snapshot work remains intact and uncommitted.

## Requirements

- **R1 — Saved mode:** add `dataset_mode: both | gpt | novelai` to the workflow
  draft, default both, omitted when default for legacy canonical identities.
  Show “仅 GPT / 仅 NovelAI / 同时使用” in the dataset stage; preserve both saved
  provider configs when switching and show/validate only selected branches.
- **R2 — Correct admission:** server derives branches from acknowledged saved
  mode, requires only selected provider/configs and one or two queue slots,
  and inserts selected run(s), media dependencies and launch in one transaction.
  Failed validation/capacity creates no partial run or launch. Existing common
  view consistency, trait review, retained-reference and owner checks remain.
- **R3 — Durable history/retry:** inactive branch id/state are null; selected
  deleted branch retains id and null state. Retry of the original operation
  returns original accepted ids even after mode/config/provider changes; no
  auto recreation. History and browser guards support old pairs and new singles.
- **R4 — Explicit migration:** schema19 rebuilds launch columns as nullable with
  at least one branch id required. Preserve every old rowid/value, owner PK/FK,
  ordering and canonical request/snapshot text. Update readiness/latest schema
  expectations and deployment-source accepted schema range, never execute against
  real state. No sentinel ids, dummy runs or fabricated provider results.
- **R5 — Verification/privacy:** synthetic fixtures/fake providers only, Python
  3.14 frozen backend pytest/Ruff/offline lock and deployment-source tests; web
  independent source review, ESLint/TypeScript and fresh env-free locked build.
  Private disposable verification under `/var/tmp`, removed afterward. No real
  DB/media/caption/export/log/API inspection, frontend/helper/browser automated
  tests, paid requests or lowered storage reserves.

## Acceptance Criteria

- **AC1 (R1):** select and save each mode, reopen/restore it, change modes without
  losing either editor's settings. Legacy missing/default mode canonical payload
  remains unchanged. Only selected provider editors and errors gate launch.
- **AC2 (R2):** single GPT succeeds with no NovelAI provider/config; single NovelAI
  succeeds with no GPT provider/config when references already exist. A single
  launch fits the last free queue slot; pair still needs two and rolls back on
  insufficient space. Missing selected service/config or invalid selected inputs
  causes zero new runs/launches.
- **AC3 (R3):** single/pair ids and lanes match selected modes, stopped/deleted
  runs retain existing behavior, and repeat identity reconciles the original
  accepted branch(es) after draft edits, provider removal and database restart.
  Changed operation input conflicts; foreign/auth/Origin protections remain.
- **AC4 (R4):** synthetic18->19 upgrade preserves all old launch rows exactly,
  including rowids, request/snapshot text and references; repeat migration is
  idempotent, nullable single inserts work and both-null insert is refused.
  Source preflight accepts19 and rejects unsupported newer schema.
- **AC5 (R5):** deterministic OpenAPI changes are reviewed, final backend gate and
  relevant deploy-source tests pass, frontend final source/build inputs match the
  isolated env-free build, and temporary trees are removed.

## Out of Scope

View generation/correction provider choice or prompts/reference projection,
trait advice behavior, standalone dataset mode changes, GPU LoRA training,
existing saved data content inspection/backfill, new external dependencies and
any release operation. No new default negative prompt or rewriting saved configs.

## Artifacts and Risks

`design.md` fixes wire/migration/transaction/UI boundaries; `implement.md` defines
ownership and validation. Mode belongs to saved draft/version, not an untracked
launch argument. Schema19 and nullable launch responses require compatible API
before the future web release; old API rollback after migration is unsupported.
No unresolved product question remains.
