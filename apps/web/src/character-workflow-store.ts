import { makeAutoObservable, runInAction, toJS } from 'mobx'
import { ApiFailure, errorText, type Capabilities, type WorkspaceApi } from './api'
import { workflowActive, workflowDraftPayload, workflowViews, type WorkflowAdvice, type WorkflowDetail, type WorkflowDraft, type WorkflowLaunch, type WorkflowOperation, type WorkflowPreparation, type WorkflowRevision, type WorkflowSave, type WorkflowSummary, type WorkflowView } from './character-workflow-types'

type Pending =
  | { kind: 'create'; workflowId: string; body: { id: string; name: string; draft: WorkflowDraft } }
  | { kind: 'preparation'; workflowId: string; body: WorkflowPreparation }
  | { kind: 'advice' | 'launch'; workflowId: string; body: WorkflowOperation }

const message = (error: unknown): string => error instanceof ApiFailure ? errorText(error) : '无法连接服务，请重试。'
// Server defaults add optional nulls; compare acknowledged drafts independent of key order.
function normalized(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(normalized)
  if (value !== null && typeof value === 'object') return Object.fromEntries(Object.entries(value)
    .filter(([, item]) => item !== null && item !== undefined).sort(([a], [b]) => a.localeCompare(b))
    .map(([key, item]) => [key, normalized(item)]))
  return value
}
const merge = <T extends { id: string; created_at: number }>(current: T[], page: T[]): T[] => {
  const ids = new Set(page.map(item => item.id))
  return [...page, ...current.filter(item => !ids.has(item.id))].sort((left, right) => right.created_at - left.created_at || right.id.localeCompare(left.id))
}

/** Owns saved drafts and observation only. Detaching never cancels server work. */
export class CharacterWorkflowStore {
  open = false
  step = 0
  list: WorkflowSummary[] = []
  listOffset = 0
  listNext: number | null = null
  listLoading = false
  detail: WorkflowDetail | null = null
  draft: WorkflowDraft | null = null
  name = ''
  loading = false
  saving = false
  dirty = false
  acting = false
  error = ''
  saveError = ''
  readError = ''
  pending: Pending | null = null
  capabilities: Capabilities | null = null
  revisions: WorkflowRevision[] = []
  advice: WorkflowAdvice[] = []
  launches: WorkflowLaunch[] = []
  revisionsNext: number | null = null
  adviceNext: number | null = null
  launchesNext: number | null = null
  moreLoading = false
  private epoch = 0
  private listEpoch = 0
  private readSequence = 0
  private acceptedReads = new Map<string, number>()
  private edits = 0
  private savePromise: Promise<boolean> | null = null
  private saveTimer: ReturnType<typeof setTimeout> | null = null
  private pollTimer: ReturnType<typeof setTimeout> | null = null
  private readController: AbortController | null = null
  private writeController: AbortController | null = null
  private listController: AbortController | null = null
  private paginationController: AbortController | null = null

  constructor(
    private readonly api: WorkspaceApi,
    private readonly onActivity: () => void,
    private readonly onShow: () => void = () => {},
  ) {
    makeAutoObservable(this, undefined, { autoBind: true })
  }

  get completeViews(): boolean {
    return Boolean(this.draft && this.views.every(view => {
      const revision = this.selectedRevision(view)
      return revision?.status === 'succeeded' && revision.sha256 && !this.viewIssue(view, revision)
    }))
  }

  get views(): readonly WorkflowView[] { return this.draft ? workflowViews(this.draft) : [] }

  get viewLabel(): string { return this.draft?.view_mode === 'four' ? '四视图' : '三视图' }

  selectedRevision(view: WorkflowView): WorkflowRevision | undefined {
    const id = this.draft?.selected_views[view]
    return [...this.revisions, ...(this.detail?.selected_revisions ?? [])].find(item => item.id === id && item.view === view)
  }

  get frontConfirmed(): boolean {
    const front = this.selectedRevision('front')
    return Boolean(front?.status === 'succeeded' && front.sha256)
  }

