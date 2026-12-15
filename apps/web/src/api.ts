import { xhrUpload } from './upload-xhr'
import type { GlossaryEntry, GlossaryImportItem, GlossaryImportMode, GlossaryImportResult, GlossarySnapshot } from './glossary'
import { isRecipeSnapshotList } from './recipe-snapshots'
import { isSnapshot, isSnapshotPage, validRequestSections, type PromptSections, type PromptSnapshot, type PromptSnapshotCreate, type PromptSnapshotPage } from './prompt-sections'
import type { DatasetDraw, DatasetRecipeSnapshot, PartitionGroup, RecipeReference, Recipe, RecipeSummary, SampleResult, StoredRecipe, StyleEdits } from './recipe'
import { workflowDraftPayload, type WorkflowAdvice, type WorkflowDetail, type WorkflowDraft, type WorkflowLaunch, type WorkflowOperation, type WorkflowPage, type WorkflowPreparation, type WorkflowPreparationResult, type WorkflowRevision, type WorkflowRevisionImport, type WorkflowRevisionTransform, type WorkflowSave, type WorkflowSummary, type WorkflowView, type SimilarWorkflow } from './character-workflow-types'
export type { PromptSections, PromptSnapshot, PromptSnapshotCreate, PromptSnapshotEntry, PromptSnapshotSummary, PromptSnapshotPage } from './prompt-sections'

export interface UserInfo {
  id: string
  label: string
}

export interface UserPreferences {
  last_recipe_novelai: string | null
  last_recipe_comfy: string | null
  last_comfy_server_id: string | null
}

export interface AccountBalance {
  fixed: number
  purchased: number
  total: number
  fetched_at: number
}

export interface CharacterPrompt {
  prompt: string
  x?: number
  y?: number
}

export interface ExperimentWeight {
  tag_index: number
  label: string
  weight: string
}

export interface DatasetItem {
  id: string
  /** Shared scene; on multi-person items each person lives in `characters`. */
  prompt: string
  characters?: CharacterPrompt[]
  /** Optional per-item canvas (both or neither); absent uses the run size. */
  width?: number
  height?: number
  /** Random-recipe items: frozen draws, per-item style/negative edits and source recipe. */
  draws?: DatasetDraw[]
  style_edits?: StyleEdits
  negative_edits?: StyleEdits
  recipe?: RecipeReference
}

export interface RerunEdits {
  prompt?: string
  style_prompt?: string
  /** Multi-person groups: one prompt per person, same order and count; positions are kept. */
  characters?: string[]
}

export interface ReferenceImageUse {
  id: string
  sha256: string
  origin?: 'library' | 'workflow'
}

/** Frozen reference images for one character dataset group; bytes stay on the server. */
export interface ReferenceUse {
  mode: 'vibe' | 'img2img' | 'gpt' | 'gemini' | 'precise'
  images: ReferenceImageUse[]
  strength?: number | null
  noise?: number | null
  information_extracted?: number | null
  reference_strength?: number | null
  gpt_quality?: 'low' | 'medium' | 'high' | null
  /** Precise Reference only (NovelAI director reference, V4.5). */
  precise_type?: PreciseType | null
  precise_strength?: number | null
  precise_fidelity?: number | null
  /** GPT and Gemini only: identity tags stressed in the instruction and tags it must not draw. */
  key_traits?: string | null
  avoid_traits?: string | null
}

export type PreciseType = 'character' | 'style' | 'character&style'

export interface Capabilities {
  gpt_image: boolean
  gpt_image_model: string | null
  /** Server cap for one GPT run's concurrency (absent on older servers). */
  gpt_concurrency_max?: number | null
  /** Gemini image relay configured (absent on older servers = unavailable). */
  gemini_image?: boolean
  gemini_image_model?: string | null
  /** Server cap for one Gemini run's concurrency. */
  gemini_concurrency_max?: number | null
  novelai_images?: boolean
  trait_advice?: boolean
}

export interface ReferenceImage {
  id: string
  sha256: string
  mime_type: 'image/png' | 'image/jpeg'
  width: number
  height: number
  byte_size: number
  source: 'upload' | 'result'
  created_at: number
}

export interface TraitAdviceResult {
  suggestion: string
  translations: { tag: string; translation: string }[]
}

export interface CharacterRunRequest {
  traits: string
  mode: 'vibe' | 'img2img' | 'gpt' | 'gemini' | 'precise'
  reference_ids: string[]
  strength?: number
  noise?: number
  information_extracted?: number
  reference_strength?: number
  gpt_quality?: 'low' | 'medium' | 'high'
  precise_type?: PreciseType
  precise_strength?: number
  precise_fidelity?: number
  key_traits?: string
  avoid_traits?: string
}

export interface CharacterRunPlan {
  traits: string
  mode: 'vibe' | 'img2img' | 'gpt' | 'gemini' | 'precise'
  references: ReferenceImageUse[]
  strength?: number | null
  noise?: number | null
  information_extracted?: number | null
  reference_strength?: number | null
  gpt_quality?: 'low' | 'medium' | 'high' | null
  precise_type?: PreciseType | null
  precise_strength?: number | null
  precise_fidelity?: number | null
  key_traits?: string | null
  avoid_traits?: string | null
}

export interface StudioRandomItem {
  id: string
  prompt: string
  characters?: CharacterPrompt[]
  prompt_sections?: PromptSections | null
  width?: number
  height?: number
  draws?: readonly DatasetDraw[]
  style_edits?: StyleEdits
  negative_edits?: StyleEdits
  recipe?: RecipeReference
}

export interface ExperimentContext {
  id: string
  ordinal: string
  total: string
  /** Absent for style weight groups; dataset/studio_random groups carry one item and no weights. */
  kind?: 'dataset' | 'studio_random'
  item?: DatasetItem
  studio_item?: StudioRandomItem
  weights: ExperimentWeight[]
  /** Dataset/studio-random: an owner re-run of this ordinal (new random seed); names the replaced job. */
  rerun_of?: string
}

export interface GenerationRequest {
  prompt_comments?: boolean
  positive_prompt: string
  style_prompt: string
  character_prompts: CharacterPrompt[]
  auto_character_position?: boolean
  negative_prompt: string
  model: string
  width: number
  height: number
  steps: number
  cfg_scale: number
  sampler: string
  seed: number | null
  sample_count: number
  quality: boolean
  experiment?: ExperimentContext | null
  prompt_sections?: PromptSections | null
  reference?: ReferenceUse | null
  preparation?: {
    workflow_id: string; revision_id: string; view: WorkflowView
    source_references: ReferenceImageUse[]; base_reference: ReferenceImageUse | null; instruction: string
    front_reference?: ReferenceImageUse | null; design_notes?: string
    quality: 'low' | 'medium' | 'high'
  } | null
}

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed'

export interface HistoryItem {
  id: string
  parameters: GenerationRequest
  status: JobStatus
  created_at: number
  updated_at: number
  effective_seed: number
  error_code: string | null
  image_count: number
}

export interface GenerationView extends HistoryItem {
  image_urls: string[]
  result_expires_at: number | null
  provider_request: Record<string, unknown> | null
  /** Owner review marks: exports skip these image indexes. */
  discarded_images?: number[]
  /** Reversible horizontal mirrors of original training-image indexes. */
  mirrored_images?: number[]
  /** Permanently unavailable original image indexes; original URL slots never shift. */
  purged_images?: number[]
  /** Purged indexes whose physical cleanup needs an explicit retry. */
  purge_pending_images?: number[]
  /** Training-set groups: owner-edited training caption (content tags); null = derived from the item. */
  caption_override?: string | null
  /** Accepted per-image training-word edits keyed by original image index; absent = none. */
  caption_tag_edits?: Record<string, CaptionTagEdit>
}

/** One image's training-word edits, applied after its group caption on export. */
export interface CaptionTagEdit { add: string[]; remove: string[] }

export type ReviewAction = 'discard' | 'add_tags' | 'remove_tags' | 'mirror'
export type ReviewItemStatus = 'pending' | 'accepted' | 'rejected'
export type ReviewDecision = 'accept' | 'reject' | 'undo'
export type ReviewSort = 'item' | 'score_asc' | 'score_desc'

/** An imported training-set change request (scorer/tagger output awaiting owner review). */
export interface ReviewRequestSummary {
  id: string
  title: string
  source: string
  thresholds: Record<string, number>
  score_keys: string[]
  /** This request's additions to the owner's global tag filter. */
  tag_filter: string[]
  created_at: number
  item_count: number
  pending_count: number
  accepted_count: number
  rejected_count: number
  action_counts: Partial<Record<ReviewAction, number>>
}

export interface ReviewRequestPage { items: ReviewRequestSummary[]; next_offset: number | null }

export interface ReviewItem {
  item_no: number
  job_id: string
  image_index: number
  action: ReviewAction
  tags: string[]
  scores: Record<string, number>
  reason: string | null
  status: ReviewItemStatus
  decided_at: number | null
  /** Accepted tag items: tags actually applied (item tags minus filtered); otherwise null. */
  applied_tags: string[] | null
  image_url: string
  experiment_id: string | null
  ordinal: string | null
  discarded: boolean
  mirrored: boolean
  purged: boolean
}

