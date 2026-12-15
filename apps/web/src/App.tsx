import { Suspense, useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import { observer } from 'mobx-react-lite'
import {
  ArrowLeft, ArrowRight, Check, ChevronDown, ChevronUp,
  FlaskConical, Image as ImageIcon, Languages, ListChecks, LogOut, RefreshCw, Search, Send, Settings2,
  Sparkles, Tags, WandSparkles, X,
} from 'lucide-react'
import type { GenerationDraft, GenerationStore } from './store'
import { AppStore, NATIVE_CHARACTER_MODELS, supportsNativeCharacters } from './store'
import { PromptSectionsEditor } from './PromptSections'
import { effectiveCharacterPrompt, promptTextTargetKey, type PromptTextTarget } from './prompt-sections'
import { SectionAssistantButton, SectionAssistantPopover, type AssistantOpening } from './SectionAssistant'
import { PromptEditor } from './PromptEditor'
import { StyleExperimentConfig, StyleExperimentProgress } from './StyleExperiment'
import {
  CharacterWorkflow, ComfyCharactersView, ComfyGalleryView, ComfyLorasView,
  ComfyScenePage, ComfyTrainingArchiveView, DatasetReviewRequests, DatasetRunConfig,
  GlossaryPage, LazyRecipeEditor, RecipeManagerPage,
} from './dataset-lazy'
import { GlossaryProvider } from './GlossaryQuickEdit'
import { RecipeQuickRoll } from './RecipeQuickRoll'
import { applySampleToStudioDraft, buildStudioRandomItem, type RolledGroupTags } from './recipe-adapter'
import type { PartitionGroup } from './recipe'
import { GenerationParameters } from './GenerationParameters'
import { SavedExperimentList, SavedResultViewer } from './SavedResults'
import { AccountBalance } from './AccountBalance'
import { ImageSaveButton, ImageSeedButton } from './ImageActions'
import { imageMirrored } from './result-images'
import { StylePresetBar } from './StylePresetBar'
import type { NovelAiStyleSettings } from './comfy-api'
import { isColabServer } from './comfy-server-memory'
import { mobileUi, setMobileTab, useIsMobile } from './mobile'
import { MobileNav } from './MobileNav'
import { TasksPage, activeTaskCount } from './TasksPage'
import { MorePage } from './MorePage'
import { NovelAiGallery } from './NovelAiGallery'
import { ColabGpuPill, ColabGpuPopover } from './ColabGpuControl'
import { ASSETS_SUBTABS, DATASET_SUBTABS, GALLERY_SUBTABS, WORKSPACE_SECTIONS } from './workspace-nav'

const MODEL_LABELS: Record<typeof NATIVE_CHARACTER_MODELS[number], string> = {
  'nai-diffusion-4-full': 'V4 Full', 'nai-diffusion-4-curated-preview': 'V4 Curated',
  'nai-diffusion-4-5-full': 'V4.5 Full', 'nai-diffusion-4-5-curated': 'V4.5 Curated',
  'nai-diffusion-5-full': 'V5 Full', 'nai-diffusion-5-curated': 'V5 Curated',
}
const clampNumber = (text: string, fallback: number, low: number, high: number) => {
  const value = Number(text)
  return Number.isFinite(value) && text.trim() !== '' ? Math.min(high, Math.max(low, value)) : fallback
}
function novelAiStyle(draft: GenerationDraft): NovelAiStyleSettings {
  return {
    kind: 'novelai', style_prompt: draft.style_prompt.slice(0, 3000), negative_prompt: draft.negative_prompt.slice(0, 3000),
    steps: Math.round(clampNumber(draft.steps, 28, 1, 50)), cfg_scale: clampNumber(draft.cfg_scale, 5, 0, 20),
    sampler: draft.sampler.trim() || 'k_euler_ancestral', quality: draft.quality,
  }
}
function applyNovelAiStyle(generation: GenerationStore, settings: NovelAiStyleSettings): void {
  generation.setField('style_prompt', settings.style_prompt)
  generation.setField('negative_prompt', settings.negative_prompt)
  generation.setField('steps', String(settings.steps))
  generation.setField('cfg_scale', String(settings.cfg_scale))
  generation.setField('sampler', settings.sampler)
  generation.setField('quality', settings.quality)
}
const SOURCE_URL = 'https://huggingface.co/spaces/SAkizuki/DanbooruSearch'
const RESOLUTION_PRESETS = [
  { id: 'small-portrait', tier: '小图', label: '竖图', width: '512', height: '768' },
  { id: 'small-square', tier: '小图', label: '方图', width: '640', height: '640' },
  { id: 'small-landscape', tier: '小图', label: '横图', width: '768', height: '512' },
  { id: 'portrait', tier: '标准', label: '竖图', width: '832', height: '1216' },
  { id: 'square', tier: '标准', label: '方图', width: '1024', height: '1024' },
  { id: 'landscape', tier: '标准', label: '横图', width: '1216', height: '832' },
  { id: 'large-portrait', tier: '大图', label: '竖图', width: '1024', height: '1536' },
  { id: 'large-square', tier: '大图', label: '方图', width: '1472', height: '1472' },
  { id: 'large-landscape', tier: '大图', label: '横图', width: '1536', height: '1024' },
] as const
const RESOLUTION_TIERS = ['小图', '标准', '大图'] as const
const SAMPLER_PRESETS = [
  { id: 'k_euler', label: 'Euler' },
  { id: 'k_euler_ancestral', label: 'Euler Ancestral' },
  { id: 'k_dpmpp_2s_ancestral', label: 'DPM++ 2S Ancestral' },
  { id: 'k_dpmpp_2m', label: 'DPM++ 2M' },
  { id: 'k_dpmpp_2m_sde', label: 'DPM++ 2M SDE' },
  { id: 'k_dpmpp_sde', label: 'DPM++ SDE' },
  { id: 'ddim_v3', label: 'DDIM' },
] as const
const PROMPT_TABS = [['positive', '正向'], ['negative', '负面']] as const
type PromptPanel = (typeof PROMPT_TABS)[number][0]

function Alert({ text }: { text: string }) {
  return text ? <p role="alert" className="alert">{text}</p> : null
}

const Login = observer(({ store }: { store: AppStore }) => {
  const tokenRef = useRef<HTMLInputElement>(null)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const token = tokenRef.current?.value.trim() ?? ''
    if (tokenRef.current) tokenRef.current.value = ''
    if (token) void store.auth.login(token)
  }

  return <main className="login-shell">
    <div className="login-brand"><ImageIcon size={24} aria-hidden="true" /> workspace</div>
    <form className="login-form" onSubmit={submit}>
      <h1>进入工作台</h1>
      <input type="text" name="username" value="workspace" autoComplete="username" readOnly hidden aria-hidden="true" tabIndex={-1} />
      <label htmlFor="access-token">访问令牌</label>
      <input id="access-token" ref={tokenRef} type="password" required autoComplete="current-password" spellCheck={false} autoCapitalize="off" />
      <Alert text={store.auth.error} />
      <button className="primary" type="submit" disabled={store.auth.status === 'loading'}>
        <LogOut className="login-icon" size={17} aria-hidden="true" />
        {store.auth.status === 'loading' ? '正在验证...' : '进入工作台'}
      </button>
    </form>
  </main>
})

