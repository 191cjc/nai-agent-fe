import { makeAutoObservable, runInAction } from 'mobx'
import { ApiFailure, errorText, type CollectionSummary, type ExperimentRunState, type ExperimentSummary, type GenerationView, type ImagePurgeResult, type RerunEdits, type ReviewSource, WorkspaceApi } from './api'
import { allImagesPurged, applyImageMirrorUpdates, imageMirrored, imagePurged, retainedImageIndexes, withImageMirror, type ImageMirrorUpdate } from './result-images'

type SavedSelection = { kind: 'generation' | 'experiment' | 'collection'; id: string }
type PagedSelection = SavedSelection & ReviewSource

/** A training set or a collection of them: both page groups through one review source. */
function paged(selection: SavedSelection | null | undefined): selection is PagedSelection {
  return selection?.kind === 'experiment' || selection?.kind === 'collection'
}
type PreloadStatus = 'idle' | 'reading' | 'loading' | 'completed' | 'cancelled' | 'capacity' | 'error'

/** Accepted detail mutations for the still-mounted review grid of this selection. */
export type DatasetReviewChange =
  | { kind: 'caption'; jobId: string; caption: string | null }
  | { kind: 'discard'; jobId: string; index: number; discarded: boolean }
  | { kind: 'mirror'; jobId: string; index: number; mirrored: boolean }
  | { kind: 'rerun'; jobId: string; run: ExperimentRunState }

interface SavedImage {
  url: string
  filename: string
  index: number
}

interface CachedImage {
  url: string
  size: number
  // Infinity represents a retained result whose API expiry is null.
  expiresAt: number
}

interface TransientImage {
  path: string
  url: string
  size: number
  expiresAt: number
}

const IMAGE_CACHE_LIMIT = 32
const IMAGE_CACHE_BYTES = 64 * 1024 * 1024
const PRELOAD_CACHE_LIMIT = 256
const PRELOAD_CACHE_BYTES = 256 * 1024 * 1024
const PRELOAD_PAGE_SIZE = 20

/** Read-only archive access, independent of the paid generation owner. */
export class SavedResultsStore {
  experiments: ExperimentSummary[] = []
  listOffset = 0
  nextListOffset: number | null = null
  listLoaded = false
  listLoading = false
  listError = ''
  collections: CollectionSummary[] = []
  collectionsLoaded = false
  collectionsLoading = false
  collectionsError = ''
  selection: SavedSelection | null = null
  /** A fresh lifetime even when the same saved set is explicitly reopened. */
  selectionVersion = 0
  /** Dataset opens use thumbnails; switching modes belongs to this selection. */
  grid = false
  purgeBusy = false
  summary: ExperimentSummary | null = null
  /** Member set ids/names of the open collection, in review order. */
  collectionMembers: { id: string; name?: string | null }[] = []
  job: GenerationView | null = null
  groupOffset = 0
  nextGroupOffset: number | null = null
  imageIndex = 0
  /** Review mode: left/right navigation skips images marked as discarded. */
  hideDiscarded = false
  discardBusy = false
  discardError = ''
  mirrorBusy = false
  mirrorError = ''
  rerunBusy = false
  rerunError = ''
  rerunMessage = ''
  image: SavedImage | null = null
  loading = false
  imageLoading = false
  error = ''
  imageError = ''
  preloadStatus: PreloadStatus = 'idle'
  preloadGroupLimit: number | null = null
  preloadProcessedGroups = 0
  preloadProcessedImages = 0
  preloadSkippedGroups = 0
  preloadFailedImages = 0
  preloadError = ''
  preloadImageError = ''
  private listEpoch = 0
  private viewerEpoch = 0
  private preloadEpoch = 0
  private mirrorRevision = 0
  private readonly mirrorUpdates = new Map<string, ImageMirrorUpdate>()
  private requestedImage: number | 'last' = 0
  private listController: AbortController | null = null
  private collectionsEpoch = 0
  private viewerController: AbortController | null = null
  private preloadController: AbortController | null = null
  private preloadCacheEnabled = false
  private readonly imageCache = new Map<string, CachedImage>()
  private imageCacheBytes = 0
  private transientImage: TransientImage | null = null
  private readonly reviewListeners = new Set<(change: DatasetReviewChange) => void>()

  constructor(
    private readonly api: WorkspaceApi,
    private readonly onDatasetCleanup: (id: string) => void = () => {},
    private readonly onImageMirror: (jobId: string, index: number, mirrored: boolean) => void = () => {},
  ) {
    makeAutoObservable<SavedResultsStore, 'reviewListeners'>(this, { reviewListeners: false }, { autoBind: true })
  }

