import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { observer } from 'mobx-react-lite'
import { ChevronDown, Download, ExternalLink, Plus, Type, RefreshCw, Server, Square, Trash2, Upload, Wand2, X } from 'lucide-react'
import {
  MODEL_FOLDERS, failureText, retentionPending,
  TRAINING_ACTIVE, type ComfyConnectProfile, type ComfyCustomNode, type ComfyImage, type ComfyLora, type ComfyLoraArch,
  type ComfyTrainingStatus, type ComfyLoraKind, type ComfyLoraLabels, type ComfyModelFile, type ComfyProfile,
  type ComfyProfileDefinition, type ComfyRunDetail, type ComfyServer, type ComfyServerInput, type ComfyTrainingSet, type ComfyTrainingSetStatus,
} from './comfy-api'
import { TrainingLauncher } from './TrainingLauncher'
import { COLAB_REASONS, COLAB_STATES, type ColabGpu, type ColabStore } from './comfy-colab.ts'
import { isColabServer } from './comfy-server-memory.ts'
import type { ComfyStore, ComfyTab } from './comfy-store'
import { ProvisionJobView, RUN_STATUS, RunLine, time } from './ComfyShared'
import { LetteringEditor } from './LetteringEditor'
import { SceneTab } from './SceneBuilder'
import { CharacterForm } from './ScenePresets'
import { isAnimaCheckpoint, normalizeDraft } from './scene-geometry'
import { SkeletonPreview } from './SkeletonEditor'

const PRIMARY_TABS: [ComfyTab, string][] = [['scene', '场景作图'], ['gallery', '图库']]
const MANAGE_TABS: [ComfyTab, string][] = [['loras', 'LoRA 库'], ['training', 'LoRA 训练'], ['servers', '服务器'], ['profiles', '环境配置']]
const ITEM_STATUS: Record<string, string> = { submitting: '提交中', running: '执行中', succeeded: '成功', failed: '失败', outcome_unknown: '结果未知', stopped: '已停止' }
const gib = (bytes: number | null) => bytes === null ? '—' : `${(bytes / 1024 ** 3).toFixed(1)} GiB`
const IMPORT_COMMAND = 'sudo /srv/novelai/current/apps/api/.venv/bin/novelai-admin comfy-import-key /home/ubuntu/.ssh/gpushare_ed25519 --name gpushare --state-dir /var/lib/novelai'

