# Character LoRA Workflow Design

Status: approved for implementation on 2026-11-13.
Product contract: `prd.md`; source evidence: `research/capability-map.md`.

## Decisions and Boundaries

- Add a saved, owner-private character workflow alongside standalone dataset
  creation. One integrated task owns the shared workflow lifecycle; backend and
  frontend are implementation stages rather than separate product deliverables.
- Generate three independent front/side/back images, one image per paid request.
  Preserve source character design and art style during preparation. Use text
  correction instructions for one view at a time, retaining every revision.
- Reuse image-capable trait advice, with editable English tags and Chinese
  meanings. An explicit user action applies a suggestion.
- Dataset generation uses the existing separate libraries, provider controls and
  editable style pools. One explicit action accepts two linked durable runs.
- Reuse generation storage, bounded GPT execution, scheduler semantics, image
  privacy, review and exports. Do not create a second unbounded image executor.

```mermaid
flowchart LR
  A[Source references] --> B[Front / side / back revisions]
  B --> C[Confirm one version per view]
  C --> D[Trait advice and manual edits]
  D --> E[Save and validate launch snapshot]
  E --> F[GPT dataset queue]
  E --> G[NovelAI Precise dataset queue]
  F --> H[Existing review and export]
  G --> H
```

## User Interface

Add a lazy-loaded character workflow dialog opened from the existing character
dataset area. It occupies the available workspace, supports narrow layouts and
has three explicit steps plus a saved-workflow list. Keep the ordinary draft,
canvas, dataset creation and background queue mounted underneath. Use the
existing native-dialog/focus conventions; closing the dialog never stops work.

1. **Three views**: choose/upload original references, name the character, then
   explicitly generate all three views or an individual missing view. Render
   front/side/back cards independently. Each card has status, thumbnail,
   click-to-enlarge, correction text, generate/revise and version selection.
   A failed view does not discard the other two. New results remain candidates
   until explicitly selected. No cropping, sheet, brush or mask editor.
2. **Character traits**: show the selected trio, explicitly request advice,
   display English and Chinese separately, and allow replace/append/manual edits.
   Preserve suggestions and edited text in the workflow. Selecting different
   references marks traits as needing review, rather than erasing them or
   automatically making another paid request.
3. **Datasets**: show shared selected references and confirmed traits, with
   separate GPT/NovelAI configuration cards and existing content pickers. Show
   per-branch item/image counts and style pools before the paired launch.
   Afterwards show both run identities, progress, Stop and saved-result links.

Persist edits with serialized, debounced saves and an expected draft version.
Show pending/failed saves; a paid action must use an acknowledged server draft.
Opening, changing steps or restoring a workflow only reads state. No provider
requests occur because a panel is rendered. Logout clears private UI state,
aborts observers and revokes image URLs; server operations retain their state.

### Existing defaults, reused without copying their tag strings

| Branch | Source | Default styles | Default content |
| --- | --- | --- | --- |
| GPT | `defaultCharacterStyles('gpt')` | 日系角色设定稿 / 清爽商业插画 / 清晰轻厚涂 / 彩色线描插画 | Existing 64-item GPT library |
| NovelAI | `defaultCharacterStyles('precise')` | 动画截图／赛璐璐 / 90 年代彩色动画 / 二次元游戏 CG / 清晰幻想厚涂 | Existing 86-item Precise library |

Each new workflow starts from these defaults and then owns its saved edits;
changes to built-ins never rewrite an existing workflow. Keep the existing
1–12-style bound. The preparation stage uses source-style-preserving instructions
and does not inherit either dataset pool. GPT dataset items see all three
selected references; NovelAI Precise keeps its existing one-image rotation.

## Persistence and Private Media

Add the next explicit migration after schema 15 (expected
`0016_character_workflows.sql`; recheck numbering immediately before coding).
Use owner-scoped foreign keys, indexes, short transactions and typed JSON:

| Record | Stored information |
| --- | --- |
| `character_workflows` | Owner/id/name, integer draft version, typed draft JSON, timestamps. Draft includes source references, selected view versions, editable traits, trait-confirmation fingerprint and two provider configurations. |
| `character_workflow_revisions` | Owner/workflow/id, operation identity, view, parent revision, immutable request/input snapshot, queued/claimed/terminal state, generation-job link, safe error and result metadata/digest. |
| `character_workflow_advice` | Owner/workflow/id, selected-view/input fingerprint, immutable input snapshot, operation state, validated bilingual result or safe error, timestamps. |
| `character_workflow_launches` | Owner/workflow/launch id, immutable launch snapshot, canonical request comparison, GPT and NovelAI run ids, timestamp. |
| Workflow media dependencies | Indexed owner/workflow references to source-library images and preparation results, for deletion checks and reference provenance. |