  viewIssue(view: WorkflowView, revision = this.selectedRevision(view)): string {
    if (this.draft?.view_mode !== 'four' || view === 'front' || view === 'side') return ''
    if (!this.frontConfirmed) return '请先确认正面版本。'
    if (!this.draft.design_notes?.trim()) return '请先填写统一设计说明。'
    if (!revision) return ''
    const front = this.selectedRevision('front')!
    if (revision.front_reference?.origin !== 'workflow' || revision.front_reference.id !== front.id || revision.front_reference.sha256 !== front.sha256) {
      return '此版本依据的正面已变化，请重新生成或回改后确认。'
    }
    return (revision.design_notes ?? '') !== this.draft.design_notes
      ? '此版本依据的设计说明已变化，请重新生成或回改后确认。' : ''
  }

  private preparationError(views: WorkflowView[]): ApiFailure | null {
    if (!this.draft || !views.length || views.some(view => !this.views.includes(view))
      || this.draft.view_mode === 'four' && views.includes('front') && views.length !== 1) {
      return new ApiFailure(422, 'workflow_view_invalid', '请分别生成正面和其他方向。')
    }
    if (this.draft.view_mode === 'four' && !views.includes('front')) {
      if (!this.frontConfirmed) return new ApiFailure(422, 'workflow_front_required', '请先确认正面版本。')
      if (!this.draft.design_notes?.trim()) return new ApiFailure(422, 'workflow_design_notes_required', '请先填写统一设计说明。')
    }
    return null
  }

  preparationIssue(views: WorkflowView[]): string {
    const error = this.preparationError(views)
    return error ? message(error) : ''
  }

  get selectionSaved(): boolean {
    return Boolean(this.detail && this.draft
      && (this.draft.view_mode ?? 'three') === (this.detail.draft.view_mode ?? 'three')
      && (this.draft.view_mode !== 'four' || (this.draft.design_notes ?? '') === (this.detail.draft.design_notes ?? ''))
      && this.views.every(view => (this.draft!.selected_views[view] ?? null) === (this.detail!.draft.selected_views[view] ?? null)))
  }

  get traitsReviewed(): boolean {
    return this.completeViews && this.selectionSaved && Boolean(this.detail?.selection_fingerprint && this.draft?.traits.trim()
      && this.draft.traits_reviewed_fingerprint === this.detail.selection_fingerprint)
  }

  get actionLocked(): boolean { return this.acting || this.pending !== null || this.loading || Boolean(this.saveError) }

  async show(id?: string): Promise<void> {
    this.open = true
    this.onShow()
    void this.loadList(this.listOffset)
    if (id && id !== this.detail?.id) await this.select(id)
    else if (this.detail) void this.refresh()
    const epoch = this.epoch
    try {
      const value = await this.api.capabilities()
      if (this.open && epoch === this.epoch) runInAction(() => { this.capabilities = value })
    } catch { /* A missing capability response never submits provider work. */ }
  }

  async loadList(offset = 0): Promise<void> {
    this.listController?.abort()
    const controller = new AbortController()
    this.listController = controller
    const epoch = ++this.listEpoch
    this.listLoading = true
    try {
      const page = await this.api.characterWorkflows(offset, controller.signal)
      if (epoch !== this.listEpoch || controller.signal.aborted) return
      runInAction(() => { this.list = page.items; this.listOffset = offset; this.listNext = page.next_offset })
    } catch (error) {
      if (epoch === this.listEpoch && !controller.signal.aborted) runInAction(() => { this.readError = message(error) })
    } finally {
      if (epoch === this.listEpoch) runInAction(() => { this.listLoading = false })
    }
  }