const ComfyImg = observer(({ store, path, alt, className }: { store: ComfyStore; path: string; alt: string; className?: string }) => {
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

const CONNECT_PROFILES: [ComfyConnectProfile, string][] = [
  ['anima', 'Anima v1.0（海外 / Colab）'],
  ['anima-mirror', 'Anima v1.0（国内镜像）'],
  ['sdxl', 'NoobAI-XL（旧版）'],
]

const ColabStart = observer(({ colab }: { colab: ColabStore }) => {
  const [gpu, setGpu] = useState<ColabGpu>('A100')
  const start = () => {
    if (window.confirm(`确认申请 Colab ${gpu}？分配成功后会消耗付费算力。\n只申请 ${gpu}，每 5 分钟重试，最多尝试 12 次。关闭页面不会停止申请，取消重试不会释放已分配的 GPU。`)) {
      void colab.start(gpu)
    }
  }
  return <div className="comfy-colab-actions">
    <div className="comfy-colab-models" role="group" aria-label="申请的 GPU 型号">
      {(['A100', 'H100'] as const).map(model => <button type="button" key={model} aria-pressed={model === gpu}
        disabled={colab.pending === 'start'} onClick={() => setGpu(model)}>{model}</button>)}
    </div>
    <button type="button" className="primary" disabled={!!colab.pending} onClick={start}>
      {colab.pending === 'start' ? '提交中…' : `申请 ${gpu}`}
    </button>
  </div>
})

const ColabReuse = observer(({ store, requestId }: { store: ComfyStore; requestId: string }) => {
  const { colab } = store
  return <button type="button" className="primary" disabled={!!colab.pending || store.acting || !!store.connectConfirm}
    onClick={() => void colab.reuse(requestId, window.confirm.bind(window))}>
    {colab.pending === 'reuse' ? '核验中…' : '复用现有 GPU'}
  </button>
})

const ColabControls = observer(({ store }: { store: ComfyStore }) => {
  const { colab } = store
  const { status, pending, error } = colab
  const requestId = status?.request_id
  useEffect(() => colab.dismissConsent, [colab])
  useEffect(() => {
    if (status?.state !== 'mounted' && store.connectConfirm?.colab) store.dismissConnectConfirm()
  }, [status?.state, store])
  if (status?.state === 'disabled') return null
  const label = status ? COLAB_STATES[status.state] : error ? '状态未知' : '查询中…'
  const showAttempt = status && (status.attempt > 0 || colab.cancellable)
  return <section className="comfy-colab" aria-label="Colab GPU">
    <div className="comfy-colab-row">
      <strong>Colab GPU</strong>
      <span role="status" className="comfy-colab-status" data-state={status?.state}>
        {status?.gpu && `${status.gpu} · `}{label}{showAttempt && ` · 尝试 ${status.attempt}/12`}
      </span>
      <button type="button" className="icon-button" title="刷新 Colab 状态" aria-label="刷新 Colab 状态"
        disabled={!!pending} onClick={colab.refresh}><RefreshCw size={14} aria-hidden="true" /></button>
    </div>
    {error && <p role="alert">{error}</p>}
    {status && (status.reason || status.retry_at) && <p>
      {status.reason && COLAB_REASONS[status.reason]}{status.reason && status.retry_at && ' · '}
      {status.retry_at && <>下次重试 <time dateTime={status.retry_at}>{new Date(status.retry_at).toLocaleTimeString('zh-CN', { hour12: false })}</time></>}
    </p>}
    {colab.billing && (colab.ready ? <p>GPU 正在计费。</p> : <p className="comfy-colab-billing" role="alert">
      {!status || status.state === 'blocked' || status.state === 'external' || status.state === 'reuse_available' || status.state === 'failed'
        ? 'GPU 可能仍在计费，请核对 Colab 会话。' : 'GPU 已开始计费，尚不能作图。'}关闭页面不会释放 GPU。
    </p>)}
    {colab.reuseRequestId && !store.colabCommand && <div className="comfy-colab-row">
      <p>SSH 2302 · 不申请或释放 GPU</p>
      <ColabReuse store={store} requestId={colab.reuseRequestId} />
    </div>}
    {colab.startable && <ColabStart colab={colab} />}
    {(colab.startable || colab.cancellable) && <p>每 5 分钟重试，最多尝试 12 次，不切换型号。</p>}
    {(colab.cancellable || status?.state === 'stopping' || status?.state === 'cancelled') && <div className="comfy-colab-row">
      <p>取消只停止重试，不释放 GPU。</p>
      {colab.cancellable && <button type="button" className="text-action danger" disabled={!!pending} onClick={colab.cancel}>
        <Square size={12} aria-hidden="true" />{pending === 'cancel' ? '停止中…' : '取消重试'}
      </button>}
    </div>}
    {status?.state === 'drive_required' && <div className="comfy-colab-row">
      <p>使用当前 GPU，不重新申请。</p>
      <button type="button" className="primary" disabled={!!pending} onClick={colab.mount}>
        {pending === 'mount' ? '提交中…' : status.reason ? '重新挂载 Google Drive' : '挂载 Google Drive'}
      </button>
    </div>}
    {status?.state === 'authorizing' && requestId && <div className="comfy-colab-actions">
      <button type="button" className={colab.canConfirm ? 'secondary' : 'primary'} disabled={!!pending}
        onClick={() => void colab.consent(requestId, window.open.bind(window))}>
        <ExternalLink size={14} aria-hidden="true" />{pending === 'consent' ? '核对中…' : colab.canConfirm ? '重新打开授权页' : '前往 Google 授权'}
      </button>
      <button type="button" className={colab.canConfirm ? 'primary' : 'secondary'} disabled={!!pending || !colab.canConfirm}
        onClick={() => void colab.confirm(requestId)}>{pending === 'confirm' ? '确认中…' : '我已完成授权'}</button>
    </div>}
    {colab.mounted && !store.colabCommand && <div className="comfy-colab-row">
      <p>海外模板 · SSH 2302</p>
      <button type="button" className="primary" disabled={!store.canConnectColab || !!store.connectConfirm}
        onClick={() => void store.connect('colab')}>连接 Anima</button>
    </div>}
  </section>
})

/** Compact GPU server selector + one-line SSH connect popover anchored to the workspace header. */
const GpuConnectPopover = observer(({ store, onClose }: { store: ComfyStore; onClose: () => void }) => {
  const server = store.servers.find(item => item.id === store.connectServerId)
  const job = server ? store.provisionJobs[server.id] : null
  const reuseRequestId = store.colabCommand && store.colab.reuseRequestId
  const hint = store.colabCommand && store.colabConnectionHint
  return <section className="comfy-gpu-popover" aria-label="GPU 服务器连接与选择">
    <div className="comfy-card-head">
      <strong>GPU 服务器</strong>
      <button className="text-action" type="button" onClick={() => { store.setTab('servers'); onClose() }}>管理全部</button>
      <button className="icon-button" type="button" aria-label="收起 GPU 面板" onClick={onClose}><X size={15} aria-hidden="true" /></button>
    </div>
    <label className="field"><span>当前作图服务器</span>
      <select value={store.serverId} onChange={event => store.setServer(event.target.value)}>
        <option value="">选择已就绪服务器…</option>
        {store.readyServers.map(item => <option key={item.id} value={item.id}>{item.name}{store.isComfyReady(item) ? ' · ComfyUI 就绪' : ' · 未启动'}</option>)}
      </select></label>
    <ColabControls store={store} />
    <div className="comfy-gpu-divider" />
    {!store.keys.length && <p className="subtle">⚠ 还没有导入 SSH 密钥，请先按「服务器」页说明导入。</p>}
    <form className="comfy-gpu-connect" onSubmit={event => { event.preventDefault(); void store.connect() }}>
      <label className="field"><span>一键连接模板</span>
        <select value={store.connectProfile} disabled={store.colabCommand} onChange={event => store.setConnectProfile(event.target.value as ComfyConnectProfile)}>
          {CONNECT_PROFILES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
      <div className="scene-connect-form">
        <input value={store.connectCommand} maxLength={1000} placeholder="粘贴 ssh -p 26130 root@..." aria-label="粘贴 ssh 登录命令"
          onChange={event => store.setConnectCommand(event.target.value)} />
        {reuseRequestId ? <ColabReuse store={store} requestId={reuseRequestId} />
          : <button className="primary" type="submit" disabled={!store.canConnectManual}>{store.colabCommand ? '连接 Anima' : '连接'}</button>}
      </div>
      {hint && <span className="subtle" role="status">{hint}</span>}
    </form>
    {store.connectConfirm && (!store.connectConfirm.colab || store.colab.mounted) && <div className="comfy-hostkey">
      <p>首次连接 {store.connectConfirm.server.host}:{store.connectConfirm.server.port}，请核对指纹：<code>{store.connectConfirm.fingerprint}</code></p>
      <div className="comfy-card-head">
        <button className="primary" type="button" disabled={store.acting || (store.connectConfirm.colab && !store.canConnectColab)}
          onClick={() => void store.connect('confirm')}>信任并连接</button>
        <button className="text-action" type="button" disabled={store.acting} onClick={store.dismissConnectConfirm}>取消</button>
      </div>
    </div>}
    {server && job && <details className="scene-job" open={job.status !== 'succeeded'}>
      <summary>准备进度 · {server.name} ({job.status === 'running' ? '进行中' : job.status === 'succeeded' ? '已完成' : job.status === 'stopped' ? '已停止' : '异常'})</summary>
      <ProvisionJobView store={store} serverId={server.id} job={job} />
    </details>}
  </section>
})

/** ``footer``: the phone bottom navigation, rendered inside the modal dialog. */
export const ComfyWorkspace = observer(({ store, footer }: { store: ComfyStore; footer?: ReactNode }) => {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [gpuOpen, setGpuOpen] = useState(false)
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const dialog = dialogRef.current; dialog?.showModal()
    return () => { dialog?.close(); if (opener?.isConnected) opener.focus({ preventScroll: true }) }
  }, [])
  const showGpu = gpuOpen || Boolean(store.connectConfirm)
  const active = store.activeServer
  const colab = store.colab
  const watchColab = showGpu || (!!active && isColabServer(active)) || (store.tab === 'servers' && store.servers.some(isColabServer))
  useEffect(() => {
    if (!watchColab) return
    void colab.open()
    return colab.close
  }, [colab, watchColab])
  const healthy = active && store.isComfyReady(active)
  const provJob = store.activeProvisionJob
  const gpuState = store.connectConfirm || provJob?.status === 'running' ? 'busy' : healthy ? 'ok' : 'idle'
  const gpuLabel = store.connectConfirm ? '待确认主机密钥'
    : provJob?.status === 'running' ? `${store.servers.find(s => s.id === store.connectServerId)?.name ?? 'GPU'} · 准备中…`
      : active ? `${active.name}${healthy ? ' · 就绪' : ''}` : '未连接 GPU'
  const renderTab = ([tab, label]: [ComfyTab, string]) => (
    <button key={tab} type="button" className={store.tab === tab ? 'active' : ''}
      aria-current={store.tab === tab ? 'page' : undefined} onClick={() => store.setTab(tab)}>
      {label}
      {tab === 'gallery' && store.activeRuns.length ? ` (${store.activeRuns.length})` : ''}
      {tab === 'training' && store.activeTrainings.length ? ` (${store.activeTrainings.length})` : ''}
    </button>
  )
  return createPortal(<dialog ref={dialogRef} className="snapshot-dialog workflow-dialog comfy-dialog" aria-labelledby="comfy-heading"
    onCancel={event => { if (event.target === event.currentTarget) { event.preventDefault(); store.close() } }}
    onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }}>
    <div className="snapshot-dialog-content">
      <header className="snapshot-dialog-header">
        <h2 id="comfy-heading"><Server size={17} aria-hidden="true" /> ComfyUI 远程作图</h2>
        <div className="comfy-header-actions">
          <button type="button" className={`comfy-gpu-pill ${gpuState}`} aria-expanded={showGpu}
            onClick={() => setGpuOpen(open => !open)} title="选择或一键连接 GPU 服务器">
            <span className="comfy-gpu-dot" aria-hidden="true" />
            <span>{gpuLabel}</span>
            <ChevronDown size={14} aria-hidden="true" />
          </button>
          <button className="icon-button" type="button" aria-label="刷新" disabled={store.loading} onClick={() => void store.refreshAll()}><RefreshCw size={16} aria-hidden="true" /></button>
          <button className="icon-button" type="button" aria-label="关闭 ComfyUI 页面" onClick={store.close}><X size={18} aria-hidden="true" /></button>
        </div>
      </header>
      {showGpu && <GpuConnectPopover store={store} onClose={() => setGpuOpen(false)} />}
      <nav className="workflow-steps comfy-tabs" aria-label="ComfyUI 页面">
        {PRIMARY_TABS.map(renderTab)}
        <span className="comfy-tabs-sep" aria-hidden="true" />
        {MANAGE_TABS.map(renderTab)}
      </nav>
      <div className="comfy-body">
        {store.error && <p className="alert" role="alert">{store.error}</p>}
        {store.notice && <p className="comfy-notice" role="status">{store.notice}</p>}
        {store.loading && <p className="subtle" role="status">正在读取…</p>}
        {store.tab === 'scene' ? <SceneTab store={store} onOpenGpu={() => setGpuOpen(true)} />
          : store.tab === 'gallery' ? <GalleryTab store={store} />
            : store.tab === 'loras' ? <LorasTab store={store} />
              : store.tab === 'training' ? <TrainingTab store={store} />
                : store.tab === 'servers' ? <ServersTab store={store} />
                  : <ProfilesTab store={store} />}
      </div>
      {footer}
    </div>
  </dialog>, document.body)
})

