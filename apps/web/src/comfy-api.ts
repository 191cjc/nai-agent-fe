import { ApiFailure, errorText, type WorkspaceApi } from './api'
import { checkedColabStatus, type ColabGpu } from './comfy-colab.ts'
import type { DatasetDraw, DatasetRecipeSnapshot, RecipeReference } from './recipe'
import type { Joint, Region, Scene } from './scene-geometry'
import type { ComfyPose3DPreset, ComfyPose3DPresetInput, ComfyPoseRender, ScenePose3DBody } from './pose3d.ts'
export type { ComfyPose3DPreset, ComfyPose3DPresetInput, ComfyPoseRender } from './pose3d.ts'

export interface ComfyKey { id: string; name: string; algorithm: string; fingerprint: string; created_at: number }

export interface ComfyProbe {
  install_dir: string; os: string | null; gpu_name: string | null; gpu_memory_mib: number | null
  driver_version: string | null; cuda_version: string | null; python_version: string | null
  git_available: boolean; disk_free_bytes: number | null
  comfyui_installed: boolean; comfyui_running: boolean; comfyui_ready: boolean
}

export interface ComfyServer {
  id: string; name: string; host: string; port: number; username: string; key_id: string; key_name: string | null
  install_dir: string | null; comfy_port: number; status: 'host_key_pending' | 'host_key_unknown' | 'ready'
  host_key_fingerprint: string | null; pending_host_key_fingerprint: string | null
  probe: ComfyProbe | null; probed_at: number | null; created_at: number; updated_at: number
}

export interface ComfyServerInput {
  name: string; host: string; port: number; username: string; key_id: string; install_dir: string | null; comfy_port: number
}

export const MODEL_FOLDERS = ['checkpoints', 'loras', 'vae', 'embeddings', 'upscale_models', 'controlnet', 'clip',
  'clip_vision', 'unet', 'diffusion_models', 'text_encoders', 'model_patches', 'ultralytics/bbox'] as const

export interface ComfyModelFile { folder: typeof MODEL_FOLDERS[number]; file_name: string; source: string; sha256: string | null; size: number | null }
export interface ComfyCustomNode { name: string; git_url: string; ref: string | null }
export interface ComfyProfileDefinition {
  comfyui_ref: string | null; pip_index_url: string | null; torch_index_url: string; github_proxy: string | null
  hf_endpoint: string; custom_nodes: ComfyCustomNode[]; models: ComfyModelFile[]; library_loras: string[]
}
export type ComfyLoraKind = 'character' | 'style' | 'other'
export type ComfyLoraArch = 'sdxl' | 'anima' | 'other'
export type ComfyLoraSliceRecipe = 'combobody' | 'nostyleleak'
export type ComfyTrainingArch = 'anima' | 'sdxl'
export type ComfyConnectProfile = 'anima' | 'anima-mirror' | 'sdxl'
export interface ComfyTrainingParams {
  epochs: number; network_dim: number; network_alpha: number; unet_lr: number; text_encoder_lr: number
  batch_size: number; resolution: number; save_every: number; repeats: number; seed: number
}
export const DEFAULT_TRAINING_PARAMS: ComfyTrainingParams = {
  epochs: 12, network_dim: 48, network_alpha: 24, unet_lr: 1e-4, text_encoder_lr: 5e-5,
  batch_size: 4, resolution: 1024, save_every: 2, repeats: 1, seed: 42,
}
export const DEFAULT_ANIMA_TRAINING_PARAMS: ComfyTrainingParams = {
  epochs: 12, network_dim: 32, network_alpha: 16, unet_lr: 1e-4, text_encoder_lr: 0,
  batch_size: 4, resolution: 1024, save_every: 2, repeats: 3, seed: 42,
}
export interface ComfyTrainingItem { generation_id: string; image_index: number; caption: string }
/** Exactly one source: site dataset items or an uploaded training set. */
export interface ComfyTrainingCreate {
  server_id: string; arch?: ComfyTrainingArch; kind: 'character' | 'style'; trigger: string; output_name: string; display_name: string
  stop_comfyui: boolean; params: ComfyTrainingParams; items?: ComfyTrainingItem[]; training_set_id?: string
}
export type ComfyTrainingSetStatus = 'processing' | 'ready' | 'failed'
/** An uploaded training set (zip of pictures + captions); only metadata reaches the browser. */
export interface ComfyTrainingSet {
  id: string; name: string; status: ComfyTrainingSetStatus; upload_size: number; image_count: number; byte_size: number
  ignored_count: number; error_code: string | null; error_detail: string[]; created_at: number; updated_at: number
}
export interface ComfyTrainingArtifact { file_name: string; bytes: number; epoch: number | null; final: boolean; lora_sha256: string | null }
export type ComfyTrainingStatus = 'preparing' | 'uploading' | 'training' | 'importing' | 'succeeded' | 'failed' | 'stopped'
export interface ComfyTraining {
  id: string; server_id: string; arch?: ComfyTrainingArch; kind: 'character' | 'style'; trigger: string; output_name: string; display_name: string
  params: ComfyTrainingParams; image_count: number; status: ComfyTrainingStatus; step: number | null; total_steps: number | null
  epoch: number | null; loss: number | null; artifacts: ComfyTrainingArtifact[]; lora_sha256: string | null; preset_id: string | null
  error_code: string | null; created_at: number; updated_at: number; finished_at: number | null; training_set_id?: string | null
}
export const TRAINING_ACTIVE: readonly ComfyTrainingStatus[] = ['preparing', 'uploading', 'training', 'importing']
export const retentionPending = (item: ComfyTraining): boolean =>
  item.status === 'failed' && item.error_code === 'comfy_training_retention_pending'
