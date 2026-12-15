import { makeAutoObservable, runInAction } from 'mobx'
import type { ComfyApi } from './comfy-api'

export const COLAB_STATES = {
  disabled: '未启用', idle: '未申请', requesting: '正在申请', waiting: '等待重试', stopping: '正在停止重试',
  cancelled: '已停止重试', exhausted: '已达尝试上限', external: '外部任务管理中（只读）', allocated: 'GPU 已分配',
  reuse_available: '现有 GPU 待确认复用',
  bridging: '正在建立 SSH 连接并核对 GPU', checking_drive: 'SSH 已验证，正在检查云端硬盘',
  drive_required: '需挂载 Google Drive', mounting: '正在挂载 Google Drive', authorizing: '等待本人授权 Google Drive',
  verifying_drive: '正在验证挂载', mounted: 'Google Drive 已挂载', provisioning: '正在初始化并检查 ComfyUI',
  ready: 'ComfyUI 已就绪，可以作图', failed: '申请失败', blocked: '已暂停，需核对会话',
}

export const COLAB_REASONS = {
  capacity: 'Colab 暂未分配 GPU', timeout: '申请超时', session_unknown: '无法确认现有会话', conflict: '已有其他会话或任务',
  controller_unavailable: '申请服务暂不可用', allocation_failed: '未能分配 GPU', bridge_failed: 'SSH 桥接失败',
  gpu_mismatch: '实际 GPU 与申请型号不符', interrupted: '任务已中断',
  drive_unavailable: '未能验证现有 Google Drive 原生挂载', consent_expired: '授权请求已过期，请重新挂载',
  mount_failed: '未能验证 Google Drive 挂载', runtime_changed: 'Colab 运行时已变更',
  provision_failed: 'ComfyUI 初始化未完成', training_active: '训练正在进行中',
  gpu_busy: 'GPU 正忙，请等待任务结束', website_login_failed: '网站 SSH 密钥登录或主机指纹校验失败',
}

export type ColabGpu = 'L4' | 'A100' | 'H100'
export interface ColabStatus {
  state: keyof typeof COLAB_STATES
  gpu: ColabGpu | null
  attempt: number
  retry_at: string | null
  reason: keyof typeof COLAB_REASONS | null
  billing: boolean
  request_id: string | null
}

export function checkedColabStatus(value: unknown): ColabStatus {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    const { state, gpu, attempt, retry_at, reason, billing, request_id } = value as Partial<ColabStatus>
    const requiresId = state === 'authorizing' || state === 'reuse_available'
    if (typeof state === 'string' && Object.hasOwn(COLAB_STATES, state)
      && typeof billing === 'boolean'
      && ((!requiresId && request_id === null)
        || (requiresId && typeof request_id === 'string' && /^[0-9a-f]{32}$/.test(request_id)))
      && (gpu === null || gpu === 'L4' || gpu === 'A100' || gpu === 'H100')
      && typeof attempt === 'number' && Number.isInteger(attempt) && attempt >= 0 && attempt <= 12
      && (retry_at === null || (typeof retry_at === 'string' && /T.*(?:Z|[+-]\d\d:\d\d)$/.test(retry_at) && Number.isFinite(Date.parse(retry_at))))
      && (reason === null || (typeof reason === 'string' && Object.hasOwn(COLAB_REASONS, reason)))) {
      return { state, gpu, attempt, retry_at, reason, billing, request_id }
    }
  }
  throw new Error('Colab 状态无效')
}

