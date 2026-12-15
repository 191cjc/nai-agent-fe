import { makeAutoObservable, reaction, runInAction } from 'mobx'
import type {
  ComfyApi, ComfyCharacterPreset, ComfyCharacterPresetInput, ComfyPosePreset, ComfyPosePresetInput, ComfyRequirementResult, ComfyRunDetail,
  ComfyBaseUpload, ComfyLora, ComfySceneAuto, ComfySceneCompileResult, ComfySceneDraft, ComfySceneVariant,
} from './comfy-api'
import type { DatasetRecipeSnapshot } from './recipe'
import {
  MAX_FIGURES, applyPosePreset, dragJointPose, isAnimaCheckpoint, splitActionTags, switchArchitecture, type JointDragMode, type SceneArchitecture, autoRegion, defaultDraft, featurePrompt, dragRegion, freeSlot, mirrorFigure, newFigure,
  normalizeDraft, refitFigure, restoreJoint, rotateFigure, scaleFigure, stripRegions, toScene, translateFigure, withBase, withComfyBase, withoutBase,
  evenlySpacedPosition, figureRegion, positionBox, type DraftFigure, type Point, type Region, type Scene, type SceneDraft,
} from './scene-geometry.ts'
import { repaintSource, type RepaintSource } from './repaint-base.ts'
import {
  defaultPose3D, defaultPose3DState, mirrorPose3DState, parseImportedPoseJson, pose3DRenderSignature,
  type ComfyPose3DPreset, type ComfyPose3DPresetInput, type ScenePose3D, type ScenePose3DBody, type ScenePose3DState,
} from './pose3d.ts'
import { decodeMask, encodeMask, maskGrid, strokeCells } from './mask-paint.ts'
import type { GenerationView } from './api'

export type SceneClient = Pick<ComfyApi, 'characterPresets' | 'createCharacterPreset' | 'updateCharacterPreset' | 'deleteCharacterPreset'
  | 'posePresets' | 'createPosePreset' | 'updatePosePreset' | 'deletePosePreset' | 'compileScene' | 'poseImage' | 'createSceneRun'
  | 'sceneDraft' | 'saveSceneDraft'> & Partial<Pick<ComfyApi, 'createSceneAuto' | 'sceneAutos' | 'run' | 'baseUploads' | 'uploadBase' | 'deleteBaseUpload' | 'checkScene' | 'pose3dPresets' | 'createPose3dPreset' | 'updatePose3dPreset' | 'deletePose3dPreset' | 'uploadPoseRender'>>
export type DraftStorage = Pick<Storage, 'getItem' | 'removeItem'>
export type DraftSyncStatus = 'loading' | 'load_error' | 'conflict' | 'saving' | 'error' | 'unsaved' | 'saved'
export type RegionHandle = 'move' | 'nw' | 'ne' | 'sw' | 'se' | 'n' | 's' | 'e' | 'w'

export interface SceneStoreOptions {
  client: SceneClient
  library?: () => ComfyLora[]
  errorText: (error: unknown) => string
  /** Where older builds kept the draft; read once to migrate it to the server, then cleared. */
  legacyStorage?: DraftStorage | null
  onRun?: (run: ComfyRunDetail) => void
  now?: () => number
  newId?: () => string
}

/** Pre-server draft location; only read for the one-time migration. */
export const DRAFT_KEY = 'nai.comfy.scene-draft.v1'
const HISTORY_LIMIT = 100
const COALESCE_MS = 1200
export const SAVE_DELAY_MS = 1000
const MAX_ACTION = 2000

/** The server draft body for a browser draft: the API scene plus per-figure action texts. */
function draftPayload(draft: SceneDraft): string {
  return JSON.stringify({ scene: toScene(draft), actions: draft.figures.map(figure => figure.action.slice(0, MAX_ACTION)) })
}

function draftFromServer(view: ComfySceneDraft): SceneDraft {
  if (!view.scene) return defaultDraft()
  return normalizeDraft({ ...view.scene, figures: view.scene.figures.map((figure, index) => ({ ...figure, action: view.actions[index] ?? '' })) })
}

/**
 * The scene builder draft: layout, repaint, figure assignments, settings and run
 * submission. The draft lives on the server (one per owner),
 * saved about a second after edits and when the page is hidden, with revision checks.
 */
export class SceneStore {
  draft: SceneDraft
  legacyPreview: SceneDraft | null = null
  selectedId: string | null = null
  selectedJoint: number | null = null
  /** Dragging a joint also moves its children (face with the nose, hand with the elbow...). */
  linkJoints = true
  characters: ComfyCharacterPreset[] = []
  /** Brush tool for NovelAI-base regions (not saved): off = boxes, paint / erase cells. */
  brushMode: 'off' | 'paint' | 'erase' = 'off'
  /** Brush radius in grid cells (8 canvas pixels each). */
  brushSize = 6
  /** Canvas view zoom (phones: two-finger pinch); s = scale, x/y = screen-pixel offset. */
  zoom = { s: 1, x: 0, y: 0 }
  /** Full-auto NovelAI chains of this session's owner (server memory, newest first). */
  autos: ComfySceneAuto[] = []
  private autoTimer: ReturnType<typeof setTimeout> | null = null
  private announced = new Set<string>()
  poses: ComfyPosePreset[] = []
  poses3d: ComfyPose3DPreset[] = []
  private pose3dRenderer: ((w: number, h: number) => Promise<Blob>) | null = null
  private pose3dRenderCache: { sig: string; renderId: string } | null = null
  acting = false
  error = ''
  notice = ''
  compiled: ComfySceneCompileResult | null = null
  serverCheck: ComfyRequirementResult | null = null
  /** Recently uploaded repaint bases (newest first); loaded on demand. */
  baseUploads: ComfyBaseUpload[] = []
  private deletedUploads = new Set<string>()
  past: string[] = []
  future: string[] = []
  // Server draft sync
  loaded = false
  private pendingBase: { base: { generation_id: string; image_index: number }; w: number; h: number; source: RepaintSource } | null = null
  loadingDraft = false
  saving = false
  syncError = ''
  /** The server draft that a save found newer than ours; the user picks which one wins. */
  conflict: ComfySceneDraft | null = null
  revision = 0
  savedPayload = ''
  private readonly options: SceneStoreOptions
  private lastKey = ''
  private lastAt = 0
  private gesture: { id: string; base: DraftFigure; before: string } | null = null
  private persistence: (() => void) | null = null
  private epoch = 0
  private saveAgain = false

  constructor(options: SceneStoreOptions) {
    this.options = options
    this.draft = defaultDraft()
    this.selectedId = this.draft.figures[0]?.id ?? null
    // Lookups used inside computed values stay plain functions so their reads are tracked.
    makeAutoObservable<SceneStore, 'options' | 'lastKey' | 'lastAt' | 'gesture' | 'persistence' | 'epoch' | 'saveAgain' | 'autoTimer' | 'announced' | 'pose3dRenderer' | 'pose3dRenderCache'>(this,
      { options: false, lastKey: false, lastAt: false, gesture: false, persistence: false, epoch: false, saveAgain: false,
        autoTimer: false, announced: false, pose3dRenderer: false, pose3dRenderCache: false,
        character: false, characterLora: false, figureLora: false, figureNegativeLora: false, isPromptAuto: false, poseInput: false,
        positionRegion: false, baseRegion: false },
      { autoBind: true })
    const stop = reaction(() => this.payload, () => { void this.save() }, { delay: SAVE_DELAY_MS })
    // A reload or tab switch right after an edit must not lose it: save when the page is hidden.
    const flush = () => this.flush()
    const hidden = () => { if (typeof document !== 'undefined' && document.visibilityState === 'hidden') this.flush() }
    if (typeof window !== 'undefined') window.addEventListener('pagehide', flush)
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', hidden)
    this.persistence = () => {
      stop()
      if (typeof window !== 'undefined') window.removeEventListener('pagehide', flush)
      if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', hidden)
    }
  }