  async select(id: string): Promise<void> {
    if (this.acting || this.loading) return
    const beforeSave = this.epoch
    if (this.dirty && !await this.flush()) return
    if (beforeSave !== this.epoch || !this.open) return
    this.stopObservation()
    const epoch = ++this.epoch
    this.loading = true
    this.error = ''; this.saveError = ''; this.readError = ''
    this.revisions = []; this.advice = []; this.launches = []
    this.moreLoading = false
    this.revisionsNext = null; this.adviceNext = null; this.launchesNext = null
    const controller = new AbortController()
    this.readController = controller
    try {
      const detail = await this.api.characterWorkflow(id, controller.signal)
      if (epoch !== this.epoch || controller.signal.aborted) return
      runInAction(() => { this.install(detail); this.step = 0 })
    } catch (error) {
      if (epoch === this.epoch && !controller.signal.aborted) runInAction(() => { this.error = message(error) })
    } finally {
      if (epoch === this.epoch) runInAction(() => { this.loading = false })
    }
    if (epoch === this.epoch && this.detail?.id === id) void this.refresh()
  }

  private install(detail: WorkflowDetail): void {
    this.detail = detail; this.draft = toJS(detail.draft); this.name = detail.name
    this.dirty = false; this.saveError = ''; this.edits += 1
  }

  private mergeRead<T extends { id: string; created_at: number; updated_at?: number }>(kind: string, current: T[], page: T[], sequence: number): T[] {
    const accepted = page.filter(item => {
      const previous = current.find(value => value.id === item.id)
      return sequence >= (this.acceptedReads.get(`${kind}:${item.id}`) ?? 0)
        && (!previous?.updated_at || !item.updated_at || item.updated_at >= previous.updated_at)
    })
    for (const item of accepted) this.acceptedReads.set(`${kind}:${item.id}`, sequence)
    return merge(current, accepted)
  }

  rename(name: string): void { if (this.name !== name) { this.name = name; this.changed() } }

  update(change: (draft: WorkflowDraft) => WorkflowDraft): void {
    if (!this.draft) return
    const previous = this.draft
    const next = change(toJS(previous))
    const selectionChanged = JSON.stringify(previous.selected_views) !== JSON.stringify(next.selected_views)
      || (previous.view_mode ?? 'three') !== (next.view_mode ?? 'three') || (previous.design_notes ?? '') !== (next.design_notes ?? '')
    const updated = { ...next, traits_reviewed_fingerprint: selectionChanged || next.traits !== previous.traits ? null : next.traits_reviewed_fingerprint }
    if (JSON.stringify(previous) === JSON.stringify(updated)) return
    this.draft = updated
    this.changed()
  }

  private changed(): void {
    if (!this.detail || !this.draft) return
    this.edits += 1; this.dirty = true
    if (this.saveTimer) clearTimeout(this.saveTimer)
    if (!this.saveError) this.saveTimer = setTimeout(() => { this.saveTimer = null; void this.flush() }, 650)
  }

  async flush(): Promise<boolean> {
    if (this.saveTimer) clearTimeout(this.saveTimer)
    this.saveTimer = null
    if (this.savePromise) return this.savePromise
    if (!this.dirty) return !this.saveError
    if (this.saveError) return false
    const promise = this.saveLoop()
    this.savePromise = promise
    try { return await promise } finally { if (this.savePromise === promise) runInAction(() => { this.savePromise = null }) }
  }

  private async saveLoop(): Promise<boolean> {
    const epoch = this.epoch
    this.saving = true
    try {
      while (this.dirty && this.detail && this.draft && epoch === this.epoch) {
        const edit = this.edits; const id = this.detail.id
        const body: WorkflowSave = { expected_version: this.detail.version, name: this.name, draft: toJS(this.draft) }
        const controller = new AbortController(); this.writeController = controller
        let result: WorkflowDetail
        try { result = await this.api.saveCharacterWorkflow(id, body, controller.signal) }
        catch (error) {
          if (epoch !== this.epoch || controller.signal.aborted) return false
          // A lost save response may already have committed. Read, never blindly overwrite.
          try {
            const remote = await this.api.characterWorkflow(id, controller.signal)
            if (epoch !== this.epoch) return false
            if (remote.name !== body.name.trim() || JSON.stringify(normalized(workflowDraftPayload(remote.draft))) !== JSON.stringify(normalized(workflowDraftPayload(body.draft)))) throw error
            result = remote
          } catch {
            if (epoch === this.epoch) runInAction(() => { this.saveError = `${message(error)} 草稿尚未确认保存；请重试保存或重新载入。` })
            return false
          }
        }
        if (epoch !== this.epoch || controller.signal.aborted) return false
        runInAction(() => {
          this.detail = result
          if (edit === this.edits) { this.draft = toJS(result.draft); this.name = result.name; this.dirty = false }
        })
      }
      return epoch === this.epoch && !this.dirty
    } finally { if (epoch === this.epoch) runInAction(() => { this.saving = false }) }
  }