Keep image bytes in the existing private disk result store. Historical
preparation images are job results, not repeated copies in the general reference
library. Introduce an additive pinned-reference origin for workflow revisions;
omit its default on legacy library references to preserve frozen JSON equality.
A workflow reference identifies an immutable successful revision, its owner and
digest; its resolver reads exactly that revision's retained result.

One shared reference resolver handles library and workflow origins for generation,
advice, validation and authenticated previews. It validates owner, success,
availability and digest; it never trusts a browser-provided filesystem path.
Do not increase/weaken the general reference library quota. Initial source
selection retains the existing 1–4-image bound; a correction may additionally
attach its one selected base revision through a separate preparation input
model, without widening the ordinary dataset reference limit.

Protect linked source references and preparation jobs from generic deletion or
purge. These checks must share transactions with reference linking and paired
launch validation. Permanent workflow-history cleanup is deferred; no workflow
delete action is introduced in this version. Existing dataset deletion remains
explicit and independent: launch history shows a deleted branch as unavailable,
never silently recreates it, and keeps its immutable launch record.

## Preparation Requests and Execution

Add optional, omitted-when-absent preparation metadata to the generation model.
It identifies the workflow/revision/view, source references, optional base image,
correction instruction and preparation image settings. Preparation requests use
the existing GPT lane and one output image; ordinary generation and dataset-run
routes reject a caller-supplied preparation purpose.

The GPT adapter selects a distinct preparation prompt builder when this metadata
is present. It preserves source art style, character face/hair/eyes/outfit/props
and colours, requests the named view with full-body framing, and prohibits sheets,
panels, text and extra characters. Corrections use the selected base result plus
the frozen original references. Existing dataset prompt construction stays
unchanged. Reuse multipart transport, bounds, redacted image digests, deadlines
and uncertain-outcome handling.

A small durable preparation dispatcher admits pending revision records through
`GenerationManager.submit(create=...)`. Its create callback atomically creates
the job and records the revision's claim/job identity before provider execution,
using the existing transactional job-creation primitive. Reuse GPT capacity,
storage reservation and lane health; use bounded, owner-fair pending scans.
Allow at most one unfinished preparation for a given workflow/view.

Creating all three initial views inserts three revision records atomically under
one operation identity. Retrying that identity returns those same revisions;
changed inputs conflict. Each view executes independently against the same
frozen source snapshot. A queue wait without a claim may resume after restart.
A claimed job interrupted after possible submission becomes `outcome_unknown`
and is never automatically replayed. Only an explicit new operation retries a
failed or uncertain view; completed siblings remain available.

Preparation jobs must not be classified as manual workspace entry-restore jobs
or dataset groups. Update the manual-only history filter and explicit history
actions so a preparation opens its workflow and never installs neutral GPT
parameters into ordinary NovelAI generation settings.

## Advice and Selection Consistency

Store the selected front/side/back revision ids and digests as a fingerprint.
Advice operations freeze that fingerprint, current traits and chosen images.
Reuse the configured image-capable advice runner and its bounded concurrency,
strict bilingual schema, timeout and isolation; do not change the configured
provider or add a second translation call.

Persist workflow advice as a deliberate workflow-only exception to the existing
stateless advice contract. General `/api/advice` and reference-library trait
advice retain their current stateless behavior. Record safe operation state before
execution and the validated result afterwards; do not log private inputs/output.
An accepted background advice operation survives browser detachment; a process
interruption after claim records an uncertain failure without automatic retry.

Applying advice must match the current selected-view fingerprint and expected
draft version. A result for older references stays in history but cannot silently
replace the current draft. On a reference change, retain manual text and require
an explicit review acknowledgement or a newly applied current suggestion before
dataset launch. Rechecking traits does not require another paid advice request.

## Atomic Paired Dataset Launch

The launch endpoint accepts a client-generated operation id and expected saved
draft version. The server builds both `DatasetRunCreate` definitions from the
saved, typed provider configurations and selected reference snapshot.

1. Resolve all three successful selected views and reviewed nonblank traits.
   Validate both content lists, every pool style, sizes, sample counts,
   concurrency and the NovelAI V4.5/Precise constraints using existing validators.
2. Check both providers are configured. Existing queued work is allowed; both
   new runs must fit the per-owner limit of ten unfinished runs.
3. In one write transaction, recheck the draft version, dependencies and queue
   count; insert both run definitions and the launch record or insert none.
   Extract a transaction-aware run-create primitive and keep the current
   single-run wrapper behavior/idempotency unchanged. Do not call two independent
   HTTP endpoints from the browser to simulate one launch.
4. Existing schedulers execute both lanes independently after commit. "Together"
   means one accepted pair, not guaranteed simultaneous provider start when a
   lane already has work. Subsequent provider failure affects that branch only;
   existing failure continuation and explicit Stop remain in force.

