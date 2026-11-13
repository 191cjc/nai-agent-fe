# Saved Character LoRA Workflow

## 1. Scope / Trigger

Use when changing the saved character workflow, preparation generations,
workflow-origin references, persisted trait advice or paired dataset launch.
This is a private three-stage dataset preparation feature, not GPU LoRA
training. Standalone dataset creation and general stateless advice retain
their existing contracts.

## 2. Signatures

All routes require the current owner; mutations also require the expected
Origin. All reads are private/no-store. Route paths below exclude the web base.

| Route | Input / output |
| --- | --- |
| `GET /api/character-workflows` | Bounded page of saved names, ids, versions and timestamps |
| `POST /api/character-workflows` | `{id, name, draft}` -> saved detail; idempotent create |
| `GET /api/character-workflows/{id}` | Saved detail and current selected/active revision summaries |
| `PUT /api/character-workflows/{id}` | `{expected_version, name, draft, apply_advice_id?, acknowledge_traits?}` -> acknowledged detail |
| `POST .../{id}/preparations` | `{operation_id, expected_version, views, base_revision_id?, instruction?}` -> accepted revision ids |
| `GET .../{id}/revisions` | Bounded revision page, optionally filtered by `view` |
| `GET .../{id}/revisions/{revision_id}` | Reconcile a loaded historical operation beyond the newest page |
| `GET/POST .../{id}/advice` | Bounded advice history / explicit `{operation_id, expected_version}` |
| `GET .../{id}/advice/{operation_id}` | Reconcile persisted advice without a provider call |
| `GET/POST .../{id}/launches` | Bounded launch history / explicit `{operation_id, expected_version}` |
| `GET .../{id}/launches/{launch_id}` | Reconcile the original accepted pair |
| `GET /api/character-workflow-references/{revision_id}/image` or `/thumbnail` | Owner-only retained successful preparation result |

Collections use `{items, next_offset}`, default `limit=20`, bounds 1..100.
Draft versions are integers. Operation identities are client-generated UUIDs.
Timestamps use epoch seconds. Migration 16 adds owner-scoped workflow, revision,
advice, launch and media dependency records; bytes remain outside SQLite.

## 3. Contracts

### Draft and explicit actions

The saved draft contains `source_reference_ids` (0..4 while drafting),
`selected_views` and `corrections` keyed by `front`, `side`, `back`, editable
`traits` and `translations`, `traits_reviewed_fingerprint`, preparation image
settings, and independent `gpt` / `novelai` provider configurations. Draft traits
may be blank; launch traits must be nonblank. Provider configurations reuse
`GenerationRequest`, existing dataset items and 1..12 styles. Initial defaults
come from the existing web factories, not duplicated prompt strings.
Provider `editor_entries` optionally retains the full content picker state
(including unselected rows, edited prompts and recipe metadata); `items` is
the selected executable projection. Restoring a workflow must not reconstruct
the editor from only the selected items and lose its other saved edits.
Editor draws reuse `DatasetDraw` (up to 128), including nested slot `values`.
Optional editor fields may return null; normalize them to omitted fields before
passing rows to existing `DatasetEntry` consumers such as the shape preview.
While editing an empty first style, the browser may retain the last valid
`parameters.style_prompt` to satisfy the embedded generation model. The visible
style pool remains authoritative; launch stays invalid until every style is
nonblank and the first style is synchronized with the parameter snapshot.

Detail responses add `selection_fingerprint`, up to three selected revisions
and up to three active revisions. Saves compare `expected_version`; a stale
tab cannot overwrite the newer draft. The client serializes debounced saves
and waits for acknowledgment before paid actions. Opening, polling, navigation
and reconnection submit no paid work. Closing the dialog does not stop work.

### Preparation and media

Each view is a separate one-image GPT operation preserving original design
and art style, with full-body front/side/back framing. New browser drafts use
`preparation.quality = 'high'`, matching both backend preparation defaults.
Saved explicit quality choices remain authoritative; opening an existing
workflow must not silently replace its settings.

