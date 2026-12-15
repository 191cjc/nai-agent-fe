import { useEffect, useRef, useState, type SetStateAction } from 'react'
import { createPortal } from 'react-dom'
import { observer } from 'mobx-react-lite'
import { BookmarkPlus, Check, Copy, Download, FlipHorizontal2, ImagePlus, Layers, LayoutGrid, Plus, RefreshCw, Sparkles, Trash2, X } from 'lucide-react'
import { MAX_EXPERIMENT_NAME, type Capabilities, type ExperimentRunState, type GenerationRequest, type ReferenceImage } from './api'
import type { AppStore } from './store'
import { PRECISE_MODELS } from './store'
import { ReferencePicker } from './ReferencePicker'
import { ReferenceThumb } from './ReferencePreview'
import { PromptLibrary } from './DatasetRun'
import { defaultCharacterEntries } from './dataset-defaults'
import { DEFAULT_NOVELAI_NEGATIVE_PROMPT } from './generation-defaults'
import { defaultCharacterStyles, characterStylePresets } from './style-presets'
import { characterCategories, type CharacterMode } from './character-prompts'
import { CUSTOM_CATEGORY, datasetItems, GPT_SIZES, NAI_SHAPE_SIZES, MAX_STYLE_POOL, MAX_TRAITS_LENGTH, RECIPE_CATEGORY, type DatasetEntry } from './dataset-run'
import { EXTERNAL_IMAGE, GEMINI_SIZES, MAX_EXTERNAL_CONCURRENCY, isExternalImageMode, laneConcurrencyMax, sizeForShape, supportedSize, workflowErrorText, type ExternalImageMode } from './image-providers'
import { appendTag, identityTags, presetPrompts, MAX_AVOID_TRAITS_LENGTH, MAX_KEY_TRAITS_LENGTH } from './character-key-traits'
import type { ComfyLora } from './comfy-api'
import { VIEW_LABELS, workflowActive, type SimilarWorkflow, type WorkflowAdvice, type WorkflowDraft, type WorkflowProviderConfig, type WorkflowView } from './character-workflow-types'
import type { CharacterWorkflowStore } from './character-workflow-store'

const STEPS = ['角色视图', '角色特征', '训练集']
const STATUS = { queued: '等待执行', claimed: '执行中', succeeded: '已完成', failed: '失败' }
const RUN_STATUS_ORDER = { running: 0, stopping: 1, stopped: 2, completed: 2 }
const time = (value: number) => new Date(value * 1000).toLocaleString()
/** Content pool and execution-config slot. */
type DatasetSlot = 'gpt' | 'gemini' | 'novelai'
/** Image service that actually executes a pool. */
type ExecutionProvider = 'gpt' | 'gemini' | 'novelai'
const PROVIDER_LABELS: Record<ExecutionProvider, string> = { gpt: 'GPT', gemini: 'Gemini', novelai: 'NovelAI' }
const CONTENT_LABELS: Record<DatasetSlot, string> = { gpt: '内容库一（原 GPT）', gemini: '内容库三（Gemini）', novelai: '内容库二（原 NovelAI）' }
const TRIPLE_GPT_CATEGORIES = new Set(['char-gpt-face', 'char-gpt-standing', 'char-gpt-upper'])
const TRIPLE_GEMINI_CATEGORIES = new Set(['char-gpt-sitting', 'char-gpt-daily', 'char-gpt-ground'])
const TRIPLE_NOVELAI_CATEGORIES = new Set(['char-precise-balance', 'char-precise-combat'])
const COMPLEX_GPT_CATEGORIES = new Set(['char-gpt-face', 'char-gpt-standing', 'char-gpt-upper', 'char-gpt-sitting', 'char-gpt-daily'])
const COMPLEX_TRIPLE_GEMINI_CATEGORIES = new Set(['char-gpt-sitting', 'char-gpt-daily'])
const COMPLEX_NOVELAI_CATEGORIES = new Set(['char-precise-identity', 'char-precise-balance'])
const MAX_DESIGN_NOTES_LENGTH = 4000
const MIN_RECOMMENDED_TRAIT_TAGS = 3

function mergeDesignNotes(current: string | undefined, frontCorrection: string): string {
  const incoming = frontCorrection.trim()
  const base = (current ?? '').trim()
  if (!incoming) return current ?? ''
  if (!base) return incoming.slice(0, MAX_DESIGN_NOTES_LENGTH)
  if (base.includes(incoming)) return base
  return `${base}\n${incoming}`.slice(0, MAX_DESIGN_NOTES_LENGTH)
}

function activeContentSlots(draft: WorkflowDraft): readonly DatasetSlot[] {
  return draft.dataset_mode === 'all' ? ['gpt', 'gemini', 'novelai'] : ['gpt', 'novelai']
}

function executionProvider(draft: WorkflowDraft, branch: DatasetSlot): ExecutionProvider {
  const mode = draft.dataset_mode ?? 'both'
  if (mode === 'both' || mode === 'all') return branch
  if (mode === 'gpt_gemini') return branch === 'gpt' ? 'gpt' : 'gemini'
  return mode
}

/** Resolve which draft slot holds execution settings for a given active provider. */
function configSlot(draft: WorkflowDraft, provider: ExecutionProvider): DatasetSlot {
  if (provider === 'novelai') return 'novelai'
  if (provider === 'gpt') return 'gpt'
  if (draft.dataset_mode === 'all') return 'gemini'
  if (draft.dataset_mode === 'gpt_gemini' && draft.gemini != null) return 'gemini'
  return 'gpt'
}

function usedProviders(mode: NonNullable<WorkflowDraft['dataset_mode']>): readonly ExecutionProvider[] {
  switch (mode) {
    case 'both': return ['gpt', 'novelai']
    case 'gpt_gemini': return ['gpt', 'gemini']
    case 'all': return ['gpt', 'gemini', 'novelai']
    default: return [mode]
  }
}

function providerAvailable(capabilities: Capabilities | null, provider: ExecutionProvider): boolean {
  if (provider === 'novelai') return Boolean(capabilities?.novelai_images)
  return externalAvailable(capabilities, provider)
}

function externalAvailable(capabilities: Capabilities | null, provider: ExternalImageMode): boolean {
  return Boolean(provider === 'gemini' ? capabilities?.gemini_image : capabilities?.gpt_image)
}

function externalConcurrencyMax(capabilities: Capabilities | null, provider: ExternalImageMode): number {
  return laneConcurrencyMax(capabilities, provider) ?? MAX_EXTERNAL_CONCURRENCY
}

function preparationProvider(draft: WorkflowDraft): ExternalImageMode {
  return draft.preparation.provider ?? 'gpt'
}

function providerDefaults(mode: CharacterMode, model?: string | null): WorkflowProviderConfig {
  const styles = defaultCharacterStyles(mode)
  const rawEntries = defaultCharacterEntries(mode)
  // For the third Gemini pool in triple-mix mode, pre-select sitting/daily/ground to avoid duplicating GPT.
  const preferred = mode === 'gemini'
    ? rawEntries.map(entry => ({ ...entry, selected: TRIPLE_GEMINI_CATEGORIES.has(entry.category) }))
    : rawEntries
  const editor_entries = preferred.some(entry => entry.selected) ? preferred : rawEntries
  const external = isExternalImageMode(mode)
  const parameters: GenerationRequest = {
    prompt_comments: true, positive_prompt: '', style_prompt: styles[0], character_prompts: [], auto_character_position: false,
    negative_prompt: external ? '' : DEFAULT_NOVELAI_NEGATIVE_PROMPT,
    model: mode === 'gpt' ? model || EXTERNAL_IMAGE.gpt.defaultModel : mode === 'gemini' ? model || EXTERNAL_IMAGE.gemini.defaultModel : PRECISE_MODELS[0],
    width: external ? 1024 : 832, height: external ? 1536 : 1216,
    steps: external ? 1 : 28, cfg_scale: external ? 0 : 5,
    sampler: external ? EXTERNAL_IMAGE[mode].sampler : 'k_euler_ancestral', seed: null, sample_count: 1, quality: !external,
  }
  const sizes = mode === 'gpt' ? GPT_SIZES : mode === 'gemini' ? GEMINI_SIZES : NAI_SHAPE_SIZES
  return { parameters, styles, editor_entries, items: datasetItems(editor_entries, styles, '', true, sizes, parameters.negative_prompt),
    ...(mode === 'precise' ? { precise_type: 'character', precise_strength: 1, precise_fidelity: 0.85 } : {}) }
}

function draftDefaults(model?: string | null): WorkflowDraft {
  return { view_mode: 'four', design_notes: '', source_reference_ids: [], selected_views: { front: null, side: null, back: null }, corrections: { front: '', side: '', back: '' },
    traits: '', translations: [], traits_reviewed_fingerprint: null, preparation: { width: 1024, height: 1536, quality: 'high' },
    gpt: providerDefaults('gpt', model), novelai: providerDefaults('precise') }
}

function restoredEntries(config: WorkflowProviderConfig): DatasetEntry[] {
  if (config.editor_entries) return config.editor_entries.map(entry => ({
    id: entry.id, category: entry.category, prompt: entry.prompt, selected: entry.selected,
    ...(entry.characters ? { characters: entry.characters } : {}), ...(entry.draws ? { draws: entry.draws } : {}),
    ...(entry.styleEdits ? { styleEdits: entry.styleEdits } : {}), ...(entry.recipe ? { recipe: entry.recipe } : {}),
    ...(entry.negativeEdits ? { negativeEdits: entry.negativeEdits } : {}),
    ...(entry.shape ? { shape: entry.shape } : {}),
  }))
  return config.items.map(item => ({ id: item.id, category: 'custom', prompt: item.prompt, selected: true,
    ...(item.negative_edits ? { negativeEdits: item.negative_edits } : {}),
    ...(item.characters?.length ? { characters: item.characters.map(character => character.prompt) } : {}) }))
}