// Gallery ------------------------------------------------------------------------------
const GalleryTab = observer(({ store }: { store: ComfyStore }) => {
  const [viewing, setViewing] = useState<ComfyImage | null>(null)
  const run = store.selectedRun
  return <div className="workflow-layout comfy-gallery">
    <aside className="workflow-sidebar" aria-label="作图记录">
      {store.runs.map(item => <button key={item.id} type="button" className={item.id === run?.id ? 'workflow-list-item selected' : 'workflow-list-item'} onClick={() => store.selectRun(item.id)}>
        {item.cover_image_id ? <ComfyImg store={store} className="comfy-cover" alt="" path={`/api/comfy/images/${item.cover_image_id}/thumbnail`} /> : <div className="comfy-cover comfy-img-missing">—</div>}
        <strong>{item.source_kind === 'scene' ? '场景 · ' : ''}{item.template_name}</strong><span>{RUN_STATUS[item.status]} · {item.image_count} 张 · {time(item.created_at)}</span></button>)}
      {!store.runs.length && <p className="subtle">还没有作图记录。</p>}
      {store.runsNext !== null && <button className="text-action" type="button" onClick={() => void store.loadRuns(store.runsNext ?? 0)}>加载更多</button>}
    </aside>
    <div className="workflow-main">{run ? <RunDetailView store={store} run={run} onView={setViewing} /> : <p className="subtle">选择左侧一条记录查看图片。</p>}</div>
    {viewing && run && <ImageViewer store={store} run={run} image={viewing} onClose={() => setViewing(null)} />}
  </div>
})

const ROLE_LABEL = { final: '终图', first_pass: '第一遍' } as const
/** Images of one item: first pass before final so each pair reads left to right. */
const orderedImages = (images: ComfyImage[]) => [...images].sort((a, b) => Number(a.role !== 'first_pass') - Number(b.role !== 'first_pass') || a.index - b.index)

const RunDetailView = observer(({ store, run, onView }: { store: ComfyStore; run: ComfyRunDetail; onView: (image: ComfyImage) => void }) => {
  const prompt = run.bindings.find(binding => binding.role === 'positive')
  const isScene = run.source_kind === 'scene'
  const paired = (run.items ?? []).some(item => item.images.some(image => image.role === 'first_pass'))
  return <div className="comfy-run-detail">
    <RunLine store={store} run={run} />
    <p className="subtle">{run.server_name} · {isScene ? '场景' : `${run.template_name} v${run.revision ?? '—'}`} · {time(run.created_at)} · 种子：{({ random: '随机', increment: '递增', fixed: '固定' })[run.seed_mode]}{run.base_seed ? `（基准 ${run.base_seed}）` : ''}</p>
    {run.error_code && <p className="alert">{failureText(run.error_code)}{run.error_message ? `：${run.error_message}` : ''}</p>}
    {isScene && run.scene ? <SceneSummary store={store} scene={run.scene} /> : prompt && <p className="comfy-prompt">{String(run.values[prompt.key] ?? '')}</p>}
    <div className="comfy-actions">
      {isScene && <button className="secondary" type="button" disabled={!run.scene} onClick={() => store.openSceneRun(run)}>在编辑器中打开</button>}
      {run.status === 'running' && <button className="secondary" type="button" disabled={store.acting} onClick={() => void store.stopRun(run.id)}><Square size={14} aria-hidden="true" /> 停止</button>}
      {(run.status !== 'running' && run.status !== 'stopping') && <button className="text-action danger" type="button" disabled={store.acting}
        onClick={() => { if (window.confirm('删除这条记录及其全部图片？此操作不可恢复。')) void store.deleteRun(run.id) }}><Trash2 size={14} aria-hidden="true" /> 删除记录</button>}
    </div>
    {paired && <p className="subtle">每张的「第一遍」（未重绘）与「终图」并排显示。</p>}
    <div className="comfy-grid">{(run.items ?? []).map(item => item.images.length ? orderedImages(item.images).map(image =>
      <button key={image.id} type="button" className={`comfy-tile${image.role === 'first_pass' ? ' comfy-tile-first' : ''}`} onClick={() => onView(image)} title={`第 ${item.ordinal} 张 · 种子 ${item.seed ?? '—'}`}>
        <ComfyImg store={store} path={image.thumbnail_url} alt={`第 ${item.ordinal} 张${paired ? ` ${ROLE_LABEL[image.role ?? 'final']}` : ''}`} />
        <span>#{item.ordinal}{image.index && !paired ? `-${image.index + 1}` : ''}{paired ? ` · ${ROLE_LABEL[image.role ?? 'final']}` : ''}</span></button>)
      : <div key={item.ordinal} className="comfy-tile comfy-tile-empty"><span>#{item.ordinal} {ITEM_STATUS[item.status]}</span>
        {item.error_code && <small>{failureText(item.error_code)}{item.error_message ? `：${item.error_message}` : ''}</small>}</div>)}</div>
  </div>
})

/** Frozen scene of a scene run: skeleton thumbnail, model badge, size, figures and characters. */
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
    <SkeletonPreview className="scene-summary-thumb" scene={draft} />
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
    <div className="comfy-viewer-bar"><span>#{image.ordinal}{image.role === 'first_pass' ? ' · 第一遍' : ''} · {image.width}×{image.height} · 种子 {item?.seed ?? '—'}</span>
      {url && <a className="text-action" href={url} download={`${baseName}.${extension}`}><Download size={14} aria-hidden="true" /> 下载原图</a>}
      {run.source_kind === 'scene' && run.scene && <button className="text-action" type="button" title="用这张图做底图，只重绘勾选的人物（框外保持原样）"
        onClick={() => { store.refineImage(run, image); onClose() }}><Wand2 size={14} aria-hidden="true" /> 精修</button>}
      <button className="text-action" type="button" disabled={!url} onClick={() => setLettering(true)}><Type size={14} aria-hidden="true" /> 镶字</button>
      <button className="text-action danger" type="button" onClick={() => { if (window.confirm('删除这张图片？')) { void store.deleteImage(run.id, image.id); onClose() } }}><Trash2 size={14} aria-hidden="true" /> 删除</button>
      <button className="icon-button" type="button" aria-label="关闭" autoFocus onClick={onClose}><X size={18} aria-hidden="true" /></button></div>
    <div className="comfy-viewer-image" onClick={onClose}>{url ? <img src={url} alt={`第 ${image.ordinal} 张`} onClick={event => event.stopPropagation()} /> : <p className="subtle">加载中…</p>}</div>
  </div>
})