function NumericField({ label, name, value, onChange, min, max, step = 1, placeholder }: {
  label: string
  name: keyof GenerationDraft
  value: string
  onChange: (name: keyof GenerationDraft, value: string) => void
  min: number
  max: number
  step?: number | 'any'
  placeholder?: string
}) {
  return <label className="field">
    <span>{label}</span>
    <input type="number" inputMode="decimal" value={value} min={min} max={max} step={step}
      placeholder={placeholder} onChange={event => onChange(name, event.target.value)} />
  </label>
}

const Editor = observer(({ store, active }: { store: AppStore; active: boolean }) => {
  const [panel, setPanel] = useState<PromptPanel>('positive')
  const [experimentOpen, setExperimentOpen] = useState(false)
  const [recipeModal, setRecipeModal] = useState<{ open: boolean; initialId?: string; includeGroups?: PartitionGroup[] }>({ open: false })
  const rolledGroupsRef = useRef<RolledGroupTags | undefined>(undefined)
  const [recipeRefresh, setRecipeRefresh] = useState(0)
  const [assistant, setAssistant] = useState<AssistantOpening | null>(null)
  const assistantSequence = useRef(0)
  const generation = store.generation
  const draft = generation.draft
  const assistantValid = assistant !== null && active && assistant.revision === generation.assistantDraftRevision
    && generation.promptTextAt(assistant.target) !== undefined && (assistant.target.scope === 'negative' ? panel === 'negative' : panel === 'positive')
  useEffect(() => { if (assistant && !assistantValid) setAssistant(null) }, [assistant, assistantValid])

  function openAssistant(target: PromptTextTarget, label: string, opener: HTMLButtonElement) {
    if (assistantValid && assistant && promptTextTargetKey(assistant.target) === promptTextTargetKey(target)) { setAssistant(null); return }
    const text = generation.promptTextAt(target)
    if (text === undefined) return
    setAssistant({ id: ++assistantSequence.current, target, label, text, revision: generation.assistantDraftRevision, opener })
  }

  function changePanel(next: PromptPanel) {
    setAssistant(null)
    setPanel(next)
  }

  function onPromptTabKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const current = PROMPT_TABS.findIndex(([name]) => name === panel)
    const next = event.key === 'ArrowDown' ? (current + 1) % PROMPT_TABS.length
      : event.key === 'ArrowUp' ? (current + PROMPT_TABS.length - 1) % PROMPT_TABS.length
        : event.key === 'Home' ? 0 : event.key === 'End' ? PROMPT_TABS.length - 1 : null
    if (next === null) return
    event.preventDefault()
    changePanel(PROMPT_TABS[next][0])
    event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus()
  }

  const studioLocked = generation.operationLocked || generation.busy || generation.activeId !== null || generation.submitUncertain
  return <div className="editor">
    <RecipeQuickRoll
      api={store.api}
      target="novelai"
      defaultKeepIdentity={draft.character_prompts.some(c => Boolean(c.sections.character.text.trim()))}
      canUndo={generation.lastRecipeUndoDraft !== null}
      disabled={studioLocked}
      refreshToken={recipeRefresh}
      onRollResult={(item, recipe, opts) => {
        const patch = applySampleToStudioDraft(item, recipe, draft, {
          includeGroups: opts.includeGroups,
          structuredSections: true,
          applyStyleEdits: true,
          applyNegativeEdits: true,
          autoShape: opts.autoShape,
          targetCharacterIndex: 0,
          previousRolledByGroup: rolledGroupsRef.current,
        })
        rolledGroupsRef.current = patch.rolledByGroup
        generation.applyRandomDraft(patch)
      }}
      onUndo={() => { rolledGroupsRef.current = undefined; generation.undoRandomDraft() }}
      onOpenEditor={(selectedId, includeGroups) => setRecipeModal({ open: true, initialId: selectedId, includeGroups })}
    />
    <div className="prompt-composer">
      <div className="prompt-tabs" role="tablist" aria-label="提示词类型" aria-orientation="vertical" onKeyDown={onPromptTabKeyDown}>
        {PROMPT_TABS.map(([name, label]) => <button key={name} id={`prompt-tab-${name}`} type="button" role="tab"
          aria-selected={panel === name} aria-controls={`prompt-panel-${name}`} tabIndex={panel === name ? 0 : -1}
          className={panel === name ? 'prompt-tab active' : 'prompt-tab'} onClick={() => changePanel(name)}>{label}</button>)}
      </div>
      <div className="prompt-panel prompt-stack" id="prompt-panel-positive" role="tabpanel" aria-labelledby="prompt-tab-positive" hidden={panel !== 'positive'}>
        <div className="field prompt-field">
          <div className="style-prompt-heading">
            <label htmlFor="style-prompt">画风</label>
            <div className="prompt-heading-actions">
              <SectionAssistantButton target={{ scope: 'style' }} label="画风" activeTarget={assistantValid ? assistant?.target ?? null : null} onOpen={openAssistant} />
              <button className={experimentOpen ? 'text-action active' : 'text-action'} type="button" aria-expanded={experimentOpen} aria-controls="style-experiment-config"
                onClick={() => setExperimentOpen(!experimentOpen)}><FlaskConical size={14} aria-hidden="true" /> 画风实验</button>
            </div>
          </div>
          <PromptEditor id="style-prompt" label="画风" value={draft.style_prompt} rows={2} placeholder="画风、媒介与画质标签"
            onFocus={() => generation.setPositiveTagTarget('style_prompt')}
            onChange={value => generation.setField('style_prompt', value)} />
          <StylePresetBar<NovelAiStyleSettings> client={store.comfy.client} target="novelai" model={draft.model}
            capture={() => novelAiStyle(draft)} apply={settings => applyNovelAiStyle(generation, settings)} />
          <StyleExperimentConfig generation={generation} hidden={!experimentOpen} />
        </div>
        <PromptSectionsEditor store={store} assistantTarget={assistantValid ? assistant?.target ?? null : null} onAssistant={openAssistant} />
      </div>
      <div className="prompt-panel" id="prompt-panel-negative" role="tabpanel" aria-labelledby="prompt-tab-negative" hidden={panel !== 'negative'}>
        <div className="field prompt-field">
          <div className="style-prompt-heading">
            <label htmlFor="negative-prompt">负面提示词</label>
            <SectionAssistantButton target={{ scope: 'negative' }} label="负面提示词" activeTarget={assistantValid ? assistant?.target ?? null : null} onOpen={openAssistant} />
          </div>
          <PromptEditor id="negative-prompt" label="负面提示词" value={draft.negative_prompt} rows={8} placeholder="排除的内容，应用于整张图像"
            onChange={value => generation.setField('negative_prompt', value)} />
        </div>
      </div>
    </div>
    <p className="prompt-hint prompt-weight-compatibility">数字权重适用于 V4 及更新模型。</p>
    {assistantValid && assistant && <SectionAssistantPopover key={assistant.id} api={store.api} generation={generation} opening={assistant} onClose={() => setAssistant(null)} />}
    {recipeModal.open && <Suspense fallback={null}>
      <LazyRecipeEditor
        api={store.api}
        open={recipeModal.open}
        initialRecipeId={recipeModal.initialId}
        initialIncludeGroups={recipeModal.includeGroups}
        onClose={() => setRecipeModal(prev => ({ ...prev, open: false }))}
        onRecipesChanged={() => setRecipeRefresh(v => v + 1)}
        consumer={{
          kind: 'novelai-studio',
          draft,
          busy: studioLocked,
          onApplySingle: (item, recipe, opts) => {
            const patch = applySampleToStudioDraft(item, recipe, draft, { ...opts, previousRolledByGroup: rolledGroupsRef.current })
            rolledGroupsRef.current = patch.rolledByGroup
            generation.applyRandomDraft(patch)
          },
          onSubmitBatch: async (items, recipe, opts, meta) => {
            const studioItems = items.map(item => buildStudioRandomItem(item, recipe, draft, opts, meta.recipeRef))
            return generation.startStudioRandomRun(studioItems, { name: meta.name, recipeSnapshots: [meta.snapshot] })
          },
        }}
      />
    </Suspense>}
  </div>
})