export interface ComfyLoraLabels { display_name: string; kind: ComfyLoraKind; arch?: ComfyLoraArch; note: string }
export interface ComfyLora extends ComfyLoraLabels { arch: ComfyLoraArch; sha256: string; file_name: string; bytes: number; created_at: number }
export interface ComfyProfile { id: string; name: string; definition: ComfyProfileDefinition; created_at: number; updated_at: number }
export interface ComfyPreset { key: string; name: string; description: string; definition: ComfyProfileDefinition }

export type ProvisionStatus = 'running' | 'succeeded' | 'failed' | 'stopped'
export interface ComfyProvisionJob {
  id: string; server_id: string; mode: 'full' | 'start'; profile_name: string | null; status: ProvisionStatus
  step: string | null; log: string; error_code: string | null; created_at: number; updated_at: number; finished_at: number | null
}

export type BindingKind = 'text' | 'string' | 'int' | 'float' | 'bool'
export type BindingRole = 'positive' | 'negative' | 'seed' | 'steps' | 'cfg' | 'sampler' | 'scheduler' | 'denoise'
  | 'width' | 'height' | 'batch_size' | 'checkpoint' | 'lora' | 'lora_strength' | 'other'
export interface ComfyBinding { key: string; label: string; role: BindingRole; kind: BindingKind; node_id: string; input: string }
export type BindingValue = string | number | boolean
export interface ComfyBoundValue extends ComfyBinding { default: BindingValue }
export type ComfyWorkflow = Record<string, { class_type: string; inputs: Record<string, unknown>; _meta?: { title?: string } }>

export interface ComfyAnalysis { node_count: number; output_nodes: string[]; bindings: ComfyBoundValue[]; warnings: string[] }
export interface ComfyTemplateSummary { id: string; name: string; current_revision: number; binding_count: number; created_at: number; updated_at: number }
export interface ComfyTemplate {
  id: string; name: string; revision: number; current_revision: number; workflow: ComfyWorkflow
  bindings: ComfyBoundValue[]; output_nodes: string[]; warnings: string[]; created_at: number; updated_at: number
}

export type SeedMode = 'random' | 'increment' | 'fixed'
export type RunStatus = 'running' | 'stopping' | 'completed' | 'stopped' | 'failed'
export type ItemStatus = 'submitting' | 'running' | 'succeeded' | 'failed' | 'outcome_unknown' | 'stopped'
export type ComfyImageRole = 'final' | 'first_pass'
export interface ComfyImage { id: string; ordinal: number; index: number; width: number; height: number; content_type: string; url: string; thumbnail_url: string; role?: ComfyImageRole }
export interface ComfySceneVariant {
  base_prompt?: string
  negative?: string
  quality?: string
  figure_prompts?: string[]
  canvas?: { w: number; h: number; line_width?: number | null }
  draws?: DatasetDraw[]
  recipe?: RecipeReference
}

export interface ComfyItem {
  ordinal: number; status: ItemStatus; seed: string | null; error_code: string | null; error_message: string | null
  images: ComfyImage[]; started_at: number | null; finished_at: number | null
  override?: Record<string, unknown> | null
  draws?: DatasetDraw[]
  recipe?: RecipeReference | null
}
export interface ComfyRun {
  id: string; source_kind?: 'template' | 'scene'; server_id: string | null; server_name: string
  /** Null for scene runs; `template_name` then holds the run name. */
  template_id: string | null; template_name: string; revision: number | null
  values: Record<string, BindingValue>; bindings: ComfyBoundValue[]; count: number; seed_mode: SeedMode; base_seed: string | null
  status: RunStatus; queue_position: number | null; succeeded_count: number; failed_count: number; image_count: number
  phase: string | null; remote_queue_position: number | null; server_error: string | null
  error_code: string | null; error_message: string | null; cover_image_id: string | null
  has_variants?: boolean
  created_at: number; updated_at: number; finished_at: number | null
}
export interface ComfyRunDetail extends ComfyRun {
  items: ComfyItem[]
  scene?: Record<string, unknown> | null
  notes?: string[]
  recipe_snapshots?: DatasetRecipeSnapshot[]
}

export interface ComfyCharacterPresetInput {
  name: string; lora_name: string | null; anima_lora_name?: string | null
  anima_negative_lora?: string | null; trigger: string
  strength: number; anima_strength?: number; anima_negative_strength?: number
  positive: string; negative: string
  pose3d_body?: ScenePose3DBody | null
}
export interface ComfyCharacterPreset extends ComfyCharacterPresetInput {
  id: string; anima_lora_name: string | null; anima_strength: number
  anima_negative_lora: string | null; anima_negative_strength: number
  created_at: number; updated_at: number
}
export interface ComfyPoseFigure { joints: Joint[]; region: Region | null; action: string }
export interface ComfyPosePresetInput { name: string; aspect_w: number; aspect_h: number; line_width: number | null; base_prompt: string; figures: ComfyPoseFigure[] }
export interface ComfyPosePreset extends ComfyPosePresetInput { id: string; key: string | null; builtin: boolean; created_at: number; updated_at: number }
/** An owner-uploaded repaint base (stored scaled to about one megapixel). */
export interface ComfyBaseUpload { id: string; width: number; height: number; source_width: number; source_height: number; byte_size: number; created_at: number }
export interface ComfySceneCompileResult { graph: Record<string, unknown>; pose_png_sha256: string | null; outputs: Record<string, ComfyImageRole>; loras: string[]; warnings: string[]
  /** Per figure: automatic conflict negatives as rendered into its region prompt. */
  figure_negatives?: string[][] }
