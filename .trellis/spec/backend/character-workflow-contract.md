# Saved Character LoRA Workflow

## 1. Scope / Trigger

Use when changing the saved character workflow, preparation generations,
workflow-origin references, persisted trait advice or selected-provider dataset launch.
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
| `GET .../{id}/launches/{launch_id}` | Reconcile the original accepted dataset branch(es) |
| `GET /api/character-workflow-references/{revision_id}/image` or `/thumbnail` | Owner-only retained successful preparation result |

Collections use `{items, next_offset}`, default `limit=20`, bounds 1..100.
Draft versions are integers. Operation identities are client-generated UUIDs.
Timestamps use epoch seconds. Migration16 adds owner-scoped workflow, revision,
advice, launch and media dependency records; migration17 extends revision views
with `left` and `right`, retaining legacy `side` rows and every existing value.
Migration19 permits nullable launch branch ids with at least one required,
preserving all old launch values and explicit rowids.
Bytes remain outside SQLite.

## 3. Contracts

### Draft and explicit actions

The saved draft contains `source_reference_ids` (0..4 while drafting),
`view_mode`, `selected_views`, per-view `corrections`, unified `design_notes`
(up to 4000 characters), editable `traits` and `translations`,
`traits_reviewed_fingerprint`, preparation image settings, and independent
`gpt` / `novelai` provider configurations. `dataset_mode` is `both` (default),
`gpt`, `novelai` or `gemini` (both pools on Gemini, executed with the `gpt`
slot's settings mapped to Gemini: sampler, model and orientation canvas; no
`gpt_quality`); omit the default during canonical serialization so old
create/save/retry identities remain unchanged. This mode controls only the final
dataset stage, never preparation, corrections or trait advice. New browser drafts explicitly use
`view_mode=four`, with required order `front,left,back,right`. Missing mode
means the existing `three` order `front,side,back`. The default three mode,
empty notes, absent left/right selections and empty left/right corrections
are omitted during serialization, preserving legacy canonical operation retry
identities. Existing three-view workflows require an explicit upgrade; keep
their historical `side` selection/corrections and never silently relabel it
as `left`. Four-mode workflows cannot be saved back as three mode. Draft traits
may be blank; launch traits must be nonblank. Provider configurations reuse
`GenerationRequest`, existing dataset items and 1..12 styles. Initial defaults
come from the existing web factories, not duplicated prompt strings.
New NovelAI branch configurations initialize `parameters.negative_prompt` from
the shared web `DEFAULT_NOVELAI_NEGATIVE_PROMPT`; GPT branches keep it empty.
Saved branch configurations remain authoritative, including explicitly empty
negative prompts. Never inject this default during loading, saving or launch,
and never rewrite existing workflow records to add it.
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

Detail responses add `selection_fingerprint`, up to four required selected
revisions and active revision summaries; historical legacy-side operations
remain accessible through revision history. Saves compare `expected_version`; a stale
tab cannot overwrite the newer draft. The client serializes debounced saves
and waits for acknowledgment before paid actions. Opening, polling, navigation
and reconnection submit no paid work. Closing the dialog does not stop work.

### Preparation and media

Each view is a separate one-image GPT operation preserving original design
and art style. Four-view preparation first generates one front image. The user
explicitly confirms a successful retained front revision and writes unified
design notes before requesting any subset of left/back/right. A front request
cannot be mixed with these dependent views. Legacy three mode retains its
existing batch behavior. New browser drafts use
`preparation.quality = 'high'`, matching both backend preparation defaults.
Saved explicit quality choices remain authoritative; opening an existing
workflow must not silently replace its settings.

