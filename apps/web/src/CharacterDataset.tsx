import { useEffect, useRef, useState } from 'react'
import { Palette, Plus, Sparkles, Trash2, Upload, X } from 'lucide-react'
import { ReferenceThumb } from './ReferencePreview'
import { ApiFailure, errorText, type Capabilities, type ReferenceImage, type TraitAdviceResult, type WorkspaceApi } from './api'
import { MAX_REFERENCES, MAX_STYLE_POOL, MAX_TRAITS_LENGTH, characterRequest, externalCharacterSettings, type CharacterSettings } from './dataset-run'
import { EXTERNAL_IMAGE, isExternalImageMode, type ExternalImageMode } from './image-providers'
import { PRECISE_MODELS } from './store'
import type { PreciseType } from './api'
import type { CharacterMode } from './character-prompts'
import { characterStylePresets, defaultCharacterStyles, presetStyles } from './style-presets'

const MAX_UPLOAD_BYTES = 8 * 1024 * 1024

export { characterSnapshotSummary } from './character-summary'

export interface CharacterState {
  /** null until checked: which external image services (GPT, Gemini) the server has configured. */
  gpt: Capabilities | null
  setGpt: (gpt: Capabilities) => void
  settings: CharacterSettings
  setSettings: (update: (current: CharacterSettings) => CharacterSettings) => void
  styles: string[]
  setStyles: (update: (current: string[]) => string[]) => void
  error: (model: string) => string
}

/** Character run settings live in the dataset panel so collapsing it keeps them. */
export function useCharacterSettings(): CharacterState {
  const [settings, setSettingsState] = useState<CharacterSettings>({ traits: '', mode: 'gpt', referenceIds: [],
    gptSize: 'portrait', gptQuality: 'auto', gptSamples: '1', gptConcurrency: '',
    geminiSize: '2:3', geminiSamples: '1', geminiConcurrency: '', preciseType: 'character', preciseStrength: '1', preciseFidelity: '0.85' })
  const [stylePools, setStylePools] = useState<Record<CharacterMode, string[]>>(() => ({
    gpt: defaultCharacterStyles('gpt'), gemini: defaultCharacterStyles('gemini'), precise: defaultCharacterStyles('precise'),
  }))
  const styles = stylePools[settings.mode]
  const [gpt, setGpt] = useState<Capabilities | null>(null)
  return {
    gpt, setGpt, settings, styles,
    setSettings: update => setSettingsState(update),
    setStyles: update => setStylePools(current => ({ ...current, [settings.mode]: update(current[settings.mode]) })),
    error: model => {
      if (settings.mode === 'gpt' && !gpt?.gpt_image) return 'GPT 生图未配置，请在服务器上设置 NAI_GPT_IMAGE_API_KEY。'
      if (settings.mode === 'gemini' && !gpt?.gemini_image) return 'Gemini 生图未配置，请在服务器上设置 NAI_GEMINI_RELAY_URL 与 NAI_GEMINI_RELAY_TOKEN。'
      try {
        characterRequest(settings, model, PRECISE_MODELS)
        return ''
      } catch (error) {
        return error instanceof Error ? error.message : '角色设置无效。'
      }
    },
  }
}

/** Mirrors server instruction wording (shared by GPT and Gemini), with a placeholder for the selected item. */
function gptPromptPreview(traits: string, style: string): string {
  return [
    'Use the attached reference image(s) only to identify the same character.',
    'Preserve the character identity, facial features, hair, eyes, outfit, accessories and weapon design and colours.',
    'Create a new image following the requested scene and pose. Pose, limb placement, expression, gaze, camera angle and framing must follow the scene and pose instructions, independently of the references.',
    `Character: ${traits.trim()}`,
    'Scene and pose: <第 1 条内容提示词>',
    ...(style.trim() ? [`Art style: ${style.trim()}`] : []),
    'Keep facial features, linework and outfit edges crisp and clear, with natural lighting that fits the requested scene and art style.',
    'Draw one character in one view only. No turnaround sheet, panels, text, watermark or signature.',
  ].join('\n')
}

function failureText(error: unknown): string {
  return error instanceof ApiFailure ? errorText(error) : error instanceof Error ? error.message : '操作失败，请重试。'
}

