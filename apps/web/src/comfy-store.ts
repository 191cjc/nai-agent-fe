import { mergeComfyRunVariantScene } from './recipe-adapter'
import { makeAutoObservable, runInAction } from 'mobx'
import type { GenerationView, WorkspaceApi } from './api'
import {
  ComfyApi, comfyErrorText, retentionPending,
  TRAINING_ACTIVE, type ComfyKey, type ComfyLora, type ComfyLoraArch, type ComfyLoraKind, type ComfyLoraLabels, type ComfyLoraSliceRecipe, type ComfyPreset, type ComfyTraining, type ComfyProfile, type ComfyProfileDefinition,
  type ComfyImage, type ComfyProvisionJob, type ComfyRun, type ComfyTrainingSet, type ComfyRunDetail, type ComfyServer, type ComfyServerInput,
} from './comfy-api'
import { ColabStore } from './comfy-colab.ts'
import { ANIMA_STYLE_LORA, isAnimaCheckpoint } from './scene-geometry.ts'
import { SceneStore, type DraftStorage } from './scene-store'
import { COLAB_COMMAND, isColabCommand, isColabServer, isSavedCommand, localServerStorage, rememberedServerId, saveServerId, sshCommand, type ServerStorage } from './comfy-server-memory.ts'

export type ComfyTab = 'scene' | 'gallery' | 'loras' | 'training' | 'servers' | 'profiles'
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
  trainings: ComfyTraining[] = []
  retryingRetentionId: string | null = null
  private trainingRevision = 0
  trainingSets: ComfyTrainingSet[] = []
  /** The training-set zip being uploaded (progress), or null. */
  setUpload: { name: string; loaded: number; total: number } | null = null
  runs: ComfyRun[] = []
  runsNext: number | null = null
  selectedRun: ComfyRunDetail | null = null
  provisionJobs: Record<string, ComfyProvisionJob | null> = {}
  // Server used by the scene builder
  private selectedServerId = ''
  private preferredServerId: string | null = null
  // One-line connect
  connectCommand = ''
  private manualProfile: 'anima' | 'anima-mirror' = 'anima'
  connectConfirm: { fingerprint: string; server: ComfyServer; colab: boolean } | null = null
  connectServerId = ''
  readonly colab: ColabStore
  readonly scene: SceneStore
  readonly client: ComfyApi
  private epoch = 0
  private timer: ReturnType<typeof setTimeout> | null = null
  private images = new Map<string, string>()
  private uploadController: AbortController | null = null

  private readonly storage: ServerStorage | null
  private readonly onShow: (tab: ComfyTab) => void

  constructor(api: WorkspaceApi, storage: ServerStorage | null = localServerStorage(), onShow: (tab: ComfyTab) => void = () => {}) {
    this.client = new ComfyApi(api)
    this.colab = new ColabStore(this.client)
    this.storage = storage
    this.onShow = onShow
    this.scene = new SceneStore({ client: this.client, library: () => this.loras, errorText: comfyErrorText, legacyStorage: localDraftStorage(), onRun: run => this.addRun(run) })
    makeAutoObservable<ComfyStore, 'client' | 'epoch' | 'timer' | 'images' | 'storage' | 'uploadController' | 'onShow'>(this,
      { client: false, epoch: false, timer: false, images: false, scene: false, colab: false, storage: false, uploadController: false, onShow: false }, { autoBind: true })
  }

  get api(): ComfyApi { return this.client }
  get colabServer(): ComfyServer | null { return this.servers.find(isColabServer) ?? null }
  isComfyReady(server: ComfyServer): boolean {
    if (!isColabServer(server)) return !!server.probe?.comfyui_ready
    return server.status === 'ready' && server.comfy_port === 8188 && this.colab.ready
  }
  get readyServers(): ComfyServer[] {
    return this.servers.filter(server => server.status === 'ready' && (!isColabServer(server) || this.isComfyReady(server)))
  }
  get activeServer(): ComfyServer | null { return this.servers.find(server => server.id === this.selectedServerId) ?? null }
  get serverId(): string {
    const server = this.activeServer
    if (!server || (isColabServer(server) && !this.isComfyReady(server))) return ''
    return server.id
  }
  get activeProvisionJob(): ComfyProvisionJob | null {
    const id = this.connectServerId || this.serverId
    return id ? this.provisionJobs[id] ?? null : null
  }
  get activeRuns(): ComfyRun[] { return this.runs.filter(unfinished) }
  get activeTrainings(): ComfyTraining[] { return this.trainings.filter(item => TRAINING_ACTIVE.includes(item.status)) }
  get initializationProfiles(): ComfyProfile[] {
    return this.profiles.filter(profile => profile.definition.models.some(model =>
      ['diffusion_models', 'unet', 'checkpoints'].includes(model.folder) && isAnimaCheckpoint(model.file_name)))
  }

  // Lifecycle ---------------------------------------------------------------------------
  async show(tab?: ComfyTab): Promise<void> {
    this.open = true
    if (tab) this.tab = tab
    this.onShow(this.tab)
    if (this.tab === 'scene') void this.scene.loadDraft()
    void this.loadTrainings().catch(() => undefined)
    await this.refreshAll()
    this.schedule()
  }

  /** Open the store in the background (e.g. from the global Colab GPU pill) without switching pages. */
  async ensureOpen(): Promise<void> {
    if (this.open) return
    this.open = true
    void this.loadTrainings().catch(() => undefined)
    await this.refreshAll()
    this.schedule()
  }

  /** Open the scene tab with a stored NovelAI image as the repaint base. */
  async repaintFrom(job: GenerationView, imageIndex: number): Promise<void> {
    const shown = this.show('scene')
    await this.scene.useBase(job, imageIndex)
    await shown
  }

  close(): void {
    // Closing the page (or logging out) saves pending scene edits right away.
    if (this.open) this.scene.flush()
    this.open = false
    this.retryingRetentionId = null
    this.colab.close()
    if (this.connectConfirm?.colab) this.connectConfirm = null
    this.epoch += 1
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
  }

  reset(): void {
    this.close()
    this.colab.reset()
    this.keys = []; this.servers = []; this.profiles = []; this.presets = []
    this.cancelTrainingSetUpload()
    this.runs = []; this.trainings = []; this.trainingSets = []; this.runsNext = null; this.selectedRun = null; this.provisionJobs = {}
    this.selectedServerId = ''
    this.preferredServerId = null
    this.connectCommand = ''; this.connectConfirm = null; this.connectServerId = ''
    this.error = ''; this.notice = ''
    this.scene.reset()
    for (const url of this.images.values()) URL.revokeObjectURL(url)
    this.images.clear()
  }

  setTab(tab: ComfyTab): void {
    this.tab = tab; this.error = ''; this.notice = ''; this.scene.clearMessages()
    if (this.open) this.onShow(tab)
    if (tab === 'scene' && this.open) void this.scene.loadDraft()
    if (tab === 'training' && this.open) {
      void this.loadTrainings().catch(() => undefined)
    }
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
      if (this.activeTrainings.length && this.tab === 'training') work.push(this.loadTrainings(epoch))
      if (this.trainingSets.some(item => item.status === 'processing') && this.tab === 'training') work.push(this.loadTrainingSets(epoch))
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

  private async guarded<T>(action: () => Promise<T>, notice = '', safeError?: string): Promise<T | undefined> {
    const epoch = this.epoch
    this.acting = true; this.error = ''; this.notice = ''
    try {
      const result = await action()
      runInAction(() => { if (epoch === this.epoch && notice) this.notice = notice })
      return result
    } catch (error) {
      runInAction(() => { if (epoch === this.epoch) this.error = comfyErrorText(error, safeError) })
      return undefined
    } finally {
      runInAction(() => { this.acting = false })
    }
  }

  async refreshAll(): Promise<void> {
    const epoch = this.epoch
    this.loading = true; this.error = ''
    try {
      const [keys, servers, profiles, presets, loras, prefs] = await Promise.all([
        this.client.keys(), this.client.servers(), this.client.profiles(), this.client.presets(), this.client.loras(),
        this.client.workspaceApi.preferences().catch(() => null)])
      if (epoch !== this.epoch) return
      runInAction(() => {
        this.loras = loras; this.keys = keys; this.servers = servers; this.profiles = profiles
        this.presets = presets.filter(preset => preset.key === 'anima-colab' || preset.key === 'anima-mirror')
        if (prefs?.last_comfy_server_id) {
          this.preferredServerId = prefs.last_comfy_server_id
          saveServerId(this.storage, prefs.last_comfy_server_id)
        }
        const readyColab = servers.find(server => isColabServer(server) && server.status === 'ready')
        const readyPreferred = this.preferredServerId
          ? servers.find(server => server.id === this.preferredServerId && server.status === 'ready')
          : undefined
        if (readyColab && (!this.activeServer || !isColabServer(this.activeServer))) this.selectedServerId = readyColab.id
        else if (!this.activeServer) this.selectedServerId = readyPreferred?.id ?? rememberedServerId(servers, this.storage)
        this.restoreConnect()
      })
      await Promise.all([this.loadRuns(0, epoch), this.scene.loadPresets(), ...servers.map(server => this.loadProvision(server.id, epoch))])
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
    if (done) runInAction(() => { this.servers = this.servers.filter(server => server.id !== id); if (this.selectedServerId === id) this.pickServer('') })
  }

  async scanHostKey(id: string): Promise<void> {
    const server = await this.guarded(() => this.client.scanHostKey(id))
    if (server) runInAction(() => this.replaceServer(server))
  }

  async trustHostKey(id: string, fingerprint: string): Promise<void> {
    const server = await this.guarded(() => this.client.trustHostKey(id, fingerprint), '已信任主机密钥。')
    if (server) runInAction(() => { this.replaceServer(server); if (!this.selectedServerId) this.pickServer(server.id) })
  }

  async probe(id: string): Promise<void> {
    const server = await this.guarded(() => this.client.probe(id), '检测完成。')
    if (server) runInAction(() => this.replaceServer(server))
  }

  // One-line connect -----------------------------------------------------------------
  setConnectCommand(value: string): void { this.connectCommand = value; this.connectConfirm = null }
  get colabCommand(): boolean { return isColabCommand(this.connectCommand) }
  get connectProfile() { return this.colabCommand ? 'anima' : this.manualProfile }
  setConnectProfile(value: string): void {
    if (!this.colabCommand && (value === 'anima' || value === 'anima-mirror')) this.manualProfile = value
  }
  dismissConnectConfirm(): void { this.connectConfirm = null }

  get colabConnectionHint(): string {
    if (this.colab.connectionHint) return this.colab.connectionHint
    if (this.acting) return '正在处理请求，请稍候。'
    if (this.connectConfirm) return '请先核对主机密钥指纹或取消确认。'
    return this.canConnectColab ? '' : 'ComfyUI 正在初始化，请等待完成。'
  }

  get canConnectColab(): boolean {
    return this.colab.mounted && !this.colab.pending && !this.acting && !this.servers.some(server =>
      isColabServer(server) && this.provisionJobs[server.id]?.status === 'running')
  }

  get canConnectManual(): boolean {
    if (this.colabCommand) return this.canConnectColab && !this.connectConfirm
    return !!this.connectCommand.trim() && !this.acting
  }

  /** Paste-an-ssh-command connect; a new host key comes back for confirmation first. */
  async connect(mode: 'manual' | 'colab' | 'confirm' = 'manual'): Promise<void> {
    const epoch = this.epoch
    const confirmation = mode === 'confirm' ? this.connectConfirm : null
    if (!this.open || this.acting || (mode === 'confirm' && !confirmation)) return
    if (mode === 'manual' && !this.canConnectManual) return
    const colab = mode === 'colab' || confirmation?.colab === true || this.colabCommand
    if (colab && (!this.canConnectColab || (mode !== 'confirm' && this.connectConfirm))) return
    const command = colab ? COLAB_COMMAND : this.connectCommand.trim()
    if (!command) return
    const fingerprint = confirmation?.fingerprint ?? null
    const profile = colab ? 'anima' : this.connectProfile
    const draft = this.scene.draft
    const styleLora = this.scene.isAnima ? draft.style.lora : ANIMA_STYLE_LORA
    const negativeLora = this.scene.isAnima ? (draft.style.negative_lora ?? null) : null
    const extraLoras = this.scene.isAnima ? Array.from(new Set(
      draft.figures.flatMap(figure => [
        ...(figure.lora_name ? [figure.lora_name] : []),
        ...(figure.negative_lora ? [figure.negative_lora] : []),
      ]),
    )) : []
    const result = await this.guarded(() => this.client.connect(command, fingerprint, {
      profile, style_lora: styleLora, negative_lora: negativeLora, extra_loras: extraLoras,
    }), '', colab ? 'Colab 连接失败，请核对 SSH 密钥和会话状态。' : undefined)
    if (epoch !== this.epoch) return
    if (colab && result?.status !== 'needs_confirmation') this.colab.refreshAfterProvision()
    if (!result) return
    runInAction(() => {
      this.replaceServer(result.server)
      this.connectServerId = result.server.id
      if (result.status === 'needs_confirmation') {
        if (colab ? !this.colab.mounted : command !== this.connectCommand.trim()) return
        this.connectConfirm = result.fingerprint ? { fingerprint: result.fingerprint, server: result.server, colab } : null
        if (!result.fingerprint) this.error = '未能读取服务器主机密钥，请确认服务器已开机后重试。'
        return
      }
      this.connectConfirm = null
      if (result.job) this.provisionJobs[result.server.id] = result.job
      if (result.server.status === 'ready') this.pickServer(result.server.id)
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
    if (mode === 'full' && !this.initializationProfiles.some(profile => profile.id === profileId)) return
    const server = this.servers.find(item => item.id === id)
    const colab = server && isColabServer(server)
    if (colab && !this.canConnectColab) return
    const job = await this.guarded(() => this.client.provision(id, mode, profileId))
    if (colab) this.colab.refreshAfterProvision()
    if (job) { runInAction(() => { this.provisionJobs[id] = job }); this.schedule() }
  }

  async stopProvision(serverId: string): Promise<void> {
    const current = this.provisionJobs[serverId]
    const colab = this.servers.some(server => server.id === serverId && isColabServer(server))
    if (current?.status !== 'running' || (colab && this.acting)) return
    const epoch = this.epoch
    const job = await this.guarded(() => this.client.stopProvision(current.id))
    if (epoch !== this.epoch || this.provisionJobs[serverId]?.id !== current.id) return
    if (job && this.provisionJobs[serverId]?.status === 'running') runInAction(() => { this.provisionJobs[serverId] = job })
    if (colab) this.colab.refreshAfterProvision()
  }

  private async loadProvision(serverId: string, epoch = this.epoch): Promise<void> {
    const previous = this.provisionJobs[serverId]
    const job = await this.client.latestProvision(serverId)
    if (epoch !== this.epoch || previous !== this.provisionJobs[serverId]) return
    runInAction(() => { this.provisionJobs[serverId] = job })
    if (previous?.status === 'running' && job && job.status !== 'running') {
      if (this.servers.some(server => server.id === serverId && isColabServer(server))) this.colab.refreshAfterProvision()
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

  async loadTrainings(epoch = this.epoch): Promise<void> {
    if (this.retryingRetentionId) return
    const revision = this.trainingRevision
    const items = await this.client.trainings()
    if (epoch !== this.epoch || revision !== this.trainingRevision) return
    const loras = items.some(item => item.status === 'succeeded' && !this.loras.some(lora => lora.sha256 === item.lora_sha256))
      ? await this.client.loras() : null
    runInAction(() => {
      if (epoch !== this.epoch || revision !== this.trainingRevision) return
      this.trainings = items
      if (loras) this.loras = loras
    })
  }

  async retryTrainingRetention(id: string): Promise<void> {
    if (!this.open || this.acting || this.retryingRetentionId || !this.trainings.some(item => item.id === id && retentionPending(item))) return
    const epoch = this.epoch
    this.trainingRevision += 1
    this.retryingRetentionId = id
    this.error = ''; this.notice = ''
    try {
      const saved = await this.client.retryTrainingRetention(id)
      if (epoch !== this.epoch) return
      if (saved.id !== id) throw new Error('训练记录不匹配')
      const done = saved.status === 'succeeded' && saved.error_code === null
      const loras = done ? await this.client.loras().catch(() => null) : null
      runInAction(() => {
        if (epoch !== this.epoch) return
        this.trainings = this.trainings.map(item => item.id === id ? saved : item)
        if (loras) this.loras = loras
        if (done) this.notice = '最终权重已核验，临时文件已清理。'
      })
    } catch (error) {
      runInAction(() => { if (epoch === this.epoch) this.error = comfyErrorText(error) })
    } finally {
      runInAction(() => { if (epoch === this.epoch) this.retryingRetentionId = null })
    }
  }

  async loadTrainingSets(epoch = this.epoch): Promise<void> {
    const items = await this.client.trainingSets()
    runInAction(() => { if (epoch === this.epoch) this.trainingSets = items })
  }

  /** Upload a training-set zip with progress; the server converts it afterwards (polled). */
  async uploadTrainingSet(file: File, name: string): Promise<void> {
    if (this.setUpload) return
    const controller = new AbortController()
    this.uploadController = controller
    this.setUpload = { name, loaded: 0, total: file.size }
    this.error = ''; this.notice = ''
    try {
      const created = await this.client.uploadTrainingSet(file, name, (loaded, total) => runInAction(() => {
        if (this.setUpload) this.setUpload = { name, loaded, total }
      }), controller.signal)
      runInAction(() => {
        this.trainingSets = [created, ...this.trainingSets.filter(item => item.id !== created.id)]
        this.notice = `「${name}」已上传，正在检查和处理图片，完成后可以训练。`
      })
    } catch (error) {
      runInAction(() => {
        this.error = controller.signal.aborted ? '' : comfyErrorText(error)
        if (controller.signal.aborted) this.notice = '已取消上传。'
      })
    } finally {
      runInAction(() => {
        if (this.uploadController === controller) { this.uploadController = null; this.setUpload = null }
      })
    }
  }

  cancelTrainingSetUpload(): void {
    this.uploadController?.abort()
  }

  async renameTrainingSet(id: string, name: string): Promise<void> {
    const saved = await this.guarded(() => this.client.renameTrainingSet(id, name), '已改名。')
    if (saved) runInAction(() => { this.trainingSets = this.trainingSets.map(item => item.id === id ? saved : item) })
  }

  async deleteTrainingSet(id: string): Promise<void> {
    const done = await this.guarded(async () => { await this.client.deleteTrainingSet(id); return true }, '训练集已删除。')
    if (done) runInAction(() => { this.trainingSets = this.trainingSets.filter(item => item.id !== id) })
  }

  async stopTraining(id: string): Promise<void> {
    const saved = await this.guarded(() => this.client.stopTraining(id), '训练已停止。')
    if (saved) runInAction(() => { this.trainings = this.trainings.map(item => item.id === id ? saved : item) })
  }

  async importTrainingArtifact(id: string, fileName: string): Promise<void> {
    const saved = await this.guarded(() => this.client.importTrainingArtifact(id, fileName), `${fileName} 已加入本机 LoRA 库。`)
    if (saved) {
      const loras = await this.client.loras().catch(() => null)
      runInAction(() => {
        this.trainings = this.trainings.map(item => item.id === id ? saved : item)
        if (loras) this.loras = loras
      })
    }
  }

  async labelLora(sha: string, labels: ComfyLoraLabels): Promise<ComfyLora | undefined> {
    const saved = await this.guarded(() => this.client.labelLora(sha, labels), 'LoRA 备注已保存。')
    if (saved) runInAction(() => { this.loras = this.loras.map(item => item.sha256 === sha ? saved : item) })
    return saved
  }

  async sliceLora(sha: string, recipe: ComfyLoraSliceRecipe = 'combobody'): Promise<ComfyLora | undefined> {
    const created = await this.guarded(() => this.client.sliceLora(sha, recipe))
    if (created) runInAction(() => {
      this.loras = [...this.loras.filter(item => item.sha256 !== created.sha256), created]
        .sort((a, b) => a.file_name.localeCompare(b.file_name))
      this.notice = `已生成切片 ${created.file_name} 并加入本机 LoRA 库。`
    })
    return created
  }

  async uploadLora(
    file: Blob,
    options: { name: string; arch?: ComfyLoraArch; kind?: ComfyLoraKind; display_name?: string; note?: string },
    callbacks: { onProgress?: (loaded: number, total: number) => void; signal?: AbortSignal } = {},
  ): Promise<ComfyLora | undefined> {
    const created = await this.guarded(() => this.client.uploadLora(file, options, callbacks))
    if (created) runInAction(() => {
      this.loras = [...this.loras.filter(item => item.sha256 !== created.sha256), created]
        .sort((a, b) => a.file_name.localeCompare(b.file_name))
      this.notice = `已上传 ${created.file_name} 到本机 LoRA 库。`
    })
    return created
  }

  setServer(id: string): void {
    this.pickServer(id)
    this.preferredServerId = id || null
    void this.client.workspaceApi.updatePreferences({ last_comfy_server_id: id || null }).catch(() => undefined)
    const server = this.servers.find(item => item.id === id)
    // Show the picked server in the connect box unless a different command is being typed.
    if (server && (!this.connectCommand.trim() || isSavedCommand(this.connectCommand, this.servers))) {
      this.connectCommand = sshCommand(server); this.connectConfirm = null; this.connectServerId = server.id
    }
  }

  private pickServer(id: string): void {
    this.selectedServerId = id
    saveServerId(this.storage, id)
  }

  /** Prefill the connect box with the selected server so reopening needs no re-typing. */
  private restoreConnect(): void {
    const server = this.activeServer
    if (!server) return
    if (!this.connectCommand.trim()) { this.connectCommand = sshCommand(server); this.connectConfirm = null }
    if (!this.connectServerId) this.connectServerId = server.id
  }

  addRun(run: ComfyRunDetail): void {
    this.runs = [run, ...this.runs.filter(item => item.id !== run.id)]
    this.selectedRun = run
    this.schedule()
  }

  /** Load a scene run's frozen scene back into the builder. */
  openSceneRun(run: ComfyRunDetail, override?: Record<string, unknown> | null): void {
    if (!run.scene) { this.error = '这条记录没有保存场景。'; return }
    const baseTarget = override ? mergeComfyRunVariantScene(run.scene, override) : run.scene
    const targetScene = (() => {
      const p3 = (baseTarget as { pose3d?: { state?: { source?: string }; source_run_id?: string | null } }).pose3d
      if (p3?.state?.source !== 'upload') return baseTarget
      return { ...baseTarget, pose3d: { ...p3, source_run_id: run.id } }
    })()
    // Tab first: a draft load it starts then sees the opened scene as a local edit.
    this.setTab('scene')
    this.scene.openScene(targetScene)
    if (run.server_id && this.readyServers.some(server => server.id === run.server_id)) this.pickServer(run.server_id)
    this.notice = override ? '已将该张随机变体载入编辑器（可撤销）。' : '已在编辑器中打开该场景（可撤销）。'
  }

  /** 精修: open a gallery image in the builder as the base of an inpaint refine. */
  refineImage(run: ComfyRunDetail, image: ComfyImage): void {
    if (!run.scene) { this.error = '这条记录没有保存场景，不能精修。'; return }
    this.setTab('scene')
    this.scene.refineImage(run.scene, image, run.id)
    if (run.server_id && this.readyServers.some(server => server.id === run.server_id)) this.pickServer(run.server_id)
    this.notice = '已载入这张图作为精修底图：只重绘勾选的人物，框外保持原样。调整框、角色强度或特征后点「开始作图」。'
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