Preparation uses a canonical standing T-pose: upright head/body, straight arms
held horizontally at shoulder height, straight legs and planted feet. Source
images identify the character and rendering style; their action, expression,
gaze, camera and composition do not determine the reference pose. Use neutral
expression, plain background, even lighting and orthographic views: direct
front, pure 90-degree profile facing image-left, and direct back without
looking over the shoulder. A side view may naturally overlap the arms; do not
twist the body to expose them. Keep head, hands and feet inside the image with
clear margins. Worn accessories retain their design; handheld props must not
force an action pose or obscure the character silhouette.

Corrections attach the chosen base revision and original references, but still
enforce the canonical pose and requested view even when the base is incorrectly
posed. Appearance corrections must not override these reference constraints.
These instructions belong only to `preparation_prompt`; ordinary GPT dataset
generation continues to follow each requested scene and pose.

Initial batch acceptance inserts
all requested revision records atomically. At most one unfinished preparation
exists per workflow/view. Same operation identity/input returns the original
attempts; changed input conflicts. Results never auto-select themselves.

Preparation reuses the bounded GPT `GenerationManager` lane, storage admission
and transactional job creation/claim. Unclaimed pending records may resume;
an interrupted claimed record becomes failed `outcome_unknown` and is never
automatically submitted again. Explicit new operations may retry.

`GenerationRequest.preparation` is server-owned metadata. Ordinary generation,
standalone dataset and style-run creation reject caller-supplied preparation.
Absent metadata stays omitted for legacy serialization. Preparation jobs are
excluded from manual workspace-entry restoration; explicit history navigation
opens their workflow rather than importing GPT parameters into an NAI draft.

Pinned legacy library references remain `{id, sha256}`. Workflow references
are `{id: revision_id, sha256, origin: 'workflow'}`. One resolver checks owner,
successful immutable revision, digest and retained availability. No caller
filesystem paths are trusted. Historical preparation results use existing
generation storage, not copies charged to the general reference library.
Linked source references and preparation results cannot be deleted/purged
through generic routes. Dependency changes and deletion checks are transactional.

### Advice and review

Workflow advice deliberately persists inputs, operation state and validated
results in private workflow storage. General `/api/advice` and library
`/api/reference-images/trait-advice` stay stateless. Reuse the existing isolated,
bounded image-capable runner and strict bilingual result validator; persist no
SDK conversation/thread or temporary workspace.

Advice freezes the selected trio fingerprint. It never mutates draft text on
completion. Explicit `apply_advice_id` must match the current trio; old results
remain visible in history. Changing the trio retains text and clears review.
`acknowledge_traits: true` explicitly reviews current nonblank manual text;
it requires no provider call. Claimed advice interrupted by restart records
`outcome_unknown`, without automatic retry.

### Atomic dataset pair

The server builds both dataset definitions from the acknowledged draft. Check
the selected successful trio, reviewed traits, both provider configurations,
NovelAI V4.5 Precise restrictions, provider configuration and two free slots in
the per-owner ten-unfinished-run limit. Recheck under a write transaction and
insert both frozen runs plus launch record, or none. Existing schedulers run
the two lanes independently after commit; queue waits are allowed.

An exact retry with the original operation id and draft version returns the
original pair even after later draft edits or run progress. Changed id reuse
conflicts. Uncertain clients reconcile the same identity instead of inventing
another one. Later workflow edits never alter accepted definitions. A deleted
completed branch returns a null run in launch history; it is not recreated.
Existing per-run Stop, review, caption edits, discard and export remain owners
of those actions. Stopping one branch does not stop its sibling.

`/api/capabilities` adds `novelai_images` and `trait_advice` alongside existing
GPT flags. These report configuration, not upstream health or generated quality.

### Browser lifecycle and presentation

The workflow owns a lazy native dialog and dedicated MobX store. The existing
canvas, ordinary draft and standalone dataset flow remain mounted underneath.
The dialog provides saved names and three stages, with independent per-view
history/correction controls, explicitly applied bilingual advice and separate
provider content/style/settings editors. Defaults reuse
`defaultCharacterStyles('gpt'|'precise')` and the existing 64/86-item libraries.