  // Derived -------------------------------------------------------------------------------
  get scene(): Scene {
    const scene = toScene(this.draft)
    if (this.isAnima) for (const figure of scene.figures) {
      const preset = this.character(figure.character_preset)
      if (!figure.lora_name && preset && !preset.anima_lora_name) {
        const matched = this.animaLoraFor(preset)
        if (matched) figure.lora_name = matched
      }
    }
    return scene
  }

  get animaFinals() {
    const finals = new Map<string, string | null>()
    for (const item of this.options.library?.() ?? []) {
      if (item.arch !== 'anima' || item.kind === 'style') continue
      const stem = /^(.+)_anima_\d+\.safetensors$/i.exec(item.file_name)?.[1]?.toLowerCase()
      if (stem) finals.set(stem, finals.has(stem) ? null : item.file_name)
    }
    return finals
  }

  animaLoraFor(preset: ComfyCharacterPreset) {
    if (preset.anima_lora_name) return preset.anima_lora_name
    const trigger = preset.trigger.trim().toLowerCase()
    const legacy = preset.lora_name?.replace(/(?:_v\d+[a-z]?)?\.safetensors$/i, '').toLowerCase()
    return this.animaFinals.get(trigger) ?? (legacy && this.animaFinals.get(legacy)) ?? null
  }
  get aspect(): number { return this.draft.canvas.w / this.draft.canvas.h }
  get selectedIndex(): number { return this.draft.figures.findIndex(figure => figure.id === this.selectedId) }
  get selected(): DraftFigure | null { return this.draft.figures.find(figure => figure.id === this.selectedId) ?? null }
  get canUndo(): boolean { return this.past.length > 0 }
  get canRedo(): boolean { return this.future.length > 0 }

  get isAnima(): boolean { return isAnimaCheckpoint(this.draft.sampler.checkpoint) }
  get positionsMode(): boolean { return this.isAnima && !this.draft.base && !!this.draft.novelai && this.draft.figures.length > 1 }
  get pose3dActive(): boolean { return this.isAnima && !this.draft.base && !this.draft.novelai && Boolean(this.draft.pose3d?.enabled) && this.draft.figures.length <= 1 }
  get legacyScene(): SceneDraft | null { return this.legacyPreview ?? (this.isAnima ? null : this.draft) }

  baseRegion(figure: DraftFigure): Region {
    if (figure.region) return figure.region
    const figures = this.draft.figures
    const index = figures.findIndex(item => item.id === figure.id)
    return { x: index / figures.length, y: 0, w: 1 / figures.length, h: 1 }
  }

  positionRegion(figure: DraftFigure): Region {
    const region = figureRegion(figure) ?? this.baseRegion(figure)
    return positionBox(region.x + region.w / 2, region.y + region.h / 2, this.draft.figures.length)
  }

  resetPositions(): void {
    if (!this.positionsMode) return
    this.update(({ figures }) => figures.forEach((figure, index) => { figure.region = evenlySpacedPosition(index, figures.length) }))
  }

  character(id: string | null): ComfyCharacterPreset | undefined {
    return id ? this.characters.find(item => item.id === id) : undefined
  }

  /** Active-architecture LoRA slot and default strength for a character preset. */
  characterLora(preset: ComfyCharacterPreset | null | undefined): { name: string | null; strength: number } {
    if (!preset) return { name: null, strength: this.isAnima ? 1 : 0.7 }
    return this.isAnima
      ? { name: this.animaLoraFor(preset), strength: preset.anima_strength ?? 1 }
      : { name: preset.lora_name ?? null, strength: preset.strength }
  }

  /** Effective LoRA for a figure (figure override wins over character preset). */
  figureLora(figure: DraftFigure): { name: string | null; strength: number; presetName: string | null; isOverride: boolean } {
    const preset = this.character(figure.character_preset)
    const base = this.characterLora(preset)
    const override = figure.lora_name?.trim() || null
    const name = override ?? base.name
    return { name, strength: base.strength, presetName: base.name, isOverride: Boolean(override && override !== base.name) }
  }

  /** Effective Anima negative style-strip LoRA for a figure (mirrors backend precedence). */
  figureNegativeLora(figure: DraftFigure): {
    lora: string | null; strength: number; source: 'off' | 'figure' | 'preset' | 'scene' | 'none'
    inheritedLora: string | null; inheritedStrength: number; inheritedSource: 'preset' | 'scene' | 'none'
  } {
    const preset = this.character(figure.character_preset)
    const presetNeg = preset?.anima_negative_lora?.trim() || null
    const presetStr = preset?.anima_negative_strength ?? -1
    const sceneNeg = this.draft.style.negative_lora?.trim() || null
    const sceneStr = this.draft.style.negative_strength ?? 0
    const inheritedLora = presetNeg ?? (sceneNeg && Math.abs(sceneStr) > 1e-6 ? sceneNeg : null)
    const inheritedStrength = presetNeg ? presetStr : (sceneNeg ? sceneStr : -1)
    const inheritedSource: 'preset' | 'scene' | 'none' = presetNeg ? 'preset' : (inheritedLora ? 'scene' : 'none')
    if (figure.negative_lora === '') {
      return { lora: null, strength: 0, source: 'off', inheritedLora, inheritedStrength, inheritedSource }
    }
    if (figure.negative_lora) {
      return {
        lora: figure.negative_lora, strength: figure.negative_strength ?? -1, source: 'figure',
        inheritedLora, inheritedStrength, inheritedSource,
      }
    }
    if (presetNeg) {
      return {
        lora: presetNeg, strength: figure.negative_strength ?? presetStr, source: 'preset',
        inheritedLora, inheritedStrength, inheritedSource,
      }
    }
    if (sceneNeg && Math.abs(figure.negative_strength ?? sceneStr) > 1e-6) {
      return {
        lora: sceneNeg, strength: figure.negative_strength ?? sceneStr, source: 'scene',
        inheritedLora, inheritedStrength, inheritedSource,
      }
    }
    return { lora: null, strength: 0, source: 'none', inheritedLora, inheritedStrength, inheritedSource }
  }

  /** Figures that load a character LoRA for the active model architecture. */
  get characterLoraCount(): number {
    return this.draft.figures.filter(figure => Boolean(this.figureLora(figure).name)).length
  }

  /** Client-side problems shown before a run (the server validates again). */
  get problems(): string[] {
    if (this.legacyScene) return ['旧版场景需先转为 Anima。']
    const problems: string[] = []
    if (this.draft.figures.length > 1 && !this.draft.base && !this.draft.novelai) {
      problems.push(this.draft.pose3d?.enabled
        ? '3D 姿势控制目前仅支持单人直出，请只保留 1 个人物或关闭 3D 姿势。'
        : 'Anima 多人场景需要先上传底图或开启「NovelAI 自动底图」（无底图模式仅支持单人直出）。')
    }
    if (this.pose3dActive && this.draft.pose3d?.state?.source === 'upload' && !this.draft.pose3d.render_id && !this.draft.pose3d.source_run_id) {
      problems.push('请先上传一张 3D 姿势图，或切回 3D 素体编辑器。')
    }
    if (!this.draft.base && this.draft.novelai && (this.draft.figures.length < 1 || this.draft.figures.length > 6)) {
      problems.push('NovelAI 自动底图需要 1 至 6 个人物。')
    }
    if (this.draft.figures.some(figure => figure.character_preset && this.characters.length && !this.character(figure.character_preset))) {
      problems.push('有人物使用的角色预设已不存在，请重新选择。')
    }
    return problems
  }