Preparation uses canonical orthographic reference poses matched to each view:
- `front` and `back`: neutral standing **A-pose** (upright head/body, straight arms angled downward away from the torso at ~30–45° with relaxed empty hands clearly separated from hips/thighs, straight legs and planted feet).
- `left`, `right`, and legacy `side`: strict 90-degree **side profile with arms hanging straight down at the sides** (head, torso, pelvis, legs and feet aligned strictly sideways with zero torso twist or front-facing legs; near arm hangs straight and relaxed beside the outer thigh with empty hand pointing straight down, far arm occluded behind the torso; never T-pose/A-pose, never arms extended forward/backward, and never floating/detached hands).

Source images identify only character design, proportions and true local base colours; their rendering style, shading, action, expression, gaze, camera and composition do not determine the output. Use neutral expression, solid pure-white background, flat completely unshaded anime character-sheet colouring, and explicit front-to-side/back anatomical side mapping:
- `left`: facing image-left (←), anatomical LEFT side near camera (matches the RIGHT half of the confirmed front view).
- `right`: facing image-right (→), anatomical RIGHT side near camera (matches the LEFT half of the confirmed front view).
- `back`: 180-degree rear view without looking over the shoulder (anatomical left from the right half of the front view appears on the LEFT half of the back view).
Keep head, hands and feet inside the image with clear margins. Worn accessories retain their design; handheld props must not force an action pose or obscure the character silhouette.

Use character anatomical left/right consistently across rotations: accessories
retain attachment side, without mirroring, duplication or relocation merely
to make them visible. Far-side details may be occluded. A ring/band may wrap
around a limb while a front-mounted ornament remains on its front. Preserve
reference-established garment attachment points, front/back hem lengths and
layers; never copy a front opening onto the rear or invent symmetric details.
These are general constraints, not a hardcoded character design.

Each dependent four-mode operation freezes `front_reference` and `design_notes`.
Attachment order is original references (1..4), confirmed front when present,
then correction base when present (at most 6 images). One preparation projection
owns that order for both manager resolution and GPT multipart recording. The
confirmed front establishes identity and attachment layout; its camera is not
copied into another view. Notes identify user-confirmed structural constraints.
Dependencies protect originals, front and correction base against generic purge.

Corrections attach the chosen base revision and original references, plus the
confirmed front for dependent four-mode views, but still
enforce the canonical pose and requested view even when the base is incorrectly
posed. Appearance corrections must not override these reference constraints.
These instructions belong only to `preparation_prompt`; ordinary GPT dataset
generation continues to follow each requested scene and pose.

Batch acceptance inserts all requested revision records atomically, only
after mode/front/notes validation and retained reference checks. At most one unfinished preparation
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

Advice freezes the active required-view fingerprint. Legacy trio fingerprints
remain byte-identical. Four-view readiness requires all four successful
revisions, each non-front revision bound to the selected front ID/digest/origin
and exact unified notes. Four-mode fingerprints include the notes. Changing
front, notes or mode preserves history/selected IDs but clears trait review
and makes dependent selections stale until compatible revisions are chosen
or explicitly regenerated. Incomplete/stale drafts remain saveable. It never mutates draft text on
completion. Explicit `apply_advice_id` must match the current view set; old results
remain visible in history. Changing the view set retains text and clears review.
`acknowledge_traits: true` explicitly reviews current nonblank manual text;
it requires no provider call. Claimed advice interrupted by restart records
`outcome_unknown`, without automatic retry.

### Atomic selected-provider datasets

Every new launch retains BOTH original content pools (`draft.gpt` and
`draft.novelai`). Saved `dataset_mode` chooses execution providers, never which
content pool is included: both uses each original provider, gpt uses GPT for both,
and novelai uses NovelAI Precise for both. The launch request remains
`{operation_id, expected_version}`. Both content configurations/items/styles must
be valid. Execution configuration/availability is required only for used providers.
Each run keeps its own source items/styles/supported metadata, while
the selected provider config supplies execution parameters/quality/concurrency/
reference settings. Synchronize parameters.style_prompt to that source pool's
first style. Cross-provider explicit item canvases map by existing orientation to
target sizes; omitted canvases remain omitted, same-provider custom sizes remain
unchanged. This detached projection never rewrites saved source configurations.
All modes require two free slots in the per-owner ten-unfinished-run limit.
Check coherent selected views/reviewed traits and recheck under a write transaction;
insert both frozen runs, media dependencies and launch, or none. Existing schedulers run
the selected lanes independently after commit; queue waits are allowed. GPT freezes
all four selected references in new mode (three in legacy mode); Precise
rotates the same frozen set one reference per item.

