import { useEffect, useMemo, useRef, useState } from 'react'
import { observer } from 'mobx-react-lite'
import { Download, RefreshCw, Shuffle, Square, Trash2, Type, Upload, Wand2, X } from 'lucide-react'
import { compactDrawLabels } from './recipe-adapter'
import {
  failureText, retentionPending, TRAINING_ACTIVE,
  type ComfyImage, type ComfyLora, type ComfyLoraArch, type ComfyLoraKind,
  type ComfyLoraLabels, type ComfyRunDetail, type ComfyTrainingStatus,
} from './comfy-api'
import type { ComfyStore } from './comfy-store'
import { RUN_STATUS, RunLine, time } from './ComfyShared'
import { LetteringEditor } from './LetteringEditor'
import { SceneTab } from './SceneBuilder'
import { CharacterForm, CharacterPresetManager } from './ScenePresets'
import { isAnimaCheckpoint, normalizeDraft } from './scene-geometry'

const ITEM_STATUS: Record<string, string> = {
  submitting: '提交中', running: '执行中', succeeded: '成功', failed: '失败', outcome_unknown: '结果未知', stopped: '已停止',
}

const ComfyImg = observer(({ store, path, alt, className }: {
  store: ComfyStore; path: string; alt: string; className?: string
}) => {
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    setUrl(null); setFailed(false)
    store.imageUrl(path, controller.signal).then(setUrl, () => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [store, path])
  if (failed) return <div className={`comfy-img-missing ${className ?? ''}`}>无预览</div>
  return url ? <img className={className} src={url} alt={alt} /> : <div className={`comfy-img-loading ${className ?? ''}`} aria-label="加载中" />
})

const ComfyBanners = observer(({ store }: { store: ComfyStore }) => <>
  {store.error && <p className="alert" role="alert">{store.error}</p>}
  {store.notice && <p className="comfy-notice" role="status">{store.notice}</p>}
  {store.loading && !store.loras.length && !store.runs.length && <p className="subtle" role="status">正在读取…</p>}
</>)

// Scene Page ---------------------------------------------------------------------------
export const ComfyScenePage = observer(({ store, onOpenGpu }: { store: ComfyStore; onOpenGpu: () => void }) => (
  <div className="comfy-page comfy-scene-page">
    {(store.error || store.notice) && <div className="comfy-banner-bar"><ComfyBanners store={store} /></div>}
    <div className="comfy-body">
      <SceneTab store={store} onOpenGpu={onOpenGpu} />
    </div>
  </div>
))

// Gallery ------------------------------------------------------------------------------
export const ComfyGalleryView = observer(({ store }: { store: ComfyStore }) => {
  const [viewing, setViewing] = useState<ComfyImage | null>(null)
  const run = store.selectedRun
  return <div className="workspace-split comfy-gallery">
    <aside className="workflow-sidebar" aria-label="ComfyUI 作图记录">
      {store.runs.map(item => <button key={item.id} type="button" className={item.id === run?.id ? 'workflow-list-item selected' : 'workflow-list-item'} onClick={() => store.selectRun(item.id)}>
        {item.cover_image_id ? <ComfyImg store={store} className="comfy-cover" alt="" path={`/api/comfy/images/${item.cover_image_id}/thumbnail`} /> : <div className="comfy-cover comfy-img-missing">—</div>}
        <strong>{item.has_variants ? '随机 · ' : item.source_kind === 'scene' ? '场景 · ' : ''}{item.template_name}</strong>
        <span>{RUN_STATUS[item.status]} · {item.image_count} 张 · {time(item.created_at)}</span>
      </button>)}
      {!store.runs.length && !store.loading && <p className="subtle">还没有 ComfyUI 作图记录。</p>}
      {store.runsNext !== null && <button className="secondary" type="button" onClick={() => void store.loadRuns(store.runsNext ?? 0)}>加载更多</button>}
    </aside>
    <div className="workflow-main">
      <ComfyBanners store={store} />
      {run ? <RunDetailView store={store} run={run} onView={setViewing} /> : <div className="workspace-empty"><p className="subtle">选择左侧一条作图记录查看图片。</p></div>}
    </div>
    {viewing && run && <ImageViewer store={store} run={run} image={viewing} onClose={() => setViewing(null)} />}
  </div>
})