function consentUrl(value: unknown): string {
  if (value && typeof value === 'object' && 'url' in value && typeof value.url === 'string'
    && value.url.startsWith('https://accounts.google.com/') && !/[\s\\#]/.test(value.url)) {
    const url = new URL(value.url)
    if (url.origin === 'https://accounts.google.com' && !url.username && !url.password) return value.url
  }
  throw new Error('授权地址无效')
}

type ColabClient = Pick<ComfyApi, 'colab' | 'startColab' | 'cancelColab' | 'reuseColab' | 'mountColabDrive' | 'colabDriveConsent' | 'confirmColabDrive'>
type ConsentTab = Pick<Window, 'closed' | 'close' | 'opener'> & {
  document: {
    body: Pick<HTMLElement, 'textContent'>
    createElement(name: 'a'): Pick<HTMLAnchorElement, 'href' | 'referrerPolicy' | 'rel' | 'target' | 'click'>
  }
}

export class ColabStore {
  status: ColabStatus | null = null
  pending: 'refresh' | 'start' | 'cancel' | 'reuse' | 'mount' | 'consent' | 'copy' | 'confirm' | null = null
  billing = false
  error = ''
  private openedRequest: string | null = null
  private readonly client: ColabClient
  private controller: AbortController | null = null
  private timer: ReturnType<typeof setTimeout> | null = null
  private watching = false
  private epoch = 0

  constructor(client: ColabClient) {
    this.client = client
    makeAutoObservable<ColabStore, 'client' | 'controller' | 'timer' | 'watching' | 'epoch'>(this,
      { client: false, controller: false, timer: false, watching: false, epoch: false }, { autoBind: true })
  }

  get startable(): boolean {
    const state = this.status?.state
    return !this.billing && (state === 'idle' || state === 'cancelled' || state === 'exhausted' || state === 'failed')
  }

  get cancellable(): boolean { return this.status?.state === 'requesting' || this.status?.state === 'waiting' }
  get mounted(): boolean { return this.status?.state === 'mounted' }
  get ready(): boolean { return this.status?.state === 'ready' }
  get reuseRequestId(): string | null { return this.status?.state === 'reuse_available' ? this.status.request_id : null }
  get canConfirm(): boolean {
    return this.status?.state === 'authorizing' && !!this.openedRequest && this.openedRequest === this.status.request_id
  }

  get connectionHint(): string {
    const status = this.status
    if (status?.state === 'disabled') return '当前账号未启用 Colab 作图，无法连接 2302。'
    if (this.pending === 'reuse') return '正在核验现有 GPU、网站 SSH 登录和 Google Drive 挂载。'
    if (this.pending === 'refresh' || !status) return this.error || '正在查询 Colab 状态，请稍候。'
    if (status.state === 'external') return '外部任务正在管理 2302，当前只读，不能连接。'
    if (this.mounted) return ''
    if (status.reason) return COLAB_REASONS[status.reason]
    if (this.reuseRequestId) return '外部训练和最终核验结束、队列清空后，才能复用现有 GPU。'
    if (this.ready) return 'ComfyUI 已就绪，无需重复连接。'
    return `2302 暂不能连接：${COLAB_STATES[status.state]}。`
  }

  open(): Promise<void> {
    this.watching = true
    return this.refresh()
  }

  close(): void {
    this.watching = false
    this.epoch += 1
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    if (this.pending === 'refresh' || this.pending === 'consent' || this.pending === 'copy') this.abort()
    this.status = null
    this.openedRequest = null
    this.billing = false
    this.error = ''
  }

  reset(): void {
    this.close()
    this.abort()
  }

  dismissConsent(): void {
    this.openedRequest = null
    if (this.pending === 'consent' || this.pending === 'copy') {
      this.abort()
      void this.refresh()
    }
  }

  private abort(): void {
    this.controller?.abort()
    this.controller = null
    this.pending = null
  }

  refresh(): Promise<void> { return this.request('refresh', signal => this.client.colab(signal)) }

  refreshAfterProvision(): void {
    if (this.pending === 'refresh') this.abort()
    void this.refresh()
  }

  async start(gpu: ColabGpu): Promise<void> {
    if (!this.startable || (gpu !== 'L4' && gpu !== 'A100' && gpu !== 'H100')) return
    await this.request('start', signal => this.client.startColab(gpu, signal))
  }

  async cancel(): Promise<void> {
    if (!this.cancellable) return
    await this.request('cancel', signal => this.client.cancelColab(signal))
  }

  async reuse(requestId: string, confirmFinished: (message: string) => boolean): Promise<void> {
    if (!this.watching || this.pending || !this.reuseRequestId || requestId !== this.reuseRequestId) return
    if (!confirmFinished('确认外部训练和最终核验均已结束，且没有正在运行或排队的任务？\n仅核对并复用现有 GPU（SSH 2302），不申请或释放 GPU，不挂载或授权 Google Drive。')) return
    if (requestId !== this.reuseRequestId) return
    await this.request('reuse', signal => this.client.reuseColab(requestId, signal))
  }

  async mount(): Promise<void> {
    if (this.status?.state !== 'drive_required') return
    await this.request('mount', signal => this.client.mountColabDrive(signal))
  }

  async consent(requestId: string, openWindow: (url: string, target: string) => ConsentTab | null): Promise<void> {
    if (!this.watching || this.pending || this.status?.state !== 'authorizing' || requestId !== this.status.request_id) return
    let tab: ConsentTab | null
    try { tab = openWindow('about:blank', '_blank') } catch { tab = null }
    if (!tab || tab.closed) {
      this.error = '未能打开授权页，请允许此网站弹出窗口后重试。'
      return
    }
    await this.request('consent', async signal => {
      const close = () => tab.close()
      let navigated = false
      signal.addEventListener('abort', close, { once: true })
      try {
        tab.opener = null
        if (tab.opener !== null) throw new Error('无法安全打开授权页')
        const page = tab.document
        page.body.textContent = '正在核对 Google Drive 授权请求…'
        const url = consentUrl(await this.client.colabDriveConsent(requestId, signal))
        signal.throwIfAborted()
        const status = await this.client.colab(signal)
        signal.throwIfAborted()
        if (status.state !== 'authorizing' || status.request_id !== requestId || this.status?.request_id !== requestId) return status
        if (tab.closed || tab.opener !== null || tab.document !== page) throw new Error('授权页已关闭或变更')
        const link = page.createElement('a')
        link.target = '_self'
        link.referrerPolicy = 'no-referrer'
        link.rel = 'noopener noreferrer'
        link.href = url
        link.click()
        navigated = true
        runInAction(() => { this.openedRequest = requestId })
        return status
      } finally {
        signal.removeEventListener('abort', close)
        if (!navigated && !signal.aborted) close()
      }
    })
  }

  async copyConsent(
    requestId: string,
    copyText: (url: string) => Promise<boolean>,
  ): Promise<{ copied: boolean; fallbackUrl: string | null } | null> {
    if (!this.watching || this.pending || this.status?.state !== 'authorizing' || requestId !== this.status.request_id) return null
    let result: { copied: boolean; fallbackUrl: string | null } | null = null
    await this.request('copy', async signal => {
      const url = consentUrl(await this.client.colabDriveConsent(requestId, signal))
      signal.throwIfAborted()
      const status = await this.client.colab(signal)
      signal.throwIfAborted()
      if (status.state !== 'authorizing' || status.request_id !== requestId || this.status?.request_id !== requestId) return status
      const copied = await copyText(url).catch(() => false)
      signal.throwIfAborted()
      result = { copied, fallbackUrl: copied ? null : url }
      runInAction(() => { this.openedRequest = requestId })
      return status
    })
    return result
  }

  async confirm(requestId: string): Promise<void> {
    if (!this.canConfirm || requestId !== this.openedRequest) return
    await this.request('confirm', signal => this.client.confirmColabDrive(requestId, signal))
  }

  private async request(action: NonNullable<ColabStore['pending']>, send: (signal: AbortSignal) => Promise<ColabStatus>): Promise<void> {
    if (!this.watching || this.pending) return
    if (this.timer) clearTimeout(this.timer)
    const epoch = this.epoch
    const controller = new AbortController()
    this.controller = controller
    this.pending = action
    const timeout = setTimeout(() => controller.abort(), action === 'refresh' || action === 'reuse' ? 75_000 : 30_000)
    let status: ColabStatus | null = null
    let staleOffer = false
    try {
      status = await send(controller.signal)
      controller.signal.throwIfAborted()
    } catch (error) {
      staleOffer = action === 'reuse' && typeof error === 'object' && error !== null && 'status' in error && error.status === 409
      status = null
    } finally {
      clearTimeout(timeout)
    }
    if (this.controller !== controller) return
    runInAction(() => {
      this.controller = null
      this.pending = null
      if (this.epoch !== epoch) {
        if (this.watching) void this.refresh()
        return
      }
      if (action === 'confirm' || status?.state !== 'authorizing' || this.openedRequest !== status.request_id) this.openedRequest = null
      this.billing = status?.billing ?? (this.billing || action === 'start' || action === 'reuse' || this.cancellable)
      this.status = status
      this.error = status ? '' : action === 'refresh' ? '无法读取状态，请稍后刷新。'
        : staleOffer ? '复用请求已失效，请刷新 Colab 状态后重新确认。'
        : action === 'consent' ? '无法打开 Google 授权页，正在核对状态。'
        : action === 'copy' ? '无法获取 Google 授权链接，正在核对状态。' : '操作结果未知，正在核对状态。'
      if (status?.state === 'disabled') return
      const interval = !status || this.cancellable || ['stopping', 'allocated', 'bridging', 'checking_drive', 'mounting',
        'authorizing', 'verifying_drive', 'provisioning'].includes(status.state) ? 5000 : 15000
      this.timer = setTimeout(this.refresh, interval)
    })
  }
}