  subscribeReviewChanges(listener: (change: DatasetReviewChange) => void): () => void {
    this.reviewListeners.add(listener)
    return () => { this.reviewListeners.delete(listener) }
  }

  private notifyReviewChange(selection: SavedSelection | null, change: DatasetReviewChange): void {
    if (selection !== this.selection || !paged(selection) || (this.summary?.kind !== 'dataset' && this.summary?.kind !== 'studio_random')) return
    this.reviewListeners.forEach(listener => listener(change))
  }

  async loadExperiments(offset = this.listOffset): Promise<void> {
    const epoch = ++this.listEpoch
    const mirrorRevision = this.mirrorRevision
    this.listController?.abort()
    const controller = new AbortController()
    this.listController = controller
    this.listLoading = true
    this.listError = ''
    try {
      const page = await this.api.experiments(offset, 20, controller.signal)
      if (epoch !== this.listEpoch) return
      runInAction(() => {
        this.experiments = page.items.map(summary => this.applyCoverMirrorUpdates(summary, mirrorRevision))
        this.listOffset = offset
        this.nextListOffset = page.next_offset
        this.listLoaded = true
      })
    } catch (error) {
      if (epoch === this.listEpoch) runInAction(() => { this.listError = errorText(error) })
    } finally {
      if (epoch === this.listEpoch) runInAction(() => { this.listLoading = false })
    }
  }

  /**
   * Permanently delete saved experiments one by one (server refuses active ones).
   * Closes the viewer if it shows a deleted set, then reloads the current page.
   */
  async deleteExperiments(ids: readonly string[]): Promise<{ deleted: string[]; groups: number; images: number; failed: { id: string; error: string }[] }> {
    const deleted: string[] = []
    const failed: { id: string; error: string }[] = []
    let groups = 0
    let images = 0
    for (const id of ids) {
      try {
        const result = await this.api.deleteExperiment(id)
        deleted.push(id)
        groups += result.deleted_groups
        images += result.deleted_images
      } catch (error) {
        failed.push({ id, error: errorText(error) })
      }
    }
    runInAction(() => {
      if (this.selection?.kind === 'experiment' && deleted.includes(this.selection.id)) this.close()
      this.experiments = this.experiments.filter(item => !deleted.includes(item.id))
    })
    // The server drops deleted sets from every collection.
    if (deleted.length && this.collectionsLoaded) void this.loadCollections()
    // A now-empty later page falls back one page.
    const offset = !this.experiments.length && this.listOffset > 0 ? Math.max(0, this.listOffset - 20) : this.listOffset
    await this.loadExperiments(offset)
    return { deleted, groups, images, failed }
  }

  /** Set or clear a saved training set's name; throws so the caller can show the error. */
  async renameExperiment(id: string, name: string): Promise<void> {
    const cleaned = name.split(/\s+/).filter(Boolean).join(' ')
    await this.api.renameExperiment(id, cleaned || null)
    runInAction(() => {
      this.experiments = this.experiments.map(item => item.id === id ? { ...item, name: cleaned || null } : item)
    })
  }

  async loadCollections(): Promise<void> {
    const epoch = ++this.collectionsEpoch
    this.collectionsLoading = true
    this.collectionsError = ''
    try {
      const items = await this.api.collections()
      if (epoch !== this.collectionsEpoch) return
      runInAction(() => {
        this.collections = items
        this.collectionsLoaded = true
      })
    } catch (error) {
      if (epoch === this.collectionsEpoch) runInAction(() => { this.collectionsError = errorText(error) })
    } finally {
      if (epoch === this.collectionsEpoch) runInAction(() => { this.collectionsLoading = false })
    }
  }

  /** Create a collection of saved training sets; throws so the caller can show the error. */
  async createCollection(name: string, experimentIds: readonly string[]): Promise<CollectionSummary> {
    const created = await this.api.createCollection(name.split(/\s+/).filter(Boolean).join(' '), experimentIds)
    await this.loadCollections()
    return created
  }

  /** Rename and/or replace the ordered member list; never changes the member sets. */
  async updateCollection(id: string, changes: { name?: string; experiment_ids?: readonly string[] }): Promise<void> {
    const name = changes.name?.split(/\s+/).filter(Boolean).join(' ')
    const updated = await this.api.updateCollection(id, { ...changes, ...(name !== undefined ? { name } : {}) })
    runInAction(() => {
      this.collections = this.collections.map(item => item.id === id ? updated : item)
    })
    // An open collection whose members changed must re-page from its new definition.
    if (this.selection?.kind === 'collection' && this.selection.id === id) {
      if (changes.experiment_ids) await this.openCollection(id)
      else runInAction(() => { if (this.summary?.id === id) this.summary = { ...this.summary, name: updated.name } })
    }
  }