const ROLE_LABEL = { final: '终图', first_pass: '第一遍' } as const
const orderedImages = (images: ComfyImage[]) => [...images].sort((a, b) => Number(a.role !== 'first_pass') - Number(b.role !== 'first_pass') || a.index - b.index)

const RunDetailView = observer(({ store, run, onView }: { store: ComfyStore; run: ComfyRunDetail; onView: (image: ComfyImage) => void }) => {
  const [drawFilter, setDrawFilter] = useState<string | null>(null)
  useEffect(() => { setDrawFilter(null) }, [run.id])
  const prompt = run.bindings.find(binding => binding.role === 'positive')
  const isScene = run.source_kind === 'scene'
  const items = useMemo(() => run.items ?? [], [run.items])
  const paired = items.some(item => item.images.some(image => image.role === 'first_pass'))
  const drawCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const item of items) {
      const unique = new Set(compactDrawLabels(item.draws ?? [], 32))
      for (const label of unique) counts.set(label, (counts.get(label) ?? 0) + 1)
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 24)
  }, [items])
  const visibleItems = drawFilter
    ? items.filter(item => compactDrawLabels(item.draws ?? [], 64).includes(drawFilter))
    : items
  return <div className="comfy-run-detail">
    <div className="detail-head">
      <div className="detail-head-info">
        <RunLine store={store} run={run} />
        <p className="subtle">
          {run.has_variants && <><Shuffle size={12} aria-hidden="true" /> 随机配方变体 · </>}
          {run.server_name} · {isScene ? '场景' : `${run.template_name} v${run.revision ?? '—'}`} · {time(run.created_at)} · 种子：{({ random: '随机', increment: '递增', fixed: '固定' })[run.seed_mode]}{run.base_seed ? `（基准 ${run.base_seed}）` : ''}
        </p>
      </div>
      <div className="action-row">
        {isScene && <button className="primary" type="button" disabled={!run.scene} onClick={() => store.openSceneRun(run)}>在编辑器中打开</button>}
        {run.status === 'running' && <button className="secondary" type="button" disabled={store.acting} onClick={() => void store.stopRun(run.id)}><Square size={14} aria-hidden="true" /> 停止</button>}
        {(run.status !== 'running' && run.status !== 'stopping') && <button className="text-action danger" type="button" disabled={store.acting}
          onClick={() => { if (window.confirm('删除这条记录及其全部图片？此操作不可恢复。')) void store.deleteRun(run.id) }}><Trash2 size={14} aria-hidden="true" /> 删除记录</button>}
      </div>
    </div>
    {run.error_code && <p className="alert">{failureText(run.error_code)}{run.error_message ? `：${run.error_message}` : ''}</p>}
    {isScene && run.scene ? <SceneSummary store={store} scene={run.scene} /> : prompt && <p className="comfy-prompt">{String(run.values[prompt.key] ?? '')}</p>}
    {drawCounts.length > 0 && <div className="comfy-variant-filter" role="group" aria-label="按抽中标签筛选">
      <button type="button" className={drawFilter === null ? 'active' : ''} onClick={() => setDrawFilter(null)}>全部（{items.length}）</button>
      {drawCounts.map(([label, count]) => (
        <button key={label} type="button" className={drawFilter === label ? 'active' : ''}
          onClick={() => setDrawFilter(current => current === label ? null : label)}>
          {label} ({count})
        </button>
      ))}
    </div>}
    {paired && <p className="subtle">每张的「第一遍」（未重绘）与「终图」并排显示。</p>}
    <div className="comfy-grid">{visibleItems.map(item => {
      const labels = compactDrawLabels(item.draws ?? [], 4)
      const tip = `第 ${item.ordinal} 张 · 种子 ${item.seed ?? '—'}${labels.length ? ` · ${labels.join(' / ')}` : ''}`
      return item.images.length ? orderedImages(item.images).map(image =>
        <button key={image.id} type="button" className={`comfy-tile${image.role === 'first_pass' ? ' comfy-tile-first' : ''}`} onClick={() => onView(image)} title={tip}>
          <ComfyImg store={store} path={image.thumbnail_url} alt={`第 ${item.ordinal} 张${paired ? ` ${ROLE_LABEL[image.role ?? 'final']}` : ''}`} />
          <span>#{item.ordinal}{image.index && !paired ? `-${image.index + 1}` : ''}{paired ? ` · ${ROLE_LABEL[image.role ?? 'final']}` : ''}{labels.length ? ` · ${labels[0]}` : ''}</span>
        </button>)
        : <div key={item.ordinal} className="comfy-tile comfy-tile-empty"><span>#{item.ordinal} {ITEM_STATUS[item.status]}</span>
          {item.error_code && <small>{failureText(item.error_code)}{item.error_message ? `：${item.error_message}` : ''}</small>}</div>
    })}</div>
  </div>
})

