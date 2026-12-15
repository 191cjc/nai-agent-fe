/** MobX store for the site-wide shared tag glossary and lazily loaded built-in dictionary. */
import { action, computed, makeObservable, observable, runInAction } from 'mobx'
import {
  lookupTag,
  normalizeGlossaryTag,
  type GlossaryEntry,
  type GlossaryImportItem,
  type GlossaryImportMode,
  type GlossaryImportResult,
  type GlossaryLookup,
  type GlossaryMap,
  type GlossarySnapshot,
} from './glossary.ts'
import { loadTagGlossary } from './review-tag-gloss.ts'

export interface GlossaryApi {
  glossary(signal?: AbortSignal): Promise<GlossarySnapshot>
  saveGlossaryEntry(tag: string, zh: string, signal?: AbortSignal): Promise<GlossaryEntry>
  deleteGlossaryEntry(tag: string, signal?: AbortSignal): Promise<void>
  importGlossary(entries: readonly GlossaryImportItem[], mode: GlossaryImportMode, signal?: AbortSignal): Promise<GlossaryImportResult>
}

export interface PreferenceStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

const INLINE_PREF_KEY = 'nai.glossary.inline'
const EMPTY_MAP: GlossaryMap = Object.freeze({})

function defaultStorage(): PreferenceStorage | null {
  try { return globalThis.localStorage ?? null } catch { return null }
}

function readInlinePref(storage: PreferenceStorage | null): boolean {
  try { return storage?.getItem(INLINE_PREF_KEY) !== '0' } catch { return true }
}

function buildMap(entries: readonly GlossaryEntry[]): GlossaryMap {
  const map: Record<string, string> = Object.create(null) as Record<string, string>
  for (const entry of entries) map[entry.tag] = entry.zh
  return map
}

function messageOf(error: unknown): string {
  if (error && typeof error === 'object' && 'message' in error && typeof (error as { message: unknown }).message === 'string') {
    const code = 'code' in error && typeof (error as { code: unknown }).code === 'string' ? (error as { code: string }).code : ''
    if (code === 'glossary_full') return '共享词典已达上限，请先删除不再使用的词条。'
    if (code === 'not_found') return '词条不存在或已被删除。'
    if (code === 'session_expired') return '登录已过期，请重新登录。'
    return (error as { message: string }).message
  }
  return '无法加载共享词典，请稍后重试。'
}

export class GlossaryStore {
  entries: readonly GlossaryEntry[] = []
  customMap: GlossaryMap = EMPTY_MAP
  limit = 10_000
  loading = false
  loaded = false
  loadError = ''

  builtin: GlossaryMap | null = null
  builtinLoading = false
  builtinError = ''

  showInline: boolean
  version = 0

  private sessionEpoch = 0
  private loadingPromise: Promise<void> | null = null
  private builtinPromise: Promise<void> | null = null
  private readonly api: GlossaryApi
  private readonly loadBuiltin: () => Promise<GlossaryMap>
  private readonly storage: PreferenceStorage | null

  constructor(
    api: GlossaryApi,
    loadBuiltin: () => Promise<GlossaryMap> = loadTagGlossary,
    storage: PreferenceStorage | null = defaultStorage(),
  ) {
    this.api = api
    this.loadBuiltin = loadBuiltin
    this.storage = storage
    this.showInline = readInlinePref(storage)
    makeObservable(this, {
      entries: observable.ref,
      customMap: observable.ref,
      limit: observable,
      loading: observable,
      loaded: observable,
      loadError: observable,
      builtin: observable.ref,
      builtinLoading: observable,
      builtinError: observable,
      showInline: observable,
      version: observable,
      builtinCount: computed,
      setShowInline: action.bound,
      toggleShowInline: action.bound,
      reset: action.bound,
    })
  }

  get builtinCount(): number {
    return this.builtin ? Object.keys(this.builtin).length : 0
  }

  private applyEntries(next: readonly GlossaryEntry[], limit?: number): void {
    this.entries = next
    this.customMap = buildMap(next)
    if (typeof limit === 'number') this.limit = limit
    this.version += 1
  }

  setShowInline(next: boolean): void {
    this.showInline = next
    try { this.storage?.setItem(INLINE_PREF_KEY, next ? '1' : '0') } catch { /* ignore */ }
    if (next) void this.ensureReady()
  }