  /** Remove only the grouping; member sets and images stay. */
  async deleteCollection(id: string): Promise<void> {
    await this.api.deleteCollection(id)
    runInAction(() => {
      if (this.selection?.kind === 'collection' && this.selection.id === id) this.close()
      this.collections = this.collections.filter(item => item.id !== id)
    })
  }

  async openCollection(id: string): Promise<void> {
    this.close()
    this.selection = { kind: 'collection', id }
    const known = this.collections.find(collection => collection.id === id) ?? null
    this.summary = known
    this.collectionMembers = known?.members ?? []
    this.grid = true
    await this.loadGroup(0, 0, true)
  }

  /** The open dataset review scope (set or collection), for grid/cleanup consumers. */
  get reviewSource(): ReviewSource | null {
    return paged(this.selection) ? { kind: this.selection.kind, id: this.selection.id } : null
  }

  async openGeneration(id: string): Promise<void> {
    this.close()
    this.selection = { kind: 'generation', id }
    await this.loadGroup(0)
  }

  async openExperiment(id: string): Promise<void> {
    this.close()
    this.selection = { kind: 'experiment', id }
    this.summary = this.experiments.find(experiment => experiment.id === id) ?? null
    this.grid = this.summary?.kind === 'dataset' || this.summary?.kind === 'studio_random'
    await this.loadGroup(0, 0, true)
  }

  get imageSlots(): number {
    return this.job?.status === 'succeeded' ? Math.max(1, this.job.image_urls.length) : 1
  }

  get currentPurged(): boolean {
    return this.job !== null && imagePurged(this.job, this.imageIndex)
  }

  get retainedIndexes(): number[] {
    return this.job ? retainedImageIndexes(this.job) : []
  }

  get canPrevious(): boolean {
    return !this.loading && !this.purgeBusy && this.job !== null && (this.retainedIndexes.some(index => index < this.imageIndex)
      || (paged(this.selection) && this.groupOffset > 0))
  }

  get canNext(): boolean {
    return !this.loading && !this.purgeBusy && this.job !== null && (this.retainedIndexes.some(index => index > this.imageIndex)
      || (paged(this.selection) && this.nextGroupOffset !== null))
  }

  get preloading(): boolean {
    return this.preloadStatus === 'reading' || this.preloadStatus === 'loading'
  }

  get cachedImageCount(): number {
    return this.imageCache.size
  }

  get cachedImageBytes(): number {
    return this.imageCacheBytes
  }

  private get cacheLimit(): number {
    return this.preloadCacheEnabled ? PRELOAD_CACHE_LIMIT : IMAGE_CACHE_LIMIT
  }

  private get cacheByteLimit(): number {
    return this.preloadCacheEnabled ? PRELOAD_CACHE_BYTES : IMAGE_CACHE_BYTES
  }