export interface ComfyConnectResult {
  status: 'needs_confirmation' | 'provisioning'; server: ComfyServer; fingerprint: string | null; auto_trusted: boolean; job: ComfyProvisionJob | null
}
/** The owner's in-progress scene (server copy). `actions` are the per-figure pose action texts. */
export interface ComfySceneDraft { scene: Scene | null; actions: string[]; revision: number; updated_at: number | null }
export interface ComfySceneDraftSave { scene: Scene; actions: string[]; base_revision: number }
export interface ComfyRequirementResult { ready: boolean; missing_nodes: string[]; missing_models: string[] }

const json = (value: unknown, method = 'POST'): RequestInit => ({ method, body: JSON.stringify(value) })

/** Style presets are listed per target and model (the same look differs between models). */
export interface NovelAiStyleSettings { kind: 'novelai'; style_prompt: string; negative_prompt: string; steps: number; cfg_scale: number; sampler: string; quality: boolean }
export interface ComfyStyleSettings {
  kind: 'comfy'; lora: string | null; strength: number; trigger: string
  negative_lora?: string | null; negative_strength?: number
  quality: string; negative: string; steps: number; cfg: number; sampler: string; scheduler: string
}
export type StyleSettings = NovelAiStyleSettings | ComfyStyleSettings
export type StyleTarget = StyleSettings['kind']
export interface ComfySceneAuto {
  id: string; name: string; server_id: string; status: 'generating' | 'repainting' | 'completed' | 'failed'
  generation_id: string | null; image_count: number; run_ids: string[]; error_code: string | null; error_message: string | null
  created_at: number; updated_at: number
}
export interface StylePresetInput { name: string; target: StyleTarget; model: string; settings: StyleSettings }
export interface StylePreset extends StylePresetInput { id: string; created_at: number; updated_at: number }

export class ComfyApi {
  constructor(private readonly api: WorkspaceApi) {}

  get workspaceApi(): WorkspaceApi { return this.api }

  search(query: string, signal?: AbortSignal) { return this.api.search(query, signal) }

  keys() { return this.api.comfy<{ items: ComfyKey[] }>('/api/comfy/keys').then(page => page.items) }
  servers() { return this.api.comfy<{ items: ComfyServer[] }>('/api/comfy/servers').then(page => page.items) }
  createServer(input: ComfyServerInput) { return this.api.comfy<ComfyServer>('/api/comfy/servers', json(input)) }
  updateServer(id: string, input: ComfyServerInput) { return this.api.comfy<ComfyServer>(`/api/comfy/servers/${id}`, json(input, 'PUT')) }
  deleteServer(id: string) { return this.api.comfy<void>(`/api/comfy/servers/${id}`, { method: 'DELETE' }) }
  scanHostKey(id: string) { return this.api.comfy<ComfyServer>(`/api/comfy/servers/${id}/host-key/scan`, { method: 'POST' }) }
  trustHostKey(id: string, fingerprint: string) { return this.api.comfy<ComfyServer>(`/api/comfy/servers/${id}/host-key/trust`, json({ fingerprint })) }
  probe(id: string) { return this.api.comfy<ComfyServer>(`/api/comfy/servers/${id}/probe`, { method: 'POST' }) }
  stopComfy(id: string) { return this.api.comfy<void>(`/api/comfy/servers/${id}/comfyui/stop`, { method: 'POST' }) }
  provision(id: string, mode: 'full' | 'start', profileId: string | null) {
    return this.api.comfy<ComfyProvisionJob>(`/api/comfy/servers/${id}/provision`, json({ mode, profile_id: profileId }))
  }
  latestProvision(id: string) { return this.api.comfy<{ job: ComfyProvisionJob | null }>(`/api/comfy/servers/${id}/provision-jobs/latest`).then(value => value.job) }
  provisionJob(id: string) { return this.api.comfy<ComfyProvisionJob>(`/api/comfy/provision-jobs/${id}`) }
  stopProvision(id: string) { return this.api.comfy<ComfyProvisionJob>(`/api/comfy/provision-jobs/${id}/stop`, { method: 'POST' }) }
  check(serverId: string, templateId: string, values: Record<string, BindingValue>) {
    return this.api.comfy<ComfyRequirementResult>(`/api/comfy/servers/${serverId}/check`, json({ template_id: templateId, values }))
  }
  checkScene(serverId: string, scene: Scene) {
    return this.api.comfy<ComfyRequirementResult>(`/api/comfy/servers/${serverId}/check-scene`, json({ scene }))
  }

