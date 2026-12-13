import { makeAutoObservable, runInAction } from 'mobx'
import type { ComfyApi } from './comfy-api'

export const COLAB_STATES = {
  disabled: '未启用', idle: '未申请', requesting: '正在申请', waiting: '等待重试', stopping: '正在停止重试',
  cancelled: '已停止重试', exhausted: '已达尝试上限', external: '外部任务进行中（只读）', allocated: 'GPU 已分配',
  bridging: '正在建立 SSH 连接并核对 GPU', checking_drive: 'SSH 已验证，正在检查云端硬盘',
  drive_required: '需挂载 Google Drive', mounting: '正在挂载 Google Drive', authorizing: '等待本人授权 Google Drive',
  verifying_drive: '正在验证挂载', mounted: 'Google Drive 已挂载', provisioning: '正在初始化并检查 ComfyUI',
  ready: 'ComfyUI 已就绪，可以作图', failed: '申请失败', blocked: '已暂停，需核对会话',
}

export const COLAB_REASONS = {
  capacity: 'Colab 暂未分配 GPU', timeout: '申请超时', session_unknown: '无法确认现有会话', conflict: '已有其他会话或任务',
  controller_unavailable: '申请服务暂不可用', allocation_failed: '未能分配 GPU', bridge_failed: 'SSH 桥接失败',
  gpu_mismatch: '实际 GPU 与申请型号不符', interrupted: '任务已中断',
  drive_unavailable: '无法访问 Google Drive', consent_expired: '授权请求已过期，请重新挂载',
  mount_failed: '未能验证 Google Drive 挂载', runtime_changed: 'Colab 运行时已变更',
  provision_failed: 'ComfyUI 初始化失败', training_active: '训练正在进行中',
}

export type ColabGpu = 'A100' | 'H100'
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
    if (typeof state === 'string' && Object.hasOwn(COLAB_STATES, state)
      && typeof billing === 'boolean'
      && ((request_id === null && state !== 'authorizing')
        || (typeof request_id === 'string' && state === 'authorizing' && /^[0-9a-f]{32}$/.test(request_id)))
      && (gpu === null || gpu === 'A100' || gpu === 'H100')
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

type ColabClient = Pick<ComfyApi, 'colab' | 'startColab' | 'cancelColab' | 'mountColabDrive' | 'colabDriveConsent' | 'confirmColabDrive'>
type ConsentTab = Pick<Window, 'closed' | 'close' | 'opener'> & {
  document: {
    body: Pick<HTMLElement, 'textContent'>
    createElement(name: 'a'): Pick<HTMLAnchorElement, 'href' | 'referrerPolicy' | 'rel' | 'target' | 'click'>
  }
}

export class ColabStore {
  status: ColabStatus | null = null
  pending: 'refresh' | 'start' | 'cancel' | 'mount' | 'consent' | 'confirm' | null = null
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
  get canConfirm(): boolean { return !!this.openedRequest && this.openedRequest === this.status?.request_id }

  open(): Promise<void> {
    this.watching = true
    return this.refresh()
  }

  close(): void {
    this.watching = false
    this.epoch += 1
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    if (this.pending === 'refresh' || this.pending === 'consent') this.abort()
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
    if (this.pending === 'consent') {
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

  async start(gpu: ColabGpu): Promise<void> {
    if (!this.startable || (gpu !== 'A100' && gpu !== 'H100')) return
    await this.request('start', signal => this.client.startColab(gpu, signal))
  }

  async cancel(): Promise<void> {
    if (!this.cancellable) return
    await this.request('cancel', signal => this.client.cancelColab(signal))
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
        if (status.request_id !== requestId || this.status?.request_id !== requestId) return status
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
    const timeout = setTimeout(() => controller.abort(), action === 'refresh' ? 75_000 : 30_000)
    let status: ColabStatus | null = null
    try {
      status = await send(controller.signal)
      controller.signal.throwIfAborted()
    } catch {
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
      if (action === 'confirm' || this.openedRequest !== status?.request_id) this.openedRequest = null
      this.billing = status?.billing ?? (this.billing || action === 'start' || this.cancellable)
      this.status = status
      this.error = status ? '' : action === 'refresh' ? '无法读取状态，请稍后刷新。'
        : action === 'consent' ? '无法打开 Google 授权页，正在核对状态。' : '操作结果未知，正在核对状态。'
      if (status?.state === 'disabled') return
      const interval = !status || this.cancellable || ['stopping', 'allocated', 'bridging', 'checking_drive', 'mounting',
        'authorizing', 'verifying_drive', 'provisioning'].includes(status.state) ? 5000 : 15000
      this.timer = setTimeout(this.refresh, interval)
    })
  }
}