  async retrySave(): Promise<void> { this.saveError = ''; await this.flush() }

  async reload(): Promise<void> {
    const id = this.detail?.id
    if (!id || this.acting || this.saving) return
    this.dirty = false; this.saveError = ''
    await this.select(id)
  }

  async create(name: string, draft: WorkflowDraft): Promise<void> {
    if (this.actionLocked) return
    const epoch = this.epoch
    this.acting = true
    try {
      if (!await this.flush() || epoch !== this.epoch || this.pending) return
      const id = crypto.randomUUID()
      runInAction(() => { this.pending = { kind: 'create', workflowId: id, body: { id, name, draft } } })
    } catch { if (epoch === this.epoch) runInAction(() => { this.error = '请通过 HTTPS 使用支持编号生成的浏览器。' }) }
    finally { if (epoch === this.epoch) runInAction(() => { this.acting = false }) }
    if (epoch === this.epoch && this.pending) await this.retryOperation()
  }

  async prepare(views: WorkflowView[], base?: string): Promise<void> {
    await this.begin('preparation', (operation) => {
      const error = this.preparationError(views)
      if (error) throw error
      return { ...operation, views, ...(base ? { base_revision_id: base } : {}), instruction: views.length === 1 ? this.draft!.corrections[views[0]] ?? '' : '' }
    })
  }

  async requestAdvice(): Promise<void> { await this.begin('advice', value => value) }
  async launch(): Promise<void> { await this.begin('launch', value => value) }

  async transformRevision(revisionId: string, action: 'mirror' | 'copy', targetView?: WorkflowView): Promise<WorkflowRevision | null> {
    if (this.actionLocked || !this.detail) return null
    const epoch = this.epoch
    this.acting = true; this.error = ''
    const controller = new AbortController(); this.writeController = controller
    try {
      if (!await this.flush() || epoch !== this.epoch || !this.detail) return null
      const result = await this.api.transformWorkflowRevision(
        this.detail.id, revisionId,
        { operation_id: crypto.randomUUID(), action, ...(targetView ? { target_view: targetView } : {}) },
        controller.signal,
      )
      if (epoch !== this.epoch) return null
      runInAction(() => { this.revisions = this.mergeRead('revisions', this.revisions, [result], ++this.readSequence) })
      return result
    } catch (error) {
      if (epoch === this.epoch && !controller.signal.aborted) runInAction(() => { this.error = message(error) })
      return null
    } finally {
      if (this.writeController === controller) runInAction(() => { this.acting = false; this.writeController = null })
    }
  }

  async importReference(view: WorkflowView, referenceId: string): Promise<WorkflowRevision | null> {
    if (this.actionLocked || !this.detail) return null
    const epoch = this.epoch
    this.acting = true; this.error = ''
    const controller = new AbortController(); this.writeController = controller
    try {
      if (!await this.flush() || epoch !== this.epoch || !this.detail) return null
      const result = await this.api.importWorkflowReference(
        this.detail.id,
        { operation_id: crypto.randomUUID(), view, reference_id: referenceId },
        controller.signal,
      )
      if (epoch !== this.epoch) return null
      runInAction(() => { this.revisions = this.mergeRead('revisions', this.revisions, [result], ++this.readSequence) })
      return result
    } catch (error) {
      if (epoch === this.epoch && !controller.signal.aborted) runInAction(() => { this.error = message(error) })
      return null
    } finally {
      if (this.writeController === controller) runInAction(() => { this.acting = false; this.writeController = null })
    }
  }