An exact retry with the original operation id and draft version returns the
original branch ids even after later mode/config edits, provider removal, restart
or run progress. Replay precedes current version/provider/config validation. Changed id reuse
conflicts. Uncertain clients reconcile the same identity instead of inventing
another one. Later workflow edits never alter accepted definitions. A deleted
completed branch retains its nonnull id with a null run in launch history; it is
not recreated. `WorkflowLaunch.gpt_run_id` and `novelai_run_id` are required nullable
strings; at least one is nonnull for historical compatibility. These legacy field
names identify source content slots; actual providers come from returned run lanes.
New acceptance always supplies both ids. Previously accepted single launches remain
single forever, including retry; a null historical id has a null run. Do not add
a missing counterpart, dummy run or sentinel id. The database
enforces `CHECK(gpt_run_id IS NOT NULL OR novelai_run_id IS NOT NULL)`.
Existing per-run Stop, review, caption edits, discard and export remain owners
of those actions. Stopping one branch does not stop its sibling.

Preparation settings carry an optional `provider` (`gpt` default, omitted;
`gemini` renders views on the Gemini lane with Gemini canvases, `quality` is
ignored and frozen as `high`). `prepare()` requires the selected provider
(503 `<provider>_image_unavailable`); dispatch waits on that lane's health.

`/api/capabilities` adds `novelai_images` and `trait_advice` alongside existing
GPT flags, plus `gemini_image` / `gemini_image_model` / `gemini_concurrency_max`. These report configuration, not upstream health or generated quality.

### Browser lifecycle and presentation

The workflow owns a lazy native dialog and dedicated MobX store. The existing
canvas, ordinary draft and standalone dataset flow remain mounted underneath.
The dialog provides saved names and three stages, with independent per-view
history/correction controls, confirmed-front then remaining-view actions,
unified design notes and an explicit legacy upgrade, explicitly applied
bilingual advice and separate
content/style editors plus used-provider settings. The final “训练集” stage saves
“全用 GPT / 全用 NovelAI / 分别使用 GPT 和 NovelAI / 全用 Gemini”. Always show both source
content/style editors; defaults/categories/resets follow their original library.
Execution settings are shown once per used provider and shared by both content
pools in all-one mode. Counts/validation use actual execution sample count/settings.
Switching mode retains both configs and does not itself invalidate view/trait
review. Action labels explain both retained datasets. History uses actual run lane
for provider labels, independently of draft mode or legacy field names; distinguish
content slots. Historical singles/deleted runs remain readable, with content-slot
labels and the existing deleted message where actual run state is unavailable.
Browser guards reject
both-null ids, invalid UUIDs, runs without an id and mismatched run ids. Defaults reuse
`defaultCharacterStyles('gpt'|'precise')` and the existing 76/93-item libraries.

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

### Key traits, exclusions, similar characters and presets (2026-11-23)

- Draft `key_traits` (≤300) and `avoid_traits` (≤500) are optional comma-separated
  tags, omitted from canonical JSON when empty (legacy save/launch identities and
  snapshots stay byte-identical). Comment lines are rejected. Editing them does
  not clear trait review.
- Launch freezes them per execution lane. GPT: `character.key_traits` /
  `avoid_traits` → `ReferenceUse` → `gpt_prompt` adds "Key identity features
  (must be clearly visible and exact): …" and "Do not draw: …" after
  `Character:`. NovelAI (precise): `traits + ", 1.2::<key>::"` (over 1000 chars →
  422 `workflow_traits_too_long`) and `avoid_traits` appended to that branch's
  `negative_prompt`; `key_traits`/`avoid_traits` on non-GPT character requests
  or references are rejected. Captions drop the whole trait prefix including the
  weighted group (`plainPromptTags`), so key traits bind to the trigger.