  get warnings(): string[] {
    const warnings: string[] = []
    if (!this.isAnima && this.characterLoraCount > 2) {
      warnings.push(`使用了 ${this.characterLoraCount} 个角色 LoRA；超过 2 个尚未实测，效果可能不稳定。`)
    }
    if (this.isAnima) {
      const missingAnima = this.draft.figures
        .map((figure, idx) => {
          const preset = this.character(figure.character_preset)
          return preset && !this.figureLora(figure).name && preset.lora_name ? `人物 ${idx + 1}（${preset.name}）` : null
        })
        .filter((text): text is string => Boolean(text))
      if (missingAnima.length) warnings.push(`${missingAnima.join('、')} 尚未配置 Anima LoRA，将仅使用特征词。`)
    }
    return warnings
  }

  dismissLegacyPreview(): void { this.legacyPreview = null }

  setArchitecture(arch: SceneArchitecture): void {
    const next = switchArchitecture(this.legacyPreview ?? this.draft, arch)
    if (next === this.draft) return
    this.legacyPreview = null
    this.checkpoint()
    this.replace(next)
  }

  /** Default run name: the assigned character names, else the server default. */
  get runName(): string | null {
    const names = this.draft.figures.map(figure => this.character(figure.character_preset)?.name).filter((name): name is string => Boolean(name))
    return names.length ? names.join(' + ').slice(0, 80) : null
  }

  isPromptAuto(figure: DraftFigure): boolean {
    return !figure.prompt.trim() || figure.prompt === featurePrompt(this.character(figure.character_preset))
  }

  // Server draft ----------------------------------------------------------------------------
  /** The body a save would send (scene + actions); compared with the last saved one. */
  get payload(): string { return draftPayload(this.draft) }

  get syncStatus(): DraftSyncStatus {
    if (!this.loaded) return this.syncError && !this.loadingDraft ? 'load_error' : 'loading'
    if (this.conflict) return 'conflict'
    if (this.saving) return 'saving'
    if (this.syncError) return 'error'
    return this.payload === this.savedPayload ? 'saved' : 'unsaved'
  }

  private legacyDraft(): SceneDraft | null {
    try {
      const text = this.options.legacyStorage?.getItem(DRAFT_KEY)
      return text ? normalizeDraft(JSON.parse(text)) : null
    } catch {
      return null  // corrupt or inaccessible: nothing to migrate
    }
  }

  private dropLegacyDraft(): void {
    try { this.options.legacyStorage?.removeItem(DRAFT_KEY) } catch { /* storage disabled */ }
  }

  /** Take over a server draft; `undoable` keeps the current draft one undo step away. */
  private adopt(view: ComfySceneDraft, undoable: boolean): void {
    const draft = draftFromServer(view)
    if (undoable) this.checkpoint()
    else { this.past = []; this.future = [] }
    this.replace(draft)
    this.selectedId = draft.figures[0]?.id ?? null
    this.revision = view.revision
    this.savedPayload = draftPayload(draft)
  }

  /**
   * Load the owner's server draft (on opening the scene tab). Unsaved local edits are kept;
   * a newer server draft then surfaces as a conflict. A draft left in local storage by older
   * builds is uploaded once when the server has none, then removed locally.
   */
  async loadDraft(): Promise<void> {
    if (this.loadingDraft || this.saving || this.conflict) return
    if (this.loaded && this.payload !== this.savedPayload) return  // the pending save checks the revision
    const epoch = this.epoch
    const before = this.payload, startRevision = this.revision
    this.loadingDraft = true; this.syncError = ''
    try {
      let view = await this.options.client.sceneDraft()
      if (epoch !== this.epoch) return
      // One-time migration of a pre-server local draft. A draft the server rejects (4xx) is
      // still opened locally, unsaved, so its content is not lost; its save error shows.
      let migrated: { draft: SceneDraft; saved: boolean } | null = null
      const legacy = view.revision === 0 && !this.loaded ? this.legacyDraft() : null
      if (legacy && this.payload === before) {
        const body = JSON.parse(draftPayload(legacy)) as { scene: Scene; actions: string[] }
        try {
          const result = await this.options.client.saveSceneDraft({ ...body, base_revision: 0 })
          view = result.draft
          if (!result.conflict) migrated = { draft: legacy, saved: true }
        } catch (error) {
          const status = (error as { status?: unknown }).status
          if (typeof status !== 'number' || status < 400 || status >= 500 || status === 401) throw error
          migrated = { draft: legacy, saved: false }
        }
        if (epoch !== this.epoch) return
      }
      if (view.revision > 0 || migrated) this.dropLegacyDraft()
      runInAction(() => {
        const edited = this.payload !== before
        if (this.loaded && (this.saving || this.revision !== startRevision)) {
          // A save raced this reload; it carries its own revision check.
        } else if (edited && view.revision !== this.revision) {
          this.conflict = view  // edits made while loading meet a different server draft
        } else if (migrated) {
          this.replace(migrated.draft); this.past = []; this.future = []
          this.selectedId = migrated.draft.figures[0]?.id ?? null
          this.revision = view.revision; this.savedPayload = migrated.saved ? draftPayload(migrated.draft) : ''
        } else if (!edited && (!this.loaded || view.revision !== this.revision)) {
          this.adopt(view, this.loaded)
        }
        this.loaded = true
        if (this.pendingBase) this.applyBase()
      })
      if (this.payload !== this.savedPayload) void this.save()
    } catch (error) {
      runInAction(() => { if (epoch === this.epoch) this.syncError = this.options.errorText(error) })
    } finally {
      runInAction(() => { if (epoch === this.epoch) this.loadingDraft = false })
    }
  }

  /** Save the draft when it differs from the last saved one (debounced by the reaction). */
  async save(keepalive = false): Promise<void> {
    if (!this.loaded || this.conflict) return
    if (this.saving) { this.saveAgain = true; return }
    const body = this.payload
    if (body === this.savedPayload) return
    const epoch = this.epoch
    this.saving = true; this.saveAgain = false
    try {
      const value = JSON.parse(body) as { scene: Scene; actions: string[] }
      const result = await this.options.client.saveSceneDraft({ ...value, base_revision: this.revision }, keepalive)
      runInAction(() => {
        if (epoch !== this.epoch) return
        this.syncError = ''
        if (result.conflict) { this.conflict = result.draft; return }
        this.revision = result.draft.revision
        this.savedPayload = body
      })
    } catch (error) {
      runInAction(() => { if (epoch === this.epoch) { this.syncError = this.options.errorText(error); this.saveAgain = false } })
    } finally {
      runInAction(() => { if (epoch === this.epoch) this.saving = false })
    }
    if (epoch === this.epoch && this.saveAgain) { this.saveAgain = false; await this.save() }
  }

  /** Best-effort immediate save that may outlive the page (pagehide, closing, logout). */
  flush(): void { void this.save(true) }

  /** Conflict choice: replace the local draft with the server one (undoable). */
  useServerDraft(): void {
    const view = this.conflict
    if (!view) return
    this.conflict = null
    this.adopt(view, true)
    if (this.payload !== this.savedPayload) void this.save()
  }