// Servers ------------------------------------------------------------------------------
const EMPTY_SERVER: ComfyServerInput = { name: '', host: '', port: 22, username: 'root', key_id: '', install_dir: null, comfy_port: 8188 }

const ServersTab = observer(({ store }: { store: ComfyStore }) => {
  const [editing, setEditing] = useState<{ id?: string; input: ComfyServerInput } | null>(null)
  return <div className="comfy-servers">
    {!store.keys.length && <div className="alert"><p>还没有导入 SSH 密钥。请在本服务器上执行一次（API 读不到你的 home 目录）：</p><code className="comfy-code">{IMPORT_COMMAND}</code></div>}
    <div className="comfy-actions"><button className="secondary" type="button" disabled={!store.keys.length} onClick={() => setEditing({ input: { ...EMPTY_SERVER, key_id: store.keys[0]?.id ?? '' } })}><Plus size={14} aria-hidden="true" /> 添加服务器</button></div>
    {editing && <ServerForm store={store} initial={editing.input} id={editing.id} onDone={() => setEditing(null)} />}
    {store.servers.map(server => <ServerCard key={server.id} store={store} server={server}
      onEdit={() => setEditing({ id: server.id, input: { name: server.name, host: server.host, port: server.port, username: server.username, key_id: server.key_id, install_dir: server.install_dir, comfy_port: server.comfy_port } })} />)}
    {!store.servers.length && <p className="subtle">租到 GPU 服务器后，把本机公钥加入其 authorized_keys，再在这里添加（或点右上角状态栏直接粘贴 ssh 命令一键连接）。</p>}
  </div>
})

const ServerForm = observer(({ store, initial, id, onDone }: { store: ComfyStore; initial: ComfyServerInput; id?: string; onDone: () => void }) => {
  const [input, setInput] = useState(initial)
  const set = <K extends keyof ComfyServerInput>(key: K, value: ComfyServerInput[K]) => setInput(current => ({ ...current, [key]: value }))
  return <form className="comfy-card" onSubmit={event => { event.preventDefault(); void store.saveServer(input, id).then(ok => { if (ok) onDone() }) }}>
    <div className="comfy-row">
      <label className="field"><span>名称</span><input required maxLength={80} value={input.name} placeholder="5090-a" onChange={event => set('name', event.target.value)} /></label>
      <label className="field"><span>主机</span><input required value={input.host} placeholder="i-2.gpushare.com" onChange={event => set('host', event.target.value.trim())} /></label>
      <label className="field"><span>SSH 端口</span><input type="number" min={1} max={65535} value={input.port} onChange={event => set('port', Number(event.target.value))} /></label>
      <label className="field"><span>用户</span><input value={input.username} onChange={event => set('username', event.target.value.trim())} /></label>
    </div>
    <div className="comfy-row">
      <label className="field"><span>SSH 密钥</span><select value={input.key_id} onChange={event => set('key_id', event.target.value)}>{store.keys.map(key => <option key={key.id} value={key.id}>{key.name} · {key.fingerprint.slice(0, 20)}…</option>)}</select></label>
      <label className="field"><span>安装目录（留空自动）</span><input value={input.install_dir ?? ''} placeholder="自动" onChange={event => set('install_dir', event.target.value.trim() || null)} /></label>
      <label className="field"><span>远端 ComfyUI 端口</span><input type="number" min={1} max={65535} value={input.comfy_port} onChange={event => set('comfy_port', Number(event.target.value))} /></label>
    </div>
    <div className="comfy-actions"><button className="primary" type="submit" disabled={store.acting}>{id ? '保存' : '添加并扫描主机密钥'}</button><button className="text-action" type="button" onClick={onDone}>取消</button></div>
    {id && <p className="subtle">修改主机或端口会清除已信任的主机密钥，需要重新确认。</p>}
  </form>
})