  loras() { return this.api.comfy<{ items: ComfyLora[] }>('/api/comfy/loras').then(page => page.items) }
  deleteLora(sha: string) { return this.api.comfy<void>(`/api/comfy/loras/${sha}`, { method: 'DELETE' }) }
  trainings() { return this.api.comfy<{ items: ComfyTraining[] }>('/api/comfy/trainings').then(page => page.items) }
  trainingSets() { return this.api.comfy<{ items: ComfyTrainingSet[] }>('/api/comfy/training-sets').then(page => page.items) }
  trainingSet(id: string) { return this.api.comfy<ComfyTrainingSet>(`/api/comfy/training-sets/${id}`) }
  /** Streams the zip with upload progress; the server converts it afterwards (status processing). */
  uploadTrainingSet(file: Blob, name: string, onProgress?: (loaded: number, total: number) => void, signal?: AbortSignal) {
    const type = file.type === 'application/x-zip-compressed' ? file.type : 'application/zip'
    return this.api.comfyUpload<ComfyTrainingSet>(`/api/comfy/training-sets/upload?name=${encodeURIComponent(name)}`, file, type, { onProgress, signal })
  }
  renameTrainingSet(id: string, name: string) { return this.api.comfy<ComfyTrainingSet>(`/api/comfy/training-sets/${id}`, json({ name }, 'PATCH')) }
  deleteTrainingSet(id: string) { return this.api.comfy<void>(`/api/comfy/training-sets/${id}`, { method: 'DELETE' }) }
  createTraining(input: ComfyTrainingCreate) { return this.api.comfy<ComfyTraining>('/api/comfy/trainings', json(input)) }
  stopTraining(id: string) { return this.api.comfy<ComfyTraining>(`/api/comfy/trainings/${id}/stop`, { method: 'POST' }) }
  retryTrainingRetention(id: string) {
    return this.api.comfy<ComfyTraining>(`/api/comfy/trainings/${id}/retention/retry`, { method: 'POST', redirect: 'error' })
  }
  importTrainingArtifact(id: string, fileName: string) {
    return this.api.comfy<ComfyTraining>(`/api/comfy/trainings/${id}/import`, json({ file_name: fileName }))
  }
  labelLora(sha: string, labels: ComfyLoraLabels) { return this.api.comfy<ComfyLora>(`/api/comfy/loras/${sha}`, json(labels, 'PATCH')) }
  sliceLora(sha: string, recipe: ComfyLoraSliceRecipe = 'combobody', outputName?: string) {
    return this.api.comfy<ComfyLora>(`/api/comfy/loras/${sha}/slice`, json({ recipe, ...(outputName ? { output_name: outputName } : {}) }))
  }
  /** Streams a local .safetensors LoRA file directly into the server's LoRA library. */
  uploadLora(
    file: Blob,
    options: { name: string; arch?: ComfyLoraArch; kind?: ComfyLoraKind; display_name?: string; note?: string },
    callbacks: { onProgress?: (loaded: number, total: number) => void; signal?: AbortSignal } = {},
  ) {
    const params = new URLSearchParams({ name: options.name })
    if (options.arch) params.set('arch', options.arch)
    if (options.kind) params.set('kind', options.kind)
    if (options.display_name) params.set('display_name', options.display_name)
    if (options.note) params.set('note', options.note)
    return this.api.comfyUpload<ComfyLora>(`/api/comfy/loras/upload?${params.toString()}`, file, 'application/octet-stream', callbacks)
  }
  presets() { return this.api.comfy<{ items: ComfyPreset[] }>('/api/comfy/profile-presets').then(page => page.items) }
  profiles() { return this.api.comfy<{ items: ComfyProfile[] }>('/api/comfy/profiles').then(page => page.items) }
  createProfile(name: string, definition: ComfyProfileDefinition) { return this.api.comfy<ComfyProfile>('/api/comfy/profiles', json({ name, definition })) }
  updateProfile(id: string, name: string, definition: ComfyProfileDefinition) {
    return this.api.comfy<ComfyProfile>(`/api/comfy/profiles/${id}`, json({ name, definition }, 'PUT'))
  }
  deleteProfile(id: string) { return this.api.comfy<void>(`/api/comfy/profiles/${id}`, { method: 'DELETE' }) }

  analyze(workflow: unknown) { return this.api.comfy<ComfyAnalysis>('/api/comfy/templates/analyze', json({ workflow })) }
  templates() { return this.api.comfy<{ items: ComfyTemplateSummary[] }>('/api/comfy/templates').then(page => page.items) }
  template(id: string) { return this.api.comfy<ComfyTemplate>(`/api/comfy/templates/${id}`) }
  createTemplate(name: string, workflow: unknown, bindings: ComfyBinding[] | null) {
    return this.api.comfy<ComfyTemplate>('/api/comfy/templates', json({ name, workflow, bindings }))
  }
  updateTemplate(id: string, name: string, bindings: ComfyBinding[] | null, workflow?: unknown) {
    return this.api.comfy<ComfyTemplate>(`/api/comfy/templates/${id}`, json({ name, ...(bindings ? { bindings } : {}), ...(workflow ? { workflow } : {}) }, 'PUT'))
  }
  deleteTemplate(id: string) { return this.api.comfy<void>(`/api/comfy/templates/${id}`, { method: 'DELETE' }) }

