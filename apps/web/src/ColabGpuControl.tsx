import { useEffect, useState } from 'react'
import { observer } from 'mobx-react-lite'
import { Check, ChevronDown, Copy, ExternalLink, RefreshCw, Square, X } from 'lucide-react'
import { COLAB_REASONS, COLAB_STATES, type ColabGpu, type ColabStore } from './comfy-colab.ts'
import type { ComfyStore } from './comfy-store'
import { ProvisionJobView, time } from './ComfyShared'

const gib = (bytes: number | null) => bytes === null ? '—' : `${(bytes / 1024 ** 3).toFixed(1)} GiB`

async function copyTextToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // Fall back to temporary textarea selection copy when async clipboard fails.
  }
  try {
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.opacity = '0'
    area.style.pointerEvents = 'none'
    document.body.appendChild(area)
    area.focus()
    area.select()
    const ok = document.execCommand('copy')
    area.remove()
    return ok
  } catch {
    return false
  }
}

const ColabStart = observer(({ colab }: { colab: ColabStore }) => {
  const [gpu, setGpu] = useState<ColabGpu>('A100')
  const start = () => {
    if (window.confirm(`确认申请 Colab ${gpu}？分配成功后会消耗付费算力。\n只申请 ${gpu}，每 5 分钟重试，最多尝试 12 次。关闭页面不会停止申请，取消重试不会释放已分配的 GPU。`)) {
      void colab.start(gpu)
    }
  }
  return <div className="comfy-colab-actions">
    <div className="segmented" role="group" aria-label="申请的 GPU 型号">
      {(['L4', 'A100', 'H100'] as const).map(model => <button type="button" key={model} className={model === gpu ? 'active' : ''}
        aria-pressed={model === gpu} disabled={colab.pending === 'start'} onClick={() => setGpu(model)}>{model}</button>)}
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

export const ColabGpuPill = observer(({ store, open, onToggle }: {
  store: ComfyStore; open: boolean; onToggle: () => void
}) => {
  const colab = store.colab
  const server = store.colabServer ?? store.activeServer
  const healthy = Boolean(server && store.isComfyReady(server))
  const provJob = store.activeProvisionJob
  const state = colab.status?.state
  const gpuTag = colab.status?.gpu ? ` ${colab.status.gpu}` : ''

  const pillTone = store.connectConfirm || provJob?.status === 'running'
    || state === 'requesting' || state === 'waiting' || state === 'authorizing' || state === 'mounted' || state === 'drive_required' || state === 'reuse_available'
    ? 'busy'
    : healthy ? 'ok' : colab.billing ? 'warn' : 'idle'

  const label = store.connectConfirm ? 'Colab · 待确认密钥'
    : provJob?.status === 'running' ? `Colab${gpuTag} · 准备中…`
      : healthy ? `Colab${gpuTag} · 就绪`
        : state === 'authorizing' ? `Colab${gpuTag} · 待授权`
          : state === 'mounted' ? `Colab${gpuTag} · 待连接`
            : state === 'drive_required' ? `Colab${gpuTag} · 待挂 Drive`
              : state === 'reuse_available' ? `Colab${gpuTag} · 可复用`
                : (state === 'requesting' || state === 'waiting') ? `Colab${gpuTag} · 申请中 ${colab.status?.attempt ?? 0}/12`
                  : colab.billing ? `Colab${gpuTag} · 计费中`
                    : 'Colab GPU'

  return <button type="button" className={`comfy-gpu-pill ${pillTone}`} aria-expanded={open}
    onClick={onToggle} title="Colab GPU 连接与状态控制">
    <span className="comfy-gpu-dot" aria-hidden="true" />
    <span>{label}</span>
    <ChevronDown size={14} aria-hidden="true" />
  </button>
})

/** Pure Colab GPU control popover anchored to the global header. */
export const ColabGpuPopover = observer(({ store, onClose }: { store: ComfyStore; onClose: () => void }) => {
  const { colab } = store
  const { status, pending, error } = colab
  const requestId = status?.request_id
  const server = store.colabServer ?? store.servers.find(item => item.id === store.connectServerId) ?? null
  const job = server ? store.provisionJobs[server.id] : null
  const probe = server?.probe ?? null
  const runningProvision = job?.status === 'running'

  useEffect(() => {
    void store.ensureOpen()
    return colab.dismissConsent
  }, [store, colab])

  const [copiedRequestId, setCopiedRequestId] = useState<string | null>(null)
  const [manualLink, setManualLink] = useState<string | null>(null)

  useEffect(() => {
    if (status?.state !== 'mounted' && store.connectConfirm?.colab) store.dismissConnectConfirm()
  }, [status?.state, store])

  useEffect(() => {
    if (status?.state !== 'authorizing' || !requestId) {
      setCopiedRequestId(null)
      setManualLink(null)
    } else if (copiedRequestId && copiedRequestId !== requestId) {
      setCopiedRequestId(null)
      setManualLink(null)
    }
  }, [status?.state, requestId, copiedRequestId])

  const copyConsent = async (id: string) => {
    setManualLink(null)
    const outcome = await colab.copyConsent(id, copyTextToClipboard)
    if (!outcome) {
      setCopiedRequestId(null)
      return
    }
    if (outcome.copied) {
      setCopiedRequestId(id)
      setManualLink(null)
    } else {
      setCopiedRequestId(null)
      setManualLink(outcome.fallbackUrl)
    }
  }

  const label = status ? COLAB_STATES[status.state] : error ? '状态未知' : '查询中…'
  const showAttempt = Boolean(status && (status.attempt > 0 || colab.cancellable))

  return <section className="comfy-gpu-popover" aria-label="Colab GPU 控制">
    <div className="popover-head">
      <div className="popover-head-title">
        <strong>Colab GPU</strong>
        <span role="status" className="comfy-colab-status" data-state={status?.state}>
          {status?.gpu && `${status.gpu} · `}{label}{showAttempt && ` · 尝试 ${status?.attempt}/12`}
        </span>
      </div>
      <div className="popover-head-actions">
        <button type="button" className="icon-button" title="刷新 Colab 状态" aria-label="刷新 Colab 状态"
          disabled={!!pending} onClick={colab.refresh}><RefreshCw size={14} aria-hidden="true" /></button>
        <button type="button" className="icon-button" aria-label="收起 Colab 面板" onClick={onClose}><X size={15} aria-hidden="true" /></button>
      </div>
    </div>

    <div className="comfy-colab">
      {error && <p className="alert" role="alert">{error}</p>}
      {store.error && <p className="alert" role="alert">{store.error}</p>}
      {store.notice && <p className="comfy-notice" role="status">{store.notice}</p>}

      {status?.state === 'disabled' ? (
        <p className="subtle">当前账号未启用 Colab GPU 控制功能。如需申请或复用 Colab 算力，请先在后端配置授权账号。</p>
      ) : <>
        {status && (status.reason || status.retry_at) && <p className="subtle">
          {status.reason && COLAB_REASONS[status.reason]}{status.reason && status.retry_at && ' · '}
          {status.retry_at && <>下次重试 <time dateTime={status.retry_at}>{new Date(status.retry_at).toLocaleTimeString('zh-CN', { hour12: false })}</time></>}
        </p>}

        {colab.billing && (colab.ready ? <p className="subtle">GPU 正在计费，ComfyUI 已就绪。</p> : <p className="comfy-colab-billing" role="alert">
          {!status || status.state === 'blocked' || status.state === 'external' || status.state === 'reuse_available' || status.state === 'failed'
            ? 'GPU 可能仍在计费，请核对 Colab 会话。' : 'GPU 已开始计费，尚不能作图。'}关闭页面不会释放 GPU。
        </p>)}

        {colab.reuseRequestId && <div className="comfy-colab-row">
          <p className="subtle">SSH 2302 · 不申请或释放 GPU</p>
          <ColabReuse store={store} requestId={colab.reuseRequestId} />
        </div>}

        {colab.startable && <ColabStart colab={colab} />}
        {(colab.startable || colab.cancellable) && <p className="prompt-hint">每 5 分钟重试，最多 12 次，不切换型号。</p>}

        {(colab.cancellable || status?.state === 'stopping' || status?.state === 'cancelled') && <div className="comfy-colab-row">
          <p className="subtle">取消只停止重试，不释放 GPU。</p>
          {colab.cancellable && <button type="button" className="text-action danger" disabled={!!pending} onClick={colab.cancel}>
            <Square size={12} aria-hidden="true" />{pending === 'cancel' ? '停止中…' : '取消重试'}
          </button>}
        </div>}

        {status?.state === 'drive_required' && <div className="comfy-colab-row">
          <p className="subtle">使用当前 GPU，不重新申请。</p>
          <button type="button" className="primary" disabled={!!pending} onClick={colab.mount}>
            {pending === 'mount' ? '提交中…' : status.reason ? '重新挂载 Google Drive' : '挂载 Google Drive'}
          </button>
        </div>}

        {status?.state === 'authorizing' && requestId && <div className="comfy-colab-auth">
          <div className="comfy-colab-actions">
            <button type="button" className={colab.canConfirm ? 'secondary' : 'primary'} disabled={!!pending}
              onClick={() => { setManualLink(null); void colab.consent(requestId, window.open.bind(window)) }}>
              <ExternalLink size={14} aria-hidden="true" />{pending === 'consent' ? '核对中…' : colab.canConfirm ? '重新打开授权页' : '前往 Google 授权'}
            </button>
            <button type="button" className="secondary" disabled={!!pending}
              onClick={() => void copyConsent(requestId)}>
              {copiedRequestId === requestId ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
              {pending === 'copy' ? '获取中…' : copiedRequestId === requestId ? '已复制链接' : '复制授权链接'}
            </button>
            <button type="button" className={colab.canConfirm ? 'primary' : 'secondary'} disabled={!!pending || !colab.canConfirm}
              onClick={() => { setManualLink(null); setCopiedRequestId(null); void colab.confirm(requestId) }}>
              {pending === 'confirm' ? '确认中…' : '我已完成授权'}
            </button>
          </div>
          {manualLink && <div className="comfy-colab-copy-fallback">
            <input type="text" readOnly value={manualLink} aria-label="Google Drive 授权链接"
              onFocus={event => event.currentTarget.select()} onClick={event => event.currentTarget.select()} />
            <p className="subtle">未能自动写入剪贴板，请手动复制上方链接并在已登录 Google 的浏览器打开，完成后点击「我已完成授权」。</p>
          </div>}
        </div>}

        {colab.mounted && <div className="comfy-colab-row">
          <p className="subtle">Anima v1.0 · SSH 2302</p>
          <button type="button" className="primary" disabled={!store.canConnectColab || !!store.connectConfirm}
            onClick={() => void store.connect('colab')}>连接 Anima</button>
        </div>}
      </>}
    </div>

    {store.connectConfirm && (!store.connectConfirm.colab || colab.mounted) && <div className="comfy-hostkey">
      <p>首次连接 {store.connectConfirm.server.host}:{store.connectConfirm.server.port}，请核对指纹：<code>{store.connectConfirm.fingerprint}</code></p>
      <div className="action-row">
        <button className="primary" type="button" disabled={store.acting || (store.connectConfirm.colab && !store.canConnectColab)}
          onClick={() => void store.connect('confirm')}>信任并连接</button>
        <button className="text-action" type="button" disabled={store.acting} onClick={store.dismissConnectConfirm}>取消</button>
      </div>
    </div>}

    {server && server.status === 'ready' && <div className="colab-runtime-meta">
      {probe && <dl className="comfy-probe compact">
        <div><dt>GPU</dt><dd>{probe.gpu_name ? `${probe.gpu_name} · ${Math.round((probe.gpu_memory_mib ?? 0) / 1024)} GB` : '—'}</dd></div>
        <div><dt>空闲磁盘</dt><dd>{gib(probe.disk_free_bytes)}</dd></div>
        <div><dt>检测时间</dt><dd>{time(server.probed_at)}</dd></div>
      </dl>}
      <div className="action-row">
        <button className="secondary" type="button" disabled={store.acting || runningProvision} onClick={() => void store.probe(server.id)}>检测环境</button>
        {probe?.comfyui_running && <button className="text-action danger" type="button" disabled={store.acting || runningProvision}
          onClick={() => void store.stopComfy(server.id)}>停止 ComfyUI</button>}
      </div>
    </div>}

    {server && job && <details className="scene-job" open={job.status !== 'succeeded'}>
      <summary>准备进度（{job.status === 'running' ? '进行中' : job.status === 'succeeded' ? '已完成' : job.status === 'stopped' ? '已停止' : '异常'}）</summary>
      <ProvisionJobView store={store} serverId={server.id} job={job} />
    </details>}
  </section>
})