  /** An explicit, read-only pass bounded to the groups recorded at its start. */
  async preloadImages(): Promise<void> {
    const selection = this.selection
    if (!paged(selection) || this.preloading || this.grid || this.purgeBusy) return
    const epoch = ++this.preloadEpoch
    const controller = new AbortController()
    this.preloadController = controller
    this.preloadCacheEnabled = true
    this.pruneExpiredImages()
    this.preloadStatus = 'reading'
    this.preloadGroupLimit = null
    this.preloadProcessedGroups = 0
    this.preloadProcessedImages = 0
    this.preloadSkippedGroups = 0
    this.preloadFailedImages = 0
    this.preloadError = ''
    this.preloadImageError = ''
    try {
      let groupLimit: number | null = null
      for (let offset = 0; groupLimit === null || offset < groupLimit; offset += PRELOAD_PAGE_SIZE) {
        runInAction(() => { this.preloadStatus = 'reading' })
        const page = await this.api.reviewPage(selection, offset, PRELOAD_PAGE_SIZE, controller.signal)
        if (!this.isCurrentPreload(epoch, selection.id, controller.signal)) return
        if (page.summary.id !== selection.id || !Number.isSafeInteger(page.summary.group_count) || page.summary.group_count < 0
          || page.items.length > PRELOAD_PAGE_SIZE
          || (selection.kind === 'experiment' && page.items.some(job => job.parameters.experiment?.id !== selection.id))) {
          throw new ApiFailure(0, 'invalid_response', '实验记录不匹配，请重新加载全部图片。')
        }
        if (groupLimit === null) {
          groupLimit = page.summary.group_count
          runInAction(() => { this.preloadGroupLimit = groupLimit })
        }
        const expectedGroups = Math.min(PRELOAD_PAGE_SIZE, groupLimit - offset)
        for (const job of page.items.slice(0, expectedGroups)) {
          if (!this.isCurrentPreload(epoch, selection.id, controller.signal)) return
          const expiresAt = job.result_expires_at ?? Infinity
          const indexes = retainedImageIndexes(job)
          if (job.status !== 'succeeded' || indexes.length === 0 || !(expiresAt > Date.now() / 1000)) {
            runInAction(() => {
              this.preloadSkippedGroups += 1
              this.preloadProcessedGroups += 1
            })
            continue
          }
          for (const index of indexes) {
            const path = job.image_urls[index]
            if (!this.isCurrentPreload(epoch, selection.id, controller.signal)) return
            runInAction(() => { this.preloadStatus = 'loading' })
            try {
              if (!this.cachedImage(path, expiresAt)) {
                // Do not evict earlier preloads just to make this pass continue.
                if (this.imageCache.size >= this.cacheLimit) {
                  runInAction(() => { this.preloadStatus = 'capacity' })
                  return
                }
                const blob = await this.api.image(path, controller.signal)
                if (!this.isCurrentPreload(epoch, selection.id, controller.signal)) return
                // Foreground navigation may have cached this same path during the read.
                if (!this.cachedImage(path, expiresAt) && !this.retainPreloadedImage(path, blob, expiresAt)) {
                  runInAction(() => { this.preloadStatus = 'capacity' })
                  return
                }
              }
            } catch (error) {
              if (!this.isCurrentPreload(epoch, selection.id, controller.signal)) return
              runInAction(() => {
                this.preloadFailedImages += 1
                this.preloadImageError = errorText(error)
              })
            }
            runInAction(() => { this.preloadProcessedImages += 1 })
          }
          runInAction(() => { this.preloadProcessedGroups += 1 })
        }
        if (page.items.length < expectedGroups) {
          throw new ApiFailure(0, 'invalid_response', '实验记录已变化，部分记录尚未检查，请重新加载全部图片。')
        }
      }
      runInAction(() => { this.preloadStatus = 'completed' })
    } catch (error) {
      if (this.isCurrentPreload(epoch, selection.id, controller.signal)) runInAction(() => {
        this.preloadStatus = 'error'
        this.preloadError = errorText(error)
      })
    } finally {
      if (this.isCurrentPreload(epoch, selection.id, controller.signal)) runInAction(() => {
        this.pruneExpiredImages()
        this.preloadController = null
      })
    }
  }

  cancelPreload(): void {
    if (!this.preloading) return
    this.preloadEpoch += 1
    this.preloadController?.abort()
    this.preloadController = null
    this.pruneExpiredImages()
    this.preloadStatus = 'cancelled'
  }

  private isCurrentPreload(epoch: number, id: string, signal: AbortSignal): boolean {
    return epoch === this.preloadEpoch && !signal.aborted && paged(this.selection) && this.selection.id === id
  }

  get currentDiscarded(): boolean {
    return this.job?.discarded_images?.includes(this.imageIndex) === true
  }

  get currentMirrored(): boolean {
    return this.job !== null && imageMirrored(this.job, this.imageIndex)
  }

  get canMirror(): boolean {
    return this.job?.parameters.experiment?.kind === 'dataset' && this.job.status === 'succeeded'
      && this.image !== null && !this.currentPurged && !this.loading && !this.imageLoading && !this.purgeBusy
  }

  private applyCoverMirrorUpdates(summary: ExperimentSummary, since: number): ExperimentSummary {
    const change = summary.cover_job_id ? this.mirrorUpdates.get(`${summary.cover_job_id}:0`) : undefined
    return change && change.revision > since ? { ...summary, cover_mirrored: change.mirrored } : summary
  }

  /** Persist a training-version edit; every cached PNG/WebP remains the original. */
  async setMirrored(mirrored: boolean): Promise<void> {
    const job = this.job
    const selection = this.selection
    const index = this.imageIndex
    if (!selection || !job || !this.canMirror || this.mirrorBusy || mirrored === this.currentMirrored) return
    const epoch = this.viewerEpoch
    this.mirrorBusy = true
    this.mirrorError = ''
    try {
      await this.api.setImageMirrored(job.id, index, mirrored)
      if (this.selection !== selection) return
      runInAction(() => {
        this.mirrorUpdates.set(`${job.id}:${index}`, { jobId: job.id, index, mirrored, revision: ++this.mirrorRevision })
        this.onImageMirror(job.id, index, mirrored)
        this.experiments = this.experiments.map(summary => index === 0 && summary.cover_job_id === job.id
          ? { ...summary, cover_mirrored: mirrored } : summary)
        this.notifyReviewChange(selection, { kind: 'mirror', jobId: job.id, index, mirrored })
        if (index === 0 && this.summary?.cover_job_id === job.id) this.summary = { ...this.summary, cover_mirrored: mirrored }
        if (this.job?.id === job.id) this.job = withImageMirror(this.job, index, mirrored)
      })
    } catch (error) {
      runInAction(() => {
        if (epoch === this.viewerEpoch && this.selection === selection) this.mirrorError = errorText(error)
      })
    } finally {
      runInAction(() => { if (this.selection === selection) this.mirrorBusy = false })
    }
  }