const GenerateControls = observer(({ store, onOpenSettings }: { store: AppStore; onOpenSettings: () => void }) => {
  const generation = store.generation
  const draft = generation.draft
  const active = generation.operationLocked || generation.experimentRunning || generation.busy || generation.activeId !== null || generation.submitUncertain
  return <div className="submit-row">
    <button className="settings-link" type="button" onClick={onOpenSettings} title="打开生成设置">
      <Settings2 size={16} aria-hidden="true" />
      <span>{draft.model || '选择模型'} · {draft.width}×{draft.height} · {draft.steps} 步</span>
    </button>
    <button className="primary generate-button" type="submit" form="generation-form" disabled={active}>
      <WandSparkles size={17} aria-hidden="true" />{generation.runs.creating ? '正在创建实验...' : generation.runs.pendingId ? '实验待核对'
        : !generation.runs.initialized ? '待连接实验状态' : generation.experimentRunning ? '实验/训练集进行中'
          : generation.activeId ? '正在生成...' : generation.submitUncertain ? '待核对历史' : generation.busy ? '正在提交...' : '生成图像'}
    </button>
  </div>
})

function SidePanel({ id, title, hidden, onClose, children }: {
  id: string
  title: string
  hidden: boolean
  onClose: () => void
  children: ReactNode
}) {
  return <aside className="settings-panel" id={id} aria-label={title} hidden={hidden}>
    <div className="settings-header"><h2>{title}</h2>
      <button className="icon-button" type="button" title={`关闭${title}`} aria-label={`关闭${title}`} onClick={onClose}><X size={18} aria-hidden="true" /></button>
    </div>
    <div className="settings-scroll">{children}</div>
  </aside>
}

const SettingsPanel = observer(({ store, hidden, onClose }: { store: AppStore; hidden: boolean; onClose: () => void }) => {
  const [manualSampler, setManualSampler] = useState(false)
  const [manualModel, setManualModel] = useState(false)
  const generation = store.generation
  const draft = generation.draft
  const showManualModel = manualModel || (draft.model !== '' && !(NATIVE_CHARACTER_MODELS as readonly string[]).includes(draft.model))
  const setNumeric = (name: keyof GenerationDraft, value: string) => generation.setField(name, value)
  const selectedResolution = RESOLUTION_PRESETS.find(preset => preset.width === draft.width && preset.height === draft.height)
  const selectedSampler = SAMPLER_PRESETS.find(preset => preset.id === draft.sampler)
  const showManualSampler = manualSampler || (draft.sampler !== '' && !selectedSampler)

  return <SidePanel id="generation-settings" title="生成设置" hidden={hidden} onClose={onClose}>
    <section className="settings-section" aria-labelledby="model-settings-title">
      <h3 id="model-settings-title">模型与采样</h3>
      <label className="field"><span>模型 <span className="required">*</span></span>
        <select value={showManualModel ? 'manual' : draft.model} onChange={event => {
          const value = event.target.value
          setManualModel(value === 'manual')
          if (value !== 'manual') generation.setField('model', value)
        }}>
          <option value="" disabled>请选择模型</option>
          {NATIVE_CHARACTER_MODELS.map(model => <option key={model} value={model}>{MODEL_LABELS[model]} · {model}</option>)}
          <option value="manual">手动输入 ID</option>
        </select></label>
      {showManualModel && <label className="field"><span>手动模型 ID <span className="required">*</span></span>
        <input value={draft.model} maxLength={80} autoComplete="off" placeholder="输入模型 ID"
          onChange={event => { setManualModel(true); generation.setField('model', event.target.value) }} /></label>}
      <p className="prompt-hint">独立人物支持列表中的 V4 / V4.5 / V5 模型。</p>
      {draft.character_prompts.some(character => effectiveCharacterPrompt(character).trim()) && draft.model.trim() && !supportsNativeCharacters(draft.model)
        && <p className="model-hint" role="status">当前模型不支持独立人物，请选择列表中的模型。</p>}
      <label className="field"><span>采样器 <span className="required">*</span></span>
        <select value={showManualSampler ? 'manual' : draft.sampler} onChange={event => {
          const value = event.target.value
          setManualSampler(value === 'manual')
          if (value !== 'manual') generation.setField('sampler', value)
        }}>
          <option value="" disabled>请选择采样器</option>
          {SAMPLER_PRESETS.map(preset => <option key={preset.id} value={preset.id}>{preset.label} · {preset.id}</option>)}
          <option value="manual">手动输入 ID</option>
        </select></label>
      {showManualSampler && <label className="field"><span>手动采样器 ID <span className="required">*</span></span>
        <input value={draft.sampler} maxLength={80} autoComplete="off" placeholder="输入采样器 ID"
          onChange={event => { setManualSampler(true); generation.setField('sampler', event.target.value) }} /></label>}
    </section>
    <section className="settings-section" aria-labelledby="canvas-settings-title">
      <h3 id="canvas-settings-title">画布</h3>
      <label className="field"><span>图像尺寸</span>
        <select value={selectedResolution?.id ?? 'history'} onChange={event => {
          const preset = RESOLUTION_PRESETS.find(option => option.id === event.target.value)
          if (preset) generation.setResolution(preset.width, preset.height)
        }}>
          {!selectedResolution && <option value="history" disabled>历史尺寸 · {draft.width}×{draft.height}</option>}
          {RESOLUTION_TIERS.map(tier => <optgroup key={tier} label={tier}>
            {RESOLUTION_PRESETS.filter(preset => preset.tier === tier).map(preset =>
              <option key={preset.id} value={preset.id}>{preset.label} · {preset.width}×{preset.height}</option>)}
          </optgroup>)}
        </select>
      </label>
    </section>
    <section className="settings-section" aria-labelledby="sampling-settings-title">
      <h3 id="sampling-settings-title">采样</h3>
      <div className="settings-grid">
        <NumericField label="步数" name="steps" value={draft.steps} min={1} max={50} onChange={setNumeric} />
        <NumericField label="CFG 系数" name="cfg_scale" value={draft.cfg_scale} min={0} max={20} step="any" onChange={setNumeric} />
        <div className="field seed-field"><label htmlFor="generation-seed">种子</label>
          <div className="seed-input-row"><input id="generation-seed" type="number" inputMode="decimal" value={draft.seed}
            min={1} max={4294967295} step={1} placeholder="随机" onChange={event => generation.setField('seed', event.target.value)} />
            <button className="icon-button" type="button" title="清空种子，使用随机种子" aria-label="清空种子，使用随机种子"
              disabled={!draft.seed} onClick={() => generation.setField('seed', '')}><X size={16} aria-hidden="true" /></button>
          </div>
        </div>
        <NumericField label="张数" name="sample_count" value={draft.sample_count} min={1} max={8} onChange={setNumeric} />
      </div>
      <label className="quality-toggle"><input type="checkbox" checked={draft.quality}
        onChange={event => generation.setField('quality', event.target.checked)} /><span>高质量预设</span></label>
    </section>
  </SidePanel>
})