  /** Conflict choice: keep the local draft and overwrite the server copy. */
  overwriteServerDraft(): Promise<void> {
    const view = this.conflict
    if (!view) return Promise.resolve()
    this.conflict = null
    this.revision = view.revision
    return this.save()
  }

  dispose(): void { this.persistence?.(); this.persistence = null }

  // History -------------------------------------------------------------------------------
  /** Record the current draft before a change; repeated edits with the same key coalesce. */
  checkpoint(key = ''): void {
    const now = this.options.now?.() ?? Date.now()
    const coalesce = key !== '' && key === this.lastKey && now - this.lastAt < COALESCE_MS
    this.lastKey = key; this.lastAt = now
    if (coalesce) return
    this.recordHistory(JSON.stringify(this.draft))
  }

  private recordHistory(snapshot: string): void {
    this.past.push(snapshot)
    if (this.past.length > HISTORY_LIMIT) this.past.splice(0, this.past.length - HISTORY_LIMIT)
    this.future = []
  }

  undo(): void {
    if (this.legacyPreview) { this.dismissLegacyPreview(); return }
    const previous = this.past.pop()
    if (previous === undefined) return
    this.future.push(JSON.stringify(this.draft))
    this.replace(JSON.parse(previous) as SceneDraft)
  }

  redo(): void {
    if (this.legacyPreview) return
    const next = this.future.pop()
    if (next === undefined) return
    this.past.push(JSON.stringify(this.draft))
    this.replace(JSON.parse(next) as SceneDraft)
  }

  private replace(draft: SceneDraft): void {
    if (draft.base?.upload_id && this.deletedUploads.has(draft.base.upload_id)) draft = withoutBase(draft)
    if (this.draft.base !== draft.base) this.setZoom(1, 0, 0)
    this.draft = draft
    if (!draft.base) this.brushMode = 'off'
    this.clearMessages()
    this.lastKey = ''; this.gesture = null; this.compiled = null; this.serverCheck = null
    if (!draft.figures.some(figure => figure.id === this.selectedId)) this.selectedId = draft.figures[0]?.id ?? null
    this.selectedJoint = null
  }

  /** Generic recorded edit, e.g. `update(d => { d.sampler.steps = 30 }, 'steps')`. */
  update(recipe: (draft: SceneDraft) => void, key = ''): void {
    this.checkpoint(key)
    recipe(this.draft)
    this.compiled = null; this.serverCheck = null
  }

  updateFigure(id: string, recipe: (figure: DraftFigure) => void, key = ''): void {
    const figure = this.draft.figures.find(item => item.id === id)
    if (!figure) return
    this.checkpoint(key ? `${key}:${id}` : '')
    recipe(figure)
    this.compiled = null; this.serverCheck = null
  }

  private setFigure(id: string, next: DraftFigure): void {
    const index = this.draft.figures.findIndex(item => item.id === id)
    if (index >= 0) this.draft.figures[index] = next
    this.compiled = null; this.serverCheck = null
  }

  // Canvas and figures --------------------------------------------------------------------
  setCanvas(w: number, h: number): void {
    const from = { w: this.draft.canvas.w, h: this.draft.canvas.h }
    if (from.w === w && from.h === h) return
    this.update(draft => {
      draft.canvas.w = w; draft.canvas.h = h
      draft.figures = draft.figures.map(figure => {
        if (this.positionsMode) return { ...figure, region: this.positionRegion(figure) }
        const next = refitFigure(figure, from, { w, h })
        return this.isAnima ? { ...next, region: figure.region } : next
      })
    })
  }

  select(id: string | null): void { this.selectedId = id; this.selectedJoint = null }
  selectJoint(index: number | null): void { this.selectedJoint = index }

  addFigure(): void {
    if (this.draft.figures.length >= MAX_FIGURES) return
    const figure = newFigure(this.aspect, freeSlot(this.draft.figures))
    this.insertFigure(figure, this.draft.figures.length)
  }

  private insertFigure(figure: DraftFigure, index: number): void {
    this.update(({ figures, base }) => {
      if (this.isAnima && !base && figures.length) {
        const centers = figures.map(item => this.positionRegion(item)).map(region => region.x + region.w / 2)
        const uniform = centers.every((center, slot) => Math.abs(center - (slot + 0.5) / figures.length) < 0.001
          && Math.abs(this.positionRegion(figures[slot]).y - 0.4) < 0.001)
        const count = figures.length + 1
        if (uniform || (figures.length === 1 && !figures[0].region)) {
          figures.splice(index, 0, figure)
          figures.forEach((item, slot) => { item.region = evenlySpacedPosition(slot, count) })
          return
        }
        const candidates = Array.from({ length: count }, (_, slot) => evenlySpacedPosition(slot, count))
        const distance = (box: Region) => Math.min(...centers.map(center => Math.abs(center - (box.x + box.w / 2))))
        figure.region = candidates.reduce((best, box) => distance(box) > distance(best) ? box : best)
      }
      figures.splice(index, 0, figure)
    })
    this.selectedId = figure.id
  }

  removeFigure(id: string): void {
    const index = this.draft.figures.findIndex(figure => figure.id === id)
    if (index < 0) return
    this.update(draft => { draft.figures.splice(index, 1) })
    if (this.selectedId === id) this.selectedId = this.draft.figures[Math.min(index, this.draft.figures.length - 1)]?.id ?? null
  }

  duplicateFigure(id: string): void {
    const source = this.draft.figures.find(figure => figure.id === id)
    if (!source || this.draft.figures.length >= MAX_FIGURES) return
    const copy = { ...translateFigure(JSON.parse(JSON.stringify(source)) as DraftFigure, 0.08, 0), id: this.newKey() }
    this.insertFigure(copy, this.draft.figures.indexOf(source) + 1)
  }

  private newKey(): string { return this.options.newId?.() ?? globalThis.crypto.randomUUID() }

  // Gestures (one undo step per drag) ------------------------------------------------------
  beginGesture(id: string): void {
    const figure = this.draft.figures.find(item => item.id === id)
    if (!figure) return
    this.lastKey = ''
    this.gesture = { id, base: JSON.parse(JSON.stringify(figure)) as DraftFigure, before: JSON.stringify(this.draft) }
    this.selectedId = id
  }

  endGesture(): boolean {
    const gesture = this.gesture
    this.gesture = null
    if (!gesture || JSON.stringify(this.draft) === gesture.before) return false
    this.recordHistory(gesture.before)
    return true
  }

  /** Move a joint during a gesture; linked/rotate modes carry its child joints (see dragJointPose). */
  dragJoint(id: string, joint: number, point: Point, mode: JointDragMode = 'single'): void {
    const figure = this.draft.figures.find(item => item.id === id)
    if (!figure) return
    const base = this.gesture?.id === id ? this.gesture.base.joints : figure.joints
    figure.joints = dragJointPose(base, joint, point, mode, this.aspect)
    this.selectedJoint = joint
    this.compiled = null; this.serverCheck = null
  }

  setLinkJoints(value: boolean): void { this.linkJoints = value }

  /** Move the whole figure by an offset from where the gesture started. */
  dragFigure(id: string, dx: number, dy: number): void {
    if (this.gesture?.id !== id) return
    this.setFigure(id, translateFigure(this.gesture.base, dx, dy))
  }