const ServerCard = observer(({ store, server, onEdit }: { store: ComfyStore; server: ComfyServer; onEdit: () => void }) => {
  const [profileId, setProfileId] = useState('')
  const job = store.provisionJobs[server.id]
  const running = job?.status === 'running'
  const probe = server.probe
  const healthy = store.isComfyReady(server)
  const colab = isColabServer(server)
  const canProvision = !store.acting && !running && (!colab || store.canConnectColab)
  const selectedProfile = profileId || store.profiles[0]?.id || ''
  return <section className="comfy-card" aria-label={server.name}>
    <div className="comfy-card-head"><strong>{server.name}</strong><span className="subtle">{server.username}@{server.host}:{server.port} · 密钥 {server.key_name ?? '（缺失）'}</span>
      <span className={`comfy-badge ${healthy ? 'ok' : ''}`}>{server.status !== 'ready' ? '待确认主机密钥' : healthy ? 'ComfyUI 就绪' : colab ? 'Colab 未就绪' : probe?.comfyui_installed ? 'ComfyUI 未运行' : probe ? '未安装 ComfyUI' : '未检测'}</span></div>
    {server.pending_host_key_fingerprint && <div className="comfy-hostkey">
      <p>{server.host_key_fingerprint ? '扫描到的新主机密钥（与已信任的不同）：' : '首次连接，请核对主机密钥指纹：'}<code>{server.pending_host_key_fingerprint}</code></p>
      <button className="secondary" type="button" disabled={store.acting} onClick={() => void store.trustHostKey(server.id, server.pending_host_key_fingerprint!)}>信任此主机密钥</button></div>}
    {server.status === 'host_key_unknown' && <p className="subtle">尚未获取主机密钥（服务器可能未开机）。</p>}
    {probe && <dl className="comfy-probe">
      <div><dt>GPU</dt><dd>{probe.gpu_name ? `${probe.gpu_name} · ${Math.round((probe.gpu_memory_mib ?? 0) / 1024)} GB` : '未检测到'}</dd></div>
      <div><dt>CUDA / 驱动</dt><dd>{probe.cuda_version ?? '—'} / {probe.driver_version ?? '—'}</dd></div>
      <div><dt>Python</dt><dd>{probe.python_version ?? '—'}{probe.git_available ? ' · git' : ' · 无 git'}</dd></div>
      <div><dt>空闲磁盘</dt><dd>{gib(probe.disk_free_bytes)}</dd></div>
      <div><dt>安装目录</dt><dd>{probe.install_dir}</dd></div>
      <div><dt>检测时间</dt><dd>{time(server.probed_at)}</dd></div></dl>}
    <div className="comfy-actions">
      <button className="text-action" type="button" disabled={store.acting} onClick={() => void store.scanHostKey(server.id)}>重新扫描主机密钥</button>
      <button className="secondary" type="button" disabled={store.acting || server.status !== 'ready'} onClick={() => void store.probe(server.id)}>检测环境</button>
      <button className="text-action" type="button" onClick={onEdit}>编辑</button>
      <button className="text-action danger" type="button" disabled={store.acting || running} onClick={() => { if (window.confirm(`删除服务器「${server.name}」？已下载的图片会保留。`)) void store.deleteServer(server.id) }}>删除</button>
    </div>
    {server.status === 'ready' && <div className="comfy-provision">
      <label className="field"><span>环境配置</span><select value={selectedProfile} onChange={event => setProfileId(event.target.value)}>
        {!store.profiles.length && <option value="">先在「环境配置」创建</option>}{store.profiles.map(profile => <option key={profile.id} value={profile.id}>{profile.name}</option>)}</select></label>
      <button className="primary" type="button" disabled={!canProvision || !selectedProfile} onClick={() => void store.provision(server.id, 'full', selectedProfile)}>初始化并启动</button>
      <button className="secondary" type="button" disabled={!canProvision} onClick={() => void store.provision(server.id, 'start', null)}>仅启动</button>
      <button className="text-action" type="button" disabled={store.acting || running || !probe?.comfyui_running} onClick={() => void store.stopComfy(server.id)}>停止</button>
    </div>}
    {job && <ProvisionJobView store={store} serverId={server.id} job={job} />}
  </section>
})

// LoRA training -------------------------------------------------------------------------
const TRAINING_STATUS: Record<ComfyTrainingStatus, string> = {
  preparing: '打包训练集', uploading: '上传中', training: '训练中', importing: '下载入库',
  succeeded: '已完成', failed: '失败', stopped: '已停止',
}

const SET_STATUS: Record<ComfyTrainingSetStatus, [string, string]> = {
  processing: ['处理中', 'running'], ready: ['可用', 'succeeded'], failed: ['失败', 'failed'],
}
const mib = (bytes: number) => `${(bytes / 1024 ** 2).toFixed(bytes < 10 * 1024 ** 2 ? 1 : 0)} MiB`

/** Uploaded training-set zips: upload with progress, status, train / rename / delete. Contents are never shown. */
const TrainingSets = observer(({ store }: { store: ComfyStore }) => {
  const input = useRef<HTMLInputElement>(null)
  const [name, setName] = useState('')
  const [training, setTraining] = useState<string | null>(null)
  const upload = store.setUpload
  const percent = upload && upload.total ? Math.min(100, Math.round(upload.loaded / upload.total * 100)) : 0
  const rename = (item: ComfyTrainingSet) => {
    const next = window.prompt('训练集名称（1–80 个字符）', item.name)?.trim()
    if (next && next !== item.name) void store.renameTrainingSet(item.id, next)
  }
  return <section className="comfy-card" aria-label="上传的训练集">
    <div className="comfy-card-head"><strong>上传的训练集</strong>
      <span className="subtle">zip 含图片（PNG/JPEG/WebP）与同名 .txt 描述词，最大 4 GB / 5000 张；网页不预览内容</span>
      <button className="icon-button" type="button" aria-label="刷新训练集" disabled={store.acting} onClick={() => void store.loadTrainingSets()}><RefreshCw size={14} aria-hidden="true" /></button></div>
    <div className="comfy-row">
      <label className="field"><span>名称（留空＝zip 文件名）</span><input maxLength={80} value={name} disabled={!!upload} placeholder="例如 秩序 第二版" onChange={event => setName(event.target.value)} /></label>
      <input ref={input} type="file" accept=".zip,application/zip,application/x-zip-compressed" hidden onChange={event => {
        const file = event.target.files?.[0]
        event.target.value = ''
        if (!file) return
        void store.uploadTrainingSet(file, name.trim() || file.name.replace(/\.zip$/i, '').slice(0, 80) || '训练集')
        setName('')
      }} />
      <button className="secondary" type="button" disabled={!!upload} onClick={() => input.current?.click()}><Upload size={14} aria-hidden="true" /> 选择 zip 上传</button>
    </div>
    {upload && <p role="status"><progress max={100} value={percent} /> 正在上传「{upload.name}」{percent}%（{mib(upload.loaded)} / {mib(upload.total)}）
      <button className="text-action" type="button" onClick={() => store.cancelTrainingSetUpload()}>取消</button></p>}
    {!store.trainingSets.length && !upload && <p className="subtle">还没有上传的训练集。</p>}
    {store.trainingSets.map(item => <article key={item.id} className="training-item">
      <div className="comfy-card-head"><strong>{item.name}</strong>
        <span className="subtle">{item.status === 'ready' ? `${item.image_count} 张 · ${mib(item.byte_size)}` : `zip ${mib(item.upload_size)}`} · {time(item.created_at)}{item.ignored_count ? ` · 忽略 ${item.ignored_count} 个非训练文件` : ''}</span>
        <span className={`comfy-status ${SET_STATUS[item.status][1]}`}>{SET_STATUS[item.status][0]}</span>
        {item.status === 'ready' && <button className="text-action" type="button" onClick={() => setTraining(training === item.id ? null : item.id)}>训练</button>}
        <button className="text-action" type="button" disabled={store.acting} onClick={() => rename(item)}>改名</button>
        <button className="text-action danger" type="button" disabled={store.acting || item.status === 'processing'}
          onClick={() => { if (window.confirm(`删除训练集「${item.name}」？已开始的训练不受影响。`)) void store.deleteTrainingSet(item.id) }}>删除</button></div>
      {item.status === 'processing' && <p className="subtle">正在检查和转换图片，图片多时需要几分钟。</p>}
      {item.status === 'failed' && <p className="alert">{failureText(item.error_code)}{item.error_detail.length > 0 && `：${item.error_detail.join('、')}${item.error_detail.length >= 20 ? ' 等' : ''}`}</p>}
      {training === item.id && <TrainingLauncher client={store.client} source={{ kind: 'upload', set: item }}
        onClose={() => setTraining(null)} onStarted={() => void store.loadTrainings().catch(() => undefined)} />}
    </article>)}
  </section>
})