  createRun(body: { id: string; server_id: string; template_id: string; values: Record<string, BindingValue>; count: number; seed_mode: SeedMode }) {
    return this.api.comfy<ComfyRunDetail>('/api/comfy/runs', json(body))
  }
  runs(offset = 0, limit = 20) { return this.api.comfy<{ items: ComfyRun[]; next_offset: number | null }>(`/api/comfy/runs?limit=${limit}&offset=${offset}`) }
  run(id: string) { return this.api.comfy<ComfyRunDetail>(`/api/comfy/runs/${id}`) }
  stopRun(id: string) { return this.api.comfy<ComfyRunDetail>(`/api/comfy/runs/${id}/stop`, { method: 'POST' }) }
  deleteRun(id: string) { return this.api.comfy<void>(`/api/comfy/runs/${id}`, { method: 'DELETE' }) }
  deleteImage(id: string) { return this.api.comfy<void>(`/api/comfy/images/${id}`, { method: 'DELETE' }) }
  image(path: string, signal?: AbortSignal) { return this.api.comfyImage(path, signal) }

  colab(signal?: AbortSignal) {
    return this.api.comfy<unknown>('/api/comfy/colab', { signal }).then(checkedColabStatus)
  }
  startColab(gpu: ColabGpu, signal?: AbortSignal) {
    return this.api.comfy<unknown>('/api/comfy/colab/start', { ...json({ gpu }), signal }).then(checkedColabStatus)
  }
  cancelColab(signal?: AbortSignal) {
    return this.api.comfy<unknown>('/api/comfy/colab/cancel', { method: 'POST', signal }).then(checkedColabStatus)
  }
  reuseColab(requestId: string, signal?: AbortSignal) {
    return this.api.comfy<unknown>('/api/comfy/colab/reuse', {
      ...json({ confirm_training_finished: true, request_id: requestId }), redirect: 'error', cache: 'no-store', signal,
    }).then(checkedColabStatus)
  }
  mountColabDrive(signal?: AbortSignal) {
    return this.api.comfy<unknown>('/api/comfy/colab/drive/mount', { method: 'POST', redirect: 'error', signal }).then(checkedColabStatus)
  }
  colabDriveConsent(requestId: string, signal?: AbortSignal) {
    return this.api.comfy<unknown>('/api/comfy/colab/drive/consent', {
      ...json({ request_id: requestId }), redirect: 'error', cache: 'no-store', signal,
    })
  }
  confirmColabDrive(requestId: string, signal?: AbortSignal) {
    return this.api.comfy<unknown>('/api/comfy/colab/drive/confirm', {
      ...json({ request_id: requestId }), redirect: 'error', signal,
    }).then(checkedColabStatus)
  }

  connect(
    command: string,
    confirmFingerprint: string | null = null,
    options: { profile?: ComfyConnectProfile; style_lora?: string | null; negative_lora?: string | null; extra_loras?: string[] } = {},
  ) {
    return this.api.comfy<ComfyConnectResult>('/api/comfy/connect', json({
      command,
      confirm_fingerprint: confirmFingerprint,
      ...(options.profile ? { profile: options.profile } : {}),
      ...(options.style_lora !== undefined ? { style_lora: options.style_lora } : {}),
      ...(options.negative_lora !== undefined ? { negative_lora: options.negative_lora } : {}),
      ...(options.extra_loras?.length ? { extra_loras: options.extra_loras } : {}),
    }))
  }