  dragRegion(id: string, handle: RegionHandle, dx: number, dy: number): void {
    if (this.gesture?.id !== id) return
    const { base } = this.gesture
    const region = dragRegion(this.baseRegion(base), handle, dx, dy)
    this.setFigure(id, { ...base, region: dx || dy ? region : base.region })
  }

  dragPosition(id: string, dx: number, dy: number): void {
    if (this.gesture?.id !== id || !this.positionsMode) return
    const { base } = this.gesture
    const start = this.positionRegion(base)
    const next = positionBox(start.x + start.w / 2 + dx, start.y + start.h / 2 + dy, this.draft.figures.length)
    this.setFigure(id, { ...base, region: next.x === start.x && next.y === start.y ? base.region : next })
  }

  // One-shot transforms ---------------------------------------------------------------------
  private transformSelected(map: (figure: DraftFigure) => DraftFigure): void {
    const figure = this.selected
    if (!figure) return
    this.checkpoint()
    this.setFigure(figure.id, map(figure))
  }

  scaleSelected(factor: number): void { this.transformSelected(figure => scaleFigure(figure, factor)) }
  rotateSelected(degrees: number): void { this.transformSelected(figure => rotateFigure(figure, degrees, this.aspect)) }
  mirrorSelected(): void { this.transformSelected(figure => mirrorFigure(figure)) }

  toggleJoint(id: string, joint: number): void {
    const figure = this.draft.figures.find(item => item.id === id)
    if (!figure) return
    const next = figure.joints[joint] ? null : restoreJoint(figure.joints, joint, this.aspect)
    this.updateFigure(id, item => { item.joints[joint] = next })
  }

  setInpaint(on: boolean): void {
    if (on) this.brushMode = 'off'
    this.update(draft => {
      if (!draft.base) return
      draft.base.inpaint = on
      if (!on) return
      const strips = stripRegions(Math.max(1, draft.figures.length))
      draft.figures.forEach((figure, index) => { figure.region ??= strips[index] })
    })
  }

  /** Manual regions start from the current automatic box (or the whole canvas). */
  setRegionManual(id: string, manual: boolean): void {
    this.updateFigure(id, figure => {
      figure.region = manual ? this.draft.base ? this.baseRegion(figure) : autoRegion(figure.joints) : null
    })
  }

  // Assignment ----------------------------------------------------------------------------
  /** Assign a character (or none). `replacePrompt` decides whether an edited prompt is rewritten. */
  assignCharacter(id: string, presetId: string | null, replacePrompt: boolean): void {
    const preset = this.character(presetId)
    this.update(draft => {
      const index = draft.figures.findIndex(item => item.id === id)
      const figure = index >= 0 ? draft.figures[index] : undefined
      if (!figure) return
      const auto = this.isPromptAuto(figure)
      figure.character_preset = presetId
      figure.lora_name = null
      figure.lora_strength = null
      figure.negative_lora = null
      figure.negative_strength = null
      if (auto || replacePrompt) figure.prompt = featurePrompt(preset)
      if (index === 0 && draft.figures.length === 1 && preset?.pose3d_body && draft.pose3d?.state) {
        draft.pose3d.state.body = { ...preset.pose3d_body }
      }
    })
  }

  // Presets -------------------------------------------------------------------------------
  private async guarded<T>(action: () => Promise<T>, notice = ''): Promise<T | undefined> {
    const epoch = this.epoch
    this.acting = true; this.error = ''; this.notice = ''
    try {
      const result = await action()
      if (epoch !== this.epoch) return undefined
      if (notice) runInAction(() => { this.notice = notice })
      return result
    } catch (error) {
      if (epoch === this.epoch) runInAction(() => { this.error = this.options.errorText(error) })
      return undefined
    } finally {
      if (epoch === this.epoch) runInAction(() => { this.acting = false })
    }
  }

  clearMessages(): void { this.error = ''; this.notice = '' }

  async loadPresets(): Promise<void> {
    const epoch = this.epoch
    const characters = await this.options.client.characterPresets()
    if (epoch !== this.epoch) return
    runInAction(() => { this.characters = characters })
    void this.loadPose3DPresets()
    void this.loadAutos().then(() => {
      if (this.autos.some(chain => chain.status === 'generating' || chain.status === 'repainting')) this.pollAutos()
    })
  }

  async saveCharacter(input: ComfyCharacterPresetInput, id?: string): Promise<ComfyCharacterPreset | undefined> {
    const preset = await this.guarded(() => id ? this.options.client.updateCharacterPreset(id, input)
      : this.options.client.createCharacterPreset(input), '角色预设已保存。')
    if (preset) runInAction(() => {
      const index = this.characters.findIndex(item => item.id === preset.id)
      if (index >= 0) this.characters[index] = preset
      else this.characters.push(preset)
    })
    return preset
  }

  /** Presets whose feature tags contain pose/framing words (those belong to the figure action). */
  get charactersWithActions(): ComfyCharacterPreset[] {
    return this.characters.filter(preset => splitActionTags(preset.positive).actions.length > 0)
  }

  /** Remove pose/framing tags from every preset's feature tags; returns how many presets changed. */
  async cleanCharacterActions(): Promise<number> {
    let changed = 0
    for (const preset of this.charactersWithActions) {
      const { name, lora_name, anima_lora_name, trigger, strength, anima_strength, negative, anima_negative_lora, anima_negative_strength, pose3d_body } = preset
      const saved = await this.saveCharacter({ name, lora_name, anima_lora_name, trigger, strength, anima_strength, negative,
        anima_negative_lora, anima_negative_strength, ...(pose3d_body !== undefined ? { pose3d_body } : {}),
        positive: splitActionTags(preset.positive).features }, preset.id)
      if (!saved) break
      changed += 1
    }
    runInAction(() => { if (changed) this.notice = `已清理 ${changed} 个角色预设中的动作词。` })
    return changed
  }

  async deleteCharacter(id: string): Promise<void> {
    const done = await this.guarded(async () => { await this.options.client.deleteCharacterPreset(id); return true }, '角色预设已删除。')
    if (!done) return
    runInAction(() => {
      this.characters = this.characters.filter(item => item.id !== id)
      if (this.draft.figures.some(figure => figure.character_preset === id)) {
        this.update(draft => { for (const figure of draft.figures) if (figure.character_preset === id) { figure.character_preset = null; figure.lora_strength = null } })
      }
    })
  }

  /** The current skeletons as a pose preset body. */
  poseInput(name: string): ComfyPosePresetInput {
    const draft = this.draft
    return {
      name, aspect_w: draft.canvas.w, aspect_h: draft.canvas.h, line_width: draft.canvas.line_width, base_prompt: draft.base_prompt,
      figures: draft.figures.map(figure => ({ joints: figure.joints.map(joint => joint ? [joint[0], joint[1]] as Point : null),
        region: figure.region ? { ...figure.region } : null, action: figure.action })),
    }
  }

  async savePose(name: string): Promise<ComfyPosePreset | undefined> {
    if (!this.draft.figures.length) { this.error = '至少需要一个人物才能保存姿势。'; return undefined }
    const preset = await this.guarded(() => this.options.client.createPosePreset(this.poseInput(name)), '姿势已保存。')
    if (preset) runInAction(() => { this.poses.push(preset) })
    return preset
  }

  /** Overwrite an own preset with the current skeletons, keeping its name. */
  async overwritePose(id: string): Promise<void> {
    const current = this.poses.find(item => item.id === id)
    if (!current || current.builtin) return
    await this.replacePose(id, this.poseInput(current.name), '姿势已更新为当前骨架。')
  }