const SceneSummary = observer(({ store, scene }: { store: ComfyStore; scene: Record<string, unknown> }) => {
  const draft = normalizeDraft(scene)
  const anima = isAnimaCheckpoint(draft.sampler.checkpoint)
  const rawRepaint = scene.repaint as Record<string, unknown> | undefined
  const keep = typeof rawRepaint?.character_lora_scale === 'number' ? rawRepaint.character_lora_scale : 0
  const modeText = draft.base
    ? anima
      ? `底图重绘 · ${draft.base.inpaint ? '局部精修' : draft.base.repaint_mode === 'seq_inpaint' ? '逐人重绘' : '区域轻锁'} · 强度 ${draft.base.denoise}`
      : `底图重绘 · 强度 ${draft.base.denoise}`
    : anima
      ? '单人直出'
      : { t4: `T4 ×${draft.repaint.scale} · ${draft.repaint.passes.join(' / ')}${keep > 0 ? ` · 角色 LoRA ×${keep}` : ''}`, regional: `区域重绘 ×${draft.repaint.scale}`, off: '不修复' }[draft.repaint.mode]
  return <div className="scene-summary">
    <div>
      <p className="subtle">
        <span className={`lora-arch-badge ${anima ? 'anima' : 'sdxl'}`}>{anima ? 'Anima' : 'NoobAI'}</span>{' '}
        {draft.canvas.w}×{draft.canvas.h} · {draft.figures.length} 人 · {modeText}
        {draft.style.lora ? ` · 画风 ${draft.style.lora} ×${draft.style.strength}` : ''}
        {draft.style.negative_lora ? ` · 负权 ${draft.style.negative_lora} ×${draft.style.negative_strength ?? 0}` : ''}
      </p>
      {draft.base?.comfy_image_id && <p className="subtle">精修{draft.base.inpaint ? '（只重绘勾选人物）' : ''} · 强度 {draft.base.denoise}
        {draft.base.source_run_id && <> · <button className="text-action" type="button" onClick={() => void store.openRun(draft.base?.source_run_id ?? '').catch(() => undefined)}>查看上一版</button></>}</p>}
      {draft.base_prompt && <p className="comfy-prompt">{draft.base_prompt}</p>}
      {draft.figures.map((figure, index) => <p key={figure.id} className="comfy-prompt"><strong>人物 {index + 1}{figure.character_preset ? ` · ${store.scene.character(figure.character_preset)?.name ?? '角色预设'}` : ''}{draft.base?.inpaint && figure.repaint === false ? '（保持原样）' : ''}：</strong>{figure.prompt}</p>)}
    </div>
  </div>
})