function statusText(status: string): string {
  return { queued: '排队中', running: '生成中', succeeded: '已完成', failed: '失败' }[status] ?? status
}

const Result = observer(({ store, hidden }: { store: AppStore; hidden: boolean }) => {
  const generation = store.generation
  const job = generation.job
  const images = generation.images
  const jobId = job?.id ?? null
  const [selection, setSelection] = useState<{ jobId: string | null; index: number | null }>({ jobId: null, index: null })
  const selectedPosition = selection.jobId === jobId ? images.findIndex(image => image.index === selection.index) : -1
  const position = selectedPosition >= 0 ? selectedPosition : 0
  const image = images[position]
  const mirrored = image !== undefined && job !== null && imageMirrored(job, image.index)
  const viewerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    setSelection(current => current.jobId === jobId && images.some(image => image.index === current.index)
      ? current : { jobId, index: images[0]?.index ?? null })
  }, [jobId, images])

  function select(nextPos: number) {
    const next = images[nextPos]
    if (!next || !job) return
    setSelection({ jobId: job.id, index: next.index })
    viewerRef.current?.focus({ preventScroll: true })
  }

  const placeholder = generation.busy ? '正在提交生成任务...'
    : generation.activeId || generation.checking ? '正在生成，请稍候...'
      : generation.experimentRunning ? '实验或训练集正在服务器运行，可在右上角「任务中心」查看进度。'
        : job?.status === 'failed' ? '本次生成失败，参数仍可查看。'
          : job?.status === 'succeeded' ? '图片已过期或暂不可用，参数仍可在「图库」中查看。'
            : '在下方填写提示词，开始创作。'

  return <section className="canvas-view result-section" aria-labelledby="result-title" hidden={hidden}>
    <div className="canvas-toolbar">
      <div className="canvas-title"><ImageIcon size={16} aria-hidden="true" /><h2 id="result-title" tabIndex={-1}>本次生成</h2>
        {job && <span className={`status status-${job.status}`} role="status">{statusText(job.status)}</span>}
        {generation.activeId && !job && <span className="status status-queued">已提交</span>}
      </div>
      {job && !generation.experimentRunning && !generation.operationLocked && job.status !== 'queued' && job.status !== 'running' && <button type="button" className="icon-button" title="关闭结果" aria-label="关闭结果"
        onClick={() => { generation.clearResult(); document.getElementById('result-title')?.focus({ preventScroll: true }) }}><Check size={18} /></button>}
    </div>
    <figure className="canvas-figure">
      <div className="experiment-image-viewer current-image-viewer" role="group" aria-label="本次生成图片切换"
        tabIndex={0} ref={viewerRef} onKeyDown={event => {
          if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
          if (event.target instanceof HTMLElement && event.target.closest('input, textarea, select, [contenteditable="true"]')) return
          if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
          event.preventDefault()
          select(position + (event.key === 'ArrowLeft' ? -1 : 1))
        }}>
        <button className="icon-button experiment-image-arrow" type="button" title="上一张生成图片" aria-label="上一张生成图片"
          disabled={!image || position === 0} onClick={() => select(position - 1)}><ArrowLeft size={22} aria-hidden="true" /></button>
        <div className="experiment-image-frame" aria-busy={generation.busy || generation.checking || generation.activeId !== null}>
          {image && job ? <><img key={image.url} src={image.url} alt={`本次生成图像 ${image.index + 1}`} className={mirrored ? 'image-mirrored' : undefined} />
            <ImageSeedButton seed={job.effective_seed} onUseSeed={seed => generation.setField('seed', String(seed))} /></>
            : <div className="canvas-placeholder" role="status">
              {generation.experimentRunning ? <FlaskConical size={32} aria-hidden="true" /> : <ImageIcon size={32} aria-hidden="true" />}
              <p>{placeholder}</p>
              {(generation.activeId || generation.busy) && <span className="progress-track" aria-label="正在生成"><span /></span>}
            </div>}
        </div>
        <button className="icon-button experiment-image-arrow" type="button" title="下一张生成图片" aria-label="下一张生成图片"
          disabled={!image || position + 1 >= images.length} onClick={() => select(position + 1)}><ArrowRight size={22} aria-hidden="true" /></button>
      </div>
      <figcaption className="canvas-caption">
        <span aria-live="polite" aria-atomic="true">{image && job ? `图像 ${image.index + 1} / ${job.image_count}`
          : job ? `实际种子 ${job.effective_seed}` : '图像画布'}</span>
        <div className="action-row">
          {image && job && !hidden && <button className="secondary" type="button" title="在场景重绘页用角色 LoRA + 画风重绘这张图"
            onClick={() => void store.comfy.repaintFrom(job, image.index)}>送去角色重绘</button>}
          {image && job && !hidden && <ImageSaveButton key={image.url} url={image.url} filename={image.filename} mirrored={mirrored}
            isCurrent={() => store.auth.status === 'ready' && !store.auth.loggingOut && store.savedResults.selection === null
              && generation.job?.id === job.id && imageMirrored(generation.job, image.index) === mirrored
              && generation.images.some(candidate => candidate.url === image.url)} />}
        </div>
      </figcaption>
    </figure>
    {(job || generation.activeId) && <div className="canvas-metadata">
      {images.length > 1 && <div className="image-selection-strip" role="group" aria-label="选择本次生成图片">
        {images.map(candidate => <button type="button" key={candidate.index} aria-pressed={image?.index === candidate.index}
          aria-label={`查看图像 ${candidate.index + 1}`} className={image?.index === candidate.index ? 'selected' : ''}
          onClick={() => setSelection({ jobId, index: candidate.index })}><img src={candidate.url} alt="" className={job && imageMirrored(job, candidate.index) ? 'image-mirrored' : undefined} /><span>{candidate.index + 1}</span></button>)}
      </div>}
      {generation.activeId && !job && <p className="prompt-hint">任务 ID：{generation.activeId}</p>}
      <Alert text={generation.imageError} />
      {(generation.error || generation.imageError) && <button className="text-action" type="button" disabled={generation.checking}
        onClick={() => void generation.refresh()}><RefreshCw size={14} aria-hidden="true" /> 检查状态</button>}
      {job && <details className="result-parameters"><summary>本次生成参数{job.status === 'succeeded' ? ` · ${job.image_count} 张` : ''}</summary>
        <GenerationParameters job={job} />
        {job.result_expires_at !== null && <p>图片私有保存至 {new Date(job.result_expires_at * 1000).toLocaleString()}；刷新后可在「图库」重新查看。</p>}
      </details>}
    </div>}
  </section>
})