  async renamePose(id: string, name: string): Promise<void> {
    const current = this.poses.find(item => item.id === id)
    if (!current || current.builtin) return
    const { aspect_w, aspect_h, line_width, base_prompt, figures } = current
    await this.replacePose(id, { name, aspect_w, aspect_h, line_width, base_prompt, figures }, '已重命名。')
  }

  private async replacePose(id: string, input: ComfyPosePresetInput, notice: string): Promise<void> {
    const preset = await this.guarded(() => this.options.client.updatePosePreset(id, input), notice)
    if (preset) runInAction(() => { this.poses = this.poses.map(item => item.id === id ? preset : item) })
  }

  async deletePose(id: string): Promise<void> {
    const done = await this.guarded(async () => { await this.options.client.deletePosePreset(id); return true }, '姿势已删除。')
    if (done) runInAction(() => { this.poses = this.poses.filter(item => item.id !== id) })
  }

  loadPose(preset: ComfyPosePreset): void {
    this.update(draft => { Object.assign(draft, applyPosePreset(draft, preset, this.characters)) })
    this.selectedId = this.draft.figures[0]?.id ?? null
    this.selectedJoint = null
  }

  /** Re-open a frozen run scene in the editor (undoable). */
  openScene(scene: unknown): void {
    this.openDraft(normalizeDraft(scene))
  }

  private openDraft(draft: SceneDraft): void {
    this.legacyPreview = isAnimaCheckpoint(draft.sampler.checkpoint) ? null : draft
    if (this.legacyPreview) return
    this.checkpoint()
    this.replace(draft)
    this.selectedId = draft.figures[0]?.id ?? null
  }

  /** Refine a ComfyUI gallery image: its run's scene with that image as an inpaint base. */
  refineImage(scene: unknown, image: { id: string; width: number; height: number }, runId: string | null): void {
    const draft = withComfyBase(normalizeDraft(scene), image, runId)
    this.brushMode = 'off'
    this.openDraft(draft)
  }

  /**
   * Repaint a stored NovelAI image: canvas = image size, one figure per NovelAI character
   * (left to right). Applied after the server draft has loaded so it is not overwritten.
   */
  /**
   * Repaint a stored NovelAI image: its scene prompt and character prompts come along,
   * each character gets the best-matching character preset and a region around its
   * position (presets are loaded first so matching can run).
   */
  async useBase(job: GenerationView, imageIndex: number): Promise<void> {
    const epoch = this.epoch
    if (!this.characters.length) {
      try { await this.loadPresets() } catch { /* match nothing; the user picks presets */ }
    }
    if (epoch !== this.epoch) return
    runInAction(() => {
      const source = repaintSource(job, this.characters)
      this.pendingBase = { base: { generation_id: job.id, image_index: imageIndex }, w: job.parameters.width, h: job.parameters.height, source }
      if (this.loaded && !this.loadingDraft) this.applyBase()
    })
  }

  private applyBase(): void {
    const pending = this.pendingBase
    this.pendingBase = null
    if (!pending) return
    const { characters, basePrompt } = pending.source
    this.openDraft(withBase(this.draft, pending.base, pending.w, pending.h, characters, basePrompt))
    if (this.legacyPreview) return
    const missing = characters.map((item, index) => item.preset ? null : index + 1).filter(item => item !== null)
    this.notice = `已载入 NovelAI 底图和原提示词，重绘区域按人物位置自动划分。${missing.length
      ? `人物 ${missing.join('、')} 没有匹配到角色预设，请手动选择。` : '每个人物都已自动匹配角色预设，确认后点「开始作图」。'}`
  }

  async loadBaseUploads(): Promise<void> {
    const list = this.options.client.baseUploads
    if (!list) return
    const items = await this.guarded(() => list.call(this.options.client))
    if (items) runInAction(() => { this.baseUploads = items })
  }

  /** Upload a picture (scaled to about one megapixel by the server) and repaint it. */
  async uploadBase(file: Blob): Promise<void> {
    const upload = this.options.client.uploadBase
    if (!upload) return
    const item = await this.guarded(() => upload.call(this.options.client, file))
    if (item) runInAction(() => {
      this.baseUploads = [item, ...this.baseUploads.filter(other => other.id !== item.id)]
      this.useUploadedBase(item)
    })
  }

  /** Repaint an uploaded picture: canvas = its stored size; the current figures are kept. */
  useUploadedBase(item: ComfyBaseUpload): void {
    this.openDraft(withBase(this.draft, { upload_id: item.id }, item.width, item.height))
    if (this.legacyPreview) return
    const scaled = item.source_width !== item.width || item.source_height !== item.height
    this.notice = `已载入上传的底图${scaled ? `（原图 ${item.source_width}×${item.source_height}，已缩放为 ${item.width}×${item.height}）` : ''}。`
      + '上传的图没有提示词：请为每个人物选择角色、填写特征，并调整区域框或用画笔涂出范围。'
  }

  async deleteBaseUpload(id: string): Promise<void> {
    const remove = this.options.client.deleteBaseUpload
    if (!remove) return
    const epoch = this.epoch
    const done = await this.guarded(async () => { await remove.call(this.options.client, id); return true })
    if (done && epoch === this.epoch) runInAction(() => {
      this.deletedUploads.add(id)
      this.baseUploads = this.baseUploads.filter(item => item.id !== id)
      if (this.draft.base?.upload_id === id) {
        this.replace(withoutBase(this.draft))
        this.notice = '当前底图已删除。'
      }
    })
  }

  clearBase(): void {
    if (!this.draft.base) return
    this.checkpoint()
    this.replace(withoutBase(this.draft))
  }

  useDirectMode(confirmKeep: (index: number) => boolean): boolean {
    const { base, novelai, figures, pose3d } = this.draft
    const single = this.isAnima && figures.length > 1
    const index = Math.max(0, this.selectedIndex)
    if (single && !confirmKeep(index)) return false
    if (base || novelai || single || pose3d?.enabled || figures.some(figure => figure.mask || figure.repaint !== undefined)) {
      const next = withoutBase(this.draft)
      if (single) next.figures = [next.figures[index]]
      if (next.pose3d?.enabled) next.pose3d = { ...next.pose3d, enabled: false }
      this.checkpoint()
      this.replace(next)
    } else {
      this.brushMode = 'off'
      this.clearMessages()
    }
    return true
  }

  usePose3DMode(confirmKeep: (index: number) => boolean): boolean {
    const { base, novelai, figures } = this.draft
    const single = this.isAnima && figures.length > 1
    const index = Math.max(0, this.selectedIndex)
    if (single && !confirmKeep(index)) return false
    const next = base || novelai || single ? withoutBase(this.draft) : JSON.parse(JSON.stringify(this.draft)) as SceneDraft
    if (single) next.figures = [next.figures[index]]
    const firstPreset = this.character(next.figures[0]?.character_preset ?? null)
    if (next.pose3d) {
      next.pose3d = { ...next.pose3d, enabled: true, state: next.pose3d.state ?? defaultPose3DState() }
    } else {
      const fresh = defaultPose3D(true)
      if (firstPreset?.pose3d_body && fresh.state) {
        fresh.state.body = { ...firstPreset.pose3d_body }
      }
      next.pose3d = fresh
    }
    this.checkpoint()
    this.replace(next)
    if (!this.poses3d.length) void this.loadPose3DPresets()
    return true
  }

  setPose3DRenderer(renderer: ((w: number, h: number) => Promise<Blob>) | null): void {
    this.pose3dRenderer = renderer
  }