- `GET /api/character-workflows/{id}/similar` → `{items: [{id, name, shared,
  suggestions}]}` (≤5): other own workflows whose weight-free traits+key tags
  share ≥3 tags or any hair/eye/hairstyle tag. `suggestions` = their key traits
  (else their hairstyle tags) absent from this workflow. Reads saved drafts via
  `json_extract`, owner-scoped, no provider call.
- The traits step can create a ComfyUI character preset through the existing
  preset API: positive = weight-free traits with key traits as `(tag:1.3)`,
  negative = exclusions; refuses an existing preset name.

## 4. Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Foreign/missing workflow, revision or launch | Owner-safe 404 |
| Missing session / invalid mutation Origin | Existing 401 / 403 |
| Stale draft or changed input with reused operation id | 409; no replacement or new paid attempt |
| Active preparation for the same view | 409; other views/history remain intact |
| Linked source/result deletion or purge | 409; dependency remains usable |
| Fewer than two unfinished-run slots, any mode | 409; no run or launch inserted |
| Incomplete/stale required views / blank or unreviewed traits | 422; no run or launch inserted |
| Four-mode dependent preparation without front/notes or mixed front batch | 422 before any paid admission |
| Invalid either content pool, or used execution settings/Precise model | 422 before provider execution |
| Unused provider service/execution settings unavailable | Does not block; its source content still must be valid |
| Invalid `dataset_mode` | 422 model validation; no draft/launch mutation |
| Advice application from another selected view set | Reject; preserve current draft and advice history |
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
- Good: select all NovelAI with retained reviewed views; both original content
  pools use NovelAI settings, without a GPT dataset service or executable GPT settings.
  View preparation/corrections still use GPT.
- Bad: silently select a newly completed revision, overwrite manual text with
  late advice, or independently POST the two datasets from the browser.

## 6. Tests Required

Automated tests must use disposable synthetic SQLite/files, fake image/advice
providers and existing offline HTTP boundaries (never connect tests to production
data). For ad-hoc inspection outside tests, real character-workflow tables and
view revision images are allowed per `AGENTS.md` (updated 2026-12-15); style
prompts, style images, image links, and credentials remain forbidden.

- Synthetic schema16-to17 migration preserves revision rowids, all columns,
  indexes, foreign keys, queued work, dependency/history links and legacy
  create/preparation retry identities; repeat migration is idempotent.
- Synthetic schema18-to19 migration preserves explicit launch rowids, every
  column including canonical request/snapshot text, composite PK and workflow FK;
  repeated migration is idempotent, single-branch inserts work, both-null fails,
  and a failed rebuild rolls back schema/version/data atomically.
- Migration/readiness and save/restore preserve settings, revision selections,
  advice history and run links; stale saves and foreign-owner ids fail safely.
- Atomic batch/idempotency and per-view active limits; correction affects only
  its requested view and never auto-selects a result.
- Initial and corrected preparation prompts enforce the view-specific pose (standing A-pose for front/back, upright arms-down 90° side profile for left/right/side),
  anatomical left/right, true occlusion, garment front/back structure and
  each strict view. Frozen original/front/base ordering and later draft
  front/notes edits cannot alter queued or accepted operations. Fake transport verifies the selected preparation quality
  reaches the GPT request; saved non-default qualities remain usable.
- Claim/restart and shutdown distinguish queued from uncertain claimed work;
  no uncertain paid operation is replayed.
- Resolver validates origins, digest, owner and availability; linked source
  deletion and preparation-result purge fail without deleting private bytes.
- Advice results stay historical, stale application fails, and explicit manual
  review allows launch without another advice call.