const TagSearch = observer(({ store }: { store: AppStore }) => {
  const tags = store.tags
  const generation = store.generation
  const positiveTargetLabel = generation.positiveTagTargets.find(target => target.value === generation.positiveTagTarget)?.label ?? '公共 · 场景'
  return <div className="tool-content">
    <form className="search-form" onSubmit={event => { event.preventDefault(); void tags.search() }}>
      <label className="sr-only" htmlFor="tag-query">搜索中文或英文标签</label>
      <input id="tag-query" value={tags.query} maxLength={100} placeholder="搜索中文或英文标签"
        onChange={event => tags.setQuery(event.target.value)} />
      <button className="primary icon-button" type="submit" title="搜索标签" aria-label="搜索标签"
        disabled={tags.loading || tags.retrySeconds > 0}><Search size={18} /></button>
    </form>
    <label className="field tag-target"><span>正向标签加入</span>
      <select value={generation.positiveTagTarget} onChange={event => generation.setPositiveTagTarget(event.target.value)}>
        {generation.positiveTagTargets.map(target => <option key={target.value} value={target.value}>{target.label}</option>)}
      </select>
    </label>
    <div className="source-line">来源：<a href={SOURCE_URL} target="_blank" rel="noopener noreferrer">DanbooruSearch</a></div>
    <Alert text={tags.error} />
    {tags.retrySeconds > 0 && <p className="subtle" role="status">{tags.retrySeconds} 秒后可重试</p>}
    {tags.loading && <p className="subtle" role="status">正在搜索...</p>}
    {tags.searched && tags.results.length === 0 && <p className="subtle">没有匹配的标签</p>}
    <div className="tag-results">{tags.results.map((candidate, index) => <article className="tag-item" key={`${candidate.tag}-${index}`}>
      <div className="tag-head"><strong>{candidate.tag}</strong>{candidate.is_nsfw === true && <span className="nsfw">NSFW</span>}</div>
      {candidate.cn_name && <div className="tag-cn">{candidate.cn_name}</div>}
      {(candidate.category || candidate.count != null || candidate.score != null) && <div className="tag-meta">
        {candidate.category && <span>{candidate.category}</span>}
        {candidate.count != null && <span>{candidate.count.toLocaleString()} 次使用</span>}
        {candidate.score != null && <span>评分 {candidate.score.toFixed(2)}</span>}
      </div>}
      {candidate.summary && <p className="tag-summary">{candidate.summary}</p>}
      <div className="tag-actions">
        <button type="button" className="text-action" title={`将 ${candidate.tag} 加入${positiveTargetLabel}`} aria-label={`将 ${candidate.tag} 加入${positiveTargetLabel}`}
          onClick={() => generation.insertTag(candidate.tag, 'positive')}>+ {positiveTargetLabel}</button>
        <button type="button" className="text-action" title={`将 ${candidate.tag} 加入负面提示词`} aria-label={`将 ${candidate.tag} 加入负面提示词`}
          onClick={() => generation.insertTag(candidate.tag, 'negative')}>+ 负面</button>
      </div>
    </article>)}</div>
  </div>
})

const Advice = observer(({ store }: { store: AppStore }) => {
  const advice = store.advice
  return <div className="tool-content">
    <p className="subtle">为 NovelAI 编写和优化提示词，优先使用兼容 Danbooru 的英文标签，也可咨询生成参数。</p>
    <form onSubmit={event => { event.preventDefault(); void advice.submit() }}>
      <label className="field" htmlFor="advice-input"><span>咨询内容</span>
        <textarea id="advice-input" value={advice.input} maxLength={4000} rows={6}
          placeholder="描述想要的 NovelAI 画面、要优化的标签或生成参数问题" onChange={event => advice.setInput(event.target.value)} /></label>
      <div className="tool-submit"><button className="primary" type="submit" disabled={advice.loading}><Send size={16} />{advice.loading ? '正在等待...' : '获取建议'}</button></div>
    </form>
    <Alert text={advice.error} />
    {advice.output && <div className="advice-output" aria-label="建议结果"><h3>建议</h3><p>{advice.output}</p></div>}
  </div>
})

const STUDIO_PANELS = [
  { name: 'settings', id: 'generation-settings', Icon: Settings2, label: '生成设置' },
  { name: 'tags', id: 'workspace-tags', Icon: Tags, label: '提示词查询' },
  { name: 'advice', id: 'workspace-advice', Icon: Sparkles, label: 'AI 建议' },
] as const
type StudioPanel = (typeof STUDIO_PANELS)[number]['name']

