import type { DatasetItem, ExperimentRunState, GenerationRequest, ReferenceImageUse, TraitAdviceResult } from './api'
import type { DatasetEntry } from './dataset-run'

export const WORKFLOW_VIEWS = ['front', 'left', 'back', 'right'] as const
export const LEGACY_WORKFLOW_VIEWS = ['front', 'side', 'back'] as const
export type WorkflowView = typeof WORKFLOW_VIEWS[number] | 'side'
export const VIEW_LABELS: Record<WorkflowView, string> = { front: '正面', left: '角色左侧', back: '背面', right: '角色右侧', side: '原侧面' }
export type WorkflowStatus = 'queued' | 'claimed' | 'succeeded' | 'failed'
/** Pydantic restores omitted editor metadata as null; normalize before editor use. */
export type WorkflowEditorEntry = Omit<DatasetEntry, 'characters' | 'draws' | 'styleEdits' | 'negativeEdits' | 'recipe'> & {
  characters?: DatasetEntry['characters'] | null
  draws?: DatasetEntry['draws'] | null
  styleEdits?: DatasetEntry['styleEdits'] | null
  negativeEdits?: DatasetEntry['negativeEdits'] | null
  recipe?: DatasetEntry['recipe'] | null
}
export interface WorkflowProviderConfig {
  parameters: GenerationRequest
  items: DatasetItem[]
  styles: string[]
  editor_entries?: WorkflowEditorEntry[] | null
  gpt_concurrency?: number | null
  gpt_quality?: 'low' | 'medium' | 'high' | null
  precise_type?: 'character' | 'style' | 'character&style' | null
  precise_strength?: number | null
  precise_fidelity?: number | null
}
export interface WorkflowDraft {
  source_reference_ids: string[]
  view_mode?: 'three' | 'four'
  /** Execution routing: both (GPT+NAI), gpt_gemini (GPT+Gemini), all (GPT+Gemini+NAI), or single-provider. */
  dataset_mode?: 'both' | 'gpt_gemini' | 'all' | 'gpt' | 'gemini' | 'novelai'
  design_notes?: string
  selected_views: Record<typeof LEGACY_WORKFLOW_VIEWS[number], string | null> & Partial<Record<'left' | 'right', string | null>>
  corrections: Record<typeof LEGACY_WORKFLOW_VIEWS[number], string> & Partial<Record<'left' | 'right', string>>
  traits: string
  /** Optional; omitted when empty to keep legacy identities. */
  key_traits?: string
  avoid_traits?: string
  translations: TraitAdviceResult['translations']
  traits_reviewed_fingerprint: string | null
  /** provider omitted = GPT; quality applies to GPT only and keeps its saved value for Gemini. */
  preparation: { width: number; height: number; quality: 'low' | 'medium' | 'high'; provider?: 'gpt' | 'gemini' }
  gpt: WorkflowProviderConfig | null
  gemini?: WorkflowProviderConfig | null
  novelai: WorkflowProviderConfig | null
}
export interface WorkflowSummary {
  id: string; name: string; version: number; created_at: number; updated_at: number
}
export interface WorkflowDetail extends WorkflowSummary {
  draft: WorkflowDraft
  selection_fingerprint: string | null
  selected_revisions: WorkflowRevision[]
  active_revisions: WorkflowRevision[]
}
export interface WorkflowRevision {
  id: string; workflow_id: string; operation_id: string; view: WorkflowView
  parent_revision_id: string | null; status: WorkflowStatus; job_id: string | null
  instruction: string; source_references: ReferenceImageUse[]; sha256: string | null
  front_reference?: ReferenceImageUse | null; design_notes?: string
  error_code: string | null; created_at: number; updated_at: number
  image_url: string | null; thumbnail_url: string | null
}
export interface WorkflowAdvice {
  id: string; workflow_id: string; status: WorkflowStatus; fingerprint: string
  result: TraitAdviceResult | null; error_code: string | null; created_at: number; updated_at: number
}
export interface WorkflowLaunch {
  id: string; workflow_id: string; draft_version: number; created_at: number
  gpt_run_id: string | null; gemini_run_id?: string | null; novelai_run_id: string | null
  gpt_run: ExperimentRunState | null; gemini_run?: ExperimentRunState | null; novelai_run: ExperimentRunState | null
}
export interface SimilarWorkflow { id: string; name: string; shared: string[]; suggestions: string[] }
export interface WorkflowPage<T> { items: T[]; next_offset: number | null }
export interface WorkflowSave {
  expected_version: number; name: string; draft: WorkflowDraft
  apply_advice_id?: string; acknowledge_traits?: boolean
}
export interface WorkflowOperation { operation_id: string; expected_version: number }
export interface WorkflowPreparation extends WorkflowOperation {
  views: WorkflowView[]; base_revision_id?: string | null; instruction?: string
}
export interface WorkflowPreparationResult { operation_id: string; revisions: WorkflowRevision[] }
export interface WorkflowRevisionTransform { operation_id: string; action: 'mirror' | 'copy'; target_view?: WorkflowView | null }
export interface WorkflowRevisionImport { operation_id: string; view: WorkflowView; reference_id: string }
export function workflowActive(status: WorkflowStatus): boolean { return status === 'queued' || status === 'claimed' }

export function workflowViews(draft: Pick<WorkflowDraft, 'view_mode'>): readonly WorkflowView[] {
  return draft.view_mode === 'four' ? WORKFLOW_VIEWS : LEGACY_WORKFLOW_VIEWS
}

/** Keep new empty defaults out of legacy operation/save identities. */
export function workflowDraftPayload(draft: WorkflowDraft): WorkflowDraft {
  const result = { ...draft, selected_views: { ...draft.selected_views }, corrections: { ...draft.corrections }, preparation: { ...draft.preparation } }
  if (result.preparation.provider === undefined || result.preparation.provider === 'gpt') delete result.preparation.provider
  if (result.view_mode !== 'four') delete result.view_mode
  if (result.dataset_mode === undefined || result.dataset_mode === 'both') delete result.dataset_mode
  if (!result.design_notes) delete result.design_notes
  if (!result.key_traits) delete result.key_traits
  if (!result.avoid_traits) delete result.avoid_traits
  if (result.gemini == null) delete result.gemini
  for (const view of ['left', 'right'] as const) {
    if (result.selected_views[view] == null) delete result.selected_views[view]
    if (!result.corrections[view]) delete result.corrections[view]
  }
  return result
}