All API/image access goes through the same-origin `WorkspaceApi`, supporting
both `/` and `/novelai/`. Workflow reference origin must carry through retained
dataset reference thumbnails and enlarged previews. Preview components own and
revoke their object URLs; no private state goes to browser storage. Session
reset invalidates reads, pending writes, polling and previews. Dialog close
detaches observation and saves pending edits without canceling server work.

Native focus/keyboard and narrow layouts follow the workspace contract.
Polling must update loaded historical active operations even after they fall
outside the newest history page. Late page/read responses cannot overwrite
newer draft or operation state. Stops remain per dataset branch; existing
review/export views keep ownership of result actions.

## 4. Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Foreign/missing workflow, revision or launch | Owner-safe 404 |
| Missing session / invalid mutation Origin | Existing 401 / 403 |
| Stale draft or changed input with reused operation id | 409; no replacement or new paid attempt |
| Active preparation for the same view | 409; other views/history remain intact |
| Linked source/result deletion or purge | 409; dependency remains usable |
| Fewer than two available unfinished-run slots | 409; neither run inserted |
| Incomplete selected trio / blank or unreviewed traits | 422; no pair inserted |
| Invalid content/style/settings or unsupported Precise model | 422 before provider execution |
| Advice application from another selected trio | Reject; preserve current draft and advice history |
| Missing provider/storage/readiness | 503; no newly accepted paid work |
| Claimed operation interrupted after possible submission | Terminal `outcome_unknown`; no automatic replay |
| Missing retained result or digest mismatch | Reference unavailable; no fallback to another image |
| Thumbnail worker busy | Safe retryable `503 thumbnail_busy`; shared preview may retry once |

## 5. Good / Base / Bad Cases

- Good: select an earlier front revision, retain later versions, review the
  unchanged manual traits, then launch exactly two frozen datasets.
- Base: close/reopen or refresh restores the named draft and operation/run
  histories; polling performs no provider call.
- Good: a lost launch response is reconciled with the original operation id
  after editing the style pool; the original run ids and definitions return.
- Bad: silently select a newly completed revision, overwrite manual text with
  late advice, or independently POST the two datasets from the browser.

## 6. Tests Required

Use disposable synthetic SQLite/files, fake image/advice providers and existing
offline HTTP boundaries. Never inspect real database/media/export content.

- Migration/readiness and save/restore preserve settings, revision selections,
  advice history and run links; stale saves and foreign-owner ids fail safely.
- Atomic batch/idempotency and per-view active limits; correction affects only
  its requested view and never auto-selects a result.
- Initial and corrected preparation prompts enforce the standing T-pose and
  each strict view. Fake transport verifies the selected preparation quality
  reaches the GPT request; saved non-default qualities remain usable.
- Claim/restart and shutdown distinguish queued from uncertain claimed work;
  no uncertain paid operation is replayed.
- Resolver validates origins, digest, owner and availability; linked source
  deletion and preparation-result purge fail without deleting private bytes.
- Advice results stay historical, stale application fails, and explicit manual
  review allows launch without another advice call.
- Queue/provider/configuration failures create zero runs; accepted launch and
  retries create exactly two; later edits and missing branches do not recreate.
- Synthetic dual-lane execution must show GPT receives the complete frozen
  trio and Precise receives its single-reference rotation; later draft changes
  cannot change accepted references, traits or styles. Nested editor draws and
  unselected rows must survive save/reentry.
- Legacy JSON omission, ordinary request rejection, manual-only entry filter,
  existing standalone datasets/review/export and deterministic OpenAPI regress.
- Frontend verification is source review, ESLint/TypeScript and an environment-
  free staged build. No frontend/browser/helper automated tests or paid probes.

## 7. Wrong vs Correct

Wrong:
```typescript
await api.createDataset(gptDraft)
await api.createDataset(novelaiDraft)
```

Correct: save the workflow draft, await its acknowledged version, then submit
one workflow launch operation. Reconcile that same identity after uncertainty.
The backend inserts both frozen definitions in one transaction.

Wrong: replay every claimed preparation/advice record after restart.
Correct: resume only unclaimed pending work and preserve uncertain outcomes
for explicit user-directed retry with a new identity.