function PageHeader<T extends string>({ tabs, active, onSelect, ariaLabel, right }: {
  tabs: readonly { id: T; label: string }[]
  active: T
  onSelect: (id: T) => void
  ariaLabel: string
  right?: ReactNode
}) {
  return <div className="page-header">
    <nav className="nav-tabs" aria-label={ariaLabel}>
      {tabs.map(tab => <button key={tab.id} type="button" className={active === tab.id ? 'active' : ''}
        aria-current={active === tab.id ? 'page' : undefined} onClick={() => onSelect(tab.id)}>
        {tab.label}
      </button>)}
    </nav>
    {right && <div className="page-header-actions">{right}</div>}
  </div>
}

const PageLoading = ({ label }: { label: string }) => (
  <div className="workspace-empty" role="status"><p className="subtle">{label}</p></div>
)

const Workspace = observer(({ store }: { store: AppStore }) => {
  const [promptsOpen, setPromptsOpen] = useState(true)
  const [focusTarget, setFocusTarget] = useState<'prompts' | 'canvas' | null>(null)
  const [styleBatchLoaded, setStyleBatchLoaded] = useState(false)
  const [confirmLogout, setConfirmLogout] = useState(false)
  const promptBodyRef = useRef<HTMLDivElement>(null)
  const promptToggleRef = useRef<HTMLButtonElement>(null)
  const [activePanel, setActivePanel] = useState<StudioPanel | null>(() =>
    typeof window !== 'undefined' && window.matchMedia('(min-width: 901px)').matches ? 'settings' : null)

  useEffect(() => { void store.enterWorkspace() }, [store])
  const mobile = useIsMobile()
  const mobileTab = mobileUi.tab
  const nav = store.nav
  const showingMobileOverlay = mobile && (mobileTab === 'tasks' || mobileTab === 'more')
  const showingStudio = !showingMobileOverlay && nav.section === 'studio'
  const showGpu = nav.gpuOpen || Boolean(store.comfy.connectConfirm)

  useEffect(() => {
    if (nav.section === 'datasets' && nav.datasetTab === 'style-batch') setStyleBatchLoaded(true)
  }, [nav.section, nav.datasetTab])

  useEffect(() => {
    if (!confirmLogout) return
    const timer = window.setTimeout(() => setConfirmLogout(false), 5000)
    return () => window.clearTimeout(timer)
  }, [confirmLogout])

  // Keep Colab status synced only while Colab UI is visible or active Colab server is in use.
  const activeServer = store.comfy.activeServer
  const watchColab = showGpu || nav.section === 'scene' || (Boolean(activeServer) && isColabServer(activeServer!))
  useEffect(() => {
    if (!watchColab) return
    void store.comfy.colab.open()
    return store.comfy.colab.close
  }, [store.comfy.colab, watchColab])

  useEffect(() => {
    if (!mobile) return
    if (mobileTab === 'tasks' || mobileTab === 'more') setActivePanel(null)
  }, [mobile, mobileTab])

  useEffect(() => {
    if (focusTarget === null || !showingStudio || (focusTarget === 'prompts' && (activePanel !== null || !promptsOpen))) return
    if (focusTarget === 'prompts') {
      const body = promptBodyRef.current
      if (body) body.scrollTop = 0
      const activeTab = body?.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]')
      const target = activeTab ?? promptToggleRef.current
      target?.focus({ preventScroll: true })
    } else document.getElementById('result-title')?.focus({ preventScroll: true })
    setFocusTarget(null)
  }, [focusTarget, activePanel, promptsOpen, showingStudio])

  function closePanel() {
    if (activePanel === null) return
    document.getElementById(`panel-toggle-${activePanel}`)?.focus()
    setActivePanel(null)
  }

  function openPanel(name: StudioPanel) {
    const previous = STUDIO_PANELS.find(panel => panel.name === activePanel)
    if (previous && previous.name !== name && document.getElementById(previous.id)?.contains(document.activeElement)) {
      document.getElementById(`panel-toggle-${name}`)?.focus()
    }
    setActivePanel(name)
  }

  function togglePrompts() {
    if (promptsOpen && (promptBodyRef.current?.contains(document.activeElement)
      || document.getElementById('section-assistant-popover')?.contains(document.activeElement)
      || document.getElementById('glossary-quick-edit')?.contains(document.activeElement))) promptToggleRef.current?.focus({ preventScroll: true })
    setPromptsOpen(!promptsOpen)
  }

  function closePrompts() {
    if (promptBodyRef.current?.contains(document.activeElement)
      || document.getElementById('section-assistant-popover')?.contains(document.activeElement)
      || document.getElementById('glossary-quick-edit')?.contains(document.activeElement)) promptToggleRef.current?.focus({ preventScroll: true })
    setFocusTarget(null)
    setPromptsOpen(false)
  }

  function openPrompts() {
    setActivePanel(null)
    setPromptsOpen(true)
    setFocusTarget('prompts')
  }

  function closeSavedResult() {
    store.savedResults.close()
    if (showingStudio) setFocusTarget('canvas')
  }

  function reuseToStudio() {
    store.savedResults.close()
    if (mobile) setMobileTab('create')
    store.navigate({ section: 'studio' })
    openPrompts()
  }

  function resumeToStudio() {
    store.savedResults.close()
    if (mobile) setMobileTab('create')
    store.navigate({ section: 'studio' })
    setActivePanel(null)
    setFocusTarget('canvas')
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const generation = store.generation
    if (generation.operationLocked || generation.experimentRunning || generation.busy || generation.activeId !== null || generation.submitUncertain) return
    if (mobile) document.querySelector('.main-column')?.scrollTo({ top: 0, behavior: 'smooth' })
    else closePrompts()
    store.savedResults.close()
    void generation.submit()
  }

  function toggleGpu() {
    const nextOpen = !nav.gpuOpen
    nav.toggleGpu()
    if (nextOpen) void store.comfy.ensureOpen()
  }

  function openGpu() {
    void store.comfy.ensureOpen()
    nav.openGpu()
  }

  function refreshDatasets() {
    if (nav.datasetTab === 'workflow') { void store.characterWorkflows.loadList(store.characterWorkflows.listOffset); if (store.characterWorkflows.detail) void store.characterWorkflows.refresh() }
    else if (nav.datasetTab === 'saved') { void store.savedResults.loadExperiments(); void store.savedResults.loadCollections() }
  }

  function refreshGallery() {
    if (nav.galleryTab === 'novelai') void store.history.load(store.history.offset)
    else void store.comfy.loadRuns(0)
  }

  function refreshAssets() {
    if (nav.assetsTab === 'training-archive') void store.comfy.loadTrainings()
    else if (nav.assetsTab === 'glossary') void store.glossary.ensureLoaded(true)
    else void store.comfy.refreshAll()
  }

  const activePanelLabel = STUDIO_PANELS.find(panel => panel.name === activePanel)?.label
  const tasksCount = activeTaskCount(store)

  const showGlossaryToggle = !mobile && (showingStudio || nav.section === 'scene' || (nav.section === 'datasets' && nav.datasetTab === 'style-batch'))

  return <GlossaryProvider store={store.glossary} api={store.api}
    onOpenManager={() => { if (mobile) setMobileTab('create'); store.savedResults.close(); store.navigate({ section: 'assets', assetsTab: 'glossary' }) }}>
  <div className={mobile ? 'app-shell is-mobile' : 'app-shell'} onKeyDown={event => {
    if (event.key === 'Escape' && !event.defaultPrevented) {
      if (confirmLogout) { event.preventDefault(); setConfirmLogout(false); return }
      if (nav.gpuOpen || nav.tasksOpen) { event.preventDefault(); nav.closePopovers(); return }
      if (showingStudio && activePanel !== null) { event.preventDefault(); closePanel() }
    }
  }}>
    <header className="app-header">
      <div className="header-left">
        <button type="button" className="brand" onClick={() => { if (mobile) setMobileTab('create'); store.navigate({ section: 'studio' }) }}>
          <ImageIcon size={20} aria-hidden="true" />
          <span>workspace</span>
        </button>
        {!mobile && <nav className="top-nav" aria-label="主工作区导航">
          {WORKSPACE_SECTIONS.map(item => {
            const isActive = nav.section === item.id
            const badge = item.id === 'scene' ? store.comfy.activeRuns.length : 0
            return <button key={item.id} type="button" className={isActive ? 'top-nav-item active' : 'top-nav-item'}
              aria-current={isActive ? 'page' : undefined}
              onClick={() => { store.savedResults.close(); store.navigate({ section: item.id }) }}>
              <span>{item.label}</span>
              {badge > 0 && <b className="nav-badge">{badge}</b>}
            </button>
          })}
        </nav>}
      </div>

      <div className="header-actions">
        {showGlossaryToggle && <button type="button" className={store.glossary.showInline ? 'header-btn active' : 'header-btn'}
          aria-pressed={store.glossary.showInline} onClick={store.glossary.toggleShowInline}
          title={store.glossary.showInline ? '关闭标签卡片内联中文翻译' : '开启标签卡片内联中文翻译'}>
          <Languages size={15} aria-hidden="true" />
          <span>译文</span>
        </button>}
        {!mobile && <button type="button" className={nav.tasksOpen ? 'header-btn active' : 'header-btn'}
          aria-expanded={nav.tasksOpen} onClick={nav.toggleTasks} title="查看进行中的生成、批跑与重绘任务">
          <ListChecks size={15} aria-hidden="true" />
          <span>任务</span>
          {tasksCount > 0 && <b className="nav-badge">{tasksCount}</b>}
        </button>}
        <ColabGpuPill store={store.comfy} open={showGpu} onToggle={toggleGpu} />
        <AccountBalance store={store.balance} />
        {!mobile && (confirmLogout
          ? <span className="logout-confirm" role="group" aria-label="确认退出登录">
              <button className="header-btn danger" type="button" disabled={store.auth.loggingOut}
                onClick={() => { setConfirmLogout(false); void store.auth.logout() }}>确认退出</button>
              <button className="icon-button" type="button" title="取消退出" aria-label="取消退出"
                onClick={() => setConfirmLogout(false)}><X size={16} aria-hidden="true" /></button>
            </span>
          : <button className="icon-button" type="button" title="退出登录" aria-label="退出登录" disabled={store.auth.loggingOut}
              onClick={() => { nav.closePopovers(); setConfirmLogout(true) }}><LogOut size={18} aria-hidden="true" /></button>)}
      </div>
    </header>

    {showGpu && <ColabGpuPopover store={store.comfy} onClose={nav.closeGpu} />}
    {!mobile && nav.tasksOpen && <TasksPage store={store} onClose={nav.closeTasks} />}
    {store.auth.error && <div className="auth-alert"><Alert text={store.auth.error} /></div>}

    <main className="workspace-body">
      {/* Studio (NovelAI) — kept mounted so prompt edits and draft drawers survive section switching */}
      <div className="studio-layout" hidden={!showingStudio}>
        <nav className="side-rail" aria-label="出图工具">
          {STUDIO_PANELS.map(({ name, id, Icon, label }) => <button key={name} id={`panel-toggle-${name}`}
            className={activePanel === name ? 'rail-button active' : 'rail-button'} type="button" title={label} aria-label={label}
            aria-expanded={activePanel === name} aria-controls={id} onClick={() => activePanel === name ? closePanel() : openPanel(name)}>
            <Icon size={19} aria-hidden="true" /><span className="rail-label">{label}</span>
          </button>)}
        </nav>
        {activePanel !== null && <button className="settings-scrim" type="button" aria-label={`关闭${activePanelLabel}`} onClick={closePanel} />}
        <SettingsPanel store={store} hidden={activePanel !== 'settings'} onClose={closePanel} />
        <SidePanel id="workspace-tags" title="提示词查询" hidden={activePanel !== 'tags'} onClose={closePanel}><TagSearch store={store} /></SidePanel>
        <SidePanel id="workspace-advice" title="AI 建议" hidden={activePanel !== 'advice'} onClose={closePanel}><Advice store={store} /></SidePanel>
        <div className="main-column">
          <div className="canvas-stage">
            <div className="canvas-region" aria-label="图像画布">
              <Result store={store} hidden={store.savedResults.selection !== null} />
              {showingStudio && <SavedResultViewer saved={store.savedResults} api={store.api} onClose={closeSavedResult}
                onUseSeed={seed => store.generation.setField('seed', String(seed))}
                canSave={() => store.auth.status === 'ready' && !store.auth.loggingOut}
                onRerunQueued={run => store.generation.runs.track(run)}
                onRepaint={(job, index) => { store.savedResults.close(); void store.comfy.repaintFrom(job, index) }} />}
            </div>
            <section className="prompt-dock" aria-label="提示词抽屉">
              <button ref={promptToggleRef} className="prompt-drawer-toggle" id="prompt-drawer-toggle" type="button"
                aria-expanded={promptsOpen} aria-controls="prompt-drawer-body" onClick={togglePrompts}>
                <span><WandSparkles size={15} aria-hidden="true" /><strong>提示词</strong><span className="prompt-drawer-summary">画风 · 公共 · 人物</span></span>
                <span className="prompt-disclosure-label">{promptsOpen ? '收起' : '展开'}{promptsOpen ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronUp size={16} aria-hidden="true" />}</span>
              </button>
              <div ref={promptBodyRef} className="prompt-drawer-body" id="prompt-drawer-body" hidden={!promptsOpen && !mobile}>
                <form id="generation-form" onSubmit={submit}><Editor store={store} active={showingStudio && (promptsOpen || mobile)} /></form>
              </div>
            </section>
          </div>
          <div className="workspace-operations"><StyleExperimentProgress generation={store.generation} saved={store.savedResults} /></div>
          {store.generation.submitUncertain && <div className="uncertain-bar" role="alert">
            <span>提交结果未知，请核对图库记录。</span>
            <button className="secondary" type="button" onClick={() => { store.navigate({ section: 'gallery', galleryTab: 'novelai' }); void store.history.load(0) }}>查看图库</button>
            <button className="secondary" type="button" onClick={() => store.generation.acknowledgeUncertain()}>核对后继续</button>
          </div>}
          {store.generation.error && !store.generation.submitUncertain && <div className="generation-feedback"><Alert text={store.generation.error} /></div>}
          <GenerateControls store={store} onOpenSettings={() => openPanel('settings')} />
        </div>
      </div>

      {/* Scene Builder (ComfyUI Anima) */}
      {!showingMobileOverlay && nav.section === 'scene' && <div className="workspace-page">
        <Suspense fallback={<PageLoading label="正在加载场景重绘工作台…" />}>
          <ComfyScenePage store={store.comfy} onOpenGpu={openGpu} />
        </Suspense>
      </div>}

      {/* Datasets & Character Workflows */}
      {!showingMobileOverlay && nav.section === 'datasets' && <div className="workspace-page">
        <PageHeader tabs={DATASET_SUBTABS} active={nav.datasetTab} ariaLabel="训练集与角色功能"
          onSelect={tab => store.navigate({ section: 'datasets', datasetTab: tab })}
          right={(nav.datasetTab === 'workflow' || nav.datasetTab === 'saved') ? <button className="icon-button" type="button" title="刷新" aria-label="刷新" onClick={refreshDatasets}><RefreshCw size={16} aria-hidden="true" /></button> : undefined} />
        <div className="workspace-page-body">
          {nav.datasetTab === 'workflow' && <Suspense fallback={<PageLoading label="正在加载角色工作流…" />}>
            <CharacterWorkflow app={store} />
          </Suspense>}
          {styleBatchLoaded && <div className="mounted-tab-host" hidden={nav.datasetTab !== 'style-batch'}>
            <Suspense fallback={<PageLoading label="正在加载画风批跑工具…" />}>
              <DatasetRunConfig generation={store.generation} api={store.api}
                onOpenSettings={() => { store.navigate({ section: 'studio' }); openPanel('settings') }} />
            </Suspense>
          </div>}
          {nav.datasetTab === 'review-requests' && <Suspense fallback={<PageLoading label="正在加载修改请求…" />}>
            <DatasetReviewRequests app={store} />
          </Suspense>}
          {nav.datasetTab === 'saved' && <div className="page-scroll"><div className="page-container">
            <SavedExperimentList saved={store.savedResults} api={store.api} onView={() => {}} activeIds={store.styleRuns.activeIds} />
          </div></div>}
        </div>
      </div>}

      {/* Unified Gallery (NovelAI + ComfyUI) */}
      {!showingMobileOverlay && nav.section === 'gallery' && <div className="workspace-page">
        <PageHeader tabs={GALLERY_SUBTABS} active={nav.galleryTab} ariaLabel="图库来源"
          onSelect={tab => store.navigate({ section: 'gallery', galleryTab: tab })}
          right={<button className="icon-button" type="button" title="刷新图库" aria-label="刷新图库" onClick={refreshGallery}><RefreshCw size={16} aria-hidden="true" /></button>} />
        <div className="workspace-page-body">
          {nav.galleryTab === 'novelai'
            ? <NovelAiGallery store={store} onReuse={reuseToStudio} onResume={resumeToStudio} />
            : <Suspense fallback={<PageLoading label="正在加载 ComfyUI 图库…" />}>
                <ComfyGalleryView store={store.comfy} />
              </Suspense>}
        </div>
      </div>}

      {/* Assets (LoRA Library + Character Presets + Training Archive) */}
      {!showingMobileOverlay && nav.section === 'assets' && <div className="workspace-page">
        <PageHeader tabs={ASSETS_SUBTABS} active={nav.assetsTab} ariaLabel="资产库分类"
          onSelect={tab => store.navigate({ section: 'assets', assetsTab: tab })}
          right={<button className="icon-button" type="button" title="刷新资产库" aria-label="刷新资产库" disabled={nav.assetsTab === 'glossary' ? store.glossary.loading : store.comfy.loading} onClick={refreshAssets}><RefreshCw size={16} aria-hidden="true" /></button>} />
        <div className="workspace-page-body">
          <Suspense fallback={<PageLoading label="正在加载资产库…" />}>
            {nav.assetsTab === 'loras' && <ComfyLorasView store={store.comfy} />}
            {nav.assetsTab === 'characters' && <ComfyCharactersView store={store.comfy} />}
            {nav.assetsTab === 'recipes' && <RecipeManagerPage api={store.api} />}
            {nav.assetsTab === 'glossary' && <GlossaryPage store={store.glossary} api={store.api} />}
            {nav.assetsTab === 'training-archive' && <ComfyTrainingArchiveView store={store.comfy} />}
          </Suspense>
        </div>
      </div>}

      {/* Mobile full-page overlays */}
      {mobile && mobileTab === 'tasks' && <TasksPage store={store} />}
      {mobile && mobileTab === 'more' && <MorePage store={store} onStudioPanel={openPanel} />}

      {/* Saved result / review-grid overlay when opened from Gallery, Datasets, or Tasks */}
      {!showingStudio && store.savedResults.selection !== null && <div className="saved-viewer-overlay" role="region" aria-label="已保存结果查看器">
        <SavedResultViewer saved={store.savedResults} api={store.api} onClose={closeSavedResult}
          onUseSeed={seed => store.generation.setField('seed', String(seed))}
          canSave={() => store.auth.status === 'ready' && !store.auth.loggingOut}
          onRerunQueued={run => store.generation.runs.track(run)}
          onRepaint={(job, index) => { store.savedResults.close(); void store.comfy.repaintFrom(job, index) }} />
      </div>}
    </main>

    {mobile && <MobileNav store={store} />}
  </div>
  </GlossaryProvider>
})

export const App = observer(({ store }: { store: AppStore }) => {
  useEffect(() => { void store.auth.restore(); return () => store.dispose() }, [store])
  if (store.auth.loggingOut) return <div className="loading-screen" role="status">正在退出...</div>
  if (store.auth.status === 'checking') return <div className="loading-screen" role="status">正在恢复会话...</div>
  if (store.auth.status === 'error') return <div className="loading-screen"><Alert text={store.auth.error} /><button className="secondary" onClick={() => void store.auth.restore()}><RefreshCw size={16} /> 重试</button></div>
  if (store.auth.status !== 'ready') return <Login store={store} />
  return <Workspace store={store} />
})