  updatePose3D(mutate: (pose3d: ScenePose3D) => void, coalesceKey?: string): void {
    this.update(draft => {
      if (!draft.pose3d) draft.pose3d = defaultPose3D(true)
      mutate(draft.pose3d)
    }, coalesceKey)
  }

  updatePose3DState(mutate: (state: ScenePose3DState) => void, coalesceKey?: string): void {
    this.update(draft => {
      if (!draft.pose3d) draft.pose3d = defaultPose3D(true)
      if (!draft.pose3d.state) draft.pose3d.state = defaultPose3DState()
      mutate(draft.pose3d.state)
    }, coalesceKey)
  }

  mirrorPose3D(): void {
    this.updatePose3D(pose3d => {
      pose3d.state = mirrorPose3DState(pose3d.state ?? defaultPose3DState())
    })
  }

  resetPose3D(): void {
    this.updatePose3D(pose3d => {
      const body = pose3d.state?.body ?? defaultPose3DState().body
      pose3d.state = { ...defaultPose3DState(), body }
    })
  }

  importPose3DJson(text: string): void {
    try {
      const current = this.draft.pose3d?.state ?? defaultPose3DState()
      const next = parseImportedPoseJson(text, current)
      this.updatePose3D(pose3d => { pose3d.state = next })
      this.notice = '已导入 3D 姿势 JSON。'
      this.error = ''
    } catch (err) {
      this.error = err instanceof Error ? err.message : '导入 3D 姿势 JSON 失败。'
    }
  }

  async uploadExternalPose3D(file: Blob): Promise<void> {
    const upload = this.options.client.uploadPoseRender
    if (!upload) return
    const uploaded = await this.guarded(() => upload.call(this.options.client, file), '已上传外部 3D 姿势图。')
    if (uploaded) {
      this.updatePose3D(pose3d => {
        const cur = pose3d.state ?? defaultPose3DState()
        pose3d.render_id = uploaded.id
        pose3d.source_run_id = null
        pose3d.state = { ...cur, source: 'upload' }
      })
    }
  }

  async loadPose3DPresets(): Promise<void> {
    const list = this.options.client.pose3dPresets
    if (!list) return
    const epoch = this.epoch
    try {
      const items = await list.call(this.options.client)
      if (epoch !== this.epoch) return
      runInAction(() => { this.poses3d = items })
    } catch { /* optional panel load */ }
  }

  applyPose3DPreset(preset: ComfyPose3DPreset, options: { resizeCanvas?: boolean; applyAction?: boolean } = {}): void {
    this.update(draft => {
      if (!draft.pose3d) draft.pose3d = defaultPose3D(true)
      const prevBody = draft.pose3d.state?.body
      const cloned = JSON.parse(JSON.stringify(preset.state)) as ScenePose3DState
      // Keep user's chosen body proportions while adopting the preset pose & camera
      if (prevBody) cloned.body = { ...prevBody }
      cloned.source = 'editor'
      cloned.preset_key = preset.key ?? preset.id
      draft.pose3d.enabled = true
      draft.pose3d.state = cloned
      if (options.resizeCanvas && !draft.base) {
        draft.canvas.w = preset.aspect_w
        draft.canvas.h = preset.aspect_h
      }
      if (options.applyAction && preset.action && draft.figures[0]) {
        draft.figures[0].action = preset.action
      }
    })
  }

  async savePose3DPreset(name: string): Promise<ComfyPose3DPreset | undefined> {
    const create = this.options.client.createPose3dPreset
    if (!create || !this.draft.pose3d?.state) return undefined
    const trimmed = name.trim()
    if (!trimmed) { this.error = '请输入 3D 姿势预设名称。'; return undefined }
    const input: ComfyPose3DPresetInput = {
      name: trimmed,
      aspect_w: this.draft.canvas.w,
      aspect_h: this.draft.canvas.h,
      action: this.draft.figures[0]?.action ?? '',
      state: JSON.parse(JSON.stringify(this.draft.pose3d.state)) as ScenePose3DState,
    }
    const created = await this.guarded(() => create.call(this.options.client, input), `已保存 3D 姿势「${trimmed}」。`)
    if (created) runInAction(() => {
      this.poses3d = [...this.poses3d, created]
      if (this.draft.pose3d?.state) this.draft.pose3d.state.preset_key = created.id
    })
    return created
  }

  async deletePose3DPreset(id: string): Promise<void> {
    const remove = this.options.client.deletePose3dPreset
    if (!remove) return
    const ok = await this.guarded(async () => { await remove.call(this.options.client, id); return true }, '已删除 3D 姿势预设。')
    if (ok) runInAction(() => {
      this.poses3d = this.poses3d.filter(item => item.id !== id)
      if (this.draft.pose3d?.state?.preset_key === id) this.draft.pose3d.state.preset_key = null
    })
  }

  async savePose3DBodyToCharacter(presetId: string, body: ScenePose3DBody | null): Promise<ComfyCharacterPreset | undefined> {
    const preset = this.character(presetId)
    if (!preset) return undefined
    const { name, lora_name, anima_lora_name, anima_negative_lora, trigger, strength, anima_strength, anima_negative_strength, positive, negative } = preset
    const saved = await this.guarded(() => this.options.client.updateCharacterPreset(presetId, {
      name, lora_name, anima_lora_name, anima_negative_lora, trigger, strength, anima_strength,
      anima_negative_strength, positive, negative, pose3d_body: body ? { ...body } : null,
    }), body ? `已将当前体型设为「${name}」默认 3D 体型。` : `已清除「${name}」的默认 3D 体型。`)
    if (saved) runInAction(() => {
      const idx = this.characters.findIndex(item => item.id === saved.id)
      if (idx >= 0) this.characters[idx] = saved
    })
    return saved
  }

  private async ensurePose3DRender(scene: Scene): Promise<Scene> {
    if (!scene.pose3d?.enabled) return scene
    if (scene.pose3d.state?.source === 'upload') {
      if (!scene.pose3d.render_id && !scene.pose3d.source_run_id) throw new Error('请先上传 3D 姿势图，或切回 3D 编辑器。')
      return scene
    }
    const sig = pose3DRenderSignature(scene.pose3d, scene.canvas.w, scene.canvas.h)
    if (this.pose3dRenderCache && this.pose3dRenderCache.sig === sig && scene.pose3d.render_id === this.pose3dRenderCache.renderId) {
      return scene
    }
    const renderer = this.pose3dRenderer
    const upload = this.options.client.uploadPoseRender
    if (!renderer || !upload) throw new Error('3D 姿势编辑器尚未就绪，请稍候重试。')
    const blob = await renderer(scene.canvas.w, scene.canvas.h)
    const rendered = await upload.call(this.options.client, blob)
    this.pose3dRenderCache = { sig, renderId: rendered.id }
    runInAction(() => {
      if (this.draft.pose3d) this.draft.pose3d.render_id = rendered.id
    })
    return { ...scene, pose3d: { ...scene.pose3d, render_id: rendered.id } }
  }

  resetDraft(): void {
    this.legacyPreview = null
    this.checkpoint()
    this.replace(defaultDraft())
  }