export interface ReviewItemPage { items: ReviewItem[]; total: number; next_offset: number | null }

export interface ReviewItemQuery {
  action?: ReviewAction | null
  status?: ReviewItemStatus | null
  sort?: ReviewSort
  scoreKey?: string | null
  offset?: number
  limit?: number
}

export type ReviewDecisionTarget =
  | { item_nos: number[] }
  | { filter: { action?: ReviewAction | null; status?: ReviewItemStatus | null } }

export interface ReviewDecisionResult {
  accepted: number
  rejected: number
  reset: number
  unchanged: number
  failed: number
  /** Tags dropped by the tag filter across the items this call accepted. */
  filtered_tags: number
  /** Accepted items whose every tag was filtered (they change nothing). */
  fully_filtered: number
  failures: { item_no: number; code: string }[]
  items: { item_no: number; status: ReviewItemStatus; decided_at: number | null }[]
}

/** The owner's global tag filter for accepting training-word items. */
export interface ReviewTagFilter { patterns: string[]; updated_at: number | null }

export interface HistoryPage {
  items: HistoryItem[]
  next_offset: number | null
}

export interface ImagePurgeResult {
  deleted_images: number
  missing_images: number
  failed_images: number
}

export type ExperimentKind = 'style' | 'dataset' | 'studio_random'

export interface ExperimentSummary {
  id: string
  kind?: ExperimentKind
  total: string
  group_count: number
  /** All saved member rows, including reruns; freezes a bounded review pass. */
  member_count?: number
  completed_count: number
  image_count: number
  created_at: number
  updated_at: number
  /** Owner display name; null/absent when unnamed. */
  name?: string | null
  /** Training sets only: character sets use reference images. */
  dataset_type?: 'style' | 'character' | null
  /** First succeeded group whose first image is not discarded; its image may have expired. */
  cover_job_id?: string | null
  /** Orientation of the cover's original image zero; absent means unedited. */
  cover_mirrored?: boolean
}

/** Longest training-set name the server accepts (after whitespace is collapsed). */
export const MAX_EXPERIMENT_NAME = 80

export interface ExperimentPage {
  items: ExperimentSummary[]
  next_offset: number | null
}

/** A named grouping of saved training sets reviewed as one view (合集). */
export interface CollectionSummary extends ExperimentSummary {
  /** Ordered member training sets. */
  members: { id: string; name?: string | null }[]
}

export interface CollectionDetailPage {
  recipe_snapshots?: DatasetRecipeSnapshot[]
  summary: CollectionSummary
  items: GenerationView[]
  next_offset: number | null
}

/** What a dataset review grid/viewer pages through: one set or one collection. */
export type ReviewSource = { kind: 'experiment' | 'collection'; id: string }

/** Most training sets one collection may reference. */
export const MAX_COLLECTION_MEMBERS = 100

export interface ExperimentDetailPage {
  /** Complete frozen templates; provided only on the first metadata page. */
  recipe_snapshots?: DatasetRecipeSnapshot[]
  summary: ExperimentSummary
  items: GenerationView[]
  next_offset: number | null
}

export interface ExperimentRunRange {
  tag_index: number
  min: string
  max: string
  step: string
}

/** One source of a re-run batch: a finished group plus the owner's optional edits. */
export interface RerunBatchItem extends RerunEdits {
  job_id: string
  /** Image of the source to mark discarded when the server submits this re-run. */
  discard_index?: number
}

export interface RerunBatchCreate {
  id: string
  /** The training set every source group belongs to. */
  experiment_id: string
  items: RerunBatchItem[]
  name?: string
}

export interface ExperimentRunDefinition {
  /** Create-only template bodies, stored once; recurring run responses omit them. */
  recipe_snapshots?: DatasetRecipeSnapshot[]
  id: string
  /** "rerun": a server-side batch of re-runs of one training set's groups. */
  kind?: ExperimentKind | 'rerun'
  parameters: GenerationRequest
  ranges: ExperimentRunRange[]
  items?: DatasetItem[]
  studio_items?: StudioRandomItem[]
  styles?: string[] | null
  /** Request shape on create; the server answers with the frozen CharacterRunPlan. */
  character?: CharacterRunRequest | CharacterRunPlan | null
  /** Display name: sent on create, echoed by the queue listing; never frozen. */
  name?: string | null
  /** GPT and Gemini runs: items generated at once (sent on create; mutable while unfinished). */
  gpt_concurrency?: number
}

export type ExperimentLane = 'novelai' | 'gpt' | 'gemini'

export interface ExperimentRunState extends ExperimentRunDefinition {
  status: 'running' | 'stopping' | 'stopped' | 'completed'
  /** Execution lane: GPT and Gemini image runs each queue apart from NovelAI runs. */
  lane?: ExperimentLane
  /** Unfinished runs: 0 is executing in its lane, N waits behind N earlier runs. */
  queue_position?: number | null
  total: string
  next_ordinal: string
  processed_count: string
  succeeded_count: string
  failed_count: string
  current_ordinal: string | null
  current_job_id: string | null
  /** Accepted groups not yet counted; GPT runs may hold several at once. */
  in_flight_count?: number
  /** Running runs: epoch seconds the lane's provider stays paused after an outage (no new items start), null when not paused. */
  provider_paused_until?: number | null
  /** GPT and Gemini runs: owner-chosen concurrency, null = server maximum. */
  parallelism?: number | null
  /** Re-run batches: their training set and one source per ordinal. */
  rerun_experiment_id?: string | null
  rerun_items?: RerunBatchItem[] | null
  seed: number
  sample_count: number
  created_at: number
  updated_at: number
  error_code: string | null
}

export interface GenerationAccepted {
  id: string
  status: JobStatus
}

export interface TagCandidate {
  tag: string
  cn_name?: string | null
  category?: string | null
  is_nsfw?: boolean | null
  count?: number | null
  score?: number | null
  summary?: string | null
}

export interface SearchResults {
  results: TagCandidate[]
  source_url?: string
}

interface ErrorBody {
  code: string
  message: string
  retryable?: boolean
}

function readErrorBody(value: unknown): Partial<ErrorBody> {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) return {}
  const fields = value as Record<string, unknown>
  return {
    code: typeof fields.code === 'string' ? fields.code : undefined,
    message: typeof fields.message === 'string' ? fields.message : undefined,
    retryable: fields.retryable === true,
  }
}

function checkedRun(value: ExperimentRunState): ExperimentRunState {
  const decimal = (field: unknown, positive = false, maxDigits = 1000) => typeof field === 'string' && field.length <= maxDigits
    && (positive ? /^[1-9]\d*$/ : /^(0|[1-9]\d*)$/).test(field)
  const parameters = value?.parameters
  const valid = value && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(value.id)
    && ['running', 'stopping', 'stopped', 'completed'].includes(value.status)
    && decimal(value.total, true) && decimal(value.next_ordinal, true, 1001)
    && decimal(value.processed_count) && decimal(value.succeeded_count) && decimal(value.failed_count)
    && (value.current_ordinal === null || decimal(value.current_ordinal, true))
    && (value.current_job_id === null || typeof value.current_job_id === 'string')
    && (value.in_flight_count === undefined || (Number.isInteger(value.in_flight_count) && value.in_flight_count >= 0))
    && (value.parallelism === undefined || value.parallelism === null || (Number.isInteger(value.parallelism) && value.parallelism >= 1))
    && Number.isInteger(value.seed) && value.seed >= 1 && value.seed <= 4294967295
    && Number.isInteger(value.sample_count) && value.sample_count >= 1 && value.sample_count <= 8
    && Number.isFinite(value.created_at) && Number.isFinite(value.updated_at)
    && (value.error_code === null || typeof value.error_code === 'string')
    && parameters && typeof parameters.style_prompt === 'string' && typeof parameters.positive_prompt === 'string'
    && typeof parameters.negative_prompt === 'string' && typeof parameters.model === 'string' && typeof parameters.sampler === 'string'
    && typeof parameters.quality === 'boolean' && Number.isFinite(parameters.cfg_scale)
    && (parameters.auto_character_position === undefined || typeof parameters.auto_character_position === 'boolean')
    && [parameters.width, parameters.height, parameters.steps, parameters.sample_count].every(Number.isInteger)
    && (parameters.seed === null || Number.isInteger(parameters.seed))
    && Array.isArray(parameters.character_prompts) && parameters.character_prompts.every(character => character && typeof character.prompt === 'string'
      && (character.x === undefined || Number.isFinite(character.x)) && (character.y === undefined || Number.isFinite(character.y)))
    && validRequestSections(parameters)
    && (value.kind === undefined || value.kind === 'style' || value.kind === 'dataset' || value.kind === 'rerun' || value.kind === 'studio_random')
    && Array.isArray(value.ranges) && (value.kind === 'dataset' || value.kind === 'rerun' || value.kind === 'studio_random' ? value.ranges.length === 0 : value.ranges.length > 0)
    && value.ranges.every(range => range && Number.isInteger(range.tag_index)
      && typeof range.min === 'string' && typeof range.max === 'string' && typeof range.step === 'string')
    && (value.kind !== 'rerun' || (typeof value.rerun_experiment_id === 'string' && Array.isArray(value.rerun_items)
      && value.rerun_items.length > 0 && value.rerun_items.every(item => item && typeof item.job_id === 'string')))
    && (value.kind !== 'dataset' || (Array.isArray(value.items) && value.items.length > 0
      && value.items.every(item => item && typeof item.id === 'string' && typeof item.prompt === 'string'
        && (item.characters === undefined || (Array.isArray(item.characters) && item.characters.every(character => character && typeof character.prompt === 'string'))))))
    && (value.kind !== 'studio_random' || (Array.isArray(value.studio_items) && value.studio_items.length > 0
      && value.studio_items.every(item => item && typeof item.id === 'string' && typeof item.prompt === 'string')))
  if (!valid) throw new ApiFailure(0, 'invalid_response', '实验响应无效，请重新连接核对。')
  return value
}