function executionError(config: WorkflowProviderConfig | null, provider: ExecutionProvider, concurrencyMax: number): string {
  if (!config) return `请先初始化 ${PROVIDER_LABELS[provider]} 生图设置。`
  try {
    const p = config.parameters
    if (!Number.isInteger(p.sample_count) || p.sample_count < 1 || p.sample_count > (isExternalImageMode(provider) ? EXTERNAL_IMAGE[provider].maxSamples : 8)) throw new Error('每条张数无效。')
    if (isExternalImageMode(provider)) {
      if (!supportedSize(provider, p.width, p.height)) throw new Error(`${PROVIDER_LABELS[provider]} 输出尺寸无效。`)
      if (config.gpt_concurrency != null && (!Number.isInteger(config.gpt_concurrency) || config.gpt_concurrency < 1 || config.gpt_concurrency > concurrencyMax)) throw new Error(`同时生成条数须为 1–${concurrencyMax}。`)
    } else {
      if (!PRECISE_MODELS.includes(p.model)) throw new Error('精准参考仅支持 V4.5 模型。')
      if (!Number.isInteger(p.steps) || p.steps < 1 || p.steps > 50 || !Number.isFinite(p.cfg_scale) || p.cfg_scale < 0 || p.cfg_scale > 20) throw new Error('请检查步数（1–50）与 CFG（0–20）。')
      if (!p.sampler.trim()) throw new Error('请填写采样器。')
      if (p.seed !== null && (!Number.isInteger(p.seed) || p.seed < 1 || p.seed > 4294967295)) throw new Error('种子须为 1–4294967295。')
      const strength = config.precise_strength ?? 1
      const fidelity = config.precise_fidelity ?? 1
      if (!Number.isFinite(strength) || strength < .01 || strength > 1 || !Number.isFinite(fidelity) || fidelity < 0 || fidelity > 1) throw new Error('请检查参考强度与保真度。')
    }
    return ''
  } catch (error) { return error instanceof Error ? error.message : '分支设置无效。' }
}

function contentError(content: WorkflowProviderConfig | null, execution: WorkflowProviderConfig | null, branch: DatasetSlot, provider: ExecutionProvider, traits: string): string {
  if (!content) return '请先初始化此内容库。'
  try {
    datasetItems(restoredEntries(content), content.styles, traits, true, undefined, isExternalImageMode(provider) ? '' : execution?.parameters.negative_prompt ?? '')
    if (!content.items.length) throw new Error('此内容库尚无可执行条目，请检查勾选和提示词。')
    if (provider === 'gpt' && execution) {
      for (const item of content.items) {
        const width = item.width ?? execution.parameters.width
        const height = item.height ?? execution.parameters.height
        // Converted content keeps its orientation; omitted canvases use the target settings.
        const size = branch !== provider && item.width != null && item.height != null
          ? GPT_SIZES[width > height ? 'landscape' : width < height ? 'portrait' : 'square']
          : { width, height }
        if (!Object.values(GPT_SIZES).some(value => value.width === size.width && value.height === size.height)) throw new Error('条目的 GPT 输出尺寸无效。')
      }
    }
    return ''
  } catch (error) { return error instanceof Error ? error.message : '内容库无效。' }
}

function slotSizes(branch: DatasetSlot) {
  return branch === 'gpt' ? GPT_SIZES : branch === 'gemini' ? GEMINI_SIZES : NAI_SHAPE_SIZES
}

function updateProviderConfig(store: CharacterWorkflowStore, branch: DatasetSlot, change: Partial<WorkflowProviderConfig>, rebuildItems = false): void {
  store.update(draft => {
    const current = draft[branch]
    if (!current) return draft
    const next = { ...current, ...change }
    // Keep the saved generation model valid while an editable first style is blank.
    next.parameters = { ...next.parameters, style_prompt: next.styles[0]?.trim() ? next.styles[0] : next.parameters.style_prompt }
    if (rebuildItems) {
      try {
        next.items = datasetItems(restoredEntries(next), next.styles, '', true, slotSizes(branch), branch === 'novelai' ? next.parameters.negative_prompt : '')
      } catch { next.items = [] }
    }
    return { ...draft, [branch]: next }
  })
}

function reselectSlot(
  config: WorkflowProviderConfig,
  branch: DatasetSlot,
  categories: ReadonlySet<string>,
  preserveUserEntries = false,
): WorkflowProviderConfig {
  const editor_entries = restoredEntries(config).map(entry => (
    preserveUserEntries && (entry.category === CUSTOM_CATEGORY || entry.category === RECIPE_CATEGORY)
      ? entry
      : { ...entry, selected: categories.has(entry.category) }
  ))
  let items = config.items
  try {
    items = datasetItems(editor_entries, config.styles, '', true, slotSizes(branch), branch === 'novelai' ? config.parameters.negative_prompt : '')
  } catch { items = [] }
  return { ...config, editor_entries, items }
}

const ViewsCompareDialog = observer(({ app, entries, onClose }: {
  app: AppStore; entries: { view: WorkflowView; id: string }[]; onClose: () => void
}) => {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const closeRef = useRef(onClose)
  const [urls, setUrls] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const entriesKey = entries.map(entry => `${entry.view}:${entry.id}`).join(',')
  useEffect(() => { closeRef.current = onClose }, [onClose])
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const dialog = dialogRef.current
    dialog?.showModal()
    return () => { dialog?.close(); if (opener?.isConnected) opener.focus({ preventScroll: true }) }
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    const created: string[] = []
    setError('')
    void Promise.all(entries.map(async entry => {
      const blob = await app.api.referenceImage(entry.id, controller.signal, 'workflow')
      if (controller.signal.aborted) return null
      const url = URL.createObjectURL(blob)
      created.push(url)
      return [entry.id, url] as const
    })).then(results => {
      if (controller.signal.aborted) return
      const next: Record<string, string> = {}
      for (const pair of results) { if (pair) next[pair[0]] = pair[1] }
      setUrls(next)
    }).catch(() => { if (!controller.signal.aborted) setError('部分原图加载失败，请稍后重试。') })
    return () => { controller.abort(); created.forEach(url => URL.revokeObjectURL(url)) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [app.api, entriesKey])
  return createPortal(<dialog ref={dialogRef} className="snapshot-dialog workflow-compare-dialog" aria-label="多视图并排对照"
    onCancel={event => { if (event.target === event.currentTarget) { event.preventDefault(); closeRef.current() } }}
    onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }}
    onClick={event => { if (event.target === event.currentTarget) closeRef.current() }}>
    <div className="snapshot-dialog-content">
      <header className="snapshot-dialog-header"><h2>已确认视图并排对照</h2>
        <button className="icon-button" type="button" aria-label="关闭对照" onClick={onClose}><X size={18} aria-hidden="true" /></button></header>
      <div className="workflow-compare-body">
        {error && <p className="alert" role="alert">{error}</p>}
        <div className="workflow-compare-grid">{entries.map(entry => <figure key={entry.view}>
          <figcaption>{VIEW_LABELS[entry.view]}</figcaption>
          {urls[entry.id] ? <img src={urls[entry.id]} alt={`已确认${VIEW_LABELS[entry.view]}`} /> : <span className="subtle">正在加载原图…</span>}
        </figure>)}</div>
      </div>
    </div>
  </dialog>, document.body)
})

const SelectedViews = observer(({ app }: { app: AppStore }) => {
  const store = app.characterWorkflows
  const [comparing, setComparing] = useState(false)
  const confirmed = store.views.flatMap(view => {
    const id = store.draft?.selected_views[view]
    return id ? [{ view, id }] : []
  })
  return <div className="workflow-selected-wrap">
    <div className="workflow-selected" aria-label={`已确认的${store.viewLabel}`}>
      {store.views.map(view => {
        const id = store.draft?.selected_views[view]
        const issue = id ? store.viewIssue(view) : ''
        return <div key={view}><strong>{VIEW_LABELS[view]}</strong>{id
          ? <ReferenceThumb key={id} api={app.api} id={id} origin="workflow" label={`已确认${VIEW_LABELS[view]}`} />
          : <span className="subtle">尚未确认</span>}{issue && <p className="alert">{issue}</p>}</div>
      })}
    </div>
    {confirmed.length >= 2 && <button className="text-action" type="button" onClick={() => setComparing(true)}>
      <LayoutGrid size={14} aria-hidden="true" /> 并排大图对照已确认视图（{confirmed.length} 张）</button>}
    {comparing && confirmed.length >= 2 && <ViewsCompareDialog app={app} entries={confirmed} onClose={() => setComparing(false)} />}
  </div>
})