const TrainingTab = observer(({ store }: { store: ComfyStore }) => {
  const serverName = (id: string) => store.servers.find(server => server.id === id)?.name ?? '已删除的服务器'
  const setName = (id: string) => store.trainingSets.find(item => item.id === id)?.name ?? '已删除'
  return <div className="comfy-servers"><TrainingSets store={store} /><section className="comfy-card" aria-label="LoRA 训练">
    <div className="comfy-card-head"><strong>训练记录</strong>
      <span className="subtle">训练完成后最终版自动入库，中间存档可按需入库</span>
      <button className="icon-button" type="button" aria-label="刷新" disabled={store.acting || !!store.retryingRetentionId} onClick={() => void store.loadTrainings()}><RefreshCw size={14} aria-hidden="true" /></button></div>
    {!store.trainings.length && <p className="subtle">还没有训练记录。</p>}
    {store.trainings.map(item => {
      const active = TRAINING_ACTIVE.includes(item.status)
      const pending = retentionPending(item)
      const percent = item.step && item.total_steps ? Math.min(100, Math.round(item.step / item.total_steps * 100)) : null
      return <article key={item.id} className="training-item">
        <div className="comfy-card-head">
          <span className={`lora-arch-badge ${item.arch ?? 'sdxl'}`}>{item.arch === 'anima' ? 'Anima' : 'SDXL'}</span>
          <strong>{item.display_name || item.output_name}</strong>
          <span className="subtle">{item.kind === 'character' ? '角色' : '画风'} · 触发词 <code>{item.trigger}</code> · {item.output_name}.safetensors · {item.image_count} 张{item.training_set_id ? `（${setName(item.training_set_id)}）` : ''} · {serverName(item.server_id)} · {time(item.created_at)}</span>
          <span className={`comfy-status ${pending ? 'importing' : item.status}`}>{pending ? '待核验或清理' : TRAINING_STATUS[item.status]}</span>
          {pending && <button className="text-action" type="button" disabled={store.acting || !!store.retryingRetentionId}
            onClick={() => void store.retryTrainingRetention(item.id)}>
            <RefreshCw size={14} aria-hidden="true" /> {store.retryingRetentionId === item.id ? '正在重试…' : '重试核验与清理'}
          </button>}
          {active && <button className="text-action danger" type="button" disabled={store.acting}
            onClick={() => { if (window.confirm('停止这次训练？已保存的阶段存档仍可入库。')) void store.stopTraining(item.id) }}>停止</button>}</div>
        <p className="subtle">{item.params.epochs} 轮 · dim {item.params.network_dim}/{item.params.network_alpha} · UNet {item.params.unet_lr} · TE {item.params.text_encoder_lr} · batch {item.params.batch_size} · {item.params.resolution}px</p>
        {(item.step !== null || item.status === 'training') && <p>
          {percent !== null ? <><progress max={100} value={percent} /> {item.step} / {item.total_steps} 步（{percent}%）</> : '等待训练开始（缓存潜变量）…'}
          {item.epoch !== null && ` · 第 ${item.epoch} / ${item.params.epochs} 轮`}{item.loss !== null && ` · loss ${item.loss.toFixed(4)}`}</p>}
        {item.error_code && <p className="alert">{pending
          ? '训练已结束，最终权重校验或临时文件清理尚未完成。重试不会重新训练。'
          : failureText(item.error_code)}</p>}
        {item.artifacts.length > 0 && <table className="comfy-table"><thead><tr><th>存档</th><th>大小</th><th /></tr></thead><tbody>
          {item.artifacts.map(artifact => <tr key={artifact.file_name}>
            <td>{artifact.final ? '最终版' : `第 ${artifact.epoch} 轮`} · {artifact.file_name}</td><td>{(artifact.bytes / 1024 ** 2).toFixed(0)} MiB</td>
            <td>{artifact.lora_sha256 ? <span className="scene-row-actions"><span className="subtle">已入库</span>
              {item.arch === 'anima' && item.kind === 'character' && <button className="text-action" type="button" disabled={store.acting}
                onClick={() => { if (window.confirm(`为 ${artifact.file_name} 生成组合切片版（去深层 + cross_attn×0.3）并入库？`)) void store.sliceLora(artifact.lora_sha256!, 'combobody') }}> · 生成组合切片</button>}</span>
              : <button className="text-action" type="button" disabled={store.acting || store.retryingRetentionId === item.id || (artifact.final && (active || pending))}
                  onClick={() => void store.importTrainingArtifact(item.id, artifact.file_name)}>下载入库</button>}</td></tr>)}
        </tbody></table>}
      </article>
    })}
  </section></div>
})

// LoRA Library (dedicated tab) ---------------------------------------------------------
const LORA_IMPORT = 'sudo /srv/novelai/current/apps/api/.venv/bin/novelai-admin comfy-import-lora <文件.safetensors> --arch anima --state-dir /var/lib/novelai'
const LORA_SLICE = 'sudo /srv/novelai/current/apps/api/.venv/bin/novelai-admin comfy-slice-lora <文件.safetensors> --recipe combobody --import-to-library --state-dir /var/lib/novelai'

const LORA_KINDS: Record<ComfyLoraKind, string> = { character: '角色', style: '画风', other: '其他' }
const LORA_ARCHES: Record<ComfyLoraArch, string> = { anima: 'Anima', sdxl: 'SDXL', other: '其他' }

