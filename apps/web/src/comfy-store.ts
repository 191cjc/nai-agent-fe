import { makeAutoObservable, runInAction } from 'mobx'
import type { WorkspaceApi } from './api'
import {
  ComfyApi, comfyErrorText, newId,
  type BindingValue, type ComfyBinding, type ComfyKey, type ComfyLora, type ComfyPreset, type ComfyProfile, type ComfyProfileDefinition,
  type ComfyProvisionJob, type ComfyRequirementResult, type ComfyRun, type ComfyRunDetail, type ComfyServer,
  type ComfyServerInput, type ComfyTemplate, type ComfyTemplateSummary, type SeedMode,
} from './comfy-api'
import { SceneStore, type DraftStorage } from './scene-store'

export type ComfyTab = 'scene' | 'compose' | 'gallery' | 'servers' | 'workflows' | 'profiles'
const POLL_MS = 2000
const MAX_CACHED_IMAGES = 200
const unfinished = (run: { status: string }) => run.status === 'running' || run.status === 'stopping'
const localDraftStorage = (): DraftStorage | null => { try { return globalThis.localStorage ?? null } catch { return null } }

/** Owns the remote-ComfyUI page. Closing only stops observation; server work continues. */
export class ComfyStore {
  open = false
  tab: ComfyTab = 'scene'
  loading = false
  acting = false
  error = ''
  notice = ''
  keys: ComfyKey[] = []
  servers: ComfyServer[] = []
  profiles: ComfyProfile[] = []
  presets: ComfyPreset[] = []
  loras: ComfyLora[] = []
  templates: ComfyTemplateSummary[] = []
  runs: ComfyRun[] = []
  runsNext: number | null = null
  selectedRun: ComfyRunDetail | null = null
  provisionJobs: Record<string, ComfyProvisionJob | null> = {}
  // Compose draft
  serverId = ''
  templateId = ''
  template: ComfyTemplate | null = null
  values: Record<string, BindingValue> = {}
  count = 1
  seedMode: SeedMode = 'random'
  check: ComfyRequirementResult | null = null
  // One-line connect
  connectCommand = ''
  connectConfirm: { fingerprint: string; server: ComfyServer } | null = null
  connectServerId = ''
  readonly scene: SceneStore
  private readonly client: ComfyApi
  private epoch = 0
  private timer: ReturnType<typeof setTimeout> | null = null
  private images = new Map<string, string>()

  constructor(api: WorkspaceApi) {
    this.client = new ComfyApi(api)
    this.scene = new SceneStore({ client: this.client, errorText: comfyErrorText, legacyStorage: localDraftStorage(), onRun: run => this.addRun(run) })
    makeAutoObservable<ComfyStore, 'client' | 'epoch' | 'timer' | 'images'>(this,
      { client: false, epoch: false, timer: false, images: false, scene: false }, { autoBind: true })
  }

  get api(): ComfyApi { return this.client }
  get readyServers(): ComfyServer[] { return this.servers.filter(server => server.status === 'ready') }
  get activeRuns(): ComfyRun[] { return this.runs.filter(unfinished) }

  // Lifecycle ---------------------------------------------------------------------------
  async show(tab?: ComfyTab): Promise<void> {
    this.open = true
    if (tab) this.tab = tab
    if (this.tab === 'scene') void this.scene.loadDraft()
    await this.refreshAll()
    this.schedule()
  }

  close(): void {
    // Closing the page (or logging out) saves pending scene edits right away.
    if (this.open) this.scene.flush()
    this.open = false
    this.epoch += 1
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
  }

  reset(): void {
    this.close()
    this.keys = []; this.servers = []; this.profiles = []; this.presets = []; this.templates = []
    this.runs = []; this.runsNext = null; this.selectedRun = null; this.provisionJobs = {}
    this.serverId = ''; this.templateId = ''; this.template = null; this.values = {}; this.check = null
    this.connectCommand = ''; this.connectConfirm = null; this.connectServerId = ''
    this.error = ''; this.notice = ''
    this.scene.reset()
    for (const url of this.images.values()) URL.revokeObjectURL(url)
    this.images.clear()
  }