  // Server actions ------------------------------------------------------------------------
  async checkWorkflow(serverId?: string): Promise<void> {
    if (this.legacyScene) { this.error = this.problems[0]; return }
    let scene = this.scene
    if (scene.pose3d?.enabled) {
      const prepared = await this.guarded(() => this.ensurePose3DRender(scene))
      if (!prepared) return
      scene = prepared
    }
    const payload = this.payload
    const result = await this.guarded(() => this.options.client.compileScene(scene))
    if (!result || this.payload !== payload || this.legacyScene) return
    let check: ComfyRequirementResult | null = null
    if (serverId && this.options.client.checkScene) {
      check = await this.guarded(() => this.options.client.checkScene!(serverId, scene)) ?? null
      if (this.payload !== payload || this.legacyScene) return
    }
    runInAction(() => {
      this.compiled = result
      this.serverCheck = check
      if (check && !check.ready) {
        this.notice = ''
        return
      }
      const suffix = check ? '；服务器节点与模型全部就绪' : ''
      this.notice = result.warnings.length
        ? ''
        : `工作流检查通过：${Object.keys(result.graph).length} 个节点，LoRA：${result.loras.join('、') || '无'}${suffix}。`
    })
  }

  poseImage(): Promise<Blob | undefined> {
    return this.guarded(() => this.options.client.poseImage(this.scene))
  }

  async run(serverId: string): Promise<ComfyRunDetail | undefined> {
    if (!serverId || this.acting) return undefined
    const problems = this.problems
    if (problems.length) { this.error = problems[0]; return undefined }
    const baseScene = this.scene
    if (this.draft.novelai && !this.draft.base && this.options.client.createSceneAuto) {
      const body = { id: this.newKey(), server_id: serverId, name: this.runName, scene: baseScene }
      const create = this.options.client.createSceneAuto
      const count = this.draft.novelai.sample_count
      const chain = await this.guarded(() => create(body),
        `NovelAI 正在生成 ${count} 张底图，完成后会自动加入 ComfyUI 重绘队列（可关闭页面）。`)
      if (chain) runInAction(() => { this.autos = [chain, ...this.autos.filter(item => item.id !== chain.id)] })
      this.pollAutos()
      return undefined
    }
    const run = await this.guarded(async () => {
      const prepared = await this.ensurePose3DRender(baseScene)
      return this.options.client.createSceneRun({ id: this.newKey(), server_id: serverId, name: this.runName, scene: prepared })
    }, '已加入队列，可在下方或图库查看进度。')
    if (run) {
      if (run.notes?.length) runInAction(() => { this.notice = `已加入队列。${run.notes!.join('；')}。` })
      this.options.onRun?.(run)
    }
    return run
  }

  /** Replace the working draft from a random recipe roll (undoable via Ctrl+Z / undo()). */
  applyRandomDraft(next: SceneDraft): void {
    this.checkpoint()
    this.replace(next)
  }

  /** Submit a multi-variant random ComfyUI scene run (each ordinal compiles its own prompts/canvas). */
  async runVariants(
    serverId: string,
    variants: ComfySceneVariant[],
    options: { name?: string; recipeSnapshots?: DatasetRecipeSnapshot[] } = {},
  ): Promise<ComfyRunDetail | undefined> {
    if (!serverId || this.acting || !variants.length) return undefined
    const problems = this.problems
    if (problems.length) { this.error = problems[0]; return undefined }
    if (this.draft.novelai && !this.draft.base) {
      this.error = '批量随机变体请先切换到 ComfyUI 直出模式（NovelAI 自动底图暂不支持多变体批跑）。'
      return undefined
    }
    const baseScene = this.scene
    const run = await this.guarded(async () => {
      const prepared = await this.ensurePose3DRender(baseScene)
      return this.options.client.createSceneRun({
        id: this.newKey(),
        server_id: serverId,
        name: (options.name || '').trim() || this.runName || '随机配方场景',
        scene: { ...prepared, count: variants.length },
        variants,
        ...(options.recipeSnapshots?.length ? { recipe_snapshots: options.recipeSnapshots } : {}),
      })
    }, `已加入 ComfyUI 队列（${variants.length} 张随机变体），可在任务中心或 ComfyUI 图库查看进度。`)
    if (run) {
      if (run.notes?.length) runInAction(() => { this.notice = `已加入队列（${variants.length} 张）。${run.notes!.join('；')}。` })
      this.options.onRun?.(run)
    }
    return run
  }

  /** Refresh the full-auto chains; keeps polling while one is still working. */
  async loadAutos(): Promise<void> {
    const list = this.options.client.sceneAutos
    if (!list) return
    const epoch = this.epoch
    let items: ComfySceneAuto[]
    try { items = await list() } catch { return }
    if (epoch !== this.epoch) return
    runInAction(() => { this.autos = items })
    // Newly created repaint runs show up in the run list like any other scene run.
    const fetch = this.options.client.run
    for (const chain of items) {
      for (const runId of chain.run_ids) {
        if (this.announced.has(runId) || !fetch) continue
        this.announced.add(runId)
        try { this.options.onRun?.(await fetch(runId)) } catch { this.announced.delete(runId) }
      }
    }
  }

  pollAutos(): void {
    if (this.autoTimer) clearTimeout(this.autoTimer)
    this.autoTimer = setTimeout(() => {
      this.autoTimer = null
      void this.loadAutos().then(() => {
        if (this.autos.some(chain => chain.status === 'generating' || chain.status === 'repainting')) this.pollAutos()
      })
    }, 3000)
  }

  setZoom(s: number, x: number, y: number): void {
    const scale = Math.max(1, Math.min(6, s))
    this.zoom = scale === 1 ? { s: 1, x: 0, y: 0 } : { s: scale, x, y }
  }

  setBrush(mode: 'off' | 'paint' | 'erase', size?: number): void {
    this.brushMode = mode
    if (size !== undefined) this.brushSize = Math.max(1, Math.min(40, Math.round(size)))
  }

  /**
   * One brush segment for the selected figure (call inside a gesture). Painting takes the
   * cells away from every other figure, so brush regions never overlap.
   */
  paintStroke(id: string, from: Point, to: Point, erase: boolean): void {
    const { cols, rows } = maskGrid(this.draft.canvas.w, this.draft.canvas.h)
    const figure = this.draft.figures.find(item => item.id === id)
    if (!figure) return
    const own = decodeMask(figure.mask, cols, rows)
    strokeCells(own, cols, rows, from, to, this.brushSize, erase ? 0 : 1)
    figure.mask = encodeMask(own)
    if (!erase) {
      for (const other of this.draft.figures) {
        if (other.id === id || !other.mask) continue
        const cells = decodeMask(other.mask, cols, rows)
        strokeCells(cells, cols, rows, from, to, this.brushSize, 0)
        other.mask = encodeMask(cells)
      }
    }
    this.compiled = null; this.serverCheck = null
  }

  clearMask(id: string): void {
    this.updateFigure(id, figure => { figure.mask = null })
  }

  /** Session cleanup: drop server data and the in-memory draft (nothing is kept locally). */
  reset(): void {
    if (this.autoTimer) { clearTimeout(this.autoTimer); this.autoTimer = null }
    this.autos = []; this.announced.clear()
    this.deletedUploads.clear()
    this.pendingBase = null; this.baseUploads = []
    this.legacyPreview = null
    this.epoch += 1
    this.characters = []; this.poses = []; this.compiled = null; this.serverCheck = null
    this.error = ''; this.notice = ''; this.acting = false
    this.draft = defaultDraft(); this.selectedId = this.draft.figures[0]?.id ?? null; this.selectedJoint = null
    this.past = []; this.future = []; this.lastKey = ''; this.gesture = null
    this.loaded = false; this.loadingDraft = false; this.saving = false; this.saveAgain = false
    this.syncError = ''; this.conflict = null; this.revision = 0; this.savedPayload = ''
  }
}