function checkedHistoryItem<T extends HistoryItem>(item: T): T {
  if (!item?.parameters || !validRequestSections(item.parameters)) throw new ApiFailure(0, 'invalid_response', '保存的提示词分区无效，请重新加载。')
  return item
}

const workflowUuid = (value: unknown): value is string => typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(value)
function checkedWorkflowDetail(value: WorkflowDetail, id?: string): WorkflowDetail {
  const draft = value?.draft
  if (!workflowUuid(value?.id) || id !== undefined && value.id !== id || typeof value.name !== 'string'
    || !Number.isSafeInteger(value.version) || value.version < 1 || !draft || !Array.isArray(draft.source_reference_ids)
    || !draft.source_reference_ids.every(workflowUuid) || !draft.selected_views || !draft.corrections
    || !['front', 'side', 'back'].every(key => {
      const view = key as 'front' | 'side' | 'back'
      return (draft.selected_views[view] === null || workflowUuid(draft.selected_views[view])) && typeof draft.corrections[view] === 'string'
    }) || !['left', 'right'].every(key => {
      const view = key as 'left' | 'right'
      return (draft.selected_views[view] == null || workflowUuid(draft.selected_views[view]))
        && (draft.corrections[view] === undefined || typeof draft.corrections[view] === 'string')
    }) || draft.view_mode !== undefined && !['three', 'four'].includes(draft.view_mode)
    || draft.dataset_mode !== undefined && !['both', 'gpt_gemini', 'all', 'gpt', 'gemini', 'novelai'].includes(draft.dataset_mode)
    || draft.preparation?.provider !== undefined && !['gpt', 'gemini'].includes(draft.preparation.provider)
    || draft.design_notes !== undefined && (typeof draft.design_notes !== 'string' || draft.design_notes.length > 4000)
    || typeof draft.traits !== 'string' || !Array.isArray(draft.translations) || !draft.preparation
    || !Array.isArray(value.selected_revisions) || !Array.isArray(value.active_revisions)
    || !(value.selection_fingerprint === null || typeof value.selection_fingerprint === 'string')) {
    throw new ApiFailure(0, 'invalid_response', '工作流响应无效，请重新载入核对。')
  }
  for (const revision of [...value.selected_revisions, ...value.active_revisions]) checkedWorkflowOperation(revision, value.id)
  return value
}

function checkedWorkflowOperation<T extends WorkflowAdvice | WorkflowRevision | WorkflowLaunch>(value: T, workflowId: string, operationId?: string): T {
  if (!workflowUuid(value?.id) || value.workflow_id !== workflowId || operationId !== undefined && value.id !== operationId
    || !Number.isFinite(value.created_at)) throw new ApiFailure(0, 'invalid_response', '工作流操作响应无效，请核对同一操作。')
  if ('status' in value && !['queued', 'claimed', 'succeeded', 'failed'].includes(value.status)) {
    throw new ApiFailure(0, 'invalid_response', '工作流状态无效，请刷新核对。')
  }
  if ('view' in value && (!['front', 'left', 'back', 'right', 'side'].includes(value.view)
    || value.design_notes !== undefined && typeof value.design_notes !== 'string'
    || value.front_reference != null && (value.front_reference.origin !== 'workflow'
      || !workflowUuid(value.front_reference.id) || !/^[0-9a-f]{64}$/.test(value.front_reference.sha256)))) {
    throw new ApiFailure(0, 'invalid_response', '视图的方向或正面参考信息无效，请重新载入核对。')
  }
  return value
}

function checkedWorkflowLaunch(value: WorkflowLaunch, workflowId: string, operationId?: string): WorkflowLaunch {
  checkedWorkflowOperation(value, workflowId, operationId)
  const geminiId = value.gemini_run_id ?? null
  const geminiRun = value.gemini_run ?? null
  if (!(value.gpt_run_id === null || workflowUuid(value.gpt_run_id))
    || !(geminiId === null || workflowUuid(geminiId))
    || !(value.novelai_run_id === null || workflowUuid(value.novelai_run_id))
    || value.gpt_run_id === null && geminiId === null && value.novelai_run_id === null) {
    throw new ApiFailure(0, 'invalid_response', '训练集编号无效。')
  }
  if (value.gpt_run !== null && checkedRun(value.gpt_run).id !== value.gpt_run_id
    || geminiRun !== null && checkedRun(geminiRun).id !== geminiId
    || value.novelai_run !== null && checkedRun(value.novelai_run).id !== value.novelai_run_id) {
    throw new ApiFailure(0, 'invalid_response', '训练集编号不匹配。')
  }
  return value
}

/** Same-origin URL under the deployed base path (e.g. `/novelai`) for raw `src`/`href` use. */
export const webPath = (path: string): string => `${import.meta.env.BASE_URL.replace(/\/$/, '')}${path}`

export class ApiFailure extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly retryable = false,
    readonly retryAfterSeconds: number | null = null,
    /** The parsed JSON error body, for routes that return structured problem lists. */
    readonly details: unknown = undefined,
  ) {
    super(message)
  }
}

function retryAfterSeconds(value: string | null): number | null {
  if (!value) return null
  if (/^\d+$/.test(value)) return Math.min(Number(value), 86400)
  const date = Date.parse(value)
  return Number.isFinite(date) ? Math.min(86400, Math.max(0, Math.ceil((date - Date.now()) / 1000))) : null
}