  setHideDiscarded(value: boolean): void {
    this.hideDiscarded = value
  }

  /** Marks or restores the shown image on the server; the file itself is kept. */
  async toggleDiscard(): Promise<void> {
    const job = this.job
    const selection = this.selection
    const index = this.imageIndex
    if (!job || job.status !== 'succeeded' || index >= job.image_urls.length || this.currentPurged || this.discardBusy || this.purgeBusy) return
    const discarded = !this.currentDiscarded
    const epoch = this.viewerEpoch
    this.discardBusy = true
    this.discardError = ''
    try {
      await this.api.setImageDiscarded(job.id, index, discarded)
      runInAction(() => {
        this.notifyReviewChange(selection, { kind: 'discard', jobId: job.id, index, discarded })
        if (epoch !== this.viewerEpoch || this.job?.id !== job.id) return
        const marks = new Set(this.job.discarded_images ?? [])
        if (discarded) marks.add(index)
        else marks.delete(index)
        this.job = { ...this.job, discarded_images: [...marks].sort((left, right) => left - right) }
      })
    } catch (error) {
      runInAction(() => { if (epoch === this.viewerEpoch) this.discardError = errorText(error) })
    } finally {
      runInAction(() => { if (this.selection === selection) this.discardBusy = false })
    }
  }

  /** Save (string) or clear (null) the shown training-set group's caption override; throws on failure. */
  async setCaption(caption: string | null): Promise<void> {
    const job = this.job
    const selection = this.selection
    const experimentId = job?.parameters.experiment?.id
    if (!job || job.parameters.experiment?.kind !== 'dataset' || !experimentId) return
    const epoch = this.viewerEpoch
    await this.api.setCaptions(experimentId, [{ job_id: job.id, caption }])
    runInAction(() => {
      this.notifyReviewChange(selection, { kind: 'caption', jobId: job.id, caption })
      if (epoch !== this.viewerEpoch || this.job?.id !== job.id) return
      this.job = { ...this.job, caption_override: caption }
    })
  }

  /** Training-set groups only; failed groups and expired images can be re-run too. */
  get canRerun(): boolean {
    const job = this.job
    return this.selection?.kind === 'experiment' && job?.parameters.experiment?.kind === 'dataset'
      && (job.status === 'succeeded' || job.status === 'failed') && !allImagesPurged(job) && !this.currentPurged && !this.purgeBusy
  }

  /**
   * One paid generation: same frozen prompt/settings/references, one sample, new random
   * seed. Submitted as a one-item server re-run batch (like the review grid), so it waits
   * in the owner's run queue instead of being refused when the live admission queue is
   * full. The shown image is marked discarded when the server submits the re-run.
   * `batchId` is reused after an unknown outcome so a retry cannot queue it twice.
   * Resolves to the accepted run, 'refused' (definite 4xx: draw a new id) or 'unknown'.
   */
  async rerunCurrent(edits: RerunEdits, batchId: string): Promise<ExperimentRunState | 'refused' | 'unknown' | null> {
    const job = this.job
    const selection = this.selection
    if (!job || !selection || !this.canRerun || this.rerunBusy) return null
    const index = job.status === 'succeeded' && this.imageIndex < job.image_urls.length
      && !this.currentDiscarded ? this.imageIndex : null
    const epoch = this.viewerEpoch
    const name = `${(this.summary?.name || '训练集').slice(0, 72)} · 重跑`
    this.rerunBusy = true
    this.rerunError = ''
    this.rerunMessage = ''
    try {
      const run = await this.api.createRerunBatch({
        id: batchId, experiment_id: selection.id, name,
        items: [{ job_id: job.id, ...(index !== null ? { discard_index: index } : {}), ...edits }],
      })
      runInAction(() => {
        this.notifyReviewChange(selection, { kind: 'rerun', jobId: job.id, run })
        if (epoch !== this.viewerEpoch || this.job?.id !== job.id) return
        const changed = [edits.prompt !== undefined && '新训练词', edits.characters !== undefined && '新人物', edits.style_prompt !== undefined && '新画风'].filter(Boolean).join('、')
        this.rerunMessage = `已加入服务器队列（${changed || '同提示词'}、新随机种子）${run.queue_position ? `，前面还有 ${run.queue_position} 个任务` : '，马上开始'}${index !== null ? '；开始生成时原图会标记弃置（可恢复）' : ''}。可以关闭页面，进度见「实验与训练集队列」；完成后新图排在本条之后，点「刷新保存记录」后按 → 查看。`
      })
      return this.selection === selection ? run : null
    } catch (error) {
      const definite = error instanceof ApiFailure && error.status >= 400 && error.status < 500
      runInAction(() => {
        if (epoch !== this.viewerEpoch) return
        this.rerunError = definite ? errorText(error)
          : `提交结果未知：${errorText(error)} 请先在「实验与训练集队列」核对；不修改内容直接再点「提交重跑」不会重复排队。`
      })
      return this.selection === selection ? definite ? 'refused' : 'unknown' : null
    } finally {
      runInAction(() => { if (this.selection === selection) this.rerunBusy = false })
    }
  }