/** Label fields plus, for character LoRAs, the bound character preset (stored once, in the preset). */
const LoraEditor = observer(({ store, item, onDone }: { store: ComfyStore; item: ComfyLora; onDone: () => void }) => {
  const [labels, setLabels] = useState<ComfyLoraLabels>({ display_name: item.display_name, kind: item.kind, arch: item.arch, note: item.note })
  const [presetOpen, setPresetOpen] = useState(false)
  const scene = store.scene
  useEffect(() => { if (!scene.characters.length) void scene.loadPresets().catch(() => undefined) }, [scene])
  const bound = scene.characters.filter(preset => preset.anima_lora_name === item.file_name || preset.lora_name === item.file_name)
  const preset = bound[0] ?? null
  const isAnima = (labels.arch ?? item.arch) === 'anima'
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
      <div className="comfy-actions">
        <button className="primary" type="submit" disabled={store.acting}>保存</button>
        <button className="text-action" type="button" onClick={onDone}>关闭</button>
      </div>
    </form>
    {isAnima && <div className="lora-editor-preset">
      <strong>离线去画风切片</strong>
      <span className="subtle">保留本机原文件，在 LoRA 库生成一份去画风切片副本（推荐「组合切片」：丢弃 18–27 层并将 0–17 层 cross_attn × 0.3）。</span>
      <div className="comfy-actions">
        <button className="secondary" type="button" disabled={store.acting}
          onClick={() => void store.sliceLora(item.sha256, 'combobody')}>生成组合切片版（推荐）</button>
        <button className="text-action" type="button" disabled={store.acting}
          onClick={() => void store.sliceLora(item.sha256, 'nostyleleak')}>生成纯降 cross_attn×0.2 版</button>
      </div>
    </div>}
    {labels.kind === 'character' && <div className="lora-editor-preset">
      <strong>关联角色预设</strong>
      <span className="subtle">{preset ? `已绑定「${preset.name}」` : '尚未绑定角色预设'}{bound.length > 1 ? `（另有 ${bound.length - 1} 个预设引用此文件）` : ''}</span>
      {presetOpen
        ? <CharacterForm key={preset?.id ?? 'new'} scene={scene} loras={store.loras} preset={preset} lockLora={isAnima ? 'anima' : 'sdxl'}
            defaults={isAnima
              ? { name: labels.display_name || item.file_name.replace(/\.safetensors$/, ''), anima_lora_name: item.file_name, anima_strength: 1 }
              : { name: labels.display_name || item.file_name.replace(/\.safetensors$/, ''), lora_name: item.file_name, strength: 0.7 }}
            onDone={() => setPresetOpen(false)} />
        : <><p className="scene-ellipsis" title={preset?.positive}>{preset ? <>触发词 <code>{preset.trigger || '—'}</code> · {preset.positive || '（无特征词）'}</> : '—'}</p>
          <button className="secondary" type="button" onClick={() => setPresetOpen(true)}>{preset ? '编辑角色预设' : '新建角色预设'}</button></>}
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
      <strong>上传 LoRA 到本机库（支持 GPT / Gemini 去画风负权、角色或画风权重）</strong>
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
    {uploading && <div className="comfy-actions">
      <progress value={pct} max={100} />
      <span className="subtle">{pct}%（{progress ? `${(progress.loaded / 1024 ** 2).toFixed(1)} / ${(progress.total / 1024 ** 2).toFixed(1)} MiB` : ''}）</span>
      <button className="text-action danger" type="button" onClick={() => abortRef.current?.abort()}>取消上传</button>
    </div>}
    {!uploading && <div className="comfy-actions">
      <button className="primary" type="submit" disabled={!file || !fileName.trim()}><Upload size={14} aria-hidden="true" /> 开始上传入库</button>
      <button className="text-action" type="button" onClick={onDone}>取消</button>
    </div>}
  </form>
})

const LorasTab = observer(({ store }: { store: ComfyStore }) => {
  const [editing, setEditing] = useState('')
  const [uploadingOpen, setUploadingOpen] = useState(false)
  const [archFilter, setArchFilter] = useState<'all' | ComfyLoraArch>('all')
  const [kindFilter, setKindFilter] = useState<'all' | ComfyLoraKind>('all')
  const filtered = store.loras.filter(item =>
    (archFilter === 'all' || item.arch === archFilter) && (kindFilter === 'all' || item.kind === kindFilter))
  const animaCount = store.loras.filter(item => item.arch === 'anima').length
  const sdxlCount = store.loras.filter(item => item.arch === 'sdxl').length
  return <div className="comfy-servers">
    <section className="comfy-card" aria-label="本机 LoRA 库">
      <div className="comfy-card-head">
        <strong>本机 LoRA 库</strong>
        <span className="subtle">共 {store.loras.length} 个（Anima {animaCount} · SDXL {sdxlCount}）</span>
        <button className="primary" type="button" onClick={() => setUploadingOpen(v => !v)}><Upload size={14} aria-hidden="true" /> 上传 LoRA</button>
      </div>
      {uploadingOpen && <LoraUploadPanel store={store} onDone={() => setUploadingOpen(false)} />}
      <div className="comfy-filter-bar">
        <div className="scene-seg" role="group" aria-label="按底模筛选">
          {([['all', '全部'], ['anima', 'Anima'], ['sdxl', 'SDXL']] as const).map(([key, label]) => (
            <button key={key} type="button" className={archFilter === key ? 'active' : ''} onClick={() => setArchFilter(key)}>{label}</button>
          ))}
        </div>
        <div className="scene-seg" role="group" aria-label="按类型筛选">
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
                    onClick={() => { if (window.confirm(`从本机库删除 ${item.file_name}？已上传到 GPU 服务器的副本不受影响。`)) void store.deleteLora(item.sha256) }}>删除</button>
                </td></tr>)}
        </tbody>
      </table> : <p className="subtle">{store.loras.length ? '当前筛选条件下没有 LoRA。' : '本机 LoRA 库为空。'}</p>}
      <details className="comfy-cli-details">
        <summary>命令行导入 / Anima 去画风切片工具</summary>
        <p className="subtle">导入本机 LoRA（文件名含 anima 自动标为 Anima，也可用 --arch 指定）：</p>
        <code className="comfy-code">{LORA_IMPORT}</code>
        <p className="subtle">离线组合切片（去深层 18-27 + 浅层 cross_attn×0.3，生成 *_combobody.safetensors 并可选直接入库）：</p>
        <code className="comfy-code">{LORA_SLICE}</code>
      </details>
    </section>
  </div>
})

// Profiles -----------------------------------------------------------------------------
const emptyModel = (): ComfyModelFile => ({ folder: 'loras', file_name: '', source: '', sha256: null, size: null })
const emptyNode = (): ComfyCustomNode => ({ name: '', git_url: '', ref: null })

const ProfilesTab = observer(({ store }: { store: ComfyStore }) => {
  const [selected, setSelected] = useState<string>('')
  const profile = store.profiles.find(item => item.id === selected)
  return <div className="workflow-layout">
    <aside className="workflow-sidebar" aria-label="环境配置">
      <strong>从预设创建</strong>
      {store.presets.map(preset => <button key={preset.key} className="workflow-list-item" type="button" title={preset.description} disabled={store.acting}
        onClick={() => void store.saveProfile(uniqueName(store.profiles, preset.name), preset.definition).then(created => { if (created) setSelected(created.id) })}>
        <strong>{preset.name}</strong><span>{preset.description}</span></button>)}
      <strong>已保存</strong>
      {store.profiles.map(item => <button key={item.id} type="button" className={item.id === selected ? 'workflow-list-item selected' : 'workflow-list-item'} onClick={() => setSelected(item.id)}>
        <strong>{item.name}</strong><span>{item.definition.models.length} 个模型 · {item.definition.custom_nodes.length} 个节点</span></button>)}
    </aside>
    <div className="workflow-main">{profile ? <ProfileEditor key={profile.id + profile.updated_at} store={store} profile={profile} onDeleted={() => setSelected('')} />
      : <div className="workflow-empty"><p>环境配置定义一台新 GPU 服务器需要安装的 ComfyUI、节点、底模与本机 LoRA。从左侧预设新建，或选择已保存的配置进行编辑。</p></div>}</div>
  </div>
})