export function errorText(error: unknown): string {
  if (error instanceof ApiFailure) {
    const messages: Record<string, string> = {
      invalid_token: '令牌无效或已撤销。',
      unauthenticated: '会话已失效，请重新登录。',
      forbidden_origin: '访问来源不匹配，请使用配置的 HTTPS 地址。',
      validation_error: '输入不符合要求，请检查参数。',
      rate_limited: '请求过于频繁，请稍后重试。',
      queue_full: '生成队列已满，请稍后重试。',
      provider_unavailable: '图像服务暂不可用，请联系管理员。',
      result_storage_unavailable: '图片保存空间暂不可用，本次未提交生成，请稍后再试或联系管理员。',
      result_storage_error: '图片保存失败，请检查历史记录；请勿自动重新生成。',
      image_purged: '这张图片已永久清理，无法恢复。',
      invalid_review_items: '请求里有条目不是你的训练集图片，或有重复条目；整份请求未导入。',
      review_request_invalid: '请求文件格式不符合要求，整份请求未导入。',
      request_has_accepted: '这份请求还有已接受的条目，请先撤销后再删除。',
      tag_filter_invalid: '训练词过滤规则不符合要求（不能只有 *、不能含逗号、每条最多 100 字、最多 500 条）。',
      mirror_dataset_required: '只能修改训练集中的图片。',
      experiment_conflict: '这组画风实验已经提交或实验信息不一致，请先检查历史记录。',
      experiment_run_active: '已有进行中的画风实验或训练集批跑，请查看其进度或手动停止。',
      gpt_concurrency_too_high: '同时生成条数超过了服务器上限（GPT：NAI_GPT_IMAGE_CONCURRENCY；Gemini：NAI_GEMINI_IMAGE_CONCURRENCY）。',
      parallelism_unsupported: '只有 GPT 或 Gemini 角色训练集可以调整并发数。',
      nothing_to_continue: '这个训练集没有未开始的条目了。',
      continuation_unsupported: '只有训练集可以继续剩余条目。',
      experiment_run_finished: '这个任务已经结束，无法再调整。',
      experiment_run_queue_full: '排队中的实验与训练集已达 10 个上限，请等待完成或停止其中一些后再加入。',
      experiment_run_conflict: '实验编号已被其他定义使用，请检查已保存的实验。',
      prompt_snapshot_conflict: '此快照编号已用于其他内容，请关闭后重新保存。',
      experiment_run_unknown: '实验提交结果未知，请重新连接核对，不要重复开始。',
      experiment_run_missing: '尚未找到这次实验，提交结果仍待确认；请检查历史后再次连接。',
      rerun_unsupported: '只有训练集里的图片可以重跑。',
      rerun_invalid: '修改后的训练词或画风无效（不能为空，不能含 // 注释行，合计不超过 3000 字符）。',
      rerun_source_missing: '源条目已不在这个训练集里（可能已删除），这一张没有重跑。',
      rerun_image_missing: '要弃置的原图不存在。',
      caption_blank: '训练词不能为空。',
      rerun_cancelled: '服务升级前取消的排队重跑（未付费）；可在网格中重新选择后批量重跑。',
      experiment_active: '这条记录属于进行中的画风实验，请先停止实验或等待完成后删除。',
      provider_auth_error: '图像服务认证失败，请联系管理员。',
      provider_rate_limited: '图像服务限流，请稍后重试。',
      provider_error: '图像服务处理失败，请检查参数后重试。',
      invalid_request: '图像服务拒绝了参数，请检查模型和采样器。',
      unsupported_setting: '模型或采样器不受支持，请修改后重试。',
      unsupported_character_prompts: '当前图像服务不支持独立人物提示词，请联系管理员。',
      unsupported_auto_character_position: '当前图像服务不支持自动人物位置，请选择手动位置或联系管理员。',
      insufficient_balance: '图像服务余额不足，请联系管理员。',
      balance_unavailable: '图像服务余额暂不可用，请稍后刷新。',
      balance_auth_error: '余额查询认证失败，请联系管理员。',
      balance_rate_limited: '余额查询过于频繁，请稍后刷新。',
      balance_timeout: '余额查询超时，请稍后刷新。',
      balance_bad_response: '余额查询响应无效，请稍后刷新。',
      outcome_unknown: '任务结果未知，请先检查历史记录。',
      generation_failed: '生成失败，请检查服务状态。',
      not_found: '任务或图像不存在，可能已过期。',
      image_unavailable: '图像已过期或暂不可用。',
      invalid_image: '图像格式无效。',
      invalid_image_path: '图像地址无效。',
      job_active: '任务仍在运行，暂时无法删除。',
      search_busy: '标签搜索繁忙，请稍后重试。',
      search_rate_limited: '标签搜索限流，请稍后重试。',
      search_timeout: '标签搜索超时，请重试。',
      search_unavailable: '标签搜索暂不可用，请重试。',
      search_auth_error: '标签搜索认证失败，请联系管理员。',
      advice_busy: '建议服务繁忙，请稍后重试。',
      advice_timeout: '建议服务超时，请重试。',
      advice_unavailable: '建议服务暂不可用，请重试。',
      advice_failed: '建议生成失败，请重试。',
      advice_image_unsupported: '当前 AI 模型不支持读取图片，请更换支持图片的模型。',
      reference_too_large: '参考图超过 8 MB。',
      invalid_reference_image: '仅支持 PNG 或 JPEG，且宽高需在 64–2048 像素之间。',
      unsupported_media_type: '仅支持 PNG 或 JPEG 图片。',
      reference_in_use: '这张参考图被已保存的角色工作流或进行中的批跑使用，暂不能删除。',
      workflow_version_conflict: '工作流已在其他窗口修改，请重新载入后再操作。',
      workflow_operation_conflict: '这个操作编号已用于其他内容，请先核对已保存的记录。',
      workflow_view_invalid: '请使用当前模式的视图及其成功版本；四视图需先单独生成正面。',
      workflow_views_incomplete: '请先确认当前模式所需的全部视图；四视图还需与当前正面版本及设计说明一致。',
      workflow_front_required: '请先确认一个可用的正面版本，再生成其他方向。',
      workflow_design_notes_required: '请先填写统一设计说明，明确角色自身左右、配饰位置及服装前后结构。',
      workflow_traits_unreviewed: '请根据当前确认的视图检查并确认角色特征。',
      workflow_advice_stale: '这份建议对应先前的视图选择，请使用当前视图的建议或手动确认特征。',
      workflow_preparation_active: '此视图已有排队或执行中的任务，请等待完成。',
      workflow_advice_active: '已有排队或执行中的角色建议，请等待完成。',
      workflow_configuration_invalid: '请检查所选训练集的内容、画风池和生成设置。',
      workflow_reference_in_use: '这张参考图由已保存的工作流保留，暂时不能删除。',
      workflow_generation_in_use: '这张角色视图由已保存的工作流保留，暂时不能清理。',
      reference_not_found: '参考图不存在或已删除，请重新选择。',
      reference_unavailable: '参考图已被删除或内容变化，本条已跳过。',
      unsupported_reference_mode: 'NovelAI 服务不支持该参考图模式（MCP 服务未提供精准参考参数），本组未付费。',
      gpt_image_unavailable: 'GPT 生图未配置（服务器缺少 NAI_GPT_IMAGE_API_KEY）。',
      gemini_image_unavailable: 'Gemini 图像服务未配置或不可用（服务器缺少 NAI_GEMINI_RELAY_URL / NAI_GEMINI_RELAY_TOKEN）。',
      content_policy: '被图像服务内容审核拒绝，本条已跳过。',
      invalid_result: '图像服务未返回有效图片，请稍后重试。',
      not_ready: '服务暂不可用，请稍后重试。',
      glossary_full: '共享词典已达上限，请先删除不再使用的词条。',
    }
    const detail = messages[error.code] ?? error.message
    return error.retryAfterSeconds === null ? detail : `${detail} ${error.retryAfterSeconds} 秒后可重试。`
  }
  return error instanceof Error && error.name === 'AbortError'
    ? '请求已取消。'
    : '无法连接服务，请检查网络后重试。'
}

export class WorkspaceApi {
  private sessionVersion = 0
  private readonly webBasePath = import.meta.env.BASE_URL.replace(/\/$/, '')

  constructor(
    private readonly fetcher: typeof fetch = fetch,
    private readonly onUnauthorized: () => void = () => {},
  ) {}

  advanceSession(): void {
    this.sessionVersion += 1
  }

  private async request<T>(path: string, init: RequestInit = {}, skipUnauthorized = false): Promise<T> {
    const version = this.sessionVersion
    const response = await this.fetcher.call(globalThis, `${this.webBasePath}${path}`, {
      ...init,
      credentials: 'include',
      cache: 'no-store',
      headers: { ...(init.body ? { 'Content-Type': 'application/json' } : {}), ...init.headers },
    })
    if (!response.ok) {
      let raw: unknown
      let body: Partial<ErrorBody> = {}
      try {
        raw = await response.json() as unknown
        body = readErrorBody(raw)
      } catch {
        body = {}
      }
      if (response.status === 401 && !skipUnauthorized && version === this.sessionVersion) this.onUnauthorized()
      throw new ApiFailure(
        response.status,
        typeof body.code === 'string' ? body.code : 'request_error',
        typeof body.message === 'string' ? body.message : `Request failed (${response.status}).`,
        body.retryable === true,
        retryAfterSeconds(response.headers.get('Retry-After')),
        raw,
      )
    }
    return response.status === 204 ? undefined as T : await response.json() as T
  }

  session(): Promise<UserInfo> {
    return this.request('/api/auth/session', {}, true)
  }

  login(token: string): Promise<UserInfo> {
    return this.request('/api/auth/session', { method: 'POST', body: JSON.stringify({ token }) }, true)
  }

  logout(): Promise<void> {
    return this.request('/api/auth/session', { method: 'DELETE' })
  }