const ImageViewer = observer(({ store, run, image, onClose }: { store: ComfyStore; run: ComfyRunDetail; image: ComfyImage; onClose: () => void }) => {
  const item = run.items.find(entry => entry.ordinal === image.ordinal)
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => { let live = true; store.imageUrl(image.url).then(value => { if (live) setUrl(value) }, () => {}); return () => { live = false } }, [store, image.url])
  const [lettering, setLettering] = useState(false)
  const extension = image.content_type === 'image/jpeg' ? 'jpg' : image.content_type.split('/')[1]
  const baseName = `comfy-${run.id.slice(0, 8)}-${image.ordinal}-${image.index}`
  if (lettering && url) return <LetteringEditor imageId={image.id} url={url} fileName={baseName} onClose={() => setLettering(false)} />
  return <div className="comfy-viewer" role="dialog" aria-label="查看图片" onKeyDown={event => { if (event.key === 'Escape') { event.stopPropagation(); onClose() } }}>
    <div className="comfy-viewer-bar">
      <span>#{image.ordinal}{image.role === 'first_pass' ? ' · 第一遍' : ''} · {image.width}×{image.height} · 种子 {item?.seed ?? '—'}</span>
      <div className="action-row">
        {url && <a className="secondary" href={url} download={`${baseName}.${extension}`}><Download size={14} aria-hidden="true" /> 下载原图</a>}
        {run.source_kind === 'scene' && run.scene && item?.override && <button className="secondary" type="button"
          title="将这张随机变体的提示词与画布载入场景编辑器继续修改"
          onClick={() => { store.openSceneRun(run, item.override); onClose() }}><Shuffle size={14} aria-hidden="true" /> 载入此张到编辑器</button>}
        {run.source_kind === 'scene' && run.scene && <button className="primary" type="button" title="用这张图做底图，只重绘勾选的人物（框外保持原样）"
          onClick={() => { store.refineImage(run, image); onClose() }}><Wand2 size={14} aria-hidden="true" /> 精修</button>}
        <button className="secondary" type="button" disabled={!url} onClick={() => setLettering(true)}><Type size={14} aria-hidden="true" /> 镶字</button>
        <button className="text-action danger" type="button" onClick={() => { if (window.confirm('删除这张图片？')) { void store.deleteImage(run.id, image.id); onClose() } }}><Trash2 size={14} aria-hidden="true" /> 删除</button>
        <button className="icon-button" type="button" aria-label="关闭" autoFocus onClick={onClose}><X size={18} aria-hidden="true" /></button>
      </div>
    </div>
    {(item?.draws?.length || item?.override) && <div className="comfy-viewer-meta">
      {item?.draws && item.draws.length > 0 && <div className="quick-roll-chips">
        {compactDrawLabels(item.draws, 12).map((label, i) => <span key={i} className="quick-roll-chip">{label}</span>)}
      </div>}
      {typeof item?.override?.base_prompt === 'string' && item.override.base_prompt && <p className="comfy-prompt"><strong>场景：</strong>{item.override.base_prompt}</p>}
      {Array.isArray(item?.override?.figure_prompts) && item.override.figure_prompts.map((fp: unknown, idx: number) => typeof fp === 'string' && fp ? <p key={idx} className="comfy-prompt"><strong>人物 {idx + 1}：</strong>{fp}</p> : null)}
    </div>}
    <div className="comfy-viewer-image" onClick={onClose}>{url ? <img src={url} alt={`第 ${image.ordinal} 张`} onClick={event => event.stopPropagation()} /> : <p className="subtle">加载中…</p>}</div>
  </div>
})

// LoRA Library -------------------------------------------------------------------------
const LORA_IMPORT = 'sudo /srv/novelai/current/apps/api/.venv/bin/novelai-admin comfy-import-lora <文件.safetensors> --arch anima --state-dir /var/lib/novelai'
const LORA_SLICE = 'sudo /srv/novelai/current/apps/api/.venv/bin/novelai-admin comfy-slice-lora <文件.safetensors> --recipe combobody --import-to-library --state-dir /var/lib/novelai'

const LORA_KINDS: Record<ComfyLoraKind, string> = { character: '角色', style: '画风', other: '其他' }
const LORA_ARCHES: Record<ComfyLoraArch, string> = { anima: 'Anima', sdxl: 'SDXL', other: '其他' }