  setTab(tab: ComfyTab): void {
    this.tab = tab; this.error = ''; this.notice = ''; this.scene.clearMessages()
    if (tab === 'scene' && this.open) void this.scene.loadDraft()
  }

  private schedule(): void {
    if (this.timer) clearTimeout(this.timer)
    if (!this.open) return
    this.timer = setTimeout(() => { this.timer = null; void this.poll() }, POLL_MS)
  }

  private async poll(): Promise<void> {
    const epoch = this.epoch
    try {
      const work: Promise<unknown>[] = []
      if (this.activeRuns.length || this.tab === 'gallery') work.push(this.loadRuns(0, epoch))
      if (this.selectedRun && unfinished(this.selectedRun)) work.push(this.openRun(this.selectedRun.id, epoch))
      for (const [serverId, job] of Object.entries(this.provisionJobs)) {
        if (job?.status === 'running') work.push(this.loadProvision(serverId, epoch))
      }
      await Promise.all(work)
    } catch {
      // Polling errors are transient; explicit actions report their own failures.
    } finally {
      if (epoch === this.epoch) this.schedule()
    }
  }

  private async guarded<T>(action: () => Promise<T>, notice = ''): Promise<T | undefined> {
    const epoch = this.epoch
    this.acting = true; this.error = ''; this.notice = ''
    try {
      const result = await action()
      runInAction(() => { if (epoch === this.epoch && notice) this.notice = notice })
      return result
    } catch (error) {
      runInAction(() => { if (epoch === this.epoch) this.error = comfyErrorText(error) })
      return undefined
    } finally {
      runInAction(() => { this.acting = false })
    }
  }

  async refreshAll(): Promise<void> {
    const epoch = this.epoch
    this.loading = true; this.error = ''
    try {
      const [keys, servers, profiles, presets, templates, loras] = await Promise.all([
        this.client.keys(), this.client.servers(), this.client.profiles(), this.client.presets(), this.client.templates(),
        this.client.loras()])
      if (epoch !== this.epoch) return
      runInAction(() => {
        this.loras = loras; this.keys = keys; this.servers = servers; this.profiles = profiles; this.presets = presets; this.templates = templates
        if (!this.serverId || !servers.some(server => server.id === this.serverId)) this.serverId = servers.find(s => s.status === 'ready')?.id ?? ''
        if (this.templateId && !templates.some(template => template.id === this.templateId)) { this.templateId = ''; this.template = null }
      })
      await Promise.all([this.loadRuns(0, epoch), this.scene.loadPresets(), ...servers.map(server => this.loadProvision(server.id, epoch))])
      if (!this.template && templates[0]) await this.selectTemplate(templates[0].id)
    } catch (error) {
      runInAction(() => { if (epoch === this.epoch) this.error = comfyErrorText(error) })
    } finally {
      runInAction(() => { this.loading = false })
    }
  }

  // Servers --------------------------------------------------------------------------
  private replaceServer(server: ComfyServer): void {
    const index = this.servers.findIndex(item => item.id === server.id)
    if (index >= 0) this.servers[index] = server
    else this.servers.push(server)
  }

  async saveServer(input: ComfyServerInput, id?: string): Promise<boolean> {
    const server = await this.guarded(() => id ? this.client.updateServer(id, input) : this.client.createServer(input),
      id ? '服务器已保存。' : '服务器已添加，请核对主机密钥指纹后信任。')
    if (server) runInAction(() => this.replaceServer(server))
    return Boolean(server)
  }

  async deleteServer(id: string): Promise<void> {
    const done = await this.guarded(async () => { await this.client.deleteServer(id); return true }, '服务器已删除。')
    if (done) runInAction(() => { this.servers = this.servers.filter(server => server.id !== id); if (this.serverId === id) this.serverId = '' })
  }

  async scanHostKey(id: string): Promise<void> {
    const server = await this.guarded(() => this.client.scanHostKey(id))
    if (server) runInAction(() => this.replaceServer(server))
  }