/** Owner reference images with lazily loaded thumbnails; selection is capped at four. */
export function ReferencePicker({ api, selected, onChange, pruneMissing = true }: {
  api: WorkspaceApi; selected: string[]; onChange: (update: (current: string[]) => string[]) => void; pruneMissing?: boolean
}) {
  const [items, setItems] = useState<ReferenceImage[]>([])
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const uploaded = useRef<ReferenceImage[]>([])
  const input = useRef<HTMLInputElement>(null)
  const writes = useRef<AbortController | null>(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; writes.current?.abort() }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    void (async () => {
      try {
        const { items: loaded } = await api.referenceImages(controller.signal)
        if (controller.signal.aborted) return
        // Keep uploads that finished while this list was loading; the server list is otherwise authoritative.
        const known = new Set(loaded.map(item => item.id))
        const kept = uploaded.current.filter(item => !known.has(item.id))
        setItems([...kept, ...loaded])
        const present = new Set([...known, ...kept.map(item => item.id)])
        if (pruneMissing) onChange(current => current.filter(id => present.has(id)))
      } catch (exception) {
        if (!controller.signal.aborted) setError(failureText(exception))
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    })()
    return () => controller.abort()
    // Reload on explicit refresh only; local actions update the list directly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, reload])

  async function upload(files: FileList | null) {
    const file = files?.[0]
    if (input.current) input.current.value = ''
    if (!file) return
    if (!['image/png', 'image/jpeg'].includes(file.type)) { setError('仅支持 PNG 或 JPEG 图片。'); return }
    if (file.size > MAX_UPLOAD_BYTES) { setError('参考图超过 8 MB。'); return }
    setBusy(true)
    setError('')
    const controller = new AbortController()
    writes.current = controller
    try {
      const created = await api.uploadReferenceImage(file, controller.signal)
      if (!mounted.current || controller.signal.aborted) return
      uploaded.current = [created, ...uploaded.current]
      setItems(current => [created, ...current])
      onChange(current => current.length < MAX_REFERENCES ? [...current, created.id] : current)
    } catch (exception) {
      if (mounted.current && !controller.signal.aborted) setError(failureText(exception))
    } finally {
      if (mounted.current && !controller.signal.aborted) setBusy(false)
    }
  }

  async function remove(item: ReferenceImage) {
    if (!window.confirm('删除这张参考图？工作流或训练集仍在使用的参考图会保留。')) return
    setBusy(true)
    setError('')
    try {
      await api.deleteReferenceImage(item.id)
      if (!mounted.current) return
      setItems(current => current.filter(other => other.id !== item.id))
      uploaded.current = uploaded.current.filter(other => other.id !== item.id)
      onChange(current => current.filter(id => id !== item.id))
    } catch (exception) {
      if (mounted.current) setError(failureText(exception))
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  function toggle(id: string, value: boolean) {
    if (value && selected.length >= MAX_REFERENCES) { setError(`最多选择 ${MAX_REFERENCES} 张参考图。`); return }
    setError('')
    onChange(current => value ? [...current.filter(other => other !== id), id] : current.filter(other => other !== id))
  }

  return <fieldset className="dataset-categories reference-picker" disabled={busy}>
    <legend>参考图（已选 {selected.length} / {MAX_REFERENCES}）</legend>
    <p className="prompt-hint">上传 PNG / JPEG（≤ 8 MB，边长 64–2048），或在历史图片查看器中点「设为参考图」。参考图私有保存，直到你删除。</p>
    <div className="reference-grid">
      {items.map(item => <div key={item.id} className={`reference-tile${selected.includes(item.id) ? ' selected' : ''}`}>
        <ReferenceThumb api={api} id={item.id} label={`参考图 ${item.width}×${item.height}`} />
        <span className="reference-meta">
          <label className="reference-select">
            <input type="checkbox" checked={selected.includes(item.id)} aria-label="选为本次参考图" onChange={event => toggle(item.id, event.target.checked)} />
            {item.width}×{item.height}{item.source === 'result' ? ' · 历史' : ''}
          </label>
          <button className="icon-button" type="button" title="删除参考图" aria-label="删除参考图"
            onClick={event => { event.preventDefault(); void remove(item) }}><Trash2 size={13} /></button>
        </span>
      </div>)}
      <button className="reference-tile reference-upload" type="button" onClick={() => input.current?.click()}>
        <Upload size={18} aria-hidden="true" /><span>{busy ? '处理中...' : '上传参考图'}</span>
      </button>
      <input ref={input} type="file" accept="image/png,image/jpeg" hidden onChange={event => void upload(event.target.files)} />
    </div>
    <button className="text-action" type="button" disabled={loading} onClick={() => setReload(value => value + 1)}>刷新参考图列表</button>
    {loading && <p className="subtle" role="status">正在加载参考图...</p>}
    {error && <p className="alert" role="alert">{error}</p>}
  </fieldset>
}

/** Explicit, paid trait suggestion from the selected reference images; never auto-applied. */
function TraitAdvice({ api, referenceIds, traits, onApply }: {
  api: WorkspaceApi; referenceIds: string[]; traits: string; onApply: (traits: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [suggestion, setSuggestion] = useState('')
  const [translations, setTranslations] = useState<TraitAdviceResult['translations']>([])
  const [error, setError] = useState('')
  const controller = useRef<AbortController | null>(null)

  // The parent keys this component by mode, reference selection and source traits.
  useEffect(() => () => {
    controller.current?.abort()
    controller.current = null
  }, [])

  async function request() {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    setLoading(true)
    setError('')
    setSuggestion('')
    setTranslations([])
    try {
      const result = await api.traitAdvice(referenceIds, traits, current.signal)
      if (controller.current === current && !current.signal.aborted) {
        setSuggestion(result.suggestion)
        setTranslations(result.translations)
      }
    } catch (exception) {
      if (controller.current === current && !current.signal.aborted) setError(failureText(exception))
    } finally {
      if (controller.current === current) { controller.current = null; setLoading(false) }
    }
  }

  function close() {
    controller.current?.abort()
    controller.current = null
    setOpen(false)
    setLoading(false)
    setSuggestion('')
    setTranslations([])
    setError('')
  }

  const canApply = suggestion.trim().length > 0 && /^[\u0020-\u007e]+$/.test(suggestion.trim())
    && suggestion.split(',').every(tag => tag.trim().length > 0)
  const appended = [traits.trim(), suggestion.trim()].filter(Boolean).join(', ')

  if (!open) {
    return <button className="text-action" type="button" disabled={!referenceIds.length} title={referenceIds.length ? undefined : '先选择参考图'}
      onClick={() => setOpen(true)}><Sparkles size={14} aria-hidden="true" /> 根据参考图建议角色特征</button>
  }
  return <div className="dataset-export trait-advice" role="group" aria-label="角色特征 AI 建议">
    <p className="prompt-hint">将把所选 {referenceIds.length} 张参考图和当前角色特征发送给已配置的 AI 建议服务（第三方模型），每次点击是一次付费请求。建议不会自动应用。</p>
    {suggestion && <label className="field"><span>建议的英文角色特征（可编辑，仅英文会应用）</span>
      <textarea rows={3} value={suggestion} maxLength={MAX_TRAITS_LENGTH} spellCheck={false} onChange={event => {
        setSuggestion(event.target.value)
        setTranslations([])
      }} /></label>}
    {translations.length > 0 && <div className="trait-translations">
      <strong>中文逐项对照</strong>
      <dl>{translations.map(({ tag, translation }, index) => <div key={`${index}-${tag}`}>
        <dt>{tag}</dt><dd>{translation}</dd>
      </div>)}</dl>
    </div>}
    {suggestion && !translations.length && <p className="prompt-hint">英文建议已编辑，原翻译已清除；重新获取建议可生成新的中英对照。</p>}
    {suggestion && !canApply && <p className="alert" role="alert">请保留用逗号分隔的英文标签，中文翻译仅用于阅读。</p>}
    {error && <p className="alert" role="alert">{error}</p>}
    <div className="experiment-config-actions">
      <button className="primary" type="button" disabled={loading || !referenceIds.length} onClick={() => void request()}>
        <Sparkles size={14} aria-hidden="true" /> {loading ? '正在分析参考图...' : suggestion ? '重新获取建议' : '获取建议'}</button>
      {suggestion && <>
        <button className="secondary" type="button" disabled={!canApply} onClick={() => { if (canApply) { onApply(suggestion.trim()); close() } }}>替换</button>
        <button className="secondary" type="button" disabled={!canApply || appended.length > MAX_TRAITS_LENGTH}
          title={appended.length > MAX_TRAITS_LENGTH ? `追加后超过 ${MAX_TRAITS_LENGTH} 字符，请删减标签或使用替换。` : undefined} onClick={() => {
          if (!canApply || appended.length > MAX_TRAITS_LENGTH) return
          onApply(appended)
          close()
        }}>追加</button>
      </>}
      <button className="text-action" type="button" onClick={close}><X size={14} aria-hidden="true" /> 关闭</button>
    </div>
  </div>
}

/** Size, images per item and concurrency of the selected external image service. */
function ExternalImageSettings({ mode, state }: { mode: ExternalImageMode; state: CharacterState }) {
  const { settings, setSettings, styles, gpt } = state
  const provider = EXTERNAL_IMAGE[mode]
  const values = externalCharacterSettings(settings, mode)
  const keys = mode === 'gpt'
    ? { size: 'gptSize', samples: 'gptSamples', concurrency: 'gptConcurrency' } as const
    : { size: 'geminiSize', samples: 'geminiSamples', concurrency: 'geminiConcurrency' } as const
  const concurrencyMax = mode === 'gpt' ? gpt?.gpt_concurrency_max : gpt?.gemini_concurrency_max
  return <>
    <p className="prompt-hint">{mode === 'gpt'
      ? 'GPT 模式不使用 NovelAI 的模型、采样器、步数、CFG 和负面提示词。所有参考图会和下方提示词一起发送给中转站的 GPT 生图模型；每条一次付费调用，约 1–2 分钟；暴露或有版权的内容可能被审核拒绝（记为失败，继续下一条）。'
      : 'Gemini 模式不使用 NovelAI 的模型、采样器、步数、CFG 和负面提示词。所有参考图会和下方提示词一起经中转站发送给 Gemini 生图模型；每张图一次付费调用，约 10 秒；可选 14 种比例，按 1K 尺寸出图（如 2:3 约 848×1264），没有质量选项；暴露或有版权的内容可能被审核拒绝（记为失败，继续下一条）。'}</p>
    <div className="experiment-range-fields">
      <label className="field"><span>输出尺寸</span>
        <select value={values.size} onChange={event => setSettings(current => ({ ...current, [keys.size]: event.target.value }))}>
          {Object.entries(provider.choices).map(([key, size]) => <option key={key} value={key}>{size.label}</option>)}
        </select></label>
      {mode === 'gpt' && <label className="field"><span>质量</span>
        <select value={settings.gptQuality} onChange={event => setSettings(current => ({ ...current, gptQuality: event.target.value as CharacterSettings['gptQuality'] }))}>
          <option value="auto">自动</option><option value="low">低</option><option value="medium">中</option><option value="high">高</option>
        </select></label>}
      <label className="field"><span>每条张数（1–{provider.maxSamples}{mode === 'gemini' ? '；每张单独付费' : ''}）</span>
        <input type="text" inputMode="numeric" value={values.samples} onChange={event => setSettings(current => ({ ...current, [keys.samples]: event.target.value }))} /></label>
      <label className="field"><span>同时生成条数（1–{concurrencyMax ?? 16}；留空为最大，运行中可在队列里调整）</span>
        <input type="text" inputMode="numeric" placeholder={String(concurrencyMax ?? '')} value={values.concurrency}
          onChange={event => setSettings(current => ({ ...current, [keys.concurrency]: event.target.value }))} /></label>
    </div>
    <details className="dataset-category"><summary><strong>{provider.label} 提示词模板预览</strong></summary>
      <pre className="request-snapshot-json">{gptPromptPreview(settings.traits, styles[0] ?? '')}</pre></details>
  </>
}

export function CharacterRunSettings({ api, state, model, draftStyle }: {
  api: WorkspaceApi; state: CharacterState; model: string; draftStyle: string
}) {
  const { settings, setSettings, styles, setStyles, gpt, setGpt } = state

  useEffect(() => {
    const controller = new AbortController()
    api.capabilities(controller.signal).then(setGpt).catch(() => {
      if (!controller.signal.aborted) setGpt({ gpt_image: false, gpt_image_model: null, gemini_image: false, gemini_image_model: null })
    })
    return () => controller.abort()
    // setGpt is a stable state setter wrapper recreated per render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api])
  // Optional shared prefix (e.g. quality tags), empty by default. Never the draft style:
  // that is itself a style and would mix into every preset.
  const [styleOptions, setStyleOptions] = useState<Record<CharacterMode, { prefix: string; presetIds: readonly string[] }>>(() => ({
    gpt: { prefix: '', presetIds: characterStylePresets('gpt').filter(preset => preset.defaultOn).map(preset => preset.id) },
    gemini: { prefix: '', presetIds: characterStylePresets('gemini').filter(preset => preset.defaultOn).map(preset => preset.id) },
    precise: { prefix: '', presetIds: characterStylePresets('precise').filter(preset => preset.defaultOn).map(preset => preset.id) },
  }))
  const mode = settings.mode
  const { prefix, presetIds } = styleOptions[mode]
  const presets = characterStylePresets(mode)
  const recommendedIds = presets.filter(preset => preset.defaultOn).map(preset => preset.id)
  const setPrefix = (value: string) => setStyleOptions(current => ({ ...current, [mode]: { ...current[mode], prefix: value } }))
  const setPresetIds = (update: readonly string[] | ((current: readonly string[]) => readonly string[])) => setStyleOptions(current => ({
    ...current, [mode]: { ...current[mode], presetIds: typeof update === 'function' ? update(current[mode].presetIds) : update },
  }))
  const chosenPresets = presetStyles(prefix, presetIds, mode)
  const preciseSupported = PRECISE_MODELS.includes(model.trim())

  return <>
    <ReferencePicker api={api} selected={settings.referenceIds}
      onChange={update => setSettings(current => ({ ...current, referenceIds: update(current.referenceIds) }))} />
    <label className="field"><span>角色特征（每条都会带上，导出 caption 时去掉，用触发词代替）</span>
      <textarea rows={2} value={settings.traits} maxLength={MAX_TRAITS_LENGTH} spellCheck={false}
        placeholder="例如 1girl, solo, silver hair, long hair, red eyes, black hoodie"
        onChange={event => setSettings(current => ({ ...current, traits: event.target.value }))} /></label>
    <TraitAdvice key={JSON.stringify([settings.mode, settings.referenceIds, settings.traits])}
      api={api} referenceIds={settings.referenceIds} traits={settings.traits}
      onApply={traits => setSettings(current => ({ ...current, traits }))} />
    <fieldset className="dataset-categories">
      <legend>生成方式</legend>
      <label className="history-select"><input type="radio" name="character-mode" checked={settings.mode === 'gpt'} disabled={!gpt?.gpt_image}
        onChange={() => setSettings(current => ({ ...current, mode: 'gpt' }))} /> GPT 参考图生成（{gpt?.gpt_image_model ?? 'GPT 生图'}；与 NovelAI 无关{gpt && !gpt.gpt_image ? '；未配置' : ''}）</label>
      <label className="history-select"><input type="radio" name="character-mode" checked={settings.mode === 'gemini'} disabled={!gpt?.gemini_image}
        onChange={() => setSettings(current => ({ ...current, mode: 'gemini' }))} /> Gemini 参考图生成（{gpt?.gemini_image_model ?? 'Gemini 生图'}；与 NovelAI 无关{gpt && !gpt.gemini_image ? '；未配置' : ''}）</label>
      <label className="history-select"><input type="radio" name="character-mode" checked={settings.mode === 'precise'}
        onChange={() => setSettings(current => ({ ...current, mode: 'precise' }))} /> NovelAI 精准参考 Precise Reference（参考图按条目轮流使用；仅 V4.5 模型）</label>
      {isExternalImageMode(settings.mode) && <ExternalImageSettings mode={settings.mode} state={state} />}
      {settings.mode === 'precise' && <div className="experiment-range-fields">
        <label className="field"><span>参考内容</span>
          <select value={settings.preciseType} onChange={event => setSettings(current => ({ ...current, preciseType: event.target.value as PreciseType }))}>
            <option value="character">角色（只取角色外观，画风由画风池决定）</option>
            <option value="character&style">角色 + 画风</option>
            <option value="style">只取画风</option>
          </select></label>
        <label className="field"><span>强度（0.01–1，参考图的影响力）</span>
          <input type="text" inputMode="decimal" value={settings.preciseStrength} onChange={event => setSettings(current => ({ ...current, preciseStrength: event.target.value }))} /></label>
        <label className="field"><span>保真度（0–1，越高越贴近参考图细节）</span>
          <input type="text" inputMode="decimal" value={settings.preciseFidelity} onChange={event => setSettings(current => ({ ...current, preciseFidelity: event.target.value }))} /></label>
      </div>}
      {settings.mode === 'precise' && <p className="prompt-hint">精准参考用于保持角色外观，姿势和场景由条目指定；每条只用一张参考图（多张时按条目轮流）。NovelAI 对精准参考会额外扣 Anlas。训练角色 LoRA 建议选「角色」，让独立画风池负责画风。复杂动作生成后请检查肢体与关节是否正确。</p>}
      {settings.mode === 'precise' && !preciseSupported && <p className="experiment-note">当前模型不支持精准参考，请在生成设置中选择 V4.5 模型。</p>}
    </fieldset>
    <fieldset className="dataset-categories">
      <legend>{mode === 'precise' ? 'Precise' : EXTERNAL_IMAGE[mode].label} 独立画风池（{styles.length} / {MAX_STYLE_POOL}，按条目轮流使用）</legend>
      <p className="prompt-hint">每种方式各自保存画风、预设选择与公共前缀，切换时互不覆盖。默认各用 4 种清晰彩色画风，导出时默认写进 caption。设定稿风格每张仍只画一个角色、一个视角。</p>
      {styles.map((style, index) => <div className="dataset-custom" key={index}>
        <input type="text" value={style} spellCheck={false} aria-label={`画风 ${index + 1}`} placeholder="画风、媒介与画质标签"
          onChange={event => setStyles(current => current.map((item, position) => position === index ? event.target.value : item))} />
        <button className="icon-button" type="button" title="移除画风" aria-label={`移除画风 ${index + 1}`} disabled={styles.length === 1}
          onClick={() => setStyles(current => current.filter((_item, position) => position !== index))}><Trash2 size={14} /></button>
      </div>)}
      <div className="dataset-custom">
        <button className="secondary" type="button" disabled={styles.length >= MAX_STYLE_POOL} onClick={() => setStyles(current => [...current, ''])}>
          <Plus size={14} aria-hidden="true" /> 添加画风</button>
        <button className="text-action" type="button" disabled={!draftStyle.trim() || styles.length >= MAX_STYLE_POOL}
          onClick={() => setStyles(current => [...current.filter(item => item.trim()), draftStyle])}>加入当前草稿画风</button>
      </div>
      <div className="dataset-style-presets">
        <span>预设画风（已选 {presetIds.length} 个）</span>
        <div className="style-preset-picks" role="group" aria-label="选择预设画风">
          {presets.map(preset => <label key={preset.id} title={preset.tags}>
            <input type="checkbox" checked={presetIds.includes(preset.id)}
              onChange={event => setPresetIds(current => event.target.checked ? [...current, preset.id] : current.filter(id => id !== preset.id))} />
            {preset.label}{preset.note && <small>（{preset.note}）</small>}
          </label>)}
        </div>
        <div className="dataset-custom">
          <button className="text-action" type="button" onClick={() => setPresetIds(recommendedIds)}>恢复推荐</button>
          <button className="text-action" type="button" onClick={() => setPresetIds(presets.map(preset => preset.id))}>全选</button>
          <button className="text-action" type="button" onClick={() => setPresetIds([])}>全不选</button>
        </div>
        <input type="text" value={prefix} spellCheck={false} aria-label="预设公共前缀"
          placeholder="可选：公共前缀，只填质量词等非画风标签，例如 best quality, very aesthetic"
          onChange={event => setPrefix(event.target.value)} />
        <div className="dataset-custom">
          <button className="secondary" type="button" disabled={!chosenPresets.length} onClick={() => {
            if (styles.some(item => item.trim()) && !window.confirm('用所选预设画风覆盖当前画风池？')) return
            setStyles(() => chosenPresets.slice(0, MAX_STYLE_POOL))
          }}><Palette size={14} aria-hidden="true" /> 填入所选（覆盖）</button>
          <button className="text-action" type="button" disabled={!chosenPresets.length || styles.filter(item => item.trim()).length >= MAX_STYLE_POOL}
            onClick={() => setStyles(current => {
              const kept = current.filter(item => item.trim())
              const added = chosenPresets.filter(item => !kept.includes(item))
              return [...kept, ...added].slice(0, MAX_STYLE_POOL)
            })}>追加所选（最多 {MAX_STYLE_POOL} 个）</button>
        </div>
        {chosenPresets.length > MAX_STYLE_POOL && <p className="experiment-note">已选 {chosenPresets.length} 个，超过画风池上限 {MAX_STYLE_POOL}，只会填入前 {MAX_STYLE_POOL} 个。</p>}
        <p className="prompt-hint">预设只用常见的媒介和技法标签，不含画师标签；鼠标悬停可看具体标签，填入后可自由修改。不同模型效果不同，建议先用 3–5 条试跑。</p>
      </div>
    </fieldset>
  </>
}