  // Scene builder ------------------------------------------------------------------------
  characterPresets() { return this.api.comfy<{ items: ComfyCharacterPreset[] }>('/api/comfy/character-presets').then(page => page.items) }
  createCharacterPreset(input: ComfyCharacterPresetInput) { return this.api.comfy<ComfyCharacterPreset>('/api/comfy/character-presets', json(input)) }
  updateCharacterPreset(id: string, input: ComfyCharacterPresetInput) {
    return this.api.comfy<ComfyCharacterPreset>(`/api/comfy/character-presets/${id}`, json(input, 'PUT'))
  }
  deleteCharacterPreset(id: string) { return this.api.comfy<void>(`/api/comfy/character-presets/${id}`, { method: 'DELETE' }) }
  posePresets() { return this.api.comfy<{ items: ComfyPosePreset[] }>('/api/comfy/pose-presets').then(page => page.items) }
  createPosePreset(input: ComfyPosePresetInput) { return this.api.comfy<ComfyPosePreset>('/api/comfy/pose-presets', json(input)) }
  updatePosePreset(id: string, input: ComfyPosePresetInput) { return this.api.comfy<ComfyPosePreset>(`/api/comfy/pose-presets/${id}`, json(input, 'PUT')) }
  deletePosePreset(id: string) { return this.api.comfy<void>(`/api/comfy/pose-presets/${id}`, { method: 'DELETE' }) }
  pose3dPresets() { return this.api.comfy<{ items: ComfyPose3DPreset[] }>('/api/comfy/pose3d-presets').then(page => page.items) }
  createPose3dPreset(input: ComfyPose3DPresetInput) { return this.api.comfy<ComfyPose3DPreset>('/api/comfy/pose3d-presets', json(input)) }
  updatePose3dPreset(id: string, input: ComfyPose3DPresetInput) { return this.api.comfy<ComfyPose3DPreset>(`/api/comfy/pose3d-presets/${id}`, json(input, 'PUT')) }
  deletePose3dPreset(id: string) { return this.api.comfy<void>(`/api/comfy/pose3d-presets/${id}`, { method: 'DELETE' }) }
  uploadPoseRender(file: Blob) {
    return this.api.comfy<ComfyPoseRender>('/api/comfy/pose-renders', { method: 'POST', body: file, headers: { 'Content-Type': file.type || 'image/png' } })
  }
  sceneDraft() { return this.api.comfy<ComfySceneDraft>('/api/comfy/scene-draft') }
  saveSceneDraft(body: ComfySceneDraftSave, keepalive = false) { return this.api.comfySaveSceneDraft<ComfySceneDraft>(body, keepalive) }
  baseUploads() { return this.api.comfy<{ items: ComfyBaseUpload[] }>('/api/comfy/base-uploads').then(page => page.items) }
  /** Raw picture body; the server scales it to about one megapixel. */
  uploadBase(file: Blob) {
    return this.api.comfy<ComfyBaseUpload>('/api/comfy/base-uploads', { method: 'POST', body: file, headers: { 'Content-Type': file.type } })
  }
  deleteBaseUpload(id: string) { return this.api.comfy<void>(`/api/comfy/base-uploads/${id}`, { method: 'DELETE' }) }
  compileScene(scene: Scene) { return this.api.comfy<ComfySceneCompileResult>('/api/comfy/scenes/compile', json({ scene })) }
  poseImage(scene: Scene) { return this.api.comfyPoseImage(scene) }
  createSceneRun(body: {
    id: string; server_id: string; name: string | null; scene: Scene
    variants?: ComfySceneVariant[]; recipe_snapshots?: DatasetRecipeSnapshot[]
  }) {
    return this.api.comfy<ComfyRunDetail>('/api/comfy/scene-runs', json(body))
  }
  createSceneAuto(body: { id: string; server_id: string; name: string | null; scene: Scene }) {
    return this.api.comfy<ComfySceneAuto>('/api/comfy/scene-autos', json(body))
  }
  sceneAutos() { return this.api.comfy<{ items: ComfySceneAuto[] }>('/api/comfy/scene-autos').then(page => page.items) }
  stylePresets(target: StyleTarget) { return this.api.comfy<{ items: StylePreset[] }>(`/api/comfy/style-presets?target=${target}`).then(page => page.items) }
  createStylePreset(input: StylePresetInput) { return this.api.comfy<StylePreset>('/api/comfy/style-presets', json(input)) }
  updateStylePreset(id: string, input: StylePresetInput) { return this.api.comfy<StylePreset>(`/api/comfy/style-presets/${id}`, json(input, 'PUT')) }
  deleteStylePreset(id: string) { return this.api.comfy<void>(`/api/comfy/style-presets/${id}`, { method: 'DELETE' }) }
}