  private async begin(kind: 'preparation' | 'advice' | 'launch', build: (base: WorkflowOperation) => WorkflowPreparation | WorkflowOperation): Promise<void> {
    if (this.actionLocked || !this.detail) return
    const epoch = this.epoch
    this.acting = true; this.error = ''
    try {
      if (!await this.flush() || epoch !== this.epoch || !this.detail) return
      if (kind !== 'preparation' && (!this.completeViews || !this.selectionSaved || !this.detail.selection_fingerprint)) {
        runInAction(() => { this.error = '请先确认与当前正面和设计说明一致的全部视图。' })
        return
      }
      const operation = { operation_id: crypto.randomUUID(), expected_version: this.detail.version }
      runInAction(() => {
        this.pending = kind === 'preparation'
          ? { kind, workflowId: this.detail!.id, body: build(operation) as WorkflowPreparation }
          : { kind, workflowId: this.detail!.id, body: operation }
      })
    } catch (error) { if (epoch === this.epoch) runInAction(() => { this.error = message(error) }) }
    finally { if (epoch === this.epoch) runInAction(() => { this.acting = false }) }
    if (epoch === this.epoch && this.pending) await this.retryOperation()
  }

  /** Explicit retry always uses the identical UUID, version and frozen request body. */
  async retryOperation(): Promise<void> {
    const pending = this.pending
    if (!pending || this.acting) return
    const epoch = this.epoch
    this.acting = true; this.error = ''
    const controller = new AbortController(); this.writeController = controller
    try {
      if (pending.kind === 'create') {
        const result = await this.api.createCharacterWorkflow(pending.body, controller.signal)
        if (epoch !== this.epoch) return
        runInAction(() => {
          this.install(result); this.step = 0; this.revisions = []; this.advice = []; this.launches = []
          this.revisionsNext = null; this.adviceNext = null; this.launchesNext = null; this.moreLoading = false; this.acceptedReads.clear()
        })
      } else if (pending.kind === 'preparation') {
        const result = await this.api.prepareWorkflow(pending.workflowId, pending.body, controller.signal)
        if (epoch !== this.epoch) return
        if (this.detail?.id === pending.workflowId) runInAction(() => { this.revisions = this.mergeRead('revisions', this.revisions, result.revisions, ++this.readSequence) })
      } else if (pending.kind === 'advice') {
        const result = await this.api.requestWorkflowAdvice(pending.workflowId, pending.body, controller.signal)
        if (epoch !== this.epoch) return
        if (this.detail?.id === pending.workflowId) runInAction(() => { this.advice = this.mergeRead('advice', this.advice, [result], ++this.readSequence) })
      } else {
        const result = await this.api.launchWorkflow(pending.workflowId, pending.body, controller.signal)
        if (epoch !== this.epoch) return
        if (this.detail?.id === pending.workflowId) runInAction(() => { this.launches = this.mergeRead('launches', this.launches, [result], ++this.readSequence) })
      }
      if (epoch !== this.epoch) return
      runInAction(() => { this.pending = null })
      this.onActivity()
      void this.loadList(0)
    } catch (error) {
      if (epoch !== this.epoch || controller.signal.aborted) return
      const refused = error instanceof ApiFailure && (error.status >= 400 && error.status < 500
        || error.status === 503 && ['provider_unavailable', 'gpt_image_unavailable', 'gemini_image_unavailable', 'advice_unavailable'].includes(error.code))
      runInAction(() => {
        this.error = refused ? message(error) : '操作结果尚未确认。请核对历史或重试同一操作；不会创建新的请求编号。'
        if (refused) this.pending = null
      })
    } finally { if (epoch === this.epoch) runInAction(() => { this.acting = false }) }
    if (epoch === this.epoch && this.open) void this.refresh()
  }