const LoraEditor = observer(({ store, item, onDone }: { store: ComfyStore; item: ComfyLora; onDone: () => void }) => {
  const [labels, setLabels] = useState<ComfyLoraLabels>({ display_name: item.display_name, kind: item.kind, arch: item.arch, note: item.note })
  const [presetOpen, setPresetOpen] = useState(false)
  const scene = store.scene
  useEffect(() => { if (!scene.characters.length) void scene.loadPresets().catch(() => undefined) }, [scene])
  const bound = scene.characters.filter(preset => (item.arch === 'anima' ? preset.anima_lora_name : preset.lora_name) === item.file_name)
  const preset = bound[0] ?? null
  const isAnima = item.arch === 'anima' && labels.arch === 'anima'
  const set = <K extends keyof ComfyLoraLabels>(key: K, value: ComfyLoraLabels[K]) => setLabels(current => ({ ...current, [key]: value }))
  return <div className="lora-editor">
    <form onSubmit={event => { event.preventDefault(); void store.labelLora(item.sha256, labels).then(saved => { if (saved && labels.kind !== 'character') onDone() }) }}>
      <div className="comfy-row">
        <label className="field"><span>中文名 / 显示名</span><input maxLength={80} value={labels.display_name} placeholder={item.file_name} onChange={event => set('display_name', event.target.value)} /></label>
        <label className="field"><span>底模架构</span><select value={labels.arch ?? 'sdxl'} onChange={event => set('arch', event.target.value as ComfyLoraArch)}>
          {Object.entries(LORA_ARCHES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label className="field"><span>类型</span><select value={labels.kind} onChange={event => set('kind', event.target.value as ComfyLoraKind)}>
          {Object.entries(LORA_KINDS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      </div>
      <label className="field comfy-text-field"><span>备注</span><textarea rows={2} maxLength={500} value={labels.note} onChange={event => set('note', event.target.value)} /></label>
      <div className="action-footer">
        <button className="text-action" type="button" onClick={onDone}>关闭</button>
        <button className="primary" type="submit" disabled={store.acting}>保存</button>
      </div>
    </form>
    {isAnima && <div className="lora-editor-preset">
      <strong>离线去画风切片</strong>
      <span className="subtle">保留本机原文件，生成去画风切片副本（推荐组合切片：丢弃 18–27 层并将 0–17 层 cross_attn × 0.3）。</span>
      <div className="action-row">
        <button className="secondary" type="button" disabled={store.acting}
          onClick={() => void store.sliceLora(item.sha256, 'combobody')}>生成组合切片版（推荐）</button>
        <button className="text-action" type="button" disabled={store.acting}
          onClick={() => void store.sliceLora(item.sha256, 'nostyleleak')}>生成纯降 cross_attn×0.2 版</button>
      </div>
    </div>}
    {labels.kind === 'character' && (isAnima || preset) && <div className="lora-editor-preset">
      <strong>关联角色预设</strong>
      <span className="subtle">{preset ? `已绑定「${preset.name}」` : '尚未绑定角色预设'}{bound.length > 1 ? `（另有 ${bound.length - 1} 个预设引用此文件）` : ''}</span>
      {isAnima && presetOpen
        ? <CharacterForm key={preset?.id ?? 'new'} scene={scene} loras={store.loras} preset={preset} lockLora
            defaults={{ name: labels.display_name || item.file_name.replace(/\.safetensors$/, ''), anima_lora_name: item.file_name }}
            onDone={() => setPresetOpen(false)} />
        : <><p className="scene-ellipsis" title={preset?.positive}>{preset ? <>触发词 <code>{preset.trigger || '—'}</code> · {preset.positive || '（无特征词）'}</> : '—'}</p>
          {isAnima && <button className="secondary" type="button" onClick={() => setPresetOpen(true)}>{preset ? '编辑角色预设' : '新建角色预设'}</button>}</>}
    </div>}
  </div>
})

const cleanLoraFilename = (raw: string): string => {
  const base = raw.trim().replace(/^.*[/\\]/, '')
  const stem = base.replace(/\.safetensors$/i, '').replace(/[^A-Za-z0-9._+-]+/g, '_').replace(/^[^A-Za-z0-9]+/, '')
  return `${(stem || 'lora').slice(0, 148)}.safetensors`
}

const LoraUploadPanel = observer(({ store, onDone }: { store: ComfyStore; onDone: () => void }) => {
  const [file, setFile] = useState<File | null>(null)
  const [fileName, setFileName] = useState('')
  const [arch, setArch] = useState<ComfyLoraArch>('anima')
  const [kind, setKind] = useState<ComfyLoraKind>('style')
  const [displayName, setDisplayName] = useState('')
  const [note, setNote] = useState('')
  const [progress, setProgress] = useState<{ loaded: number; total: number } | null>(null)
  const [uploading, setUploading] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  useEffect(() => () => abortRef.current?.abort(), [])

  const pickFile = (picked: File | null) => {
    setFile(picked)
    if (!picked) return
    const cleaned = cleanLoraFilename(picked.name)
    setFileName(cleaned)
    const lower = cleaned.toLowerCase()
    setArch(lower.includes('sdxl') || lower.includes('noob') ? 'sdxl' : 'anima')
    setKind(lower.includes('style') || lower.includes('gpt') || lower.includes('gemini') ? 'style' : 'character')
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!file || uploading) return
    const cleaned = cleanLoraFilename(fileName || file.name)
    const controller = new AbortController()
    abortRef.current = controller
    setUploading(true)
    setProgress({ loaded: 0, total: file.size })
    try {
      const created = await store.uploadLora(
        file,
        { name: cleaned, arch, kind, display_name: displayName.trim(), note: note.trim() },
        { onProgress: (loaded, total) => setProgress({ loaded, total }), signal: controller.signal },
      )
      if (created) onDone()
    } finally {
      abortRef.current = null
      setUploading(false)
      setProgress(null)
    }
  }

  const pct = progress && progress.total > 0 ? Math.min(100, Math.round(progress.loaded / progress.total * 100)) : 0
  return <form className="lora-upload-box" onSubmit={event => void submit(event)}>
    <div className="comfy-card-head">
      <div className="card-head-title"><strong>上传 LoRA 到本机库</strong><span className="subtle">支持角色、画风或去画风负权权重</span></div>
      <button className="icon-button" type="button" aria-label="关闭上传" onClick={() => { abortRef.current?.abort(); onDone() }}><X size={15} aria-hidden="true" /></button>
    </div>
    <div className="comfy-row">
      <label className="field"><span>选择 .safetensors 文件（最大 2 GiB）</span>
        <input type="file" accept=".safetensors" disabled={uploading} onChange={event => pickFile(event.target.files?.[0] ?? null)} /></label>
      <label className="field"><span>入库文件名（*.safetensors）</span>
        <input required maxLength={160} disabled={uploading} value={fileName} placeholder="如 gemini_style_anima.safetensors"
          onChange={event => setFileName(event.target.value)} /></label>
    </div>
    <div className="comfy-row">
      <label className="field"><span>底模架构</span>
        <select disabled={uploading} value={arch} onChange={event => setArch(event.target.value as ComfyLoraArch)}>
          {Object.entries(LORA_ARCHES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
      <label className="field"><span>类型</span>
        <select disabled={uploading} value={kind} onChange={event => setKind(event.target.value as ComfyLoraKind)}>
          <option value="style">画风 / 去画风负权</option>
          <option value="character">角色</option>
          <option value="other">其他</option>
        </select></label>
      <label className="field"><span>中文显示名（选填）</span>
        <input maxLength={80} disabled={uploading} value={displayName} placeholder="如 Gemini 去画风负权"
          onChange={event => setDisplayName(event.target.value)} /></label>
    </div>
    <label className="field"><span>备注（选填）</span>
      <input maxLength={500} disabled={uploading} value={note} placeholder="如：配合 Gemini 训练集角色使用，负权强度 -1.0"
        onChange={event => setNote(event.target.value)} /></label>
    {uploading ? <div className="action-footer">
      <progress value={pct} max={100} />
      <span className="subtle">{pct}%（{progress ? `${(progress.loaded / 1024 ** 2).toFixed(1)} / ${(progress.total / 1024 ** 2).toFixed(1)} MiB` : ''}）</span>
      <button className="text-action danger" type="button" onClick={() => abortRef.current?.abort()}>取消上传</button>
    </div> : <div className="action-footer">
      <button className="text-action" type="button" onClick={onDone}>取消</button>
      <button className="primary" type="submit" disabled={!file || !fileName.trim()}><Upload size={14} aria-hidden="true" /> 开始上传入库</button>
    </div>}
  </form>
})

export const ComfyLorasView = observer(({ store }: { store: ComfyStore }) => {
  const [editing, setEditing] = useState('')
  const [uploadingOpen, setUploadingOpen] = useState(false)
  const [archFilter, setArchFilter] = useState<'all' | ComfyLoraArch>('all')
  const [kindFilter, setKindFilter] = useState<'all' | ComfyLoraKind>('all')
  const filtered = store.loras.filter(item =>
    (archFilter === 'all' || item.arch === archFilter) && (kindFilter === 'all' || item.kind === kindFilter))
  const animaCount = store.loras.filter(item => item.arch === 'anima').length
  const sdxlCount = store.loras.filter(item => item.arch === 'sdxl').length
  return <div className="page-scroll"><div className="page-container">
    <ComfyBanners store={store} />
    <section className="comfy-card" aria-label="本机 LoRA 库">
      <div className="comfy-card-head">
        <div className="card-head-title">
          <strong>本机 LoRA 库</strong>
          <span className="subtle">共 {store.loras.length} 个（Anima {animaCount} · SDXL {sdxlCount}）</span>
        </div>
        <div className="card-head-actions">
          <button className="primary" type="button" onClick={() => setUploadingOpen(v => !v)}><Upload size={14} aria-hidden="true" /> 上传 LoRA</button>
        </div>
      </div>
      {uploadingOpen && <LoraUploadPanel store={store} onDone={() => setUploadingOpen(false)} />}
      <div className="comfy-filter-bar">
        <div className="segmented" role="group" aria-label="按底模筛选">
          {([['all', '全部'], ['anima', 'Anima'], ['sdxl', 'SDXL']] as const).map(([key, label]) => (
            <button key={key} type="button" className={archFilter === key ? 'active' : ''} onClick={() => setArchFilter(key)}>{label}</button>
          ))}
        </div>
        <div className="segmented" role="group" aria-label="按类型筛选">
          {([['all', '全部类型'], ['character', '角色'], ['style', '画风'], ['other', '其他']] as const).map(([key, label]) => (
            <button key={key} type="button" className={kindFilter === key ? 'active' : ''} onClick={() => setKindFilter(key)}>{label}</button>
          ))}
        </div>
      </div>
      {filtered.length ? <table className="comfy-table">
        <thead><tr><th>名称</th><th>底模</th><th>类型</th><th>文件名</th><th>大小</th><th>备注</th><th /></tr></thead>
        <tbody>
          {filtered.map(item => editing === item.sha256
            ? <tr key={item.sha256}><td colSpan={7}><strong>{item.file_name}</strong> <code>{item.sha256.slice(0, 16)}…</code><LoraEditor store={store} item={item} onDone={() => setEditing('')} /></td></tr>
            : <tr key={item.sha256}>
                <td><strong>{item.display_name || '—'}</strong></td>
                <td><span className={`lora-arch-badge ${item.arch}`}>{LORA_ARCHES[item.arch]}</span></td>
                <td>{LORA_KINDS[item.kind]}</td>
                <td title={item.sha256}><code>{item.file_name}</code></td>
                <td>{(item.bytes / 1024 ** 2).toFixed(0)} MiB</td>
                <td className="scene-ellipsis" title={item.note}>{item.note}</td>
                <td className="scene-row-actions">
                  {item.arch === 'anima' && !/_(combobody|nostyleleak)\.safetensors$/i.test(item.file_name) && (
                    <button className="text-action" type="button" disabled={store.acting} title="生成组合切片去画风版并入库"
                      onClick={() => { if (window.confirm(`为 ${item.file_name} 生成组合切片版（*_combobody.safetensors）并加入本机 LoRA 库？`)) void store.sliceLora(item.sha256, 'combobody') }}>切片</button>
                  )}
                  <button className="text-action" type="button" onClick={() => setEditing(item.sha256)}>编辑</button>
                  <button className="text-action danger" type="button" disabled={store.acting}
                    onClick={() => { if (window.confirm(`从本机库删除 ${item.file_name}？Colab / Drive 副本不受影响。`)) void store.deleteLora(item.sha256) }}>删除</button>
                </td></tr>)}
        </tbody>
      </table> : <p className="subtle">{store.loras.length ? '当前筛选条件下没有 LoRA。' : '本机 LoRA 库为空。'}</p>}
      <details className="hint-details">
        <summary>命令行导入与切片工具（管理员）</summary>
        <p className="subtle">导入本机 LoRA：</p>
        <code className="comfy-code">{LORA_IMPORT}</code>
        <p className="subtle">离线组合切片（*_combobody.safetensors）：</p>
        <code className="comfy-code">{LORA_SLICE}</code>
      </details>
    </section>
  </div></div>
})

// Standalone Character Presets Page ----------------------------------------------------
export const ComfyCharactersView = observer(({ store }: { store: ComfyStore }) => {
  useEffect(() => { void store.scene.loadPresets().catch(() => undefined) }, [store])
  return <div className="page-scroll"><div className="page-container">
    <ComfyBanners store={store} />
    <CharacterPresetManager scene={store.scene} loras={store.loras} />
  </div></div>
})

// Training Archive (read-only historical records + retention retry & slicing) ----------
const TRAINING_STATUS: Record<ComfyTrainingStatus, string> = {
  preparing: '打包训练集', uploading: '上传中', training: '训练中', importing: '下载入库',
  succeeded: '已完成', failed: '失败', stopped: '已停止',
}

export const ComfyTrainingArchiveView = observer(({ store }: { store: ComfyStore }) => {
  useEffect(() => { void store.loadTrainings().catch(() => undefined) }, [store])
  return <div className="page-scroll"><div className="page-container">
    <ComfyBanners store={store} />
    <section className="comfy-card" aria-label="LoRA 训练历史归档">
      <div className="comfy-card-head">
        <div className="card-head-title">
          <strong>训练历史归档</strong>
          <span className="subtle">新训练已迁至 Colab / Drive 流程；此处保留历史记录查看、留存核验重试与离线切片。</span>
        </div>

      </div>
      {!store.trainings.length && <p className="subtle">还没有历史训练记录。</p>}
      {store.trainings.map(item => {
        const active = TRAINING_ACTIVE.includes(item.status)
        const pending = retentionPending(item)
        const percent = item.step && item.total_steps ? Math.min(100, Math.round(item.step / item.total_steps * 100)) : null
        return <article key={item.id} className="training-item">
          <div className="comfy-card-head">
            <div className="card-head-title">
              <span className={`lora-arch-badge ${item.arch ?? 'sdxl'}`}>{item.arch === 'anima' ? 'Anima' : 'SDXL'}</span>
              <strong>{item.display_name || item.output_name}</strong>
              <span className="subtle">{item.kind === 'character' ? '角色' : '画风'} · 触发词 <code>{item.trigger}</code> · {item.output_name}.safetensors · {item.image_count} 张 · {time(item.created_at)}</span>
            </div>
            <div className="card-head-actions">
              <span className={`comfy-status ${pending ? 'importing' : item.status}`}>{pending ? '待核验或清理' : TRAINING_STATUS[item.status]}</span>
              {pending && <button className="secondary" type="button" disabled={store.acting || !!store.retryingRetentionId}
                onClick={() => void store.retryTrainingRetention(item.id)}>
                <RefreshCw size={14} aria-hidden="true" /> {store.retryingRetentionId === item.id ? '正在重试…' : '重试核验与清理'}
              </button>}
              {active && <button className="text-action danger" type="button" disabled={store.acting}
                onClick={() => { if (window.confirm('停止这次训练？已保存的阶段存档仍可入库。')) void store.stopTraining(item.id) }}>停止</button>}
            </div>
          </div>
          <p className="subtle">{item.params.epochs} 轮 · dim {item.params.network_dim}/{item.params.network_alpha} · UNet {item.params.unet_lr} · TE {item.params.text_encoder_lr} · batch {item.params.batch_size} · {item.params.resolution}px</p>
          {(item.step !== null || item.status === 'training') && <p>
            {percent !== null ? <><progress max={100} value={percent} /> {item.step} / {item.total_steps} 步（{percent}%）</> : '等待训练开始（缓存潜变量）…'}
            {item.epoch !== null && ` · 第 ${item.epoch} / ${item.params.epochs} 轮`}{item.loss !== null && ` · loss ${item.loss.toFixed(4)}`}</p>}
          {item.error_code && <p className="alert">{pending
            ? '训练已结束，最终权重校验或临时文件清理尚未完成。重试不会重新训练。'
            : failureText(item.error_code)}</p>}
          {item.artifacts.length > 0 && <table className="comfy-table"><thead><tr><th>存档</th><th>大小</th><th /></tr></thead><tbody>
            {item.artifacts.map(artifact => <tr key={artifact.file_name}>
              <td>{artifact.final ? '最终版' : `第 ${artifact.epoch} 轮`} · {artifact.file_name}</td>
              <td>{(artifact.bytes / 1024 ** 2).toFixed(0)} MiB</td>
              <td className="scene-row-actions">{artifact.lora_sha256 ? <>
                <span className="subtle">已入库</span>
                {item.arch === 'anima' && item.kind === 'character' && <button className="text-action" type="button" disabled={store.acting}
                  onClick={() => { if (window.confirm(`为 ${artifact.file_name} 生成组合切片版（去深层 + cross_attn×0.3）并入库？`)) void store.sliceLora(artifact.lora_sha256!, 'combobody') }}>生成组合切片</button>}
              </> : <button className="text-action" type="button" disabled={store.acting || store.retryingRetentionId === item.id || (artifact.final && (active || pending))}
                onClick={() => void store.importTrainingArtifact(item.id, artifact.file_name)}>下载入库</button>}</td>
            </tr>)}
          </tbody></table>}
        </article>
      })}
    </section>
  </div></div>
})