- Every mode creates two distinct content runs with original items/styles and
  actual selected providers/settings/reference projection. Inactive execution
  errors do not block, but both content pools remain validated. Cross-provider
  explicit orientation canvases map to target sizes, absent/same-provider canvases
  and saved configs remain unchanged. Nine unfinished runs refuse every mode;
  eight allow both; injected second-run failure rolls back the entire transaction.
- Retries after mode edits, provider loss, deletion and restart return original
  ids without recreation, including previously accepted historical single runs.
- Missing/default-both draft mode has identical legacy canonical JSON; all-one
  provider mode survives save/reopen without clearing review or either config.
- Synthetic dual-lane execution must show GPT receives the complete frozen
  required view set and Precise receives its single-reference rotation; later draft changes
  cannot change accepted references, traits or styles. Nested editor draws and
  unselected rows must survive save/reentry.
- Legacy JSON omission, ordinary request rejection, manual-only entry filter,
  existing standalone datasets/review/export and deterministic OpenAPI regress.
- Frontend verification is offline `npm test` (`node --test`), source review,
  ESLint/TypeScript and an environment-free staged build. No browser E2E tests
  or paid probes.

## 7. Wrong vs Correct

Wrong:
```typescript
await api.createDataset(gptDraft)
await api.createDataset(novelaiDraft)
```

Correct: save the workflow draft, await its acknowledged version, then submit
one workflow launch operation. Reconcile that same identity after uncertainty.
The backend inserts both source content definitions in one transaction, routed
through the selected provider(s).

Wrong: select all GPT by filtering away the NovelAI content pool.
Correct: keep both source pools and project each through GPT execution settings;
provider selection must never discard training content.

Wrong: treat every null run as an unrequested branch or rebuild it on retry.
Correct: derive requested branches from their retained ids; null run with a
nonnull id means deleted, and original operation replay never creates replacement work.

Wrong: replay every claimed preparation/advice record after restart.
Correct: resume only unclaimed pending work and preserve uncertain outcomes
for explicit user-directed retry with a new identity.


### Shadowless preparation lighting & dual/triple provider mixing (2026-12-10)

- Preparation prompts (`gpt_images.preparation_prompt`) explicitly strip scene
  lighting, cast shadows, rim light, glow effects and colored ambient tint from
  source images while preserving linework, facial proportions, material
  distinctions and true base (local) colours under flat, soft, shadowless
  neutral white studio lighting with no ground shadow beneath the feet.
  Corrections inherit the same flat shadowless lighting constraint.
- `WorkflowDraft.dataset_mode` adds `gpt_gemini` (pool 1 on GPT, pool 2 on
  Gemini, using `draft.gemini` when set else `draft.gpt` execution settings) and
  `all` (triple mix: pool 1 on GPT, pool 3 `draft.gemini` on Gemini, pool 2 on
  NovelAI, inserting three runs atomically in one transaction and requiring
  three free queue slots). `draft.gemini` is omitted when null to preserve
  legacy canonical bytes.
- Migration 31 (`0031_workflow_gemini_branch.sql`) adds nullable
  `gemini_run_id TEXT` to `character_workflow_launches`; `WorkflowLaunch`
  exposes `gemini_run_id` / `gemini_run` (default null) and requires at least
  one nonnull branch id across `gpt_run_id`, `gemini_run_id` and
  `novelai_run_id`.
- New NovelAI Precise workflow/standalone defaults set `precise_fidelity = 0.85`
  so style pools are not over-locked to reference rendering; saved drafts stay
  authoritative.