  async move(direction: -1 | 1): Promise<void> {
    const selection = this.selection
    if (!selection || this.grid) return
    await this.step(direction)
    // In review mode keep going the same way past discarded images (bounded).
    for (let hops = 0; this.selection === selection && !this.grid
      && (this.currentPurged || (this.hideDiscarded && this.currentDiscarded)) && hops < 2000; hops += 1) {
      if (direction === -1 ? !this.canPrevious : !this.canNext) break
      await this.step(direction)
    }
  }

  private async step(direction: -1 | 1): Promise<void> {
    if (direction === -1 ? !this.canPrevious : !this.canNext) return
    const indexes = this.retainedIndexes
    const index = direction === 1 ? indexes.find(index => index > this.imageIndex) : [...indexes].reverse().find(index => index < this.imageIndex)
    if (index !== undefined) {
      await this.loadGroup(this.groupOffset, index)
    } else if (direction === -1) {
      await this.loadGroup(this.groupOffset - 1, 'last')
    } else if (this.nextGroupOffset !== null) {
      await this.loadGroup(this.nextGroupOffset)
    }
  }

  /** Opens one group/image of the current experiment, e.g. from the review grid. */
  async showGroup(offset: number, image = 0): Promise<void> {
    if (!paged(this.selection) || !Number.isSafeInteger(offset) || offset < 0 || this.purgeBusy) return
    this.grid = false
    await this.loadGroup(offset, image)
  }

  showGrid(): void {
    if (!paged(this.selection) || (this.summary?.kind !== 'dataset' && this.summary?.kind !== 'studio_random') || this.purgeBusy) return
    this.grid = true
    this.clearViewerImages()
  }

  async showSingle(): Promise<void> {
    const selection = this.selection
    await this.showGroup(this.groupOffset, this.imageIndex)
    if (this.selection === selection && !this.grid && this.currentPurged && this.canNext) await this.move(1)
  }

  /** One current-set mutation; late results cannot repopulate another selection/session. */
  async purgeDiscardedImages(): Promise<ImagePurgeResult> {
    const selection = this.selection
    if (!paged(selection) || (this.summary?.kind !== 'dataset' && this.summary?.kind !== 'studio_random') || this.purgeBusy) {
      throw new ApiFailure(0, 'invalid_state', '请先打开要清理的训练集。')
    }
    this.purgeBusy = true
    this.clearViewerImages()
    // A collection cleans every member set: invalidate each one's cached results.
    const scopes = selection.kind === 'collection' ? this.collectionMembers.map(member => member.id) : [selection.id]
    scopes.forEach(id => this.onDatasetCleanup(id))
    try {
      return await this.api.purgeDiscardedImages(selection.id, selection.kind)
    } finally {
      // A resumed generation may finish while cleanup is in flight, including
      // after this saved selection closes or is replaced.
      scopes.forEach(id => this.onDatasetCleanup(id))
      if (this.selection === selection) {
        this.clearViewerImages()
        // Refresh even after a transport error: the server may already have purged files.
        await Promise.all([this.loadGroup(this.groupOffset, this.requestedImage), this.loadExperiments(),
          ...(selection.kind === 'collection' ? [this.loadCollections()] : [])])
        if (this.selection === selection) runInAction(() => { this.purgeBusy = false })
      }
    }
  }

  async retry(): Promise<void> {
    if (this.loading || !this.selection) return
    await this.loadGroup(this.groupOffset, this.requestedImage)
  }

