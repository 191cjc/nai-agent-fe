# Character workflow API wire shapes

Stable backend/frontend contract. All keys snake_case. UUID strings. Epoch-second timestamps.
Existing `GenerationRequest`, `DatasetItem`, `TraitTranslation`, `TraitAdviceResult`, `RunState` types reused.
All collections `{items: [...], next_offset: number | null}` with `limit=20` (1..100), `offset=0`.

## Draft and saving

`WorkflowDraft`:
```
{
 source_reference_ids: string[], // 0..4 original library ids; preparation requires 1..4
 selected_views: {front: string|null, side: string|null, back: string|null},
 corrections: {front: string, side: string, back: string},
 traits: string, // <=1000, may be empty while drafting
 translations: TraitTranslation[],
 traits_reviewed_fingerprint: string|null,
 preparation: {width: 1024, height: 1536, quality: 'low'|'medium'|'high'},
 gpt: WorkflowProviderConfig|null,
 novelai: WorkflowProviderConfig|null
}
```
`WorkflowProviderConfig` = `{parameters: GenerationRequest, items: DatasetItem[], styles: string[], gpt_concurrency?: number|null, gpt_quality?: 'low'|'medium'|'high'|null, precise_type?: 'character'|'style'|'character&style'|null, precise_strength?: number|null, precise_fidelity?: number|null, editor_entries?: WorkflowEditorEntry[]|null}`. Draft configs may be null before user initializes existing defaults. Config parameters have empty positive_prompt, no reference/experiment/preparation, and style_prompt=styles[0]. Backend validates full dataset definitions at launch.

POST `/api/character-workflows` body `{id, name, draft}` → 201 `WorkflowDetail`. Exact idempotency; changed id reuse 409.
PUT `/api/character-workflows/{id}` body `{expected_version, name, draft, apply_advice_id?: string|null, acknowledge_traits?: boolean}` → `WorkflowDetail`.
GET detail → `WorkflowDetail`:
```
{id, name, version, draft, created_at, updated_at,
 selection_fingerprint: string|null,
 selected_revisions: WorkflowRevision[], // <=3
 active_revisions: WorkflowRevision[] // <=3
}
```
When selecting a different trio, server clears review fingerprint, preserving traits/translations. `acknowledge_traits: true` reviews nonblank current traits against complete selected trio. `apply_advice_id` validates current fingerprint, replacing draft traits/translations with saved suggestion and marks reviewed. UI explicit append may edit fields and acknowledge instead.
GET collection → page of `{id,name,version,created_at,updated_at}`.

`WorkflowEditorEntry` preserves `{id: string, category: string, prompt: string, selected: boolean, characters?: string[]|null, draws?: {partition:string,option:string,label:string}[]|null, styleEdits?: {add:string[],remove:string[]}|null, recipe?: {id:string,name:string}|null, shape?: 'portrait'|'square'|'landscape'|null}`. Optional editor keys may return null and must normalize to absent in frontend editor objects. Maximum 4000 entries; editor metadata never enters provider definitions.

## Preparation and revision history

POST `/api/character-workflows/{id}/preparations`:
`{operation_id, expected_version, views: ('front'|'side'|'back')[], base_revision_id?: string|null, instruction?: string}`.
`views` unique 1..3; correction/base only with one view. Frozen original refs and draft preparation settings. 202 `{operation_id, revisions: WorkflowRevision[]}`. Exact retry returns original revisions, conflicting reuse 409. No draft auto-selection.
GET revisions page optionally `?view=front`. GET `/api/character-workflows/{workflow_id}/revisions/{revision_id}` returns one owner-scoped `WorkflowRevision` for polling historical in-flight versions. No dedicated preparation operation route.

`WorkflowRevision`:
```
{id, workflow_id, operation_id, view, parent_revision_id: string|null,
 status: 'queued'|'claimed'|'succeeded'|'failed', job_id: string|null,
 instruction: string, source_references: ReferenceImageUse[],
 sha256: string|null, error_code: string|null, created_at, updated_at,
 image_url: string|null, thumbnail_url: string|null}
```
URLs `/api/character-workflow-references/{revision_id}/image` and `/thumbnail` appear only on success. Resolve via authenticated existing client. Pinned workflow reference `{id: revision_id, sha256, origin: 'workflow'}`; legacy library `{id,sha256}` omits origin. New `GenerationRequest.preparation` optional `{workflow_id,revision_id,view,source_references,base_reference,instruction,quality}`; ordinary client endpoints reject it. History frontend must open workflow for preparations instead of ordinary draft restoration.

## Advice

POST `/api/character-workflows/{id}/advice` body `{operation_id, expected_version}` → 202 `WorkflowAdvice`.
GET collection page, GET `.../advice/{operation_id}` → `WorkflowAdvice`:
`{id, workflow_id, status: 'queued'|'claimed'|'succeeded'|'failed', fingerprint, result: TraitAdviceResult|null, error_code: string|null, created_at, updated_at}`.
No auto-apply. Explicit PUT apply/acknowledge as above. Claimed restart uncertainty is failed `outcome_unknown`.

## Launch pair

POST `/api/character-workflows/{id}/launches` body `{operation_id, expected_version}` → 202 `WorkflowLaunch`.
GET collection page and GET `.../launches/{launch_id}` → same:
```
{id, workflow_id, draft_version, gpt_run_id, novelai_run_id,
 gpt_run: RunState|null, novelai_run: RunState|null, created_at}
```
Null run denotes deleted branch. No implicit recreation. Existing run routes poll/stop/review/export. Same id+original version returns original pair after edits/progress.

Capabilities retains `gpt_image`/`gpt_image_model`/`gpt_concurrency_max` and adds `novelai_images: boolean`, `trait_advice: boolean` (configuration only).

Errors: ApiError standard. 404 ownership; 409 stale/id-conflict/active/in-use/queue-full; 422 incomplete/not-reviewed/invalid definition; 503 provider/storage/readiness.