  toggleShowInline(): void {
    this.setShowInline(!this.showInline)
  }

  ensureLoaded(force = false): Promise<void> {
    if (!force && this.loaded) return Promise.resolve()
    if (!force && this.loadingPromise) return this.loadingPromise
    const epoch = this.sessionEpoch
    runInAction(() => {
      this.loading = true
      this.loadError = ''
    })
    const promise = this.api.glossary().then(snapshot => {
      if (epoch !== this.sessionEpoch) return
      runInAction(() => {
        this.applyEntries(snapshot.entries, snapshot.limit)
        this.loaded = true
        this.loadError = ''
      })
    }).catch(error => {
      if (epoch !== this.sessionEpoch) return
      runInAction(() => {
        this.loadError = messageOf(error)
      })
    }).finally(() => {
      if (this.loadingPromise === promise) this.loadingPromise = null
      if (epoch === this.sessionEpoch) {
        runInAction(() => { this.loading = false })
      }
    })
    this.loadingPromise = promise
    return promise
  }

  ensureBuiltin(): Promise<void> {
    if (this.builtin !== null) return Promise.resolve()
    if (this.builtinPromise) return this.builtinPromise
    runInAction(() => {
      this.builtinLoading = true
      this.builtinError = ''
    })
    const promise = this.loadBuiltin().then(table => {
      runInAction(() => {
        this.builtin = table
        this.builtinError = ''
        this.version += 1
      })
    }).catch(() => {
      runInAction(() => {
        this.builtinError = '内置词典加载失败，请刷新重试。'
      })
    }).finally(() => {
      if (this.builtinPromise === promise) this.builtinPromise = null
      runInAction(() => { this.builtinLoading = false })
    })
    this.builtinPromise = promise
    return promise
  }

  async ensureReady(): Promise<void> {
    await Promise.all([this.ensureLoaded(), this.ensureBuiltin()])
  }

  lookup(raw: string): GlossaryLookup {
    return lookupTag(raw, this.customMap, this.builtin)
  }

  async save(rawTag: string, rawZh: string): Promise<GlossaryEntry> {
    const epoch = this.sessionEpoch
    const saved = await this.api.saveGlossaryEntry(rawTag, rawZh)
    if (epoch === this.sessionEpoch) {
      runInAction(() => {
        const next = [saved, ...this.entries.filter(item => item.tag !== saved.tag)]
        this.applyEntries(next)
        this.loaded = true
        this.loadError = ''
      })
    }
    return saved
  }

  async remove(rawTag: string): Promise<void> {
    const epoch = this.sessionEpoch
    const key = normalizeGlossaryTag(rawTag)
    await this.api.deleteGlossaryEntry(key || rawTag)
    if (epoch === this.sessionEpoch) {
      runInAction(() => {
        const next = this.entries.filter(item => item.tag !== key)
        if (next.length !== this.entries.length) this.applyEntries(next)
      })
    }
  }

  async importEntries(items: readonly GlossaryImportItem[], mode: GlossaryImportMode): Promise<GlossaryImportResult> {
    const epoch = this.sessionEpoch
    const result = await this.api.importGlossary(items, mode)
    if (epoch === this.sessionEpoch) {
      runInAction(() => {
        this.applyEntries(result.entries)
        this.loaded = true
        this.loadError = ''
      })
    }
    return result
  }

  /** Clear server-backed entries on logout/401 while retaining the read-only built-in table. */
  reset(): void {
    this.sessionEpoch += 1
    this.loadingPromise = null
    this.entries = []
    this.customMap = EMPTY_MAP
    this.loading = false
    this.loaded = false
    this.loadError = ''
    this.version += 1
  }
}

const activeStoreBox = observable.box<GlossaryStore | null>(null, { deep: false })

export const setActiveGlossaryStore = action((store: GlossaryStore | null): void => {
  activeStoreBox.set(store)
})

/** Active shared custom glossary for non-context helpers (translatePrompt, recipe-gloss). */
export function getActiveCustomGlossary(): GlossaryMap {
  return activeStoreBox.get()?.customMap ?? EMPTY_MAP
}

export function getActiveGlossaryVersion(): number {
  return activeStoreBox.get()?.version ?? 0
}