  private async loadGroup(offset: number, requestedImage: number | 'last' = 0, preferGrid = false): Promise<void> {
    const selection = this.selection
    if (!selection) return
    const epoch = ++this.viewerEpoch
    const mirrorRevision = this.mirrorRevision
    this.viewerController?.abort()
    const controller = new AbortController()
    this.viewerController = controller
    this.releaseImage()
    this.discardError = ''
    this.mirrorError = ''
    this.rerunError = ''
    this.rerunMessage = ''
    this.groupOffset = offset
    this.requestedImage = requestedImage
    this.job = null
    this.nextGroupOffset = null
    this.imageIndex = 0
    this.loading = true
    this.imageLoading = false
    this.error = ''
    this.imageError = ''
    try {
      let job: GenerationView | undefined
      let summary: ExperimentSummary | null = null
      let nextOffset: number | null = null
      if (paged(selection)) {
        const page = await this.api.reviewPage(selection, offset, 1, controller.signal)
        job = page.items[0]
        summary = page.summary
        nextOffset = page.next_offset
        if (summary.id !== selection.id || (selection.kind === 'experiment' && job && job.parameters.experiment?.id !== selection.id)) {
          throw new ApiFailure(0, 'invalid_response', '实验记录不匹配，请重新打开。')
        }
        if (selection.kind === 'collection' && epoch === this.viewerEpoch) {
          const members = (page.summary as CollectionSummary).members
          runInAction(() => { this.collectionMembers = members })
        }
      } else {
        job = await this.api.generation(selection.id, controller.signal)
      }
      if (epoch !== this.viewerEpoch) return
      if (!job && summary?.kind !== 'dataset' && summary?.kind !== 'studio_random') throw new ApiFailure(404, 'not_found', '没有可查看的实验组。')
      runInAction(() => {
        this.job = job ? applyImageMirrorUpdates(job, this.mirrorUpdates.values(), mirrorRevision) : null
        this.summary = summary ? this.applyCoverMirrorUpdates(summary, mirrorRevision) : null
        if (preferGrid) this.grid = summary?.kind === 'dataset' || summary?.kind === 'studio_random'
        this.nextGroupOffset = nextOffset
        const indexes = this.retainedIndexes
        this.imageIndex = requestedImage === 'last' ? indexes.at(-1) ?? 0
          : indexes.find(index => index >= requestedImage) ?? indexes[0] ?? 0
        this.loading = false
      })
      if (!this.grid) await this.loadSelectedImage(epoch, controller.signal)
      if (!this.grid && (job?.status === 'queued' || job?.status === 'running')) {
        // Re-runs finish in the background; refresh this entry until it settles.
        setTimeout(() => { if (epoch === this.viewerEpoch) void this.retry() }, 5000)
      }
    } catch (error) {
      if (epoch === this.viewerEpoch) runInAction(() => { this.error = errorText(error) })
    } finally {
      if (epoch === this.viewerEpoch) runInAction(() => { this.loading = false })
    }
  }

  private async loadSelectedImage(epoch: number, signal: AbortSignal): Promise<void> {
    if (epoch !== this.viewerEpoch) return
    this.pruneExpiredImages()
    const job = this.job
    const index = this.imageIndex
    const path = job?.status === 'succeeded' && !imagePurged(job, index) ? job.image_urls[index] : undefined
    if (!job || !path) return
    this.imageLoading = true
    try {
      const expiresAt = job.result_expires_at ?? Infinity
      if (expiresAt <= Date.now() / 1000) {
        throw new ApiFailure(404, 'image_unavailable', 'This result image has expired.')
      }
      let url = this.cachedImage(path, expiresAt)
      if (!url) {
        const blob = await this.api.image(path, signal)
        if (epoch !== this.viewerEpoch) return
        if (expiresAt <= Date.now() / 1000) {
          throw new ApiFailure(404, 'image_unavailable', 'This result image has expired.')
        }
        // A completed read can only populate this still-open viewer's cache.
        url = this.cachedImage(path, expiresAt) ?? this.retainImage(path, blob, expiresAt)
      }
      runInAction(() => {
        this.image = { url, index, filename: `generation-${job.id}-${job.effective_seed}-${index + 1}.png` }
      })
    } catch (error) {
      if (epoch === this.viewerEpoch) runInAction(() => { this.imageError = errorText(error) })
    } finally {
      if (epoch === this.viewerEpoch) runInAction(() => { this.imageLoading = false })
    }
  }

  private cachedImage(path: string, expiresAt: number): string | null {
    this.pruneExpiredImages()
    let cached = this.imageCache.get(path)
    const transient = this.transientImage
    // Explicit preload may make an already displayed oversized PNG cacheable.
    // Transfer its existing URL rather than downloading/owning it a second time.
    if (!cached && transient?.path === path
      && Math.min(expiresAt, transient.expiresAt) > Date.now() / 1000
      && this.imageCache.size < this.cacheLimit && this.imageCacheBytes + transient.size <= this.cacheByteLimit) {
      cached = { url: transient.url, size: transient.size, expiresAt: Math.min(expiresAt, transient.expiresAt) }
      this.imageCache.set(path, cached)
      this.imageCacheBytes += transient.size
      this.transientImage = null
    }
    if (!cached) return null
    if (!(expiresAt > Date.now() / 1000)) {
      this.removeCachedImage(path)
      return null
    }
    // A metadata refresh never extends the original cached lifetime.
    cached.expiresAt = Math.min(cached.expiresAt, expiresAt)
    if (cached.expiresAt <= Date.now() / 1000) {
      this.removeCachedImage(path)
      return null
    }
    this.imageCache.delete(path)
    this.imageCache.set(path, cached)
    return cached.url
  }