  async trustHostKey(id: string, fingerprint: string): Promise<void> {
    const server = await this.guarded(() => this.client.trustHostKey(id, fingerprint), '已信任主机密钥。')
    if (server) runInAction(() => { this.replaceServer(server); if (!this.serverId) this.serverId = server.id })
  }

  async probe(id: string): Promise<void> {
    const server = await this.guarded(() => this.client.probe(id), '检测完成。')
    if (server) runInAction(() => this.replaceServer(server))
  }

  // One-line connect -----------------------------------------------------------------
  setConnectCommand(value: string): void { this.connectCommand = value; this.connectConfirm = null }

  /** Paste-an-ssh-command connect; a new host key comes back for confirmation first. */
  async connect(confirm = false): Promise<void> {
    const command = this.connectCommand.trim()
    if (!command) return
    const fingerprint = confirm ? this.connectConfirm?.fingerprint ?? null : null
    const result = await this.guarded(() => this.client.connect(command, fingerprint))
    if (!result) return
    runInAction(() => {
      this.replaceServer(result.server)
      this.connectServerId = result.server.id
      if (result.status === 'needs_confirmation') {
        this.connectConfirm = result.fingerprint ? { fingerprint: result.fingerprint, server: result.server } : null
        if (!result.fingerprint) this.error = '未能读取服务器主机密钥，请确认服务器已开机后重试。'
        return
      }
      this.connectConfirm = null
      if (result.job) this.provisionJobs[result.server.id] = result.job
      if (result.server.status === 'ready') this.serverId = result.server.id
      this.notice = `${result.auto_trusted ? '主机密钥与已信任的相同，已自动信任。' : '已连接。'}正在检查并补齐环境、启动 ComfyUI…`
    })
    this.schedule()
  }

  async stopComfy(id: string): Promise<void> {
    await this.guarded(() => this.client.stopComfy(id), 'ComfyUI 已停止。')
    const server = await this.client.servers().catch(() => null)
    if (server) runInAction(() => { this.servers = server })
  }

  async provision(id: string, mode: 'full' | 'start', profileId: string | null): Promise<void> {
    const job = await this.guarded(() => this.client.provision(id, mode, profileId))
    if (job) { runInAction(() => { this.provisionJobs[id] = job }); this.schedule() }
  }

  async stopProvision(serverId: string): Promise<void> {
    const current = this.provisionJobs[serverId]
    if (!current) return
    const job = await this.guarded(() => this.client.stopProvision(current.id))
    if (job) runInAction(() => { this.provisionJobs[serverId] = job })
  }

  private async loadProvision(serverId: string, epoch = this.epoch): Promise<void> {
    const job = await this.client.latestProvision(serverId)
    if (epoch !== this.epoch) return
    const previous = this.provisionJobs[serverId]
    runInAction(() => { this.provisionJobs[serverId] = job })
    if (previous?.status === 'running' && job && job.status !== 'running') {
      const servers = await this.client.servers().catch(() => null)
      if (servers && epoch === this.epoch) runInAction(() => { this.servers = servers })
    }
  }

  // Profiles ---------------------------------------------------------------------------
  async saveProfile(name: string, definition: ComfyProfileDefinition, id?: string): Promise<ComfyProfile | undefined> {
    const profile = await this.guarded(() => id ? this.client.updateProfile(id, name, definition)
      : this.client.createProfile(name, definition), '环境配置已保存。')
    if (profile) runInAction(() => {
      const index = this.profiles.findIndex(item => item.id === profile.id)
      if (index >= 0) this.profiles[index] = profile
      else this.profiles.push(profile)
    })
    return profile
  }

  async deleteProfile(id: string): Promise<void> {
    const done = await this.guarded(async () => { await this.client.deleteProfile(id); return true }, '环境配置已删除。')
    if (done) runInAction(() => { this.profiles = this.profiles.filter(profile => profile.id !== id) })
  }

  async deleteLora(sha: string): Promise<void> {
    const done = await this.guarded(async () => { await this.client.deleteLora(sha); return true }, 'LoRA 已从本机库删除。')
    if (done) runInAction(() => { this.loras = this.loras.filter(item => item.sha256 !== sha) })
  }