const MESSAGES: Record<string, string> = {
  comfy_training_set_too_large: '训练集 zip 超过 4 GB。', comfy_training_set_limit: '上传的训练集太多（最多 100 个），请先删除一些。',
  comfy_training_set_not_found: '训练集不存在或已删除。', comfy_training_set_not_ready: '训练集还没处理完或处理失败，不能训练。',
  comfy_training_set_processing: '训练集正在处理，完成后才能删除。', comfy_training_set_name_invalid: '训练集名称需要 1–80 个字符。',
  ssh_key_missing: '所选 SSH 密钥不存在，请先在服务器上执行 novelai-admin comfy-import-key 导入。',
  ssh_unreachable: '无法通过 SSH 连接服务器，请检查地址、端口和服务器是否开机。',
  ssh_auth_failed: '服务器拒绝了这把密钥，请确认公钥已加入 authorized_keys。',
  ssh_host_key_mismatch: '服务器主机密钥与已信任的不一致（可能已重装或被冒充）。确认后请重新扫描并信任。',
  ssh_host_key_unpinned: '请先确认并信任服务器主机密钥。',
  ssh_upload_failed: '文件上传失败。',
  remote_timeout: '远端命令超时。',
  comfy_unreachable: 'ComfyUI 未响应，请先在服务器页初始化或启动 ComfyUI。',
  comfy_timeout: 'ComfyUI 请求超时。',
  comfy_bad_response: 'ComfyUI 响应异常。',
  comfy_probe_failed: '服务器检测失败。',
  comfy_server_not_found: '服务器不存在。',
  comfy_server_name_taken: '服务器名称已被使用。',
  comfy_server_changed: '服务器信息已变化，请刷新后重试。',
  comfy_server_busy: '服务器正在初始化或仍有未完成的作图任务。',
  comfy_profile_not_found: '环境配置不存在。',
  comfy_profile_name_taken: '环境配置名称已被使用。',
  comfy_profile_required: '请选择环境配置。',
  comfy_provision_active: '这台服务器正在初始化，请等待完成或停止。',
  comfy_provision_not_found: '初始化记录不存在。',
  colab_not_ready: 'Colab 尚未就绪，请在 GPU 面板核对连接和初始化状态。',
  colab_forbidden: '当前账号未启用 Colab 作图。',
  colab_training_unavailable: '此桥接端口不接受网页训练任务，请使用单独授权的 Colab 训练流程。',
  colab_drive_unmounted: 'Google Drive 未挂载，请在 GPU 面板重新挂载。',
  colab_lora_missing: 'Google Drive 中缺少所需的 LoRA，请核对云端副本。',
  colab_lora_timeout: '从 Google Drive 读取 LoRA 超时，请检查挂载状态。',
  colab_lora_invalid: 'Google Drive 中的 LoRA 未通过校验，请核对云端副本。',
  colab_lora_failed: '从 Google Drive 读取 LoRA 失败，请检查挂载状态和文件权限。',
  comfy_workflow_ui_format: '这是 ComfyUI 普通保存格式。请在 ComfyUI 中使用「导出 (API)」并上传导出的文件。',
  comfy_workflow_invalid: '工作流 JSON 无效。',
  comfy_binding_invalid: '参数绑定无效，请检查节点与输入。',
  comfy_template_not_found: '工作流不存在。',
  comfy_template_name_taken: '工作流名称已被使用。',
  comfy_value_invalid: '参数值无效。',
  comfy_run_not_found: '作图任务不存在。',
  comfy_run_conflict: '任务编号冲突，请刷新后重新提交。',
  comfy_run_queue_full: '未完成的作图任务过多（上限 20），请等待或停止一些。',
  comfy_run_active: '任务仍在进行，请先停止。',
  comfy_image_not_found: '图片不存在或已删除。',
  comfy_lora_not_found: 'LoRA 不存在或已删除。',
  comfy_lora_slice_unsupported: '只有 Anima 底模的 LoRA 支持离线切片去画风。',
  comfy_lora_slice_failed: 'LoRA 切片失败（文件格式异常或磁盘空间不足）。',
  comfy_lora_name_taken: '同名 LoRA 文件已存在于本机 LoRA 库中，请更换文件名。',
  comfy_lora_name_invalid: 'LoRA 文件名须为英文字母或数字开头的 .safetensors 文件名。',
  comfy_lora_invalid: '上传的文件不是有效的 .safetensors 模型文件。',
  comfy_lora_too_large: 'LoRA 文件超过 2 GiB 上限。',
  comfy_ssh_command_invalid: '无法识别这条 ssh 命令，请粘贴形如 ssh -p 26130 root@i-2.gpushare.com 的命令。',
  comfy_character_not_found: '角色预设不存在或已删除。',
  comfy_character_name_taken: '角色预设名称已被使用。',
  comfy_scene_auto_size: 'NovelAI 底图的宽高必须是 64 的倍数且不超过 2048，请调整画布尺寸。',
  comfy_scene_auto_prompt: '有人物既没有提示词也没有角色预设特征。',
  comfy_scene_auto_figures: 'NovelAI 自动底图需要 1-6 个人物。',
  comfy_scene_auto_required: '这个场景开启了 NovelAI 自动底图，请用「开始作图」提交。',
  novelai_paused: 'NovelAI 暂时不可用，请稍后再试。',
  queue_full: 'NovelAI 队列已满，请稍后再试。',
  generation_not_configured: 'NovelAI 生成服务未配置。',
  style_preset_name_taken: '这个模型下已有同名画风预设。',
  style_preset_not_found: '画风预设不存在，可能已被删除。',
  style_preset_limit: '画风预设太多了（最多 500 个）。',
  comfy_pose_not_found: '姿势预设不存在或已删除。',
  comfy_pose_name_taken: '姿势预设名称已被使用。',
  comfy_pose_builtin: '内置姿势不能修改或删除，可另存为自己的预设。',
  comfy_pose3d_not_found: '3D 姿势预设不存在或已删除。',
  comfy_pose3d_name_taken: '3D 姿势预设名称已被使用。',
  comfy_pose3d_builtin: '内置 3D 姿势不能修改或删除，可另存为自己的预设。',
  comfy_pose3d_limit: '保存的 3D 姿势预设数量已达上限。',
  comfy_pose_render_invalid: '3D 姿势图格式或尺寸无效（需 256–4096 且为 8 的倍数）。',
  comfy_pose_render_too_large: '3D 姿势图超过 16 MiB 限制。',
  comfy_pose_render_not_found: '3D 姿势渲染图已过期或不存在，请重新提交。',
  comfy_scene_pose3d_anima_only: '3D 姿势控制仅支持 Anima 模型。',
  comfy_scene_pose3d_no_base: '3D 姿势控制仅用于无底图单人直出，请先移除底图。',
  comfy_scene_pose3d_single_only: '3D 姿势控制目前仅支持单人直出，请保留 1 个人物。',
  comfy_scene_pose3d_unavailable: '3D 姿势渲染图不可用，请重试。',
  comfy_scene_pose3d_size: '3D 姿势图尺寸与当前画布不一致，请重新渲染。',
  comfy_preset_limit: '预设数量已达上限。',
  comfy_scene_preset_missing: '有人物使用的角色预设已被删除，请重新选择。',
  comfy_scene_region_missing: '多人场景中每个人物都需要区域框或至少一个可见关节。',
  comfy_scene_anima_base_required: 'Anima 多人场景需要先上传底图或开启「NovelAI 自动底图」（无底图模式仅支持单人直出）。',
  comfy_pose_unavailable: '骨架图丢失，无法继续这次作图。',
  comfy_scene_draft_too_large: '场景草稿过大，无法保存到服务器。',
  comfy_scene_draft_conflict: '场景草稿已在其他设备或标签页中修改。',
  comfy_pose_upload_failed: '骨架图上传到 ComfyUI 失败。',
  comfy_training_not_found: '训练记录不存在。',
  comfy_training_retention_pending: '权重备份或校验尚未完成，请检查存储和连接状态。',
  comfy_training_retention_unavailable: '暂时无法核验或保存训练权重，请检查存储和备份状态。',
  comfy_training_active: '这台服务器上已有训练在进行，请等它结束或先停止。',
  comfy_training_name_taken: '输出文件名已被本机 LoRA 库或其他训练使用，请换一个。',
  comfy_training_name_invalid: '输出文件名只能用字母、数字、下划线、点和短横线。',
  comfy_training_duplicate_image: '同一张图被选了两次。',
  comfy_training_artifact_not_found: '这个训练存档不存在。',
  comfy_training_download_failed: '从 GPU 服务器下载 LoRA 失败。',
  comfy_training_import_failed: 'LoRA 入库失败（文件名可能已被占用）。',
  comfy_training_disk_full: '本服务器磁盘空间不足。',
}