const ImportReferencePicker = observer(({ app, view }: { app: AppStore; view: WorkflowView }) => {
  const store = app.characterWorkflows
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<ReferenceImage[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [notice, setNotice] = useState('')
  function load() {
    setLoading(true); setNotice('')
    void app.api.referenceImages().then(page => setItems(page.items)).catch(() => setNotice('无法读取参考图库。')).finally(() => setLoading(false))
  }
  useEffect(() => { if (open && items === null && !loading) load() }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  async function pick(referenceId: string) {
    setNotice('')
    const created = await store.importReference(view, referenceId)
    if (created) setNotice('已导入为新版本，请在下方版本记录中确认使用。')
  }
  return <details className="workflow-versions" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary><ImagePlus size={13} aria-hidden="true" /> 从参考图库导入此视图（免费）</summary>
    {loading && <p className="subtle">正在读取参考图库…</p>}
    {notice && <p className="experiment-note">{notice}</p>}
    {items && !items.length && <p className="subtle">参考图库暂无图片，可先在上方上传。</p>}
    {items && items.length > 0 && <>
      <div className="workflow-import-grid">{items.map(ref => <div key={ref.id} className="workflow-import-item">
        <ReferenceThumb api={app.api} id={ref.id} label={`参考图 ${ref.width}×${ref.height}`} />
        <button type="button" className="text-action" disabled={store.actionLocked} onClick={() => void pick(ref.id)}>导入</button>
      </div>)}</div>
      <button type="button" className="text-action" disabled={loading} onClick={load}><RefreshCw size={12} aria-hidden="true" /> 刷新参考图库</button>
    </>}
  </details>
})

const ViewCard = observer(({ app, view, historical = false }: { app: AppStore; view: WorkflowView; historical?: boolean }) => {
  const store = app.characterWorkflows
  const draft = store.draft!
  const selected = draft.selected_views[view]
  const [notice, setNotice] = useState('')
  const correctionInputRef = useRef<HTMLTextAreaElement>(null)
  const isDependentFour = !historical && draft.view_mode === 'four' && view !== 'front' && view !== 'side'
  const rawRevisions = [...store.revisions, ...(store.detail?.selected_revisions ?? []), ...(store.detail?.active_revisions ?? [])]
    .filter((item, index, all) => item.view === view && all.findIndex(other => other.id === item.id) === index)
  const revisionRank = (item: typeof rawRevisions[number]) => {
    if (!isDependentFour) return 0
    if (workflowActive(item.status)) return 0
    if (item.status === 'succeeded' && !store.viewIssue(view, item)) return 1
    if (item.status === 'failed') return 2
    return 3
  }
  const latestRevision = [...rawRevisions].sort((a, b) => b.created_at - a.created_at || b.id.localeCompare(a.id))[0]
  const revisions = [...rawRevisions].sort((a, b) => revisionRank(a) - revisionRank(b) || b.created_at - a.created_at || b.id.localeCompare(a.id))
  const compatibleCount = isDependentFour
    ? revisions.filter(item => item.status === 'succeeded' && !store.viewIssue(view, item)).length
    : 0
  const staleCount = isDependentFour
    ? revisions.filter(item => item.status === 'succeeded' && Boolean(store.viewIssue(view, item))).length
    : 0
  const active = revisions.some(item => workflowActive(item.status))
  const preparationIssue = historical ? '' : store.preparationIssue([view])
  const selectedIssue = selected ? store.viewIssue(view) : ''
  const canPrepare = !store.actionLocked && !active && !preparationIssue && draft.source_reference_ids.length > 0 && externalAvailable(store.capabilities, preparationProvider(draft))
  const oppositeView: WorkflowView | null = !historical && draft.view_mode === 'four'
    ? (view === 'left' ? 'right' : view === 'right' ? 'left' : null)
    : null
  const frontText = view === 'front' ? (draft.corrections.front ?? '').trim() : ''
  const canSyncFrontToNotes = !historical && draft.view_mode === 'four' && view === 'front' && Boolean(frontText) && !(draft.design_notes ?? '').includes(frontText)
  function syncFrontToNotes() {
    if (!frontText) return
    store.update(current => ({ ...current, design_notes: mergeDesignNotes(current.design_notes, frontText) }))
    setNotice('已将正面调整说明同步到上方「统一设计说明」。')
  }
  function reviseFrom(revisionId: string) {
    if (!draft.corrections[view]?.trim()) {
      setNotice('请先在上方「调整说明」写明要局部修改的服饰或细节（其余已正确部分会保留），再点「基于此版本回改」。')
      correctionInputRef.current?.focus()
      correctionInputRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      return
    }
    setNotice('')
    void store.prepare([view], revisionId)
  }
  async function mirrorOrCopy(revisionId: string, action: 'mirror' | 'copy', target?: WorkflowView) {
    setNotice('')
    const created = await store.transformRevision(revisionId, action, target)
    if (created) {
      setNotice(target && target !== view
        ? `已${action === 'mirror' ? '左右镜像并' : '直接'}生成到「${VIEW_LABELS[target]}」版本记录。`
        : '已生成左右镜像版本，请检查后点「确认使用此版本」。')
    }
  }
  async function downloadPng(revisionId: string) {
    setNotice('')
    try {
      const blob = await app.api.referenceImage(revisionId, undefined, 'workflow')
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${(store.detail?.name || 'character').replace(/[^\w\u4e00-\u9fa5-]+/g, '_')}-${view}-${revisionId.slice(0, 8)}.png`
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch { setNotice('下载原图失败，请重试。') }
  }
  async function saveToLibrary(jobId: string) {
    setNotice('')
    try {
      await app.api.referenceFromResult(jobId, 0)
      setNotice('已存入通用参考图库。')
    } catch { setNotice('存入参考图库失败（可能已存在或尺寸超出参考库上限）。') }
  }
  return <section className="workflow-view-card" aria-label={`${VIEW_LABELS[view]}版本`}>
    <header><h3>{VIEW_LABELS[view]}</h3>
      {selected && selectedIssue
        ? <span className="workflow-status-stale">已选版本已过期</span>
        : selected
          ? <span className={isDependentFour ? 'workflow-status-match' : undefined}>{isDependentFour ? '已确认（匹配当前正面）' : '已确认一个版本'}</span>
          : <span>尚未确认</span>}
    </header>
    {selected && <>
      <ReferenceThumb key={selected} api={app.api} id={selected} origin="workflow" label={`已确认${VIEW_LABELS[view]}`} />
      {!historical && <div className="workflow-rev-actions">
        <button type="button" className="text-action" disabled={store.actionLocked} onClick={() => void mirrorOrCopy(selected, 'mirror')}><FlipHorizontal2 size={13} aria-hidden="true" /> 左右镜像</button>
        {oppositeView && <button type="button" className="text-action" disabled={store.actionLocked} onClick={() => void mirrorOrCopy(selected, 'mirror', oppositeView)}><FlipHorizontal2 size={13} aria-hidden="true" /> 镜像到{VIEW_LABELS[oppositeView]}</button>}
        <button type="button" className="text-action" onClick={() => void downloadPng(selected)}><Download size={13} aria-hidden="true" /> 下载</button>
      </div>}
    </>}
    {selectedIssue && <p className="alert">{selectedIssue}{compatibleCount > 0 ? ` 下方已有 ${compatibleCount} 个匹配当前正面的版本，可直接切换确认。` : ''}</p>}
    {notice && <p className="experiment-note" role="status">{notice}</p>}
    {historical ? <p className="prompt-hint">升级前的侧面版本仍保存在这里，不参与当前四视图。</p> : <>
    <label className="field"><span>调整说明（只影响此视图）</span><textarea ref={correctionInputRef} value={draft.corrections[view] ?? ''} rows={3} maxLength={2000}
      placeholder="例如：右腿改为裸腿配金环不要白袜；双臂裸露，白色披风垂在背后不是长袖；其余已正确部分保持不变"
      onChange={event => store.update(current => ({ ...current, corrections: { ...current.corrections, [view]: event.target.value } }))} /></label>
    <div className="experiment-config-actions">
      <button className="secondary" type="button" disabled={!canPrepare}
        onClick={() => void store.prepare([view])}><Sparkles size={14} aria-hidden="true" /> {revisions.length ? '重新生成（付费）' : '生成（付费）'}</button>
      <button className="text-action" type="button" disabled={!canPrepare || !selected || !draft.corrections[view]?.trim()}
        onClick={() => { if (selected) void store.prepare([view], selected) }}>基于确认版本回改（付费）</button>
      {canSyncFrontToNotes && <button className="text-action" type="button" disabled={store.actionLocked}
        onClick={syncFrontToNotes}>同步到统一设计说明</button>}
    </div>
    {preparationIssue && <p className="prompt-hint">{preparationIssue}</p>}
    <ImportReferencePicker app={app} view={view} />
    </>}
    {active && <p className="subtle" role="status">此视图正在排队或执行，可继续编辑其他步骤。</p>}
    {selected && latestRevision?.status === 'failed' && latestRevision.error_code && (
      <p className="alert" role="alert">最近一次生成失败（{time(latestRevision.created_at)}）：{workflowErrorText(latestRevision.error_code, 'preparation')}</p>
    )}
    <details className="workflow-versions" open={!selected || Boolean(selectedIssue)}><summary>{isDependentFour && revisions.length > 0
      ? `版本记录（匹配当前正面 ${compatibleCount} · 历史／过期 ${staleCount}）`
      : `版本记录（${revisions.length}）`}</summary>
      {!revisions.length && <p className="subtle">生成或导入的结果会保存在这里，请手动确认一个版本。</p>}
      {revisions.map(item => {
        const itemIssue = item.status === 'succeeded' ? store.viewIssue(view, item) : ''
        const isStale = isDependentFour && item.status === 'succeeded' && Boolean(itemIssue)
        const isMatch = isDependentFour && item.status === 'succeeded' && !itemIssue
        const cardClass = ['workflow-revision', selected === item.id ? 'selected' : '', isStale ? 'stale' : ''].filter(Boolean).join(' ')
        return <article key={item.id} className={cardClass}>
        {item.status === 'succeeded' && <ReferenceThumb api={app.api} id={item.id} origin="workflow" label={`${VIEW_LABELS[view]}候选 ${time(item.created_at)}`} />}
        <div><div className="workflow-rev-meta"><span className="subtle">{time(item.created_at)} · {STATUS[item.status]}{item.parent_revision_id ? ' · 派生' : ''}</span>
          {isMatch && <span className="workflow-rev-badge match">匹配当前正面</span>}
          {isStale && <span className="workflow-rev-badge stale">绑定旧正面／说明（已过期）</span>}</div>
          {item.instruction && <p>{item.instruction}</p>}
          {itemIssue && <p className="prompt-hint">{itemIssue}</p>}
          {item.error_code && <p className="alert" role="alert">{workflowErrorText(item.error_code, 'preparation')}</p>}
          {item.status === 'succeeded' && <div className="workflow-rev-actions">
            {!historical && <button type="button" className="text-action" disabled={store.acting || selected === item.id || Boolean(store.viewIssue(view, item))}
              onClick={() => store.update(current => ({ ...current, selected_views: { ...current.selected_views, [view]: item.id } }))}>
              <Check size={13} aria-hidden="true" /> {selected === item.id ? '已确认使用' : '确认使用此版本'}</button>}
            {!historical && <button type="button" className="text-action" disabled={!canPrepare} onClick={() => reviseFrom(item.id)}>
              <Sparkles size={13} aria-hidden="true" /> 基于此版本回改（付费）</button>}
            {!historical && <button type="button" className="text-action" disabled={store.actionLocked} onClick={() => void mirrorOrCopy(item.id, 'mirror')}>
              <FlipHorizontal2 size={13} aria-hidden="true" /> 左右镜像</button>}
            {oppositeView && <button type="button" className="text-action" disabled={store.actionLocked} onClick={() => void mirrorOrCopy(item.id, 'mirror', oppositeView)}>
              <FlipHorizontal2 size={13} aria-hidden="true" /> 镜像到{VIEW_LABELS[oppositeView]}</button>}
            {oppositeView && <button type="button" className="text-action" disabled={store.actionLocked} onClick={() => void mirrorOrCopy(item.id, 'copy', oppositeView)}>
              <Copy size={13} aria-hidden="true" /> 复制到{VIEW_LABELS[oppositeView]}</button>}
            <button type="button" className="text-action" onClick={() => void downloadPng(item.id)}>
              <Download size={13} aria-hidden="true" /> 下载</button>
            {item.job_id && <button type="button" className="text-action" onClick={() => void saveToLibrary(item.job_id!)}>
              <BookmarkPlus size={13} aria-hidden="true" /> 存入参考库</button>}
          </div>}</div>
        </article>
      })}
    </details>
  </section>
})

const PreparationStep = observer(({ app }: { app: AppStore }) => {
  const store = app.characterWorkflows
  const draft = store.draft!
  const four = draft.view_mode === 'four'
  const hasActive = store.detail?.active_revisions.some(item => workflowActive(item.status)) || store.revisions.some(item => workflowActive(item.status))
  const remaining: WorkflowView[] = ['left', 'back', 'right']
  const remainingIssue = four ? store.preparationIssue(remaining) : ''
  const provider = preparationProvider(draft)
  const available = externalAvailable(store.capabilities, provider)
  const disabled = store.actionLocked || Boolean(hasActive) || !draft.source_reference_ids.length || !available
  return <>
    <p className="prompt-hint">{four
      ? '准备正面、角色左侧、背面、角色右侧四张独立全身图。建议先填写「统一设计说明」标清服饰层次、裸露部位、披风/袖子分离、左右不对称细节与需排除的背景/道具，再生成并确认正面，最后生成另外三个方向。左右均以角色自身为准；远侧配饰可被遮挡，不应换侧或复制。'
      : '此工作流保留原来的正面、侧面、背面三视图。可继续使用，也可升级为先确认正面、再生成左右及背面的四视图。'}</p>
    <p className="prompt-hint">生成与回改统一转为无阴影平涂角色设定稿（仅提取角色设计与固有色，不保留原图渲染画风与光影）：正/背面使用双臂斜下微张的自然 A-pose，左/右视图使用 90° 纯侧面自然垂手站姿。每次操作保留记录，新结果需要手动确认。</p>
    {!four && <div className="experiment-config-actions"><button type="button" className="secondary" disabled={store.actionLocked || Boolean(hasActive)}
      onClick={() => store.update(current => ({ ...current, view_mode: 'four' }))}>升级为四视图</button><span className="prompt-hint">保留原正面、背面和侧面历史；升级后需补齐左右侧面，并让背面依据当前正面和设计说明重新生成或回改。</span></div>}
    <ReferencePicker api={app.api} selected={draft.source_reference_ids} pruneMissing={false} onChange={update => store.update(current => ({ ...current, source_reference_ids: update(current.source_reference_ids) }))} />
    <div className="experiment-range-fields">
      <label className="field"><span>视图生图服务</span><select value={provider}
        onChange={event => {
          const next = event.target.value as ExternalImageMode
          store.update(current => {
            // Keep the chosen orientation on the new service's canvas; GPT stays the omitted default.
            const size = sizeForShape(next, current.preparation.width, current.preparation.height)
            const preparation: WorkflowDraft['preparation'] = { ...current.preparation, width: size.width, height: size.height, provider: next }
            if (next === 'gpt') delete preparation.provider
            return { ...current, preparation }
          })
        }}>
        <option value="gpt">GPT</option>
        <option value="gemini" disabled={provider !== 'gemini' && store.capabilities !== null && !store.capabilities.gemini_image}>Gemini</option>
      </select></label>
      <label className="field"><span>视图输出尺寸</span><select value={`${draft.preparation.width}x${draft.preparation.height}`}
        onChange={event => { const [width, height] = event.target.value.split('x').map(Number); store.update(current => ({ ...current, preparation: { ...current.preparation, width, height } })) }}>
        {Object.values(EXTERNAL_IMAGE[provider].choices).map(size => <option key={size.label} value={`${size.width}x${size.height}`}>{size.label}</option>)}
      </select></label>
      {provider === 'gpt' && <label className="field"><span>视图质量</span><select value={draft.preparation.quality} onChange={event => store.update(current => ({ ...current, preparation: { ...current.preparation, quality: event.target.value as WorkflowDraft['preparation']['quality'] } }))}>
        <option value="low">低</option><option value="medium">中</option><option value="high">高</option></select></label>}
    </div>
    {four ? <>
      <label className="field"><span>统一设计说明（以角色自身左右为准，正面与其余方向共用）</span><textarea rows={4} maxLength={MAX_DESIGN_NOTES_LENGTH} value={draft.design_notes ?? ''}
        placeholder="建议在生成正面之前先写清（正面可选、其余三方向必填）：例如剔除背景座椅与武器；双臂裸露，白色披风挂在肩后不是长袖；右腿裸腿配金环，左腿白色过膝袜；抹胸露肩剪裁；背面裙摆为完整长尾不重复正面开衩。"
        onChange={event => store.update(current => ({ ...current, design_notes: event.target.value }))} /></label>
      {(() => {
        const frontCorrection = (draft.corrections.front ?? '').trim()
        const notesText = (draft.design_notes ?? '').trim()
        return frontCorrection.length >= 12 && !notesText.includes(frontCorrection)
          ? <div className="workflow-sync-hint"><p className="prompt-hint">提示：你在下方「正面」调整说明中填写了详细描述，但尚未同步到这里；批量生成左侧、背面、右侧时只会读取「统一设计说明」。</p>
            <button type="button" className="secondary" disabled={store.actionLocked}
              onClick={() => store.update(current => ({ ...current, design_notes: mergeDesignNotes(current.design_notes, frontCorrection) }))}>将正面调整说明同步到这里</button></div>
          : null
      })()}
      <p className="prompt-hint">此说明会完整保存，并同步用于正面、后续各方向及局部回改。若在生成左/背/右后修改说明或更换正面，旧视图仍保留，但需重新生成或回改至一致才能进入角色特征和训练集。</p>
      <button className="primary" type="button" disabled={disabled} onClick={() => void store.prepare(['front'])}><Sparkles size={15} aria-hidden="true" /> 生成正面（1 次付费请求）</button>
      <p className="prompt-hint">在正面版本记录中确认满意的版本（若局部服饰有偏差，可直接在候选卡片点「基于此版本回改」微调），再生成另外三个方向；后续方向以确认正面为服饰主锚点。</p>
      <button className="primary" type="button" disabled={disabled || Boolean(remainingIssue)}
        onClick={() => void store.prepare(remaining)}><Sparkles size={15} aria-hidden="true" /> 生成左侧、背面、右侧（3 次付费请求）</button>
      {remaining.some(view => Boolean(draft.corrections[view]?.trim())) && <p className="prompt-hint">提示：批量生成三方向只使用「统一设计说明」；单个视图卡片里的「调整说明」需点击该卡片内的生成或回改按钮才会生效。</p>}
      {remainingIssue && <p className="prompt-hint">{remainingIssue}</p>}
    </> : <button className="primary" type="button" disabled={disabled}
      onClick={() => void store.prepare([...store.views])}><Sparkles size={15} aria-hidden="true" /> 生成三张独立视图（3 次付费请求）</button>}
    {store.capabilities && !available && <p className="alert">{EXTERNAL_IMAGE[provider].label} 生图尚未配置。</p>}
    <SelectedViews app={app} />
    <div className="workflow-views">{store.views.map(view => <ViewCard key={view} app={app} view={view} />)}</div>
    {four && <details className="workflow-versions"><summary>升级前的侧面历史</summary><ViewCard app={app} view="side" historical /></details>}
    {store.revisionsNext !== null && <button className="text-action" type="button" disabled={store.moreLoading} onClick={() => void store.loadMore('revisions')}>加载更早的视图版本</button>}
  </>
})

const AdviceResult = observer(({ app, item }: { app: AppStore; item: WorkflowAdvice }) => {
  const store = app.characterWorkflows
  const [text, setText] = useState(item.result?.suggestion ?? '')
  const current = store.selectionSaved && item.fingerprint === store.detail?.selection_fingerprint
  const valid = text.trim().length > 0 && /^[\u0020-\u007e]+$/.test(text.trim()) && text.split(',').every(tag => tag.trim())
  const edited = text !== item.result?.suggestion
  const appended = [store.draft?.traits.trim(), text.trim()].filter(Boolean).join(', ')
  function apply(append: boolean) {
    if (!current || !valid || store.actionLocked || (append && appended.length > MAX_TRAITS_LENGTH)) return
    if (!append && !edited) { void store.reviewTraits(item.id); return }
    store.update(draft => ({ ...draft, traits: append ? appended : text.trim(), translations: append || edited ? [] : item.result!.translations }))
    void store.reviewTraits()
  }
  return <article className="workflow-advice-result">
    <p className="subtle">{time(item.created_at)} · {STATUS[item.status]}{!current ? ' · 来自先前的视图选择' : ''}</p>
    {item.error_code && <p className="alert" role="alert">{workflowErrorText(item.error_code, 'advice')}</p>}
    {item.result && <>
      <label className="field"><span>英文建议（可修改）</span><textarea rows={3} maxLength={MAX_TRAITS_LENGTH} value={text} spellCheck={false} onChange={event => setText(event.target.value)} /></label>
      {!edited && item.result.translations.length > 0 && <div className="trait-translations"><strong>中文逐项对照</strong><dl>{item.result.translations.map((entry, index) => <div key={index}><dt>{entry.tag}</dt><dd>{entry.translation}</dd></div>)}</dl></div>}
      {edited && <p className="prompt-hint">已编辑英文建议，应用时不会带入原中文对照。</p>}
      {!valid && <p className="alert">请使用逗号分隔的英文标签。</p>}
      <div className="experiment-config-actions"><button className="secondary" type="button" disabled={store.actionLocked || !current || !valid} onClick={() => apply(false)}>替换并确认特征</button>
        <button className="text-action" type="button" disabled={store.actionLocked || !current || !valid || appended.length > MAX_TRAITS_LENGTH} onClick={() => apply(true)}>追加并确认特征</button></div>
      {!current && <p className="prompt-hint">视图选择已经变化，旧建议保留供查看，不能直接应用。</p>}
    </>}
  </article>
})

const TraitsStep = observer(({ app }: { app: AppStore }) => {
  const store = app.characterWorkflows
  const draft = store.draft!
  const traitCount = identityTags(draft.traits).length
  return <>
    <SelectedViews app={app} />
    <label className="field"><span>英文角色特征（每条共用，导出 caption 时用触发词代替）</span><textarea rows={4} maxLength={MAX_TRAITS_LENGTH} value={draft.traits} spellCheck={false}
      placeholder="保留角色身份、发型、眼睛、服装等特征，动作与画风放在各自内容库和画风池"
      onChange={event => store.update(current => ({ ...current, traits: event.target.value, translations: [] }))} /></label>
    {draft.traits.trim() && traitCount < MIN_RECOMMENDED_TRAIT_TAGS && (
      <p className="workflow-warn-hint">提示：当前角色特征仅有 {traitCount} 个标签，生图阶段缺少文字锚定（复杂服饰在大动态下更易变形或漏件），且不利于生成完整 ComfyUI 角色预设。建议补全发色、瞳色、服饰与标志配饰，或点击下方「根据确认视图获取建议」。</p>
    )}
    <KeyTraits app={app} />
    {draft.translations.length > 0 && <div className="trait-translations"><strong>已保存的中文对照</strong><dl>{draft.translations.map((entry, index) => <div key={index}><dt>{entry.tag}</dt><dd>{entry.translation}</dd></div>)}</dl></div>}
    <p className={store.traitsReviewed ? 'experiment-note' : 'prompt-hint'}>{store.traitsReviewed ? `当前${store.viewLabel}和角色特征已确认。` : '视图、设计说明或特征更改后，需要明确检查并确认；手动文字会保留。'}</p>
    <div className="experiment-config-actions">
      <button className="primary" type="button" disabled={store.actionLocked || !store.completeViews || !store.capabilities?.trait_advice || store.advice.some(item => workflowActive(item.status))}
        onClick={() => void store.requestAdvice()}><Sparkles size={14} aria-hidden="true" /> 根据确认视图获取建议（付费）</button>
      <button className="secondary" type="button" disabled={store.actionLocked || !store.completeViews || !draft.traits.trim() || store.traitsReviewed} onClick={() => void store.reviewTraits()}><Check size={14} aria-hidden="true" /> 已检查，确认当前特征</button>
    </div>
    <p className="prompt-hint">建议会把当前模式下全部确认视图与当前特征交给已配置的 AI 服务。只在点击时请求，结果不会自动替换手动文字。</p>
    {store.capabilities && !store.capabilities.trait_advice && <p className="subtle">AI 图片建议未配置，可直接手动编辑并确认特征。</p>}
    <div className="workflow-advice-history">{store.advice.map(item => <AdviceResult key={`${item.id}:${item.status}`} app={app} item={item} />)}</div>
    {store.adviceNext !== null && <button className="text-action" type="button" disabled={store.moreLoading} onClick={() => void store.loadMore('advice')}>加载更早的建议</button>}
  </>
})

/** Key identity traits, exclusions, similar-character hints and preset creation. */
const KeyTraits = observer(({ app }: { app: AppStore }) => {
  const store = app.characterWorkflows
  const draft = store.draft!
  const id = store.detail?.id
  const version = store.detail?.version
  const [similar, setSimilar] = useState<SimilarWorkflow[]>([])
  useEffect(() => {
    if (!id) return
    const controller = new AbortController()
    app.api.similarCharacterWorkflows(id, controller.signal)
      .then(items => { if (!controller.signal.aborted) setSimilar(items) })
      .catch(() => { if (!controller.signal.aborted) setSimilar([]) })
    return () => controller.abort()
  }, [app, id, version])
  const addAvoid = (tag: string) => store.update(current => ({ ...current, avoid_traits: appendTag(current.avoid_traits ?? '', tag) }))
  return <section className="workflow-key-traits">
    <label className="field"><span>关键特征（3～5 个最能认出角色的标签；GPT／Gemini 提示中重点强调，NovelAI 加权 1.2，同样不进训练描述）</span>
      <input value={draft.key_traits ?? ''} maxLength={MAX_KEY_TRAITS_LENGTH} spellCheck={false} placeholder="例如 center part, parted bangs, green crystal hair ornament"
        onChange={event => store.update(current => ({ ...current, key_traits: event.target.value }))} /></label>
    <label className="field"><span>排除项（不能出现的特征；GPT／Gemini 写明不要画，NovelAI 追加到负面词）</span>
      <input value={draft.avoid_traits ?? ''} maxLength={MAX_AVOID_TRAITS_LENGTH} spellCheck={false} placeholder="例如 hair between eyes, side braids"
        onChange={event => store.update(current => ({ ...current, avoid_traits: event.target.value }))} /></label>
    {similar.length > 0 && <div className="workflow-similar"><strong>相似角色（同框时容易融合）</strong>
      {similar.map(item => <p key={item.id}>{item.name}：共有 {item.shared.join(', ')}
        {item.suggestions.length > 0 && <> · 加入排除项：{item.suggestions.map(tag =>
          <button key={tag} className="text-action" type="button" disabled={store.actionLocked} onClick={() => addAvoid(tag)}>{tag}</button>)}</>}</p>)}
    </div>}
    <PresetFromWorkflow app={app} />
  </section>
})

const PresetFromWorkflow = observer(({ app }: { app: AppStore }) => {
  const store = app.characterWorkflows
  const draft = store.draft!
  const [open, setOpen] = useState(false)
  const [loras, setLoras] = useState<ComfyLora[] | null>(null)
  const [form, setForm] = useState({ name: '', lora: '', trigger: '', strength: '1' })
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  useEffect(() => {
    if (!open || loras) return
    let live = true
    app.comfy.api.loras().then(items => { if (live) setLoras(items.filter(item => item.arch === 'anima')) }).catch(() => { if (live) { setLoras([]); setMessage('无法读取 LoRA 库。') } })
    return () => { live = false }
  }, [app, open, loras])
  const prompts = presetPrompts(draft.traits, draft.key_traits ?? '', draft.avoid_traits ?? '')
  const strength = Number(form.strength)
  const name = (form.name || store.detail?.name || '').trim()
  const picked = loras?.find(item => item.file_name === form.lora)
  const valid = Boolean(name && picked && form.trigger.trim() && prompts.positive && Number.isFinite(strength) && strength >= -4 && strength <= 4)
  const create = async () => {
    if (!valid || !picked) return
    setBusy(true); setMessage('')
    try {
      const existing = await app.comfy.api.characterPresets()
      if (existing.some(preset => preset.name === name)) { setMessage(`已有名为「${name}」的预设，请换一个名称。`); return }
      await app.comfy.api.createCharacterPreset({
        name,
        lora_name: null,
        anima_lora_name: picked.file_name,
        trigger: form.trigger.trim(),
        strength: 0.7,
        anima_strength: strength,
        ...prompts,
      })
      setMessage(`已创建角色预设「${name}」，场景作图中可直接选用。`)
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '创建预设失败。')
    } finally { setBusy(false) }
  }
  if (!open) return <button className="text-action" type="button" onClick={() => setOpen(true)}>用当前特征生成 ComfyUI 角色预设…</button>
  return <div className="workflow-preset">
    <strong>生成角色预设</strong>
    <label className="field"><span>名称</span><input value={form.name} placeholder={store.detail?.name} maxLength={200} onChange={event => setForm({ ...form, name: event.target.value })} /></label>
    <label className="field"><span>Anima LoRA</span><select value={form.lora} onChange={event => setForm({ ...form, lora: event.target.value })}>
      <option value="">{loras === null ? '读取中…' : loras.length ? '选择 LoRA 库中的文件' : '库中暂无 Anima LoRA'}</option>
      {loras?.map(lora => <option key={lora.sha256} value={lora.file_name}>{lora.file_name}</option>)}
    </select></label>
    <label className="field"><span>触发词</span><input value={form.trigger} maxLength={200} spellCheck={false} placeholder="例如 aoqinuoya" onChange={event => setForm({ ...form, trigger: event.target.value })} /></label>
    <label className="field"><span>强度</span><input type="number" step="0.05" min={-4} max={4} value={form.strength} onChange={event => setForm({ ...form, strength: event.target.value })} /></label>
    <p className="prompt-hint">正向：{prompts.positive || '（请先填写特征）'}</p>
    <p className="prompt-hint">负向：{prompts.negative || '（无排除项）'}</p>
    {message && <p className="experiment-note">{message}</p>}
    <div className="experiment-config-actions">
      <button className="secondary" type="button" disabled={!valid || busy} onClick={() => void create()}>创建预设</button>
      <button className="text-action" type="button" onClick={() => setOpen(false)}>收起</button>
    </div>
  </div>
})

const ExecutionSettings = observer(({ app, slot, provider }: { app: AppStore; slot: DatasetSlot; provider: ExecutionProvider }) => {
  const store = app.characterWorkflows
  const draft = store.draft!
  const config = draft[slot] ?? null
  const external = isExternalImageMode(provider) ? provider : null
  const concurrencyMax = external ? externalConcurrencyMax(store.capabilities, external) : 16
  const title = `${PROVIDER_LABELS[provider]} 生图设置`
  if (!config) return <section className="workflow-provider"><h3>{title}</h3><p className="prompt-hint">请先初始化{CONTENT_LABELS[slot]}，同时恢复此服务的默认生图设置。</p>
    {slot === 'gemini' && <button type="button" className="secondary" onClick={() => store.update(current => ({ ...current, gemini: providerDefaults('gemini', store.capabilities?.gemini_image_model) }))}>初始化 Gemini 默认设置</button>}</section>
  const error = executionError(config, provider, concurrencyMax)
  const p = config.parameters
  const mode = draft.dataset_mode ?? 'both'
  const sharedSingle = mode === 'gpt' || mode === 'gemini' || mode === 'novelai'
  const targetLabel = mode === 'gpt_gemini' && provider === 'gemini' ? CONTENT_LABELS.novelai : CONTENT_LABELS[slot]
  function update(change: Partial<WorkflowProviderConfig>) { updateProviderConfig(store, slot, change) }
  function parameter(change: Partial<GenerationRequest>) { update({ parameters: { ...p, ...change } }) }
  return <section className="workflow-provider" aria-label={title}>
    <h3>{title}</h3>
    <p className="prompt-hint">{sharedSingle ? '两套内容库共用下面的生图设置，画风仍按各自的画风池轮换。' : `用于${targetLabel}。`}</p>
    <p className="prompt-hint">{external ? `每条同时使用已确认的${store.viewLabel}。${external === 'gemini' ? 'Gemini 按构图方向选 2:3 / 1:1 / 3:2 比例，以 1K 尺寸出图（竖图约 848×1264），每张单独付费，没有质量选项。' : ''}` : '每条轮流使用一张确认参考图；仅 V4.5 模型，独立计算 Anlas。'}</p>
    <div className="experiment-range-fields">
      {external ? <>
        <label className="field"><span>服务器配置的 {PROVIDER_LABELS[external]} 模型</span><input value={(external === 'gemini' ? store.capabilities?.gemini_image_model ?? EXTERNAL_IMAGE.gemini.defaultModel : store.capabilities?.gpt_image_model) ?? p.model} readOnly /></label>
        {external === 'gpt' && <label className="field"><span>质量</span><select value={config.gpt_quality ?? 'auto'} onChange={event => update({ gpt_quality: event.target.value === 'auto' ? null : event.target.value as WorkflowProviderConfig['gpt_quality'] })}>
          <option value="auto">自动</option><option value="low">低</option><option value="medium">中</option><option value="high">高</option></select></label>}
        <label className="field"><span>同时生成条数（1–{concurrencyMax}，留空为最大）</span><input type="number" min={1} max={concurrencyMax} placeholder={String(concurrencyMax)} value={config.gpt_concurrency ?? ''} onChange={event => update({ gpt_concurrency: event.target.value === '' ? null : Number(event.target.value) })} /></label>
      </> : <>
        <label className="field"><span>NovelAI 模型</span><select value={p.model} onChange={event => parameter({ model: event.target.value })}>{PRECISE_MODELS.map(model => <option key={model} value={model}>{model}</option>)}</select></label>
        <label className="field"><span>采样器</span><input value={p.sampler} maxLength={100} onChange={event => parameter({ sampler: event.target.value })} /></label>
        <label className="field"><span>步数</span><input type="number" min={1} max={50} value={p.steps} onChange={event => parameter({ steps: Number(event.target.value) })} /></label>
        <label className="field"><span>CFG</span><input type="number" min={0} max={20} step="0.1" value={p.cfg_scale} onChange={event => parameter({ cfg_scale: Number(event.target.value) })} /></label>
        <label className="field"><span>基础种子（留空为随机）</span><input type="number" min={1} max={4294967295} value={p.seed ?? ''} onChange={event => parameter({ seed: event.target.value === '' ? null : Number(event.target.value) })} /></label>
        <label className="field"><span>参考内容</span><select value={config.precise_type ?? 'character'} onChange={event => update({ precise_type: event.target.value as WorkflowProviderConfig['precise_type'] })}>
          <option value="character">角色</option><option value="character&style">角色 + 画风</option><option value="style">只取画风</option></select></label>
        <label className="field"><span>参考强度（0.01–1）</span><input type="number" min={.01} max={1} step=".01" value={config.precise_strength ?? 1} onChange={event => update({ precise_strength: Number(event.target.value) })} /></label>
        <label className="field"><span>保真度（0–1）</span><input type="number" min={0} max={1} step=".01" value={config.precise_fidelity ?? 1} onChange={event => update({ precise_fidelity: Number(event.target.value) })} /></label>
      </>}
      <label className="field"><span>每条张数</span><input type="number" min={1} max={external ? EXTERNAL_IMAGE[external].maxSamples : 8} value={p.sample_count} onChange={event => parameter({ sample_count: Number(event.target.value) })} /></label>
    </div>
    {provider === 'novelai' && <><label className="history-select"><input type="checkbox" checked={p.quality} onChange={event => parameter({ quality: event.target.checked })} /> 高质量</label><label className="field"><span>负面提示词</span><textarea rows={2} maxLength={3000} value={p.negative_prompt} onChange={event => parameter({ negative_prompt: event.target.value })} /></label></>}
    {error && <p className="alert" role="alert">{error}</p>}
  </section>
})

const ContentEditor = observer(({ app, branch }: { app: AppStore; branch: DatasetSlot }) => {
  const store = app.characterWorkflows
  const draft = store.draft!
  const config = draft[branch] ?? null
  const mode: CharacterMode = branch === 'novelai' ? 'precise' : branch
  const title = CONTENT_LABELS[branch]
  const defaultModel = mode === 'gemini' ? store.capabilities?.gemini_image_model : store.capabilities?.gpt_image_model
  if (!config) return <section className="workflow-provider"><h3>{title}</h3><button type="button" className="secondary" onClick={() => store.update(current => ({ ...current, [branch]: providerDefaults(mode, defaultModel) }))}>初始化默认内容与四画风池</button></section>
  const entries = restoredEntries(config)
  const selectedCount = entries.filter(entry => entry.selected).length
  const presets = characterStylePresets(mode)
  const provider = executionProvider(draft, branch)
  const execution = draft[configSlot(draft, provider)] ?? null
  const samples = execution?.parameters.sample_count
  const error = contentError(config, execution, branch, provider, draft.traits)
  function update(change: Partial<WorkflowProviderConfig>) { updateProviderConfig(store, branch, change, true) }
  function setEntries(value: SetStateAction<DatasetEntry[]>) { update({ editor_entries: typeof value === 'function' ? value(restoredEntries(store.draft![branch]!)) : value }) }
  return <section className="workflow-provider" aria-label={`${title}内容与画风`}>
    <h3>{title}</h3>
    <p className="prompt-hint">使用 {PROVIDER_LABELS[provider]} · 已选 {selectedCount} 条{samples !== undefined && <> · 每条 {samples} 张 · 共 {selectedCount * samples} 张</>} · {config.styles.length} 个画风轮换</p>
    <p className="prompt-hint">保留此内容库的勾选、提示词与画风；横竖构图按所用生图服务适配。</p>
    <fieldset className="dataset-categories"><legend>独立可编辑画风池（{config.styles.length} / {MAX_STYLE_POOL}）</legend>
      {config.styles.map((style, index) => <div className="dataset-custom" key={index}><input value={style} maxLength={3000} spellCheck={false} aria-label={`${title}画风 ${index + 1}`}
        onChange={event => update({ styles: config.styles.map((value, i) => i === index ? event.target.value : value) })} />
        <button className="icon-button" type="button" aria-label={`删除${title}画风 ${index + 1}`} disabled={config.styles.length <= 1} onClick={() => update({ styles: config.styles.filter((_, i) => i !== index) })}><Trash2 size={14} aria-hidden="true" /></button></div>)}
      <div className="dataset-custom"><button className="secondary" type="button" disabled={config.styles.length >= MAX_STYLE_POOL} onClick={() => update({ styles: [...config.styles, ''] })}><Plus size={14} aria-hidden="true" /> 添加画风</button>
        <button className="text-action" type="button" onClick={() => { if (window.confirm(`恢复 ${title} 的默认四画风池？`)) update({ styles: defaultCharacterStyles(mode) }) }}>恢复四个默认画风</button>
        <select aria-label={`追加${title}预设画风`} value="" disabled={config.styles.length >= MAX_STYLE_POOL} onChange={event => { const preset = presets.find(item => item.id === event.target.value); if (preset) update({ styles: [...config.styles, preset.tags] }) }}>
          <option value="">追加预设画风…</option>{presets.map(preset => <option key={preset.id} value={preset.id}>{preset.label}</option>)}</select></div>
    </fieldset>
    <details className="workflow-library"><summary>编辑内容库（{entries.filter(entry => entry.selected).length} / {entries.length}）</summary>
      <PromptLibrary entries={entries} setEntries={setEntries} categories={characterCategories(mode)} defaults={() => defaultCharacterEntries(mode)} placeholder="portrait, smile, looking at viewer" name={`${title}角色训练集`} allowCharacters={false} showShape />
    </details>
    {error && <p className="alert" role="alert">{error}</p>}
  </section>
})

const RunBranch = observer(({ app, label, run, id, onReview }: { app: AppStore; label: string; run: ExperimentRunState | null; id: string; onReview: (id: string) => void }) => {
  if (!run) return <div className="workflow-run"><strong>{label}</strong><p className="subtle">训练集已删除，不会自动重建。</p></div>
  // Either observer can be disconnected; same-second updates must also advance monotonically.
  const current = [run, app.styleRuns.runs.find(item => item.id === id), app.styleRuns.finished.find(item => item.id === id)]
    .filter((item): item is ExperimentRunState => Boolean(item))
    .sort((left, right) => right.updated_at - left.updated_at || Number(right.processed_count) - Number(left.processed_count)
      || RUN_STATUS_ORDER[right.status] - RUN_STATUS_ORDER[left.status])[0]
  const active = current && ['running', 'stopping'].includes(current.status)
  const mode = current.character?.mode
  const provider = current.lane ?? (isExternalImageMode(mode) ? mode : current.character ? 'novelai' : null)
  return <div className="workflow-run"><strong>{label}{provider && ` · ${PROVIDER_LABELS[provider]}`}</strong><span className="subtle">{id.slice(0, 8)}</span>
    <p role="status">{current ? `${current.processed_count} / ${current.total} 条 · 成功 ${current.succeeded_count} · 失败 ${current.failed_count} · ${{ running: '执行或排队中', stopping: '正在停止', stopped: '已停止', completed: '已结束' }[current.status]}` : '状态暂不可用'}</p>
    <div className="experiment-config-actions">{active && <button className="secondary" type="button" disabled={app.styleRuns.isStopping(id) || current?.status === 'stopping'} onClick={() => void app.styleRuns.stop(id)}>停止此分支</button>}
      <button className="text-action" type="button" onClick={() => onReview(id)}>检查图片／编辑 caption／导出</button></div>
  </div>
})

const DatasetStep = observer(({ app }: { app: AppStore }) => {
  const store = app.characterWorkflows
  const draft = store.draft!
  const mode = draft.dataset_mode ?? 'both'
  const slots = activeContentSlots(draft)
  const providers = usedProviders(mode)
  const invalid = slots.map(slot => {
    const provider = executionProvider(draft, slot)
    return contentError(draft[slot] ?? null, draft[configSlot(draft, provider)] ?? null, slot, provider, draft.traits)
  }).find(Boolean)
    || providers.map(provider => executionError(
      draft[configSlot(draft, provider)] ?? null, provider,
      isExternalImageMode(provider) ? externalConcurrencyMax(store.capabilities, provider) : 16,
    )).find(Boolean)
    || ''
  const missingProviders = providers.filter(provider => !providerAvailable(store.capabilities, provider))
  const missingProvider = missingProviders.length > 0
  const providerLabel = providers.map(provider => PROVIDER_LABELS[provider]).join('、')
  const totalImages = slots.every(slot => Boolean(draft[slot]))
    ? slots.reduce((sum, slot) => {
      const provider = executionProvider(draft, slot)
      const samples = draft[configSlot(draft, provider)]?.parameters.sample_count ?? 0
      return sum + (draft[slot]?.items.length ?? 0) * samples
    }, 0)
    : null
  const geminiUnavailable = store.capabilities !== null && !store.capabilities.gemini_image
  function selectMode(next: NonNullable<WorkflowDraft['dataset_mode']>) {
    store.update(current => ({
      ...current,
      dataset_mode: next,
      ...((next === 'gpt_gemini' || next === 'all') && current.gemini == null
        ? { gemini: providerDefaults('gemini', store.capabilities?.gemini_image_model) }
        : {}),
    }))
  }
  function applyTripleRecommendation() {
    store.update(current => {
      const gpt = current.gpt ?? providerDefaults('gpt', store.capabilities?.gpt_image_model)
      const gemini = current.gemini ?? providerDefaults('gemini', store.capabilities?.gemini_image_model)
      const novelai = current.novelai ?? providerDefaults('precise')
      return {
        ...current,
        gpt: reselectSlot(gpt, 'gpt', TRIPLE_GPT_CATEGORIES),
        gemini: reselectSlot(gemini, 'gemini', TRIPLE_GEMINI_CATEGORIES),
        novelai: reselectSlot(novelai, 'novelai', TRIPLE_NOVELAI_CATEGORIES),
      }
    })
  }
  function applyComplexOutfitSelection() {
    store.update(current => {
      const gpt = current.gpt ?? providerDefaults('gpt', store.capabilities?.gpt_image_model)
      const novelai = current.novelai ?? providerDefaults('precise')
      if (current.dataset_mode === 'all') {
        const gemini = current.gemini ?? providerDefaults('gemini', store.capabilities?.gemini_image_model)
        return {
          ...current,
          gpt: reselectSlot(gpt, 'gpt', TRIPLE_GPT_CATEGORIES, true),
          gemini: reselectSlot(gemini, 'gemini', COMPLEX_TRIPLE_GEMINI_CATEGORIES, true),
          novelai: reselectSlot(novelai, 'novelai', COMPLEX_NOVELAI_CATEGORIES, true),
        }
      }
      return {
        ...current,
        gpt: reselectSlot(gpt, 'gpt', COMPLEX_GPT_CATEGORIES, true),
        novelai: reselectSlot(novelai, 'novelai', COMPLEX_NOVELAI_CATEGORIES, true),
      }
    })
  }
  const traitCount = identityTags(draft.traits).length
  function review(id: string) { void app.savedResults.openExperiment(id) }
  const modeHint = mode === 'both'
    ? '内容库一由 GPT 生成，内容库二由 NovelAI 生成，各自使用对应服务的设置。'
    : mode === 'gpt_gemini'
      ? '内容库一由 GPT 生成，内容库二由 Gemini 生成，各自使用独立生图设置与画风池。'
      : mode === 'all'
        ? '三引擎分工：内容库一由 GPT 生成，内容库三由 Gemini 生成，内容库二由 NovelAI 生成，各用独立生图设置与画风池。'
        : `两套内容都由 ${providerLabel} 生成，共用该服务的生图设置；两套画风池各自保留。`
  const branchCountText = mode === 'all' ? '三套' : '两套'
  const launchButtonLabel = mode === 'all'
    ? '用 GPT、Gemini 与 NovelAI 创建三套训练集（付费）'
    : mode === 'both' || mode === 'gpt_gemini'
      ? `分别用 ${providers.map(provider => PROVIDER_LABELS[provider]).join(' 与 ')} 创建两套训练集（付费）`
      : `全用 ${providerLabel} 创建两套训练集（付费）`
  return <>
    <SelectedViews app={app} />
    <p className="workflow-traits"><strong>共用角色特征：</strong>{draft.traits || '尚未填写'}</p>
    {draft.traits.trim() && traitCount < MIN_RECOMMENDED_TRAIT_TAGS && (
      <p className="workflow-warn-hint">提示：当前角色特征仅有 {traitCount} 个标签，建议返回第二步补全核心服饰与外貌特征以稳定复杂服装一致性。</p>
    )}
    {draft.key_traits?.trim() && <p className="workflow-traits"><strong>关键特征：</strong>{draft.key_traits}</p>}
    {draft.avoid_traits?.trim() && <p className="workflow-traits"><strong>排除项：</strong>{draft.avoid_traits}</p>}
    {!store.traitsReviewed && <p className="alert">请在第二步检查并确认当前{store.viewLabel}的角色特征。</p>}
    <label className="field"><span>训练集生图服务</span><select value={mode}
      onChange={event => selectMode(event.target.value as NonNullable<WorkflowDraft['dataset_mode']>)}>
      <option value="both">分别使用 GPT 和 NovelAI</option>
      <option value="gpt_gemini" disabled={mode !== 'gpt_gemini' && geminiUnavailable}>分别使用 GPT 和 Gemini{geminiUnavailable ? '（Gemini 未配置）' : ''}</option>
      <option value="all" disabled={mode !== 'all' && geminiUnavailable}>三引擎混用：GPT + Gemini + NovelAI{geminiUnavailable ? '（Gemini 未配置）' : ''}</option>
      <option value="gpt">全用 GPT</option>
      <option value="gemini" disabled={mode !== 'gemini' && geminiUnavailable}>全用 Gemini{geminiUnavailable ? '（未配置）' : ''}</option>
      <option value="novelai">全用 NovelAI</option>
    </select></label>
    <p className="prompt-hint">{mode === 'all' ? '三引擎混用会同时创建三套训练集（需占用 3 个队列名额）。' : '始终保留下面两套训练内容。'}{modeHint}</p>
    <div className="experiment-config-actions">
      {mode === 'all' && <button type="button" className="secondary" onClick={applyTripleRecommendation}>按三混推荐分工调整勾选</button>}
      <button type="button" className="secondary" onClick={applyComplexOutfitSelection}>复杂服饰推荐勾选（跳过瑜伽／前屈／地面）</button>
      <span className="prompt-hint">{mode === 'all'
        ? '三混默认：GPT 38 条 + Gemini 38 条 + NovelAI 32 条；复杂服饰推荐会额外跳过地面趴爬、瑜伽、前屈与激烈战斗（保留 38 + 26 + 30 条及自定义条目），不改动提示词。'
        : '适合长裙拖尾、不对称服饰与大型刚体配饰：保留肖像／站姿／半身／坐姿／日常（64 条）与基础身份／平衡（30 条），跳过地面趴爬、瑜伽、前屈与激烈战斗，保留自定义条目。'}</span>
    </div>
    <div className="workflow-providers">{providers.map(provider => <ExecutionSettings key={provider} app={app} slot={configSlot(draft, provider)} provider={provider} />)}</div>
    <div className="workflow-providers">{slots.map(slot => <ContentEditor key={slot} app={app} branch={slot} />)}</div>
    {!invalid && totalImages !== null && <p className="prompt-hint">{branchCountText}训练集合计 {totalImages} 张。</p>}
    <p className="prompt-hint">一次操作会依据已确认的{store.viewLabel}与角色特征，使用 {providerLabel} 创建{branchCountText}训练集。各分支独立继续、失败或停止。现有队列可能延后执行，之后修改本工作流不会改变已启动的训练集。</p>
    <button className="primary" type="button" disabled={store.actionLocked || !store.traitsReviewed || !store.completeViews || Boolean(invalid) || missingProvider}
      onClick={() => void store.launch()}><Layers size={15} aria-hidden="true" /> {launchButtonLabel}</button>
    {store.capabilities && missingProvider && <p className="alert">请配置 {missingProviders.map(provider => PROVIDER_LABELS[provider]).join('、')} 生图服务。</p>}
    {app.styleRuns.stopError && <p className="alert">{app.styleRuns.stopError}</p>}
    <div className="workflow-launches">{store.launches.map(launch => <article className="workflow-launch" key={launch.id}><h3>{time(launch.created_at)} · 保存版本 {launch.draft_version}</h3>
      <div className="workflow-providers">
        {launch.gpt_run_id !== null && <RunBranch app={app} label={CONTENT_LABELS.gpt} run={launch.gpt_run} id={launch.gpt_run_id} onReview={review} />}
        {launch.gemini_run_id != null && <RunBranch app={app} label={CONTENT_LABELS.gemini} run={launch.gemini_run ?? null} id={launch.gemini_run_id} onReview={review} />}
        {launch.novelai_run_id !== null && <RunBranch app={app} label={CONTENT_LABELS.novelai} run={launch.novelai_run} id={launch.novelai_run_id} onReview={review} />}
      </div>
    </article>)}</div>
    {store.launchesNext !== null && <button className="text-action" type="button" disabled={store.moreLoading} onClick={() => void store.loadMore('launches')}>加载更早的训练集</button>}
  </>
})

export const CharacterWorkflow = observer(({ app }: { app: AppStore }) => {
  const store: CharacterWorkflowStore = app.characterWorkflows
  const [newName, setNewName] = useState('')
  return <div className="workspace-split character-workflow-page" aria-label="角色 LoRA 训练集工作流">
      <aside className="workflow-sidebar" aria-label="已保存的角色工作流">
        <label className="field"><span>新工作流名称</span><input value={newName} maxLength={MAX_EXPERIMENT_NAME} placeholder="输入角色名称" onChange={event => setNewName(event.target.value)} /></label>
        <button className="primary" type="button" disabled={store.actionLocked || !newName.trim()} onClick={() => void store.create(newName.trim(), draftDefaults(store.capabilities?.gpt_image_model))}><Plus size={14} aria-hidden="true" /> 创建工作流</button>
        <div className="history-toolbar"><strong>已保存</strong><button className="icon-button" type="button" aria-label="刷新工作流列表" disabled={store.listLoading} onClick={() => void store.loadList(store.listOffset)}><RefreshCw size={15} aria-hidden="true" /></button></div>
        {store.listLoading && <p className="subtle" role="status">正在读取…</p>}
        {store.list.map(item => <button className={item.id === store.detail?.id ? 'workflow-list-item selected' : 'workflow-list-item'} key={item.id} type="button" disabled={store.acting || store.loading} aria-current={item.id === store.detail?.id ? 'true' : undefined}
          onClick={() => void store.select(item.id)}><strong>{item.name || '未命名角色'}</strong><span>{time(item.updated_at)}</span></button>)}
        {!store.list.length && !store.listLoading && <p className="subtle">创建第一个角色工作流，或刷新已保存列表。</p>}
        <div className="pager"><button className="text-action" type="button" disabled={store.listLoading || store.listOffset === 0} onClick={() => void store.loadList(Math.max(0, store.listOffset - 20))}>上一页</button><button className="text-action" type="button" disabled={store.listLoading || store.listNext === null} onClick={() => { if (store.listNext !== null) void store.loadList(store.listNext) }}>下一页</button></div>
      </aside><div className="workflow-main">
        {store.loading && <p className="subtle" role="status">正在恢复工作流…</p>}
        {store.error && <p className="alert" role="alert">{store.error}</p>}
        {store.pending && <div className="workflow-pending"><p>操作结果待确认，重新提交会核对并复用同一个操作。</p><button className="secondary" type="button" disabled={store.acting} onClick={() => void store.retryOperation()}>核对／重试同一操作</button></div>}
        {store.readError && <p className="alert" role="alert">状态读取未完成：{store.readError} <button type="button" className="text-action" onClick={() => void store.refresh()}>刷新状态</button></p>}
        {store.detail && store.draft ? <>
          <div className="workflow-draft-heading"><label className="field"><span>角色名称</span><input value={store.name} maxLength={MAX_EXPERIMENT_NAME} disabled={store.acting} onChange={event => store.rename(event.target.value)} /></label>
            <div role="status" aria-live="polite">{store.saving ? '正在保存…' : store.saveError ? '保存未确认' : store.dirty ? '等待保存…' : `已完整保存 · 版本 ${store.detail.version}`}</div>
            <button className="text-action" type="button" disabled={store.saving || store.acting || !store.dirty && !store.saveError} onClick={() => void store.retrySave()}>保存草稿</button>
            <button className="text-action" type="button" disabled={store.saving || store.acting} onClick={() => { if ((!store.dirty && !store.saveError) || window.confirm('重新载入服务器版本？未保存的本地修改会丢失。')) void store.reload() }}>重新载入</button>
            <button className="text-action" type="button" onClick={() => void store.refresh()}>刷新执行状态</button></div>
          {store.saveError && <p className="alert" role="alert">{store.saveError}</p>}
          <nav className="workflow-steps" aria-label="工作流步骤">{STEPS.map((label, index) => <button key={label} className={store.step === index ? 'active' : ''} type="button" aria-current={store.step === index ? 'step' : undefined} onClick={() => { store.step = index }}>{index + 1}. {label}</button>)}</nav>
          <fieldset className="workflow-step" disabled={store.acting || store.loading}><legend className="sr-only">{STEPS[store.step]}</legend>
            {store.step === 0 ? <PreparationStep key={store.detail.id} app={app} /> : store.step === 1 ? <TraitsStep key={store.detail.id} app={app} /> : <DatasetStep key={store.detail.id} app={app} />}
          </fieldset>
          <footer className="workflow-step-footer"><button type="button" className="secondary" disabled={store.step === 0} onClick={() => { store.step -= 1 }}>上一步</button><button type="button" className="primary" disabled={store.step === 2} onClick={() => { store.step += 1 }}>下一步</button></footer>
        </> : !store.loading && <div className="workflow-empty"><Sparkles size={28} aria-hidden="true" /><p>创建或打开一个角色，依次准备四视图、确认特征，再选择 GPT、Gemini、NovelAI 单用、双混或三引擎混用来创建训练集。已有三视图工作流可继续打开使用。</p></div>}
      </div>
  </div>
})