  async preferences(signal?: AbortSignal): Promise<UserPreferences> {
    const value = await this.request<unknown>('/api/account/preferences', { signal })
    if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
      const fields = value as Record<string, unknown>
      const opt = (field: unknown): string | null => (typeof field === 'string' && field ? field : null)
      return {
        last_recipe_novelai: opt(fields.last_recipe_novelai),
        last_recipe_comfy: opt(fields.last_recipe_comfy),
        last_comfy_server_id: opt(fields.last_comfy_server_id),
      }
    }
    return { last_recipe_novelai: null, last_recipe_comfy: null, last_comfy_server_id: null }
  }

  updatePreferences(patch: Partial<UserPreferences>): Promise<UserPreferences> {
    return this.request('/api/account/preferences', { method: 'PATCH', body: JSON.stringify(patch) })
  }

  async balance(signal?: AbortSignal): Promise<AccountBalance> {
    const value = await this.request<unknown>('/api/account/balance', { signal })
    if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
      const fields = value as Record<string, unknown>
      const count = (field: unknown): field is number => typeof field === 'number' && Number.isSafeInteger(field) && field >= 0
      if (Object.keys(fields).length === 4 && count(fields.fixed) && count(fields.purchased)
        && count(fields.total) && count(fields.fetched_at)
        && Number.isSafeInteger(fields.fixed + fields.purchased) && fields.total === fields.fixed + fields.purchased) {
        return { fixed: fields.fixed, purchased: fields.purchased, total: fields.total, fetched_at: fields.fetched_at }
      }
    }
    throw new ApiFailure(0, 'balance_bad_response', '余额查询响应无效，请稍后刷新。')
  }

  submit(parameters: GenerationRequest): Promise<GenerationAccepted> {
    return this.request('/api/generations', { method: 'POST', body: JSON.stringify(parameters) })
  }

  async generation(id: string, signal?: AbortSignal): Promise<GenerationView> {
    return checkedHistoryItem(await this.request<GenerationView>(`/api/generations/${encodeURIComponent(id)}`, { signal }))
  }

  async history(offset: number, limit = 20, manualOnly = false): Promise<HistoryPage> {
    const page = await this.request<HistoryPage>(`/api/generations?offset=${offset}&limit=${limit}${manualOnly ? '&manual_only=true' : ''}`)
    page.items.forEach(checkedHistoryItem)
    return page
  }

  experiments(offset = 0, limit = 20, signal?: AbortSignal, kind?: ExperimentKind): Promise<ExperimentPage> {
    const query = kind ? `&kind=${encodeURIComponent(kind)}` : ''
    return this.request(`/api/style-experiments?offset=${offset}&limit=${limit}${query}`, { signal })
  }

  async experiment(id: string, offset = 0, limit = 1, signal?: AbortSignal): Promise<ExperimentDetailPage> {
    const page = await this.request<ExperimentDetailPage>(`/api/style-experiments/${encodeURIComponent(id)}?offset=${offset}&limit=${limit}`, { signal })
    page.items.forEach(checkedHistoryItem)
    if (page.recipe_snapshots !== undefined && !isRecipeSnapshotList(page.recipe_snapshots)) {
      throw new ApiFailure(0, 'invalid_response', '训练集模板快照无效，请刷新重试。')
    }
    return page
  }

  async collections(signal?: AbortSignal): Promise<CollectionSummary[]> {
    const page = await this.request<{ items: CollectionSummary[] }>('/api/dataset-collections', { signal })
    if (!Array.isArray(page?.items) || page.items.some(item => !Array.isArray(item?.members))) {
      throw new ApiFailure(0, 'invalid_response', '合集列表无效，请重新加载。')
    }
    return page.items
  }

  async collection(id: string, offset = 0, limit = 1, signal?: AbortSignal): Promise<CollectionDetailPage> {
    const page = await this.request<CollectionDetailPage>(`/api/dataset-collections/${encodeURIComponent(id)}?offset=${offset}&limit=${limit}`, { signal })
    page.items.forEach(checkedHistoryItem)
    if (!Array.isArray(page.summary?.members)) throw new ApiFailure(0, 'invalid_response', '合集记录无效，请重新打开。')
    if (page.recipe_snapshots !== undefined && !isRecipeSnapshotList(page.recipe_snapshots)) {
      throw new ApiFailure(0, 'invalid_response', '训练集模板快照无效，请刷新重试。')
    }
    return page
  }

  /** One page of a dataset review source; collection items belong to its member sets. */
  async reviewPage(source: ReviewSource, offset = 0, limit = 1, signal?: AbortSignal): Promise<ExperimentDetailPage> {
    if (source.kind === 'experiment') return this.experiment(source.id, offset, limit, signal)
    const page = await this.collection(source.id, offset, limit, signal)
    const members = new Set(page.summary.members.map(member => member.id))
    if (page.summary.id !== source.id || page.items.some(job => !members.has(job.parameters.experiment?.id ?? ''))) {
      throw new ApiFailure(0, 'invalid_response', '合集记录不匹配，请重新打开。')
    }
    return page
  }

  async createCollection(name: string, experimentIds: readonly string[]): Promise<CollectionSummary> {
    return this.request('/api/dataset-collections', { method: 'POST', body: JSON.stringify({ name, experiment_ids: experimentIds }) })
  }

  async updateCollection(id: string, changes: { name?: string; experiment_ids?: readonly string[] }): Promise<CollectionSummary> {
    const summary = await this.request<CollectionSummary>(`/api/dataset-collections/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(changes) })
    if (summary?.id !== id) throw new ApiFailure(0, 'invalid_response', '合集编号不匹配，请刷新列表核对。')
    return summary
  }

  deleteCollection(id: string): Promise<void> {
    return this.request(`/api/dataset-collections/${encodeURIComponent(id)}`, { method: 'DELETE' })
  }

  async promptSnapshots(offset = 0, signal?: AbortSignal): Promise<PromptSnapshotPage> {
    const page = await this.request<unknown>(`/api/prompt-snapshots?limit=20&offset=${offset}`, { signal })
    if (!isSnapshotPage(page)) throw new ApiFailure(0, 'invalid_response', '快照列表无效，请重新加载。')
    return page
  }

  async promptSnapshot(id: string, signal?: AbortSignal): Promise<PromptSnapshot> {
    const snapshot = await this.request<unknown>(`/api/prompt-snapshots/${encodeURIComponent(id)}`, { signal })
    if (!isSnapshot(snapshot) || snapshot.id !== id) throw new ApiFailure(0, 'invalid_response', '快照内容无效，请重新加载。')
    return snapshot
  }

  async savePromptSnapshot(snapshot: PromptSnapshotCreate, signal?: AbortSignal): Promise<PromptSnapshot> {
    const saved = await this.request<unknown>('/api/prompt-snapshots', { method: 'POST', body: JSON.stringify(snapshot), signal })
    if (!isSnapshot(saved) || saved.id !== snapshot.id) throw new ApiFailure(0, 'invalid_response', '快照保存结果无效，请刷新列表核对。')
    return saved
  }

  deletePromptSnapshot(id: string, signal?: AbortSignal): Promise<void> {
    return this.request(`/api/prompt-snapshots/${encodeURIComponent(id)}`, { method: 'DELETE', signal })
  }

  async createExperimentRun(definition: ExperimentRunDefinition, signal?: AbortSignal): Promise<ExperimentRunState> {
    const run = checkedRun(await this.request<ExperimentRunState>('/api/style-experiment-runs', { method: 'POST', body: JSON.stringify(definition), signal }))
    if (run.id !== definition.id) throw new ApiFailure(0, 'invalid_response', '实验编号不匹配，请重新连接核对。')
    return run
  }

  async createDatasetRun(definition: ExperimentRunDefinition, signal?: AbortSignal): Promise<ExperimentRunState> {
    const body = {
      id: definition.id, parameters: definition.parameters, items: definition.items,
      ...(definition.recipe_snapshots?.length ? { recipe_snapshots: definition.recipe_snapshots } : {}),
      ...(definition.styles ? { styles: definition.styles } : {}),
      ...(definition.character ? { character: definition.character } : {}),
      ...(definition.name ? { name: definition.name } : {}),
      ...(definition.gpt_concurrency ? { gpt_concurrency: definition.gpt_concurrency } : {}),
    }
    const run = checkedRun(await this.request<ExperimentRunState>('/api/dataset-runs', { method: 'POST', body: JSON.stringify(body), signal }))
    if (run.id !== definition.id || run.kind !== 'dataset') throw new ApiFailure(0, 'invalid_response', '实验编号不匹配，请重新连接核对。')
    return run
  }

  async createStudioRandomRun(definition: ExperimentRunDefinition, signal?: AbortSignal): Promise<ExperimentRunState> {
    const body = {
      id: definition.id,
      parameters: definition.parameters,
      items: definition.studio_items,
      ...(definition.recipe_snapshots?.length ? { recipe_snapshots: definition.recipe_snapshots } : {}),
      ...(definition.name ? { name: definition.name } : {}),
    }
    const run = checkedRun(await this.request<ExperimentRunState>('/api/studio-random-runs', { method: 'POST', body: JSON.stringify(body), signal }))
    if (run.id !== definition.id || run.kind !== 'studio_random') throw new ApiFailure(0, 'invalid_response', '实验编号不匹配，请重新连接核对。')
    return run
  }

  async activeExperimentRun(signal?: AbortSignal): Promise<{ run: ExperimentRunState | null }> {
    const response = await this.request<{ run: ExperimentRunState | null }>('/api/style-experiment-runs/active', { signal })
    return { run: response?.run === null ? null : checkedRun(response?.run) }
  }

  /** The owner's unfinished runs, oldest first. */
  async queuedExperimentRuns(signal?: AbortSignal): Promise<ExperimentRunState[]> {
    const response = await this.request<{ runs: ExperimentRunState[] }>('/api/style-experiment-runs/queue', { signal })
    if (!Array.isArray(response?.runs)) throw new ApiFailure(0, 'invalid_response', '实验队列响应无效，请重新连接。')
    return response.runs.map(checkedRun)
  }

  async experimentRun(id: string, signal?: AbortSignal): Promise<ExperimentRunState> {
    const run = checkedRun(await this.request<ExperimentRunState>(`/api/style-experiment-runs/${encodeURIComponent(id)}`, { signal }))
    if (run.id !== id) throw new ApiFailure(0, 'invalid_response', '实验编号不匹配，请重新连接核对。')
    return run
  }

  async stopExperimentRun(id: string, signal?: AbortSignal): Promise<ExperimentRunState> {
    const run = checkedRun(await this.request<ExperimentRunState>(`/api/style-experiment-runs/${encodeURIComponent(id)}/stop`, { method: 'POST', signal }))
    if (run.id !== id) throw new ApiFailure(0, 'invalid_response', '实验编号不匹配，请重新连接核对。')
    return run
  }

  async continueRun(id: string, newId: string, signal?: AbortSignal): Promise<ExperimentRunState> {
    const run = checkedRun(await this.request<ExperimentRunState>(`/api/style-experiment-runs/${encodeURIComponent(id)}/continue`, {
      method: 'POST', body: JSON.stringify({ id: newId }), signal,
    }))
    if (run.id !== newId) throw new ApiFailure(0, 'invalid_response', '实验编号不匹配，请重新连接核对。')
    return run
  }

  async setRunParallelism(id: string, parallelism: number, signal?: AbortSignal): Promise<ExperimentRunState> {
    const run = checkedRun(await this.request<ExperimentRunState>(`/api/style-experiment-runs/${encodeURIComponent(id)}/parallelism`, {
      method: 'PUT', body: JSON.stringify({ parallelism }), signal,
    }))
    if (run.id !== id) throw new ApiFailure(0, 'invalid_response', '实验编号不匹配，请重新连接核对。')
    return run
  }

  deleteExperiment(id: string): Promise<{ deleted_groups: number; deleted_images: number }> {
    return this.request(`/api/style-experiments/${encodeURIComponent(id)}`, { method: 'DELETE' })
  }

  async purgeDiscardedImages(id: string, kind: ReviewSource['kind'] = 'experiment'): Promise<ImagePurgeResult> {
    const root = kind === 'collection' ? '/api/dataset-collections' : '/api/style-experiments'
    const result = await this.request<ImagePurgeResult>(`${root}/${encodeURIComponent(id)}/discarded-images`, { method: 'DELETE' })
    if (!result || ![result.deleted_images, result.missing_images, result.failed_images].every(value => Number.isSafeInteger(value) && value >= 0)) {
      throw new ApiFailure(0, 'invalid_response', '清理结果无法确认，请刷新记录后重试清理。')
    }
    return result
  }

  renameExperiment(id: string, name: string | null): Promise<void> {
    return this.request(`/api/style-experiments/${encodeURIComponent(id)}/name`, { method: 'PUT', body: JSON.stringify({ name }) })
  }

  setImageDiscarded(jobId: string, index: number, discarded: boolean): Promise<void> {
    return this.request(`/api/generations/${encodeURIComponent(jobId)}/images/${index}/discard`, { method: discarded ? 'PUT' : 'DELETE' })
  }

  setImageMirrored(jobId: string, index: number, mirrored: boolean): Promise<void> {
    return this.request(`/api/generations/${encodeURIComponent(jobId)}/images/${index}/mirror`, { method: mirrored ? 'PUT' : 'DELETE' })
  }

  reviewRequests(offset = 0, signal?: AbortSignal): Promise<ReviewRequestPage> {
    return this.request(`/api/dataset-review-requests?offset=${offset}&limit=50`, { signal })
  }

  reviewRequest(id: string, signal?: AbortSignal): Promise<ReviewRequestSummary> {
    return this.request(`/api/dataset-review-requests/${encodeURIComponent(id)}`, { signal })
  }

  /** Import one scorer request file (already parsed JSON); the server validates every item. */
  createReviewRequest(body: unknown): Promise<ReviewRequestSummary> {
    return this.request('/api/dataset-review-requests', { method: 'POST', body: JSON.stringify(body) })
  }

  deleteReviewRequest(id: string): Promise<void> {
    return this.request(`/api/dataset-review-requests/${encodeURIComponent(id)}`, { method: 'DELETE' })
  }

  reviewItems(id: string, query: ReviewItemQuery, signal?: AbortSignal): Promise<ReviewItemPage> {
    const params = new URLSearchParams({ offset: String(query.offset ?? 0), limit: String(query.limit ?? 60) })
    if (query.action) params.set('action', query.action)
    if (query.status) params.set('status', query.status)
    if (query.sort && query.sort !== 'item' && query.scoreKey) {
      params.set('sort', query.sort)
      params.set('score_key', query.scoreKey)
    }
    return this.request(`/api/dataset-review-requests/${encodeURIComponent(id)}/items?${params}`, { signal })
  }

  decideReviewItems(id: string, decision: ReviewDecision, target: ReviewDecisionTarget): Promise<ReviewDecisionResult> {
    return this.request(`/api/dataset-review-requests/${encodeURIComponent(id)}/decisions`, {
      method: 'POST', body: JSON.stringify({ decision, ...target }),
    })
  }

  reviewTagFilter(signal?: AbortSignal): Promise<ReviewTagFilter> {
    return this.request('/api/dataset-review-tag-filter', { signal })
  }

  setReviewTagFilter(patterns: string[]): Promise<ReviewTagFilter> {
    return this.request('/api/dataset-review-tag-filter', { method: 'PUT', body: JSON.stringify({ patterns }) })
  }

  setReviewRequestTagFilter(id: string, patterns: string[]): Promise<ReviewRequestSummary> {
    return this.request(`/api/dataset-review-requests/${encodeURIComponent(id)}/tag-filter`, {
      method: 'PUT', body: JSON.stringify({ patterns }),
    })
  }

  /** One paid generation: the same training-set group, one sample, a new random seed. */
  /** One paid re-run; optional edits replace this re-run's content prompt (and caption) or style. */
  /** Queue a server-side re-run batch; retrying with the same id returns the same batch. */
  async createRerunBatch(batch: RerunBatchCreate, signal?: AbortSignal): Promise<ExperimentRunState> {
    const run = checkedRun(await this.request<ExperimentRunState>('/api/rerun-batches', { method: 'POST', body: JSON.stringify(batch), signal }))
    if (run.id !== batch.id) throw new ApiFailure(0, 'invalid_response', '重跑批次编号不匹配，请刷新队列核对。')
    return run
  }

  /** Set (string) or clear (null) training-caption overrides of one training set's groups. */
  setCaptions(experimentId: string, items: { job_id: string; caption: string | null }[]): Promise<{ updated: number }> {
    return this.request(`/api/style-experiments/${encodeURIComponent(experimentId)}/captions`, {
      method: 'PUT', body: JSON.stringify({ items }),
    })
  }

  deleteGeneration(id: string): Promise<void> {
    return this.request(`/api/generations/${encodeURIComponent(id)}`, { method: 'DELETE' })
  }

  listRecipes(signal?: AbortSignal): Promise<RecipeSummary[]> {
    return this.request('/api/dataset-recipes', { signal })
  }

  getRecipe(id: string, signal?: AbortSignal): Promise<StoredRecipe> {
    return this.request(`/api/dataset-recipes/${encodeURIComponent(id)}`, { signal })
  }

  saveRecipe(id: string, name: string, recipe: Recipe, expectedUpdatedAt?: number): Promise<StoredRecipe> {
    return this.request(`/api/dataset-recipes/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify({ name, recipe, ...(expectedUpdatedAt === undefined ? {} : { expected_updated_at: expectedUpdatedAt }) }),
    })
  }

  deleteRecipe(id: string): Promise<void> {
    return this.request(`/api/dataset-recipes/${encodeURIComponent(id)}`, { method: 'DELETE' })
  }

  basicRecipeTemplate(signal?: AbortSignal): Promise<Recipe> {
    return this.request('/api/dataset-recipes/templates/basic', { signal })
  }

  characterDrawingRecipeTemplate(signal?: AbortSignal): Promise<Recipe> {
    return this.request('/api/dataset-recipes/templates/character-drawing', { signal })
  }

  sampleRecipe(
    recipe: Recipe,
    n: number,
    seed: number,
    signalOrOptions?: AbortSignal | { include_segments?: boolean; omit_groups?: PartitionGroup[]; signal?: AbortSignal },
  ): Promise<SampleResult> {
    const isSignal = signalOrOptions instanceof AbortSignal
    const signal = isSignal ? signalOrOptions : signalOrOptions?.signal
    const opts = isSignal ? undefined : signalOrOptions
    return this.request('/api/dataset-recipes/sample', {
      method: 'POST',
      body: JSON.stringify({
        recipe, n, seed,
        ...(opts?.include_segments ? { include_segments: true } : {}),
        ...(opts?.omit_groups?.length ? { omit_groups: opts.omit_groups } : {}),
      }),
      signal,
    })
  }

  search(query: string, signal?: AbortSignal): Promise<SearchResults> {
    return this.request('/api/tags/search', {
      method: 'POST',
      body: JSON.stringify({ query, limit: 10 }),
      signal,
    })
  }

  capabilities(signal?: AbortSignal): Promise<Capabilities> {
    return this.request('/api/capabilities', { signal })
  }

  glossary(signal?: AbortSignal): Promise<GlossarySnapshot> {
    return this.request('/api/glossary', { signal })
  }

  saveGlossaryEntry(tag: string, zh: string, signal?: AbortSignal): Promise<GlossaryEntry> {
    return this.request('/api/glossary/entries', {
      method: 'PUT',
      body: JSON.stringify({ tag, zh }),
      signal,
    })
  }

  deleteGlossaryEntry(tag: string, signal?: AbortSignal): Promise<void> {
    return this.request(`/api/glossary/entries?tag=${encodeURIComponent(tag)}`, {
      method: 'DELETE',
      signal,
    })
  }

  importGlossary(entries: readonly GlossaryImportItem[], mode: GlossaryImportMode, signal?: AbortSignal): Promise<GlossaryImportResult> {
    return this.request('/api/glossary/import', {
      method: 'POST',
      body: JSON.stringify({ entries, mode }),
      signal,
    })
  }

  characterWorkflows(offset = 0, signal?: AbortSignal): Promise<WorkflowPage<WorkflowSummary>> {
    return this.request(`/api/character-workflows?limit=20&offset=${offset}`, { signal })
  }

  /** Other own workflows sharing hair/eye identity tags; read-only, no provider call. */
  async similarCharacterWorkflows(id: string, signal?: AbortSignal): Promise<SimilarWorkflow[]> {
    const page = await this.request<{ items: SimilarWorkflow[] }>(`/api/character-workflows/${encodeURIComponent(id)}/similar`, { signal })
    if (!Array.isArray(page?.items) || !page.items.every(item => typeof item?.name === 'string' && Array.isArray(item.shared) && Array.isArray(item.suggestions))) {
      throw new Error('相似角色响应无效。')
    }
    return page.items
  }

  async characterWorkflow(id: string, signal?: AbortSignal): Promise<WorkflowDetail> {
    return checkedWorkflowDetail(await this.request<WorkflowDetail>(`/api/character-workflows/${encodeURIComponent(id)}`, { signal }), id)
  }

  async createCharacterWorkflow(value: { id: string; name: string; draft: WorkflowDraft }, signal?: AbortSignal): Promise<WorkflowDetail> {
    return checkedWorkflowDetail(await this.request<WorkflowDetail>('/api/character-workflows', { method: 'POST', body: JSON.stringify({ ...value, draft: workflowDraftPayload(value.draft) }), signal }), value.id)
  }

  async saveCharacterWorkflow(id: string, value: WorkflowSave, signal?: AbortSignal): Promise<WorkflowDetail> {
    return checkedWorkflowDetail(await this.request<WorkflowDetail>(`/api/character-workflows/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify({ ...value, draft: workflowDraftPayload(value.draft) }), signal }), id)
  }

  async workflowRevisions(id: string, offset = 0, signal?: AbortSignal): Promise<WorkflowPage<WorkflowRevision>> {
    const page = await this.request<WorkflowPage<WorkflowRevision>>(`/api/character-workflows/${encodeURIComponent(id)}/revisions?limit=20&offset=${offset}`, { signal })
    if (!Array.isArray(page?.items)) throw new ApiFailure(0, 'invalid_response', '视图记录响应无效，请重新载入核对。')
    page.items.forEach(item => checkedWorkflowOperation(item, id))
    return page
  }

  async workflowRevision(id: string, revisionId: string, signal?: AbortSignal): Promise<WorkflowRevision> {
    return checkedWorkflowOperation(await this.request<WorkflowRevision>(`/api/character-workflows/${encodeURIComponent(id)}/revisions/${encodeURIComponent(revisionId)}`, { signal }), id, revisionId)
  }

  async transformWorkflowRevision(id: string, revisionId: string, value: WorkflowRevisionTransform, signal?: AbortSignal): Promise<WorkflowRevision> {
    return checkedWorkflowOperation(await this.request<WorkflowRevision>(
      `/api/character-workflows/${encodeURIComponent(id)}/revisions/${encodeURIComponent(revisionId)}/transform`,
      { method: 'POST', body: JSON.stringify(value), signal },
    ), id)
  }

  async importWorkflowReference(id: string, value: WorkflowRevisionImport, signal?: AbortSignal): Promise<WorkflowRevision> {
    return checkedWorkflowOperation(await this.request<WorkflowRevision>(
      `/api/character-workflows/${encodeURIComponent(id)}/revisions/import-reference`,
      { method: 'POST', body: JSON.stringify(value), signal },
    ), id)
  }

  async prepareWorkflow(id: string, value: WorkflowPreparation, signal?: AbortSignal): Promise<WorkflowPreparationResult> {
    const result = await this.request<WorkflowPreparationResult>(`/api/character-workflows/${encodeURIComponent(id)}/preparations`, { method: 'POST', body: JSON.stringify(value), signal })
    if (result?.operation_id !== value.operation_id || !Array.isArray(result.revisions) || result.revisions.length !== value.views.length
      || !value.views.every(view => result.revisions.some(revision => revision.view === view && revision.operation_id === value.operation_id))) throw new ApiFailure(0, 'invalid_response', '视图操作响应不匹配，请核对同一操作。')
    result.revisions.forEach(revision => checkedWorkflowOperation(revision, id))
    return result
  }

  workflowAdvice(id: string, offset = 0, signal?: AbortSignal): Promise<WorkflowPage<WorkflowAdvice>> {
    return this.request(`/api/character-workflows/${encodeURIComponent(id)}/advice?limit=20&offset=${offset}`, { signal })
  }

  async requestWorkflowAdvice(id: string, value: WorkflowOperation, signal?: AbortSignal): Promise<WorkflowAdvice> {
    return checkedWorkflowOperation(await this.request<WorkflowAdvice>(`/api/character-workflows/${encodeURIComponent(id)}/advice`, { method: 'POST', body: JSON.stringify(value), signal }), id, value.operation_id)
  }

  async workflowAdviceOperation(id: string, operationId: string, signal?: AbortSignal): Promise<WorkflowAdvice> {
    return checkedWorkflowOperation(await this.request<WorkflowAdvice>(`/api/character-workflows/${encodeURIComponent(id)}/advice/${encodeURIComponent(operationId)}`, { signal }), id, operationId)
  }

  async workflowLaunches(id: string, offset = 0, signal?: AbortSignal): Promise<WorkflowPage<WorkflowLaunch>> {
    const page = await this.request<WorkflowPage<WorkflowLaunch>>(`/api/character-workflows/${encodeURIComponent(id)}/launches?limit=20&offset=${offset}`, { signal })
    return { ...page, items: page.items.map(item => checkedWorkflowLaunch(item, id)) }
  }

  async launchWorkflow(id: string, value: WorkflowOperation, signal?: AbortSignal): Promise<WorkflowLaunch> {
    return checkedWorkflowLaunch(await this.request<WorkflowLaunch>(`/api/character-workflows/${encodeURIComponent(id)}/launches`, { method: 'POST', body: JSON.stringify(value), signal }), id, value.operation_id)
  }

  async workflowLaunch(id: string, operationId: string, signal?: AbortSignal): Promise<WorkflowLaunch> {
    return checkedWorkflowLaunch(await this.request<WorkflowLaunch>(`/api/character-workflows/${encodeURIComponent(id)}/launches/${encodeURIComponent(operationId)}`, { signal }), id, operationId)
  }

  referenceImages(signal?: AbortSignal): Promise<{ items: ReferenceImage[] }> {
    return this.request('/api/reference-images', { signal })
  }

  uploadReferenceImage(file: Blob, signal?: AbortSignal): Promise<ReferenceImage> {
    return this.request('/api/reference-images', {
      method: 'POST', body: file, headers: { 'Content-Type': file.type }, signal,
    })
  }

  referenceFromResult(jobId: string, imageIndex: number, signal?: AbortSignal): Promise<ReferenceImage> {
    return this.request('/api/reference-images/from-result', {
      method: 'POST', body: JSON.stringify({ job_id: jobId, image_index: imageIndex }), signal,
    })
  }

  deleteReferenceImage(id: string): Promise<void> {
    return this.request(`/api/reference-images/${encodeURIComponent(id)}`, { method: 'DELETE' })
  }

  /** Small WebP preview of an owner reference image; the full image loads only on demand. */
  async referenceThumbnail(id: string, signal?: AbortSignal, origin: 'library' | 'workflow' = 'library'): Promise<Blob> {
    if (!/^[0-9a-f-]{36}$/.test(id)) throw new ApiFailure(0, 'invalid_reference', 'Invalid reference image id.')
    const version = this.sessionVersion
    const response = await this.fetcher.call(globalThis, `${this.webBasePath}/api/${origin === 'workflow' ? 'character-workflow-references' : 'reference-images'}/${id}/thumbnail`, { credentials: 'include', cache: 'default', signal })
    if (response.status === 401) {
      if (version === this.sessionVersion) this.onUnauthorized()
      throw new ApiFailure(401, 'session_expired', 'Session expired.')
    }
    if (response.status === 503) throw new ApiFailure(503, 'thumbnail_busy', '预览生成繁忙。', true)
    if (!response.ok) throw new ApiFailure(response.status, 'image_unavailable', '参考图预览不可用。')
    const blob = await response.blob()
    if (blob.type !== 'image/webp') throw new ApiFailure(0, 'invalid_image', 'Unexpected image format.')
    return blob
  }

  async referenceImage(id: string, signal?: AbortSignal, origin: 'library' | 'workflow' = 'library'): Promise<Blob> {
    if (!/^[0-9a-f-]{36}$/.test(id)) throw new ApiFailure(0, 'invalid_image_path', 'Invalid reference image.')
    const version = this.sessionVersion
    const response = await this.fetcher.call(globalThis, `${this.webBasePath}/api/${origin === 'workflow' ? 'character-workflow-references' : 'reference-images'}/${id}/image`, { credentials: 'include', cache: 'default', signal })
    if (response.status === 401) {
      if (version === this.sessionVersion) this.onUnauthorized()
      throw new ApiFailure(401, 'session_expired', 'Session expired.')
    }
    if (!response.ok) throw new ApiFailure(response.status, 'image_unavailable', 'Reference image is unavailable.')
    return response.blob()
  }

  async traitAdvice(referenceIds: string[], traits: string, signal?: AbortSignal): Promise<TraitAdviceResult> {
    const result = await this.request<TraitAdviceResult>('/api/reference-images/trait-advice', {
      method: 'POST', body: JSON.stringify({ reference_ids: referenceIds, traits }), signal,
    })
    if (!result || typeof result.suggestion !== 'string' || !result.suggestion.trim() || result.suggestion.length > 1000
      || /[^\u0020-\u007e]/.test(result.suggestion)
      || !Array.isArray(result.translations) || !result.translations.length || result.translations.length > 100) {
      throw new ApiFailure(0, 'invalid_response', '角色建议缺少有效的中英对照，请确认服务器已更新。')
    }
    const tags = result.suggestion.split(',').map(tag => tag.trim())
    if (tags.length !== result.translations.length || !result.translations.every((entry, index) =>
      entry && typeof entry.tag === 'string' && entry.tag === tags[index] && entry.tag.length > 0 && entry.tag.length <= 1000
      && typeof entry.translation === 'string' && entry.translation.length <= 300 && /[\u3400-\u9fff]/.test(entry.translation))) {
      throw new ApiFailure(0, 'invalid_response', '角色建议的英文标签与中文翻译不对应，请重新检查。')
    }
    return result
  }

  advice(input: string, signal?: AbortSignal): Promise<{ suggestion: string }> {
    return this.request('/api/advice', { method: 'POST', body: JSON.stringify({ input }), signal })
  }

  /** Small WebP preview of a retained result for grid review (same owner/expiry rules). */
  async thumbnail(imagePath: string, signal?: AbortSignal): Promise<Blob> {
    if (!/^\/api\/generation-results\/[0-9a-f-]+\/images\/\d+$/.test(imagePath)) {
      throw new ApiFailure(0, 'invalid_image_path', 'Invalid result image path.')
    }
    const version = this.sessionVersion
    const response = await this.fetcher.call(globalThis, `${this.webBasePath}${imagePath}/thumbnail`, { credentials: 'include', cache: 'default', signal })
    if (response.status === 401) {
      if (version === this.sessionVersion) this.onUnauthorized()
      throw new ApiFailure(401, 'session_expired', 'Session expired.')
    }
    if (response.status === 503) throw new ApiFailure(503, 'thumbnail_busy', '预览生成繁忙。', true)
    if (!response.ok) throw new ApiFailure(response.status, 'image_unavailable', 'This result image has expired or is unavailable.')
    const blob = await response.blob()
    if (blob.type !== 'image/webp') throw new ApiFailure(0, 'invalid_image', 'Unexpected image format.')
    return blob
  }

  /** JSON calls for the remote ComfyUI page; restricted to its own route prefix. */
  /** Creates the XMLHttpRequest used for uploads with progress (replaceable in tests). */
  xhrFactory: () => XMLHttpRequest = () => new XMLHttpRequest()

  /**
   * Raw-body upload under /api/comfy/ with upload progress (fetch has none). Same credentials,
   * error shape and 401 handling as ``request``; aborting rejects with an AbortError.
   */
  comfyUpload<T>(path: string, body: Blob, contentType: string,
    options: { onProgress?: (loaded: number, total: number) => void; signal?: AbortSignal } = {}): Promise<T> {
    if (!path.startsWith('/api/comfy/') || path.includes('..')) {
      return Promise.reject(new ApiFailure(0, 'invalid_request_path', 'Invalid ComfyUI path.'))
    }
    const version = this.sessionVersion
    return xhrUpload<T>(this.xhrFactory(), `${this.webBasePath}${path}`, body, contentType, {
      ...options,
      onUnauthorized: () => { if (version === this.sessionVersion) this.onUnauthorized() },
      failure: (status, parsed, retryAfter) => {
        const error: Partial<ErrorBody> = parsed ? readErrorBody(parsed) : {}
        return new ApiFailure(status, typeof error.code === 'string' ? error.code : status ? 'request_error' : 'network_error',
          typeof error.message === 'string' ? error.message : status ? `Request failed (${status}).` : 'Network error during upload.',
          status === 0 || error.retryable === true, retryAfterSeconds(retryAfter))
      },
    })
  }

  comfy<T>(path: string, init: RequestInit = {}): Promise<T> {
    if (!path.startsWith('/api/comfy/') || path.includes('..')) {
      return Promise.reject(new ApiFailure(0, 'invalid_request_path', 'Invalid ComfyUI path.'))
    }
    return this.request<T>(path, init)
  }

  /** Owner-only bytes of an image collected from a remote ComfyUI host (or its preview). */
  async comfyImage(path: string, signal?: AbortSignal): Promise<Blob> {
    if (!/^\/api\/comfy\/images\/[0-9a-f-]{36}(\/thumbnail)?$/.test(path)) {
      throw new ApiFailure(0, 'invalid_image_path', 'Invalid result image path.')
    }
    const version = this.sessionVersion
    const response = await this.fetcher.call(globalThis, `${this.webBasePath}${path}`, { credentials: 'include', cache: 'default', signal })
    if (response.status === 401) {
      if (version === this.sessionVersion) this.onUnauthorized()
      throw new ApiFailure(401, 'session_expired', 'Session expired.')
    }
    if (response.status === 503) throw new ApiFailure(503, 'thumbnail_busy', '预览生成繁忙。', true)
    if (!response.ok) throw new ApiFailure(response.status, 'image_unavailable', 'This result image is unavailable.')
    const blob = await response.blob()
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(blob.type)) throw new ApiFailure(0, 'invalid_image', 'Unexpected image format.')
    return blob
  }

  /**
   * PUT the owner's scene-builder draft. A 409 `comfy_scene_draft_conflict` resolves with the
   * server's current draft instead of throwing. `keepalive` lets a save outlive the page
   * (pagehide); such a save never ends the session on 401 (it may race a logout).
   */
  async comfySaveSceneDraft<T>(body: unknown, keepalive = false): Promise<{ conflict: boolean; draft: T }> {
    const version = this.sessionVersion
    const text = JSON.stringify(body)
    const response = await this.fetcher.call(globalThis, `${this.webBasePath}/api/comfy/scene-draft`, {
      method: 'PUT', body: text, headers: { 'Content-Type': 'application/json' }, credentials: 'include', cache: 'no-store',
      // Browsers refuse keepalive bodies above 64 KiB; larger drafts fall back to a normal request.
      ...(keepalive && new TextEncoder().encode(text).length < 60_000 ? { keepalive: true } : {}),
    })
    let value: unknown = null
    if (!response.ok) {
      try { value = await response.json() } catch { value = null }
      const body = readErrorBody(value)
      const current = value !== null && typeof value === 'object' ? (value as Record<string, unknown>).current : undefined
      if (response.status === 409 && body.code === 'comfy_scene_draft_conflict' && current && typeof current === 'object') {
        return { conflict: true, draft: current as T }
      }
      if (response.status === 401 && !keepalive && version === this.sessionVersion) this.onUnauthorized()
      throw new ApiFailure(response.status, body.code ?? 'request_error',
        body.message ?? `Request failed (${response.status}).`, body.retryable === true)
    }
    return { conflict: false, draft: await response.json() as T }
  }

  /** Server-rendered ControlNet pose PNG for an unsaved scene (exact image a run would use). */
  async comfyPoseImage(scene: unknown, signal?: AbortSignal): Promise<Blob> {
    const version = this.sessionVersion
    const response = await this.fetcher.call(globalThis, `${this.webBasePath}/api/comfy/scenes/pose-image`, {
      method: 'POST', body: JSON.stringify({ scene }), headers: { 'Content-Type': 'application/json' },
      credentials: 'include', cache: 'no-store', signal,
    })
    if (!response.ok) {
      let body: Partial<ErrorBody> = {}
      try { body = readErrorBody(await response.json() as unknown) } catch { body = {} }
      if (response.status === 401 && version === this.sessionVersion) this.onUnauthorized()
      throw new ApiFailure(response.status, typeof body.code === 'string' ? body.code : 'request_error',
        typeof body.message === 'string' ? body.message : `Request failed (${response.status}).`)
    }
    const blob = await response.blob()
    if (blob.type !== 'image/png') throw new ApiFailure(0, 'invalid_image', 'Unexpected image format.')
    return blob
  }

  async image(path: string, signal?: AbortSignal): Promise<Blob> {
    if (!/^\/api\/generation-results\/[0-9a-f-]+\/images\/\d+$/.test(path)) {
      throw new ApiFailure(0, 'invalid_image_path', 'Invalid result image path.')
    }
    const version = this.sessionVersion
    const response = await this.fetcher.call(globalThis, `${this.webBasePath}${path}`, { credentials: 'include', cache: 'default', signal })
    if (response.status === 401) {
      if (version === this.sessionVersion) this.onUnauthorized()
      throw new ApiFailure(401, 'session_expired', 'Session expired.')
    }
    if (!response.ok) throw new ApiFailure(response.status, 'image_unavailable', 'This result image has expired or is unavailable.')
    const blob = await response.blob()
    if (blob.type !== 'image/png') throw new ApiFailure(0, 'invalid_image', 'Unexpected image format.')
    return blob
  }
}