  // Templates --------------------------------------------------------------------------
  async createTemplate(name: string, workflow: unknown, bindings: ComfyBinding[] | null): Promise<ComfyTemplate | undefined> {
    const template = await this.guarded(() => this.client.createTemplate(name, workflow, bindings), '工作流已保存。')
    if (template) {
      runInAction(() => { this.templates = [this.summary(template), ...this.templates] })
      await this.selectTemplate(template.id)
    }
    return template
  }

  async updateTemplate(id: string, name: string, bindings: ComfyBinding[] | null, workflow?: unknown): Promise<ComfyTemplate | undefined> {
    const template = await this.guarded(() => this.client.updateTemplate(id, name, bindings, workflow), '工作流已保存为新版本。')
    if (template) runInAction(() => {
      this.templates = [this.summary(template), ...this.templates.filter(item => item.id !== id)]
      if (this.templateId === id) this.applyTemplate(template)
    })
    return template
  }

  async deleteTemplate(id: string): Promise<void> {
    const done = await this.guarded(async () => { await this.client.deleteTemplate(id); return true }, '工作流已删除（已完成的作图记录保留）。')
    if (done) runInAction(() => {
      this.templates = this.templates.filter(template => template.id !== id)
      if (this.templateId === id) { this.templateId = ''; this.template = null; this.values = {} }
    })
  }

  private summary(template: ComfyTemplate): ComfyTemplateSummary {
    return { id: template.id, name: template.name, current_revision: template.current_revision,
      binding_count: template.bindings.length, created_at: template.created_at, updated_at: template.updated_at }
  }

  // Compose ----------------------------------------------------------------------------
  setServer(id: string): void { this.serverId = id; this.check = null }

  async selectTemplate(id: string): Promise<void> {
    const epoch = this.epoch
    this.templateId = id; this.check = null
    if (!id) { this.template = null; this.values = {}; return }
    try {
      const template = await this.client.template(id)
      if (epoch === this.epoch && this.templateId === id) runInAction(() => this.applyTemplate(template))
    } catch (error) {
      runInAction(() => { if (epoch === this.epoch) this.error = comfyErrorText(error) })
    }
  }

  private applyTemplate(template: ComfyTemplate): void {
    const previous = this.values
    this.template = template
    this.values = Object.fromEntries(template.bindings.map(binding => [binding.key,
      binding.key in previous && typeof previous[binding.key] === typeof binding.default ? previous[binding.key] : binding.default]))
  }

  setValue(key: string, value: BindingValue): void { this.values[key] = value; this.check = null }
  resetValues(): void { if (this.template) { this.values = {}; this.applyTemplate(this.template) } }
  setCount(value: number): void { this.count = Math.max(1, Math.min(500, Math.round(value) || 1)) }
  setSeedMode(mode: SeedMode): void { this.seedMode = mode }

  reuse(run: ComfyRun): void {
    if (run.source_kind === 'scene' || run.template_id === null) { if ('scene' in run) this.openSceneRun(run as ComfyRunDetail); return }
    const templateId = run.template_id
    this.tab = 'compose'
    if (run.server_id) this.serverId = run.server_id
    void this.selectTemplate(templateId).then(() => runInAction(() => {
      for (const [key, value] of Object.entries(run.values)) if (this.template?.bindings.some(b => b.key === key)) this.values[key] = value
      this.seedMode = run.seed_mode; this.count = run.count
    }))
  }

  async checkRequirements(): Promise<void> {
    if (!this.serverId || !this.templateId) return
    const result = await this.guarded(() => this.client.check(this.serverId, this.templateId, this.values))
    if (result) runInAction(() => { this.check = result })
  }

  async submit(): Promise<void> {
    if (!this.serverId || !this.templateId || this.acting) return
    const body = { id: newId(), server_id: this.serverId, template_id: this.templateId, values: { ...this.values },
      count: this.count, seed_mode: this.seedMode }
    const run = await this.guarded(() => this.client.createRun(body), '已加入队列，可在图库查看进度。')
    if (run) this.addRun(run)
  }