  private retainImage(path: string, blob: Blob, expiresAt: number): string {
    this.pruneExpiredImages()
    if (expiresAt <= Date.now() / 1000) {
      throw new ApiFailure(404, 'image_unavailable', 'This result image has expired.')
    }
    let cacheable = expiresAt > Date.now() / 1000
      && blob.size <= this.cacheByteLimit
    if (cacheable) {
      while (this.imageCache.size >= this.cacheLimit || this.imageCacheBytes + blob.size > this.cacheByteLimit) {
        // The visible cached URL remains valid until navigation releases its reference.
        const oldest = [...this.imageCache].find(([, entry]) => entry.url !== this.image?.url)
        if (!oldest) { cacheable = false; break }
        this.removeCachedImage(oldest[0])
      }
    }
    const url = URL.createObjectURL(blob)
    if (cacheable) {
      this.imageCache.set(path, { url, size: blob.size, expiresAt })
      this.imageCacheBytes += blob.size
    } else {
      // Uncacheable images belong only to the current display.
      this.transientImage = { path, url, size: blob.size, expiresAt }
    }
    return url
  }

  private retainPreloadedImage(path: string, blob: Blob, expiresAt: number): boolean {
    this.pruneExpiredImages()
    if (expiresAt <= Date.now() / 1000) {
      throw new ApiFailure(404, 'image_unavailable', 'This result image has expired.')
    }
    if (this.imageCache.size >= this.cacheLimit || this.imageCacheBytes + blob.size > this.cacheByteLimit) return false
    // Background reads never create display-owned/transient URLs or evict entries.
    const url = URL.createObjectURL(blob)
    this.imageCache.set(path, { url, size: blob.size, expiresAt })
    this.imageCacheBytes += blob.size
    return true
  }

  private removeCachedImage(path: string): void {
    const cached = this.imageCache.get(path)
    if (!cached) return
    this.imageCache.delete(path)
    this.imageCacheBytes -= cached.size
    if (this.image?.url === cached.url) this.image = null
    URL.revokeObjectURL(cached.url)
  }

  private pruneExpiredImages(): void {
    const now = Date.now() / 1000
    for (const [path, cached] of this.imageCache) {
      if (cached.expiresAt <= now) this.removeCachedImage(path)
    }
  }

  private releaseImage(): void {
    if (this.transientImage) URL.revokeObjectURL(this.transientImage.url)
    this.transientImage = null
    this.image = null
  }

  private clearViewerImages(): void {
    this.viewerEpoch += 1
    this.preloadEpoch += 1
    this.viewerController?.abort()
    this.preloadController?.abort()
    this.viewerController = null
    this.preloadController = null
    this.preloadCacheEnabled = false
    this.releaseImage()
    for (const path of this.imageCache.keys()) this.removeCachedImage(path)
    this.loading = false
    this.imageLoading = false
    this.preloadStatus = 'idle'
    this.preloadGroupLimit = null
    this.preloadProcessedGroups = 0
    this.preloadProcessedImages = 0
    this.preloadSkippedGroups = 0
    this.preloadFailedImages = 0
    this.preloadError = ''
    this.preloadImageError = ''
  }

  close(): void {
    this.clearViewerImages()
    this.reviewListeners.clear()
    this.selectionVersion += 1
    this.grid = false
    this.purgeBusy = false
    this.selection = null
    this.summary = null
    this.collectionMembers = []
    this.job = null
    this.groupOffset = 0
    this.nextGroupOffset = null
    this.imageIndex = 0
    this.requestedImage = 0
    this.loading = false
    this.imageLoading = false
    this.error = ''
    this.imageError = ''
    this.discardBusy = false
    this.discardError = ''
    this.mirrorBusy = false
    this.mirrorError = ''
    this.rerunBusy = false
    this.rerunError = ''
    this.rerunMessage = ''
  }

  reset(): void {
    this.mirrorUpdates.clear()
    this.mirrorRevision = 0
    this.close()
    this.listEpoch += 1
    this.listController?.abort()
    this.listController = null
    this.experiments = []
    this.listOffset = 0
    this.nextListOffset = null
    this.listLoaded = false
    this.listLoading = false
    this.listError = ''
    this.collectionsEpoch += 1
    this.collections = []
    this.collectionsLoaded = false
    this.collectionsLoading = false
    this.collectionsError = ''
  }
}