  async reviewTraits(adviceId?: string): Promise<void> {
    if (this.actionLocked || !this.detail) return
    this.acting = true; this.error = ''
    const epoch = this.epoch
    try {
      if (!await this.flush() || epoch !== this.epoch || !this.detail || !this.draft) return
      if (!this.completeViews || !this.selectionSaved || !this.detail.selection_fingerprint) {
        runInAction(() => { this.error = '请先确认与当前正面和设计说明一致的全部视图。' })
        return
      }
      const edit = this.edits
      const controller = new AbortController(); this.writeController = controller
      const result = await this.api.saveCharacterWorkflow(this.detail.id, {
        expected_version: this.detail.version, name: this.name, draft: toJS(this.draft),
        ...(adviceId ? { apply_advice_id: adviceId } : { acknowledge_traits: true }),
      }, controller.signal)
      if (epoch !== this.epoch || controller.signal.aborted) return
      runInAction(() => {
        this.detail = result
        if (edit === this.edits) { this.draft = toJS(result.draft); this.name = result.name; this.dirty = false }
      })
    } catch (error) { if (epoch === this.epoch) runInAction(() => { this.error = message(error) }) }
    finally { if (epoch === this.epoch) runInAction(() => { this.acting = false }) }
  }

  async refresh(): Promise<void> {
    const id = this.detail?.id
    if (!this.open || !id || this.loading) return
    if (this.pollTimer) clearTimeout(this.pollTimer)
    this.readController?.abort()
    const controller = new AbortController(); this.readController = controller
    const epoch = this.epoch
    const sequence = ++this.readSequence
    const olderRevisions = this.revisions.filter(item => workflowActive(item.status))
    const olderAdvice = this.advice.filter(item => workflowActive(item.status))
    const olderLaunches = this.launches.filter(item => [item.gpt_run, item.gemini_run, item.novelai_run].some(run => run && ['running', 'stopping'].includes(run.status)))
    const current = () => epoch === this.epoch && this.open && !controller.signal.aborted && this.detail?.id === id
    const results = await Promise.allSettled([
      this.api.characterWorkflow(id, controller.signal), this.api.workflowRevisions(id, 0, controller.signal),
      this.api.workflowAdvice(id, 0, controller.signal), this.api.workflowLaunches(id, 0, controller.signal),
    ])
    if (!current()) return
    runInAction(() => {
      this.readError = ''
      const [detail, revisions, advice, launches] = results
      if (detail.status === 'fulfilled') {
        const remote = detail.value
        if (remote.version >= (this.detail?.version ?? 0)) {
          if (!this.dirty && !this.saving && !this.acting) this.install(remote)
          else if (this.detail && remote.version === this.detail.version) this.detail = remote
          else if (!this.saving && !this.acting) this.saveError = '草稿已在其他窗口修改，请重新载入后编辑。'
        }
        this.revisions = this.mergeRead('revisions', this.revisions, [...remote.active_revisions, ...remote.selected_revisions], sequence)
      }
      if (revisions.status === 'fulfilled') { this.revisions = this.mergeRead('revisions', this.revisions, revisions.value.items, sequence); if (this.revisionsNext === null) this.revisionsNext = revisions.value.next_offset }
      if (advice.status === 'fulfilled') { this.advice = this.mergeRead('advice', this.advice, advice.value.items, sequence); if (this.adviceNext === null) this.adviceNext = advice.value.next_offset }
      if (launches.status === 'fulfilled') { this.launches = this.mergeRead('launches', this.launches, launches.value.items, sequence); if (this.launchesNext === null) this.launchesNext = launches.value.next_offset }
      const failure = results.find(result => result.status === 'rejected')
      if (failure?.status === 'rejected') this.readError = message(failure.reason)
    })
    const extra = await Promise.allSettled([
      ...olderRevisions.map(item => this.api.workflowRevision(id, item.id, controller.signal).then(value => {
        if (current()) runInAction(() => { this.revisions = this.mergeRead('revisions', this.revisions, [value], sequence) })
      })),
      ...olderAdvice.map(item => this.api.workflowAdviceOperation(id, item.id, controller.signal).then(value => {
        if (current()) runInAction(() => { this.advice = this.mergeRead('advice', this.advice, [value], sequence) })
      })),
      ...olderLaunches.map(item => this.api.workflowLaunch(id, item.id, controller.signal).then(value => {
        if (current()) runInAction(() => { this.launches = this.mergeRead('launches', this.launches, [value], sequence) })
      })),
    ])
    if (current() && extra.some(result => result.status === 'rejected')) runInAction(() => { this.readError = '部分较早操作的状态未能核对，请刷新。' })
    if (current() && (this.revisions.some(item => workflowActive(item.status)) || this.advice.some(item => workflowActive(item.status))
      || this.launches.some(item => [item.gpt_run, item.gemini_run, item.novelai_run].some(run => run && ['running', 'stopping'].includes(run.status))))) {
      this.pollTimer = setTimeout(() => { this.pollTimer = null; void this.refresh() }, 2500)
    }
  }