function uniqueName(profiles: ComfyProfile[], base: string): string {
  let name = base, index = 2
  while (profiles.some(profile => profile.name === name)) name = `${base} (${index++})`
  return name.slice(0, 80)
}

const ProfileEditor = observer(({ store, profile, onDeleted }: { store: ComfyStore; profile: ComfyProfile; onDeleted: () => void }) => {
  const [name, setName] = useState(profile.name)
  const [definition, setDefinition] = useState<ComfyProfileDefinition>(profile.definition)
  const set = <K extends keyof ComfyProfileDefinition>(key: K, value: ComfyProfileDefinition[K]) => setDefinition(current => ({ ...current, [key]: value }))
  const setModel = (index: number, patch: Partial<ComfyModelFile>) => set('models', definition.models.map((model, i) => i === index ? { ...model, ...patch } : model))
  const setNode = (index: number, patch: Partial<ComfyCustomNode>) => set('custom_nodes', definition.custom_nodes.map((node, i) => i === index ? { ...node, ...patch } : node))
  return <form className="comfy-upload" onSubmit={event => { event.preventDefault(); void store.saveProfile(name.trim(), definition, profile.id) }}>
    <label className="field"><span>名称</span><input value={name} maxLength={80} onChange={event => setName(event.target.value)} /></label>
    <div className="comfy-row">
      <label className="field"><span>HuggingFace 地址</span><input value={definition.hf_endpoint} onChange={event => set('hf_endpoint', event.target.value)} /></label>
      <label className="field"><span>pip 镜像（可空）</span><input value={definition.pip_index_url ?? ''} onChange={event => set('pip_index_url', event.target.value || null)} /></label>
      <label className="field"><span>PyTorch 源</span><input value={definition.torch_index_url} onChange={event => set('torch_index_url', event.target.value)} /></label>
      <label className="field"><span>GitHub 加速前缀（可空）</span><input value={definition.github_proxy ?? ''} placeholder="https://ghproxy.example/" onChange={event => set('github_proxy', event.target.value || null)} /></label>
      <label className="field"><span>ComfyUI 版本（可空=最新）</span><input value={definition.comfyui_ref ?? ''} onChange={event => set('comfyui_ref', event.target.value || null)} /></label>
    </div>
    <h3>模型</h3>
    <table className="comfy-table"><thead><tr><th>目录</th><th>文件名</th><th>来源</th><th>SHA-256</th><th>字节数</th><th /></tr></thead><tbody>
      {definition.models.map((model, index) => <tr key={index}>
        <td><select value={model.folder} aria-label="目录" onChange={event => setModel(index, { folder: event.target.value as ComfyModelFile['folder'] })}>{MODEL_FOLDERS.map(folder => <option key={folder}>{folder}</option>)}</select></td>
        <td><input value={model.file_name} aria-label="文件名" onChange={event => setModel(index, { file_name: event.target.value.trim() })} /></td>
        <td><input value={model.source} aria-label="来源" onChange={event => setModel(index, { source: event.target.value.trim() })} /></td>
        <td><input value={model.sha256 ?? ''} aria-label="SHA-256" onChange={event => setModel(index, { sha256: event.target.value.trim() || null })} /></td>
        <td><input type="number" min={1} value={model.size ?? ''} aria-label="字节数" onChange={event => setModel(index, { size: event.target.value ? Number(event.target.value) : null })} /></td>
        <td><button className="icon-button" type="button" aria-label="移除模型" onClick={() => set('models', definition.models.filter((_, i) => i !== index))}><X size={14} aria-hidden="true" /></button></td></tr>)}
    </tbody></table>
    <button className="text-action" type="button" onClick={() => set('models', [...definition.models, emptyModel()])}><Plus size={14} aria-hidden="true" /> 添加模型</button>
    <h3>本机 LoRA（初始化时上传）</h3>
    {store.loras.length ? <div className="comfy-lora-picks">{store.loras.map(item => <label key={item.sha256} className="check-field">
      <input type="checkbox" checked={(definition.library_loras ?? []).includes(item.sha256)} onChange={event => set('library_loras', event.target.checked
        ? [...(definition.library_loras ?? []), item.sha256] : (definition.library_loras ?? []).filter(sha => sha !== item.sha256))} />
      <span className={`lora-arch-badge ${item.arch}`}>{LORA_ARCHES[item.arch]}</span>
      <span>{item.display_name ? `${item.display_name} · ` : ''}{item.file_name} · {(item.bytes / 1024 ** 2).toFixed(0)} MiB</span></label>)}</div> : <p className="subtle">本机 LoRA 库为空。</p>}
    {(definition.library_loras ?? []).some(sha => !store.loras.some(item => item.sha256 === sha)) && <p className="alert">有已勾选的 LoRA 已不在本机库中，初始化会失败；请取消勾选。</p>}
    <h3>自定义节点</h3>
    <table className="comfy-table"><thead><tr><th>目录名</th><th>Git 地址</th><th>分支/标签</th><th /></tr></thead><tbody>
      {definition.custom_nodes.map((node, index) => <tr key={index}>
        <td><input value={node.name} aria-label="目录名" onChange={event => setNode(index, { name: event.target.value.trim() })} /></td>
        <td><input value={node.git_url} aria-label="Git 地址" onChange={event => setNode(index, { git_url: event.target.value.trim() })} /></td>
        <td><input value={node.ref ?? ''} aria-label="分支或标签" onChange={event => setNode(index, { ref: event.target.value.trim() || null })} /></td>
        <td><button className="icon-button" type="button" aria-label="移除节点" onClick={() => set('custom_nodes', definition.custom_nodes.filter((_, i) => i !== index))}><X size={14} aria-hidden="true" /></button></td></tr>)}
    </tbody></table>
    <button className="text-action" type="button" onClick={() => set('custom_nodes', [...definition.custom_nodes, emptyNode()])}><Plus size={14} aria-hidden="true" /> 添加节点</button>
    <div className="comfy-actions">
      <button className="primary" type="submit" disabled={store.acting || !name.trim()}>保存</button>
      <button className="text-action danger" type="button" disabled={store.acting} onClick={() => { if (window.confirm('删除这个环境配置？')) void store.deleteProfile(profile.id).then(onDeleted) }}><Trash2 size={14} aria-hidden="true" /> 删除</button>
    </div>
  </form>
})
