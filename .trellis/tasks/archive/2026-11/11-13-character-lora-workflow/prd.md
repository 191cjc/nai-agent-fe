# Character LoRA preparation workflow

## Goal and Approval State

Provide one saved character LoRA dataset workflow: prepare and revise three
reference views, obtain and edit identity traits, and start linked GPT and NovelAI
datasets. The user approved planning and the product choices below.
The user explicitly approved implementation with “开始实施” on 2026-11-13;
the task is now in progress.

## Background and Source Evidence

- Existing character creation provides reference selection, identity advice,
  per-mode controls and datasets, but no connected saved preparation workflow
  (`apps/web/src/CharacterDataset.tsx:27`,
  `apps/web/src/CharacterDataset.tsx:260`,
  `apps/web/src/DatasetRun.tsx:197`).
- The current GPT dataset wrapper explicitly requests a single view and prohibits
  turnaround sheets; a preparation request must retain single-view output while
  preserving source style (`apps/api/src/novelai_api/gpt_images.py:37`).
- GPT uses all selected references; NovelAI Precise rotates one per item and is
  V4.5-only (`apps/api/src/novelai_api/dataset_plan.py:108`,
  `apps/web/src/store.ts:73`).
- Durable run creation and per-lane execution already freeze input definitions
  and reference digests (`apps/api/src/novelai_api/style_experiments.py:262`,
  `apps/api/src/novelai_api/style_experiments.py:783`).
- Source capability research: `research/capability-map.md`.

## Requirements and Confirmed Decisions

- R1 — Connect the three stages and save each named character workflow. Retain
  original-reference choices, view selections, correction instructions/results,
  advice results, edited traits, independent provider settings and linked runs.
  Carry confirmed outputs forward without re-uploading or manually copying IDs.
- R2 — The user chose three independent images: front, side and back. Generate
  each with GPT from original references while preserving character design and
  original art style. Allow initial creation together and individual view creation
  or text-instruction correction; no combined sheet or cropping stage.
- R3 — The user chose complete persistence and version history. Keep every view's
  preparation attempts/results, explicitly select one confirmed version per view,
  and allow selecting an older version without removing newer history. Restore
  selections, history, draft traits and settings after refresh or later reentry.
- R4 — Request identity-focused advice from the confirmed trio, show editable
  English tags with Chinese meanings, and apply suggestions only explicitly.
  Keep identity separate from per-item pose/scene/style. Changing references
  preserves manual text and asks the user to review it before dataset launch;
  it must not silently replace text or automatically request paid advice.
- R5 — The user chose existing independently editable multi-style pools for the
  dataset stage (`apps/web/src/style-presets.ts:12`,
  `apps/web/src/style-presets.ts:21`). Start new workflows with the current four
  styles and content library for each provider (GPT 64 items, Precise 86), then
  preserve workflow-specific edits. One launch accepts two linked durable runs
  from the same confirmed references and traits. Retain independent provider
  controls, item selection, per-branch progress and Stop. Require both valid,
  configured branches and queue space before accepting either; never duplicate
  a branch while reconciling a retry. Existing lane queues may delay actual start.
- R6 — Preserve standalone character creation, historical frozen definitions and
  current review, discard, caption editing, reruns and export. Later workflow
  edits must not alter previously launched datasets. Character captions retain
  their current style/identity separation and discard/purge filtering.

## Acceptance Criteria

- [x] AC1 / R1: A saved workflow restores its sources, three view selections,
  correction and advice history, editable traits, both configurations and linked
  runs, and carries selected references between steps without manual copying.
- [x] AC2 / R2: Three distinct view operations request one front/side/back image
  each, preserve source style/design in their instructions and support an
  individual correction without regenerating the other views.
- [x] AC3 / R3: A newer result does not overwrite a confirmed selection. The user
  can select an earlier result, keep all newer history and return after refresh
  with exactly the saved selections/settings.
- [x] AC4 / R4: English suggestions are editable, Chinese meanings stay separate,
  and late advice for superseded references cannot overwrite the current draft.
  Reference changes preserve text and require an explicit trait-review action.
- [x] AC5 / R5: Fresh workflows reuse the current four styles per provider;
  pool edits remain independent and survive refresh. One accepted launch creates
  exactly two linked runs or none. Same-id retries after a lost response or later
  draft edits return the original pair. Each branch can be observed/stopped alone.
- [x] AC6 / R6: Workflow edits leave launched definitions unchanged. Existing
  standalone creation, history, legacy execution, review and export regressions
  remain compatible; preparation does not become an ordinary restored GPT draft.
- [x] AC7: Ownership, migration, restore, stale-result, reference protection,
  interrupted-operation and atomic-launch checks pass using disposable synthetic
  data and fake providers. Required backend checks and frontend lint/build pass
  without private-content inspection or paid calls.

## Constraints and Out of Scope

- Follow owner-private authenticated API/image boundaries; keep image bytes out
  of SQLite and retain existing bounded storage admission and general-reference
  quotas. Protect media needed by saved history and launched datasets.
- Inspect and verify source, schema and synthetic fixtures only. Never inspect
  real database values, reference/generated images, captions, exports or runtime
  provider payloads. Preserve concurrent workspace edits outside task scope.
- Every generation, correction, advice and dataset launch requires an explicit
  product action. Merely opening a workflow, moving steps or reconnecting must
  never submit paid work. Claimed uncertain work is not automatically replayed.
- This planning task does not authorize real paid probes, application-database
  migration, service restart or deployment.
- Outside this delivery: GPU LoRA training, external trainer uploads, automatic
  quality grading, brush/mask editing, combined-sheet cropping and permanent
  workflow-history cleanup. Existing dataset review/export remains in scope.

## Planning Artifacts and Review Gate

`design.md` defines architecture, persistence, API contracts, concurrency,
compatibility and rollback. `implement.md` defines ordered work and validation.
Both context manifests contain real spec/research entries. No blocking product
questions remain; final user review passed and `task.py start` completed.

## Delivery Authorization

After implementation review, the user explicitly requested “提交并且部署”.
Local feature/fix commits and the coordinated schema16 API/web publication
are complete. `release.md` records the exact source, private backup, permitted
metadata verification and retained-file checksum evidence. Private content
inspection and new paid probes remain prohibited.