  async loadMore(kind: 'revisions' | 'advice' | 'launches'): Promise<void> {
    const id = this.detail?.id; const offset = kind === 'revisions' ? this.revisionsNext : kind === 'advice' ? this.adviceNext : this.launchesNext
    if (!id || offset === null || this.moreLoading) return
    const epoch = this.epoch; const sequence = ++this.readSequence; this.moreLoading = true
    this.paginationController?.abort()
    const controller = new AbortController(); this.paginationController = controller
    try {
      if (kind === 'revisions') {
        const page = await this.api.workflowRevisions(id, offset, controller.signal)
        if (epoch === this.epoch && !controller.signal.aborted) runInAction(() => { this.revisions = this.mergeRead('revisions', this.revisions, page.items, sequence); this.revisionsNext = page.next_offset })
      } else if (kind === 'advice') {
        const page = await this.api.workflowAdvice(id, offset, controller.signal)
        if (epoch === this.epoch && !controller.signal.aborted) runInAction(() => { this.advice = this.mergeRead('advice', this.advice, page.items, sequence); this.adviceNext = page.next_offset })
      } else {
        const page = await this.api.workflowLaunches(id, offset, controller.signal)
        if (epoch === this.epoch && !controller.signal.aborted) runInAction(() => { this.launches = this.mergeRead('launches', this.launches, page.items, sequence); this.launchesNext = page.next_offset })
      }
    } catch (error) { if (epoch === this.epoch && !controller.signal.aborted) runInAction(() => { this.readError = message(error) }) }
    finally { if (epoch === this.epoch && this.paginationController === controller) runInAction(() => { this.moreLoading = false; this.paginationController = null }) }
  }

  close(): void { this.open = false; this.stopObservation(); void this.flush() }

  private stopObservation(): void {
    this.readController?.abort(); this.readController = null
    this.paginationController?.abort(); this.paginationController = null; this.moreLoading = false
    if (this.pollTimer) clearTimeout(this.pollTimer)
    this.pollTimer = null
  }

  detach(): void {
    this.open = false; this.epoch += 1; this.listEpoch += 1
    this.stopObservation(); this.writeController?.abort(); this.listController?.abort()
    if (this.saveTimer) clearTimeout(this.saveTimer)
    this.saveTimer = null; this.savePromise = null; this.saving = false; this.acting = false; this.loading = false; this.listLoading = false; this.moreLoading = false
  }

  reset(): void {
    this.detach(); this.detail = null; this.draft = null; this.name = ''; this.list = []; this.revisions = []; this.advice = []; this.launches = []
    this.pending = null; this.capabilities = null; this.dirty = false; this.error = ''; this.saveError = ''; this.readError = ''
    this.acceptedReads.clear()
    this.listOffset = 0; this.listNext = null; this.revisionsNext = null; this.adviceNext = null; this.launchesNext = null
  }
}