export function comfyErrorText(error: unknown, safeError?: string): string {
  if (safeError) return error instanceof ApiFailure && error.code.startsWith('colab_') ? MESSAGES[error.code] ?? safeError : safeError
  // The connect parser explains in Chinese which part of the pasted command is wrong.
  if (error instanceof ApiFailure && error.code === 'comfy_ssh_command_invalid' && /[\u3400-\u9fff]/.test(error.message)) return error.message
  if (error instanceof ApiFailure && MESSAGES[error.code]) return MESSAGES[error.code]
  if (error instanceof ApiFailure && error.code === 'validation_error') return '输入不符合要求，请检查各字段格式。'
  return errorText(error)
}

const ITEM_CODES: Record<string, string> = {
  comfy_prompt_rejected: 'ComfyUI 拒绝了工作流', comfy_submit_failed: '提交失败', comfy_execution_failed: '执行出错',
  comfy_item_timeout: '超时', comfy_download_failed: '图片下载失败', comfy_invalid_image: '图片格式无效',
  result_storage_unavailable: '本机存储空间不足', outcome_unknown: '结果未知（未重复提交）',
  comfy_requirements_missing: '服务器缺少节点或模型', interrupted: '服务重启中断',
  comfy_pose_upload_failed: '骨架图上传失败', comfy_pose_unavailable: '骨架图丢失',
  provision_base_failed: '安装 ComfyUI 失败', provision_node_failed: '安装节点失败', provision_model_failed: '下载模型失败',
  provision_start_failed: '启动失败', provision_lora_missing: '本机 LoRA 库缺少所选 LoRA',
  provision_lora_failed: '上传 LoRA 失败', comfy_start_timeout: 'ComfyUI 启动后未就绪', provision_internal_error: '内部错误',
  comfy_trainer_missing: 'GPU 服务器上未找到 sd-scripts 训练环境（Anima 需含 anima_train_network.py）',
  comfy_training_checkpoint_missing: 'GPU 服务器上缺少对应底模文件（Anima 需 UNet/Qwen3/VAE；SDXL 需 NoobAI 底模）',
  comfy_training_prepare_failed: '准备训练目录失败', comfy_training_remote_disk_full: 'GPU 服务器磁盘空间不足',
  comfy_training_upload_failed: '上传训练集失败', comfy_training_launch_failed: '启动训练失败',
  comfy_training_failed: '训练出错退出', comfy_training_lost: '训练进程消失（服务器可能重启或已退租）',
  comfy_training_runs_active: '这台服务器还有作图任务在跑，未停止 ComfyUI', comfy_training_source_not_found: '训练集里有图片已不存在',
  comfy_training_empty: '没有可用的图片（都已弃置或过期）', comfy_training_internal_error: '内部错误',
  comfy_training_disk_full: '本服务器磁盘空间不足', comfy_training_download_failed: '下载 LoRA 失败',
  comfy_training_import_failed: 'LoRA 入库失败', ssh_unreachable: '连不上 GPU 服务器',
  comfy_training_set_zip_invalid: '不是有效的 zip 文件', comfy_training_set_zip_bomb: 'zip 内容异常（条目过多、解压后过大或压缩比异常）',
  comfy_training_set_encrypted: 'zip 里有加密文件，请去掉密码后重新打包', comfy_training_set_caption_missing: '有图片缺少同名 .txt 描述词',
  comfy_training_set_caption_empty: '有描述词文件是空的', comfy_training_set_caption_invalid: '有描述词不是 UTF-8 文本或超过 4000 字符',
  comfy_training_set_duplicate_name: '不同文件夹里有同名的图片或描述词', comfy_training_set_image_invalid: '有图片无法读取（损坏或格式不支持）',
  comfy_training_set_empty: 'zip 里没有图片', comfy_training_set_too_many: '图片超过 5000 张',
  comfy_training_set_interrupted: '处理时服务重启中断，请重新上传', comfy_training_set_failed: '处理失败',
}

export function failureText(code: string | null): string {
  if (!code) return ''
  return ITEM_CODES[code] ?? MESSAGES[code] ?? code
}

export function newId(): string {
  return crypto.randomUUID()
}