An exact retry returns the same pair even after progress or later draft edits;
compare its original requested draft version/identity against the saved launch,
not against today's mutable draft. Reusing the id for different inputs conflicts.
Browser uncertainty reconciles the launch id with GET and never invents a new
id automatically. Editing references, traits or styles after launch leaves both
frozen definitions unchanged; an explicit later launch can produce a new pair.

## API Surface and Errors

Concrete route names below are the implementation contract; standard error
envelopes, owner-safe 404, Origin checks, no-store and base-path handling apply.

| Route | Purpose |
| --- | --- |
| `GET/POST /api/character-workflows` | Paginated saved list / idempotent create |
| `GET/PUT /api/character-workflows/{id}` | Restore details / save typed draft with expected version |
| `POST /api/character-workflows/{id}/preparations` | Create one view or all three revision operations |
| `GET /api/character-workflows/{id}/revisions` | Page per-view history; parent detail includes selected/current operation summaries |
| `GET /api/character-workflows/{id}/revisions/{revision_id}` | Reconcile loaded historical active revisions outside the newest page |
| `POST /api/character-workflows/{id}/advice` | Accept one explicit persisted advice operation |
| `GET /api/character-workflows/{id}/advice` | Page historical advice attempts/results without resubmitting |
| `GET /api/character-workflows/{id}/advice/{operation_id}` | Reconcile/poll its validated result or safe terminal error |
| `POST /api/character-workflows/{id}/launches` | Atomically accept a dataset pair |
| `GET /api/character-workflows/{id}/launches/{launch_id}` | Restore/reconcile the pair and frozen launch identity |
| `GET /api/character-workflows/{id}/launches` | Page the workflow's historical launch snapshots and branch links |
| `GET /api/character-workflow-references/{revision_id}/image` and `/thumbnail` | Owner-only retained preparation result and bounded preview |

Selections and trait-review acknowledgements use the versioned draft PUT; no
additional action endpoint is needed. All collection/detail reads are bounded;
revision and launch history page separately rather than expanding without limit.
Add optional NovelAI/advice availability flags to `/api/capabilities`, preserving
the existing GPT fields; UI availability must not claim upstream health.

Use 409 for stale draft, operation-id conflict, reference/job in use, preparation
already active or insufficient run queue space. Use 422 for invalid/incomplete
views, unreviewed traits or invalid provider configuration, and 503 for missing
providers/storage/readiness. Existing generation/provider errors remain safe
terminal operation codes. Same-id lookup/reconciliation performs no provider call.

## Frontend Ownership and Compatibility

- `CharacterWorkflow.tsx` owns the step UI; a dedicated MobX workflow store owns
  draft versions, serialized saves, operations, polling epochs and object URLs.
- Reuse reference thumbnails, prompt libraries, trait result presentation and
  default factories through small shared components/helpers. Do not duplicate
  current 64/86-item libraries or style tag strings.
- `WorkspaceApi` owns all typed routes and safe returned image-path handling.
  `AppStore` owns login/logout lifecycle for the workflow store.
- Pair progress tracks both existing run ids; review/export delegate to current
  saved-result stores. Stop one branch without stopping the other.
- Provider configurations retain optional bounded `editor_entries` alongside
  executable selected `items`, so unselected and manually edited content-library
  rows also survive reopening. These editor fields never enter frozen run inputs.
- Existing standalone requests omit all new optional metadata. Old frozen
  definitions retain their original serialization, models and execution behavior.

## Validation, Rollout and Deferred Items

Backend verification uses synthetic sources/images, disposable SQLite and fake
providers only. Cover migration, ownership, saved-state round trips, revision
selection, claim/restart uncertainty, safe reference resolution/deletion guards,
stale advice, atomic pair creation and lost-response idempotency. Preserve existing
run queue, rerun, retention, caption and API contract regressions.
New stores/services must keep construction and OpenAPI generation free of
database, media and provider side effects; start dispatchers only in lifespan
after readiness and stop them before executor shutdown.

Frontend verification follows project policy: independent source review,
ESLint/TypeScript and a fresh production build from source/config only, without
environment files or private media; no frontend/browser/helper automated tests.
Review keyboard/focus, hidden content, narrow layouts and asynchronous cleanup
from code. Real art-style/identity/pose quality remains operator acceptance.

Publish a compatible API/migration before the new web UI in any later rollout.
This task prepares code and migration files; it does not run a real migration,
restart services, make paid probes or deploy. Preserve any concurrent workspace
edits. Roll back the web entry first if necessary; keep a schema-compatible API
for newly saved workflows and never reverse-migrate by deleting private data.

Deferred: GPU LoRA training, external uploads, automatic image-quality grading,
brush/mask editing, combined-sheet cropping and permanent workflow-history
cleanup. Ordinary review/export remains available for both generated datasets.