  addRun(run: ComfyRunDetail): void {
    this.runs = [run, ...this.runs.filter(item => item.id !== run.id)]
    this.selectedRun = run
    this.schedule()
  }

  /** Load a scene run's frozen scene back into the builder. */
  openSceneRun(run: ComfyRunDetail): void {
    if (!run.scene) { this.error = '这条记录没有保存场景。'; return }
    // Tab first: a draft load it starts then sees the opened scene as a local edit.
    this.setTab('scene')
    this.scene.openScene(run.scene)
    if (run.server_id && this.readyServers.some(server => server.id === run.server_id)) this.serverId = run.server_id
    this.notice = '已在编辑器中打开该场景（可撤销）。'
  }

  // Gallery ----------------------------------------------------------------------------
  async loadRuns(offset = 0, epoch = this.epoch): Promise<void> {
    const page = await this.client.runs(offset)
    if (epoch !== this.epoch) return
    runInAction(() => {
      // Merge so a background refresh of page one keeps older pages the user already loaded.
      const fresh = new Map(page.items.map(item => [item.id, item]))
      const loadedMore = this.runs.length > page.items.length
      const updated = this.runs.map(run => fresh.get(run.id) ?? run)
      const added = page.items.filter(item => !this.runs.some(run => run.id === item.id))
      this.runs = [...updated, ...added].sort((left, right) => right.created_at - left.created_at || right.id.localeCompare(left.id))
      if (offset !== 0 || !loadedMore) this.runsNext = page.next_offset
    })
  }

  async openRun(id: string, epoch = this.epoch): Promise<void> {
    try {
      const run = await this.client.run(id)
      if (epoch !== this.epoch) return
      runInAction(() => {
        if (this.selectedRun === null || this.selectedRun.id === id) this.selectedRun = run
        const index = this.runs.findIndex(item => item.id === id)
        if (index >= 0) this.runs[index] = run
      })
    } catch (error) {
      runInAction(() => { if (epoch === this.epoch) this.error = comfyErrorText(error) })
    }
  }

  selectRun(id: string | null): void {
    this.selectedRun = id ? this.runs.find(run => run.id === id) as ComfyRunDetail ?? null : null
    if (id) void this.openRun(id)
  }

  async stopRun(id: string): Promise<void> {
    const run = await this.guarded(() => this.client.stopRun(id), '已请求停止。')
    if (run) runInAction(() => { if (this.selectedRun?.id === id) this.selectedRun = run; this.runs = this.runs.map(item => item.id === id ? run : item) })
  }

  async deleteRun(id: string): Promise<void> {
    const done = await this.guarded(async () => { await this.client.deleteRun(id); return true }, '记录与图片已删除。')
    if (done) runInAction(() => { this.runs = this.runs.filter(run => run.id !== id); if (this.selectedRun?.id === id) this.selectedRun = null })
  }

  async deleteImage(runId: string, imageId: string): Promise<void> {
    const done = await this.guarded(async () => { await this.client.deleteImage(imageId); return true }, '图片已删除。')
    if (done) { this.forget(`/api/comfy/images/${imageId}`); await this.openRun(runId) }
  }

  /** Object URL for an authenticated image, kept in a small bounded cache. */
  async imageUrl(path: string, signal?: AbortSignal): Promise<string> {
    const cached = this.images.get(path)
    if (cached) { this.images.delete(path); this.images.set(path, cached); return cached }
    const blob = await this.client.image(path, signal)
    const existing = this.images.get(path)
    if (existing) return existing
    const url = URL.createObjectURL(blob)
    this.images.set(path, url)
    while (this.images.size > MAX_CACHED_IMAGES) {
      const [oldest, oldUrl] = this.images.entries().next().value as [string, string]
      this.images.delete(oldest); URL.revokeObjectURL(oldUrl)
    }
    return url
  }

  private forget(path: string): void {
    for (const key of [path, `${path}/thumbnail`]) {
      const url = this.images.get(key)
      if (url) { URL.revokeObjectURL(url); this.images.delete(key) }
    }
  }
}