- Gemini view preparation (`gemini_images.gemini_preparation_parts`) uses interleaved role-labeled image parts, front-loads and recency-checks the user's revision instruction and confirmed design notes (explicitly overriding conflicting reference details), and sets `thinkingConfig.thinkingLevel = HIGH` with `responseModalities = [TEXT, IMAGE]` on `gemini-3.1-flash-image*`.
- View preparation no longer asks GPT or Gemini to preserve the source images' rendering/art style: both `gpt_images.preparation_prompt` and `gemini_images.gemini_preparation_parts` standardize views to a clean, flat-color, completely unshaded anime character design sheet on a solid pure-white background (zero shading/shadows/ambient occlusion), taking only character identity, proportions, outfit/hair design and true base local colours from references.

### Local view transform, reference import and side-by-side compare (2026-12-10)

- `POST /api/character-workflows/{id}/revisions/{revision_id}/transform`
  (`{operation_id, action: 'mirror'|'copy', target_view?}`) creates a zero-cost
  local immutable `WorkflowRevision` (HTTP 201) without any paid provider call:
  `mirror` horizontally flips the PNG (`ImageOps.mirror`), `copy` copies bytes
  to a different target view (`left` ↔ `right`). Non-front targets in four-view
  mode bind to the current confirmed front and `design_notes` so the result can
  be selected immediately. Never auto-selects; idempotent per `operation_id`.
- `POST /api/character-workflows/{id}/revisions/import-reference`
  (`{operation_id, view, reference_id}`) imports an owner reference-library
  image as a local PNG `WorkflowRevision` (HTTP 201), enabling manual external
  retouching or existing clean sheets without paid regeneration.
- Browser UI adds one-click horizontal mirror, left↔right mirror/copy, PNG
  download, save-to-reference-library, import-from-reference-library and a
  side-by-side full-image comparison dialog for confirmed views.

### Outfit-fidelity view preparation & direct candidate revision (2026-12-14)

- Both `gpt_images.preparation_prompt` and `gemini_images.gemini_preparation_parts`
  frame view preparation as exact outfit reproduction (not a loose brand-new
  redesign): they front-load user revision instructions and confirmed design
  notes, explicitly index attached sources/front/base images, designate the
  confirmed front view as the primary visual anchor for dependent views, and
  enforce garment fidelity rules (no auto-symmetrization of asymmetric clothing
  under A-pose, strict cape/loose-sleeve vs bare-skin separation, exclusion of
  background furniture/props/VFX from clothing, seam/pattern retention under
  flat unshaded colouring, and localized preservation of unchanged accurate
  regions during base-revision edits).
- GPT `/images/edits` multipart fields remain unchanged (no unverified extra
  relay parameters).
- Browser UI places unified `design_notes` above the `front` preparation action
  (matching the backend, which already forwards `design_notes` to `front`) and
  adds a direct “基于此版本回改” action on every succeeded revision card.

### Complex-outfit dataset & workflow guardrails (2026-12-14)

- Dataset `gpt_images.gpt_prompt` (shared by GPT and Gemini dataset lanes)
  explicitly preserves anatomical left/right outfit asymmetry without
  swapping or auto-symmetrizing, and instructs unspecified-scene items to
  use clean plain, soft neutral or varied simple everyday backgrounds rather
  than repeatedly inventing ornate thematic temples, palaces, waterfalls,
  floating petals or light beams matched to the outfit.
- Both `gpt_images.preparation_prompt` and `gemini_images.gemini_preparation_parts`
  add natural-gravity resting hair/drape guidance (unless design notes or
  revision instructions explicitly ask for floating/windblown hair) and
  exclude floating creatures, butterflies, drifting petals and sparkles from
  attaching to hair, horns, antlers, headwear or clothing.
- Browser workflow UI adds: one-click sync from `corrections.front` into
  unified `design_notes` (plus a reminder when front notes are detailed but
  unsynced); non-blocking warnings when `traits` has fewer than 3 tags;
  explicit match/stale badges, automatic revision-list expansion and
  compatible-first sorting on four-view dependent cards; and a one-click
  “复杂服饰推荐勾选” action in Stage 3 that deselects extreme pose
  categories (`ground`/`yoga`/`fold`/`combat`) while preserving custom and
  recipe entries.
