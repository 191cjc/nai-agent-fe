/** Shared React context and floating quick-edit popover for the site-wide tag glossary. */
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { observer } from 'mobx-react-lite'
import { BookOpen, RotateCcw, Save, Search, Trash2, X } from 'lucide-react'
import { errorText, type TagCandidate, type WorkspaceApi } from './api'
import { MAX_GLOSSARY_ZH_LENGTH, normalizeGlossaryTag, validateGlossaryZh } from './glossary'
import { setActiveGlossaryStore, type GlossaryStore } from './glossary-store'

interface QuickEditRequest {
  id: number
  key: string
  raw: string
  anchor: HTMLElement
}

export interface GlossaryContextValue {
  store: GlossaryStore
  openQuickEdit: (tag: string, anchor: HTMLElement, raw?: string) => void
  openManager?: () => void
}

const GlossaryContext = createContext<GlossaryContextValue | null>(null)

export function useGlossary(): GlossaryContextValue | null {
  return useContext(GlossaryContext)
}

export function GlossaryProvider({ store, api, onOpenManager, children }: {
  store: GlossaryStore
  api: Pick<WorkspaceApi, 'search'>
  onOpenManager?: () => void
  children: ReactNode
}) {
  const [request, setRequest] = useState<QuickEditRequest | null>(null)
  const seqRef = useRef(0)

  useEffect(() => {
    setActiveGlossaryStore(store)
    return () => setActiveGlossaryStore(null)
  }, [store])

  const openQuickEdit = useCallback((tag: string, anchor: HTMLElement, raw?: string) => {
    const key = normalizeGlossaryTag(tag)
    if (!key) return
    void store.ensureReady()
    setRequest(current => current && current.anchor === anchor && current.key === key
      ? null
      : { id: ++seqRef.current, key, raw: raw ?? tag, anchor })
  }, [store])

  const close = useCallback(() => setRequest(null), [])

  const openManagerRef = useRef(onOpenManager)
  useEffect(() => { openManagerRef.current = onOpenManager }, [onOpenManager])
  const hasManager = Boolean(onOpenManager)
  const openManager = useCallback(() => { openManagerRef.current?.() }, [])

  const value = useMemo<GlossaryContextValue>(
    () => ({ store, openQuickEdit, openManager: hasManager ? openManager : undefined }),
    [store, openQuickEdit, hasManager, openManager],
  )

  return <GlossaryContext.Provider value={value}>
    {children}
    {request && <GlossaryQuickEditPopover key={request.id} request={request} store={store} api={api}
      onClose={close} onOpenManager={onOpenManager ? () => { close(); onOpenManager() } : undefined} />}
  </GlossaryContext.Provider>
}

function isAnchorVisible(element: HTMLElement): boolean {
  if (!element.isConnected || element.closest('[hidden], [inert]')) return false
  const rect = element.getBoundingClientRect()
  return rect.width > 0 || rect.height > 0
}

const GlossaryQuickEditPopover = observer(({ request, store, api, onClose, onOpenManager }: {
  request: QuickEditRequest
  store: GlossaryStore
  api: Pick<WorkspaceApi, 'search'>
  onClose: () => void
  onOpenManager?: () => void
}) => {
  const hit = store.lookup(request.key)
  const [draft, setDraft] = useState(() => hit.customZh ?? hit.builtinZh ?? '')
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [searching, setSearching] = useState(false)
  const [candidates, setCandidates] = useState<TagCandidate[] | null>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const searchAbort = useRef<AbortController | null>(null)
  const closeRef = useRef(onClose)
  closeRef.current = onClose

  // If the dictionary finished loading right after opening, populate the untouched input.
  useEffect(() => {
    if (!dirty) setDraft(hit.customZh ?? hit.builtinZh ?? '')
  }, [dirty, hit.customZh, hit.builtinZh])

  useEffect(() => () => searchAbort.current?.abort(), [])

  useLayoutEffect(() => {
    const panel = panelRef.current
    if (!panel) return
    let frame = 0
    const position = () => {
      if (!isAnchorVisible(request.anchor)) { closeRef.current(); return }
      const margin = 8
      const rect = request.anchor.getBoundingClientRect()
      const vw = window.visualViewport?.width ?? window.innerWidth
      const vh = window.visualViewport?.height ?? window.innerHeight
      const ox = window.visualViewport?.offsetLeft ?? 0
      const oy = window.visualViewport?.offsetTop ?? 0
      const pw = panel.offsetWidth || 320
      const ph = panel.offsetHeight || 200
      let left = rect.left
      if (left + pw > ox + vw - margin) left = ox + vw - pw - margin
      if (left < ox + margin) left = ox + margin
      let top = rect.bottom + 6
      if (top + ph > oy + vh - margin && rect.top - ph - 6 >= oy + margin) {
        top = rect.top - ph - 6
      } else if (top + ph > oy + vh - margin) {
        top = Math.max(oy + margin, oy + vh - ph - margin)
      }
      panel.style.left = `${Math.round(left)}px`
      panel.style.top = `${Math.round(top)}px`
    }
    const schedule = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(position) }
    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && !panel.contains(event.target) && !request.anchor.contains(event.target)) {
        closeRef.current()
      }
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      closeRef.current()
    }
    position()
    inputRef.current?.focus({ preventScroll: true })
    inputRef.current?.select()
    window.addEventListener('resize', schedule)
    window.addEventListener('scroll', schedule, true)
    window.visualViewport?.addEventListener('resize', schedule)
    document.addEventListener('pointerdown', onPointerDown, true)
    document.addEventListener('keydown', onKeyDown, true)
    const resize = new ResizeObserver(schedule)
    resize.observe(panel)
    return () => {
      cancelAnimationFrame(frame)
      resize.disconnect()
      window.removeEventListener('resize', schedule)
      window.removeEventListener('scroll', schedule, true)
      window.visualViewport?.removeEventListener('resize', schedule)
      document.removeEventListener('pointerdown', onPointerDown, true)
      document.removeEventListener('keydown', onKeyDown, true)
      if ((panel.contains(document.activeElement) || document.activeElement === document.body) && isAnchorVisible(request.anchor)) {
        request.anchor.focus({ preventScroll: true })
      }
    }
  }, [request])

  async function save() {
    if (busy) return
    const check = validateGlossaryZh(draft)
    if (!check.ok) { setError(check.error); return }
    setBusy(true)
    setError('')
    try {
      await store.save(request.key, check.zh)
      onClose()
    } catch (failure) {
      setError(errorText(failure))
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await store.remove(request.key)
      onClose()
    } catch (failure) {
      setError(errorText(failure))
    } finally {
      setBusy(false)
    }
  }

  async function lookupOnline() {
    searchAbort.current?.abort()
    const controller = new AbortController()
    searchAbort.current = controller
    setSearching(true)
    setError('')
    try {
      const response = await api.search(request.key, controller.signal)
      if (!controller.signal.aborted) setCandidates(response.results.slice(0, 8))
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorText(failure))
    } finally {
      if (searchAbort.current === controller) {
        searchAbort.current = null
        setSearching(false)
      }
    }
  }

  const badge = hit.customZh !== null
    ? (hit.builtinZh !== null ? '已覆盖内置' : '共享词条')
    : (hit.builtinZh !== null ? '内置词条' : '未收录')
  const showRawNote = request.raw.trim() && request.raw.trim() !== request.key
  const portalTarget = request.anchor.closest('dialog') ?? document.body

  return createPortal(
    <div id="glossary-quick-edit" ref={panelRef} className="glossary-popover" role="dialog" aria-label={`编辑 ${request.key} 的中文翻译`}>
      <header className="glossary-popover-head">
        <div className="glossary-popover-title">
          <code>{request.key}</code>
          <span className={`glossary-badge ${hit.customZh !== null ? 'custom' : hit.builtinZh !== null ? 'builtin' : 'missing'}`}>{badge}</span>
        </div>
        <button type="button" className="icon-button" aria-label="关闭词条编辑" onClick={onClose}><X size={15} aria-hidden="true" /></button>
      </header>
      {showRawNote && <p className="glossary-popover-meta">原文：<span>{request.raw.trim()}</span></p>}
      {hit.builtinZh !== null && <p className="glossary-popover-meta">内置释义：<span>{hit.builtinZh}</span></p>}
      <div className="glossary-popover-form">
        <input ref={inputRef} type="text" value={draft} maxLength={MAX_GLOSSARY_ZH_LENGTH} disabled={busy}
          aria-label="中文释义" placeholder="输入中文释义（Enter 保存）"
          onChange={event => { setDraft(event.target.value); setDirty(true); setError('') }}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
              event.preventDefault()
              event.stopPropagation()
              void save()
            }
          }} />
        <div className="glossary-popover-actions">
          <button type="button" className="primary" disabled={busy || !draft.trim()} onClick={() => void save()}>
            <Save size={13} aria-hidden="true" />{busy ? '保存中…' : '保存'}
          </button>
          <button type="button" className="secondary" disabled={busy || searching} onClick={() => void lookupOnline()} title="通过 DanbooruSearch 查找中文候选">
            <Search size={13} aria-hidden="true" />{searching ? '查询中…' : '查候选'}
          </button>
          {hit.customZh !== null && <button type="button" className="text-action danger" disabled={busy} onClick={() => void remove()}>
            {hit.builtinZh !== null ? <RotateCcw size={13} aria-hidden="true" /> : <Trash2 size={13} aria-hidden="true" />}
            {hit.builtinZh !== null ? '恢复内置' : '删除'}
          </button>}
        </div>
      </div>
      {error && <p className="prompt-weight-error" role="alert">{error}</p>}
      {candidates && <div className="glossary-candidates">
        {candidates.length === 0 && <span className="subtle">未查到相关候选词。</span>}
        {candidates.map((item, index) => <div key={`${item.tag}-${index}`} className="glossary-candidate-row">
          <div className="glossary-candidate-text">
            <code>{item.tag}</code>
            <span>{item.cn_name ?? '无中文'}</span>
          </div>
          {item.cn_name && <button type="button" className="text-action" onClick={() => {
            setDraft(item.cn_name!)
            setDirty(true)
            setError('')
            inputRef.current?.focus()
          }}>填入</button>}
        </div>)}
      </div>}
      <footer className="glossary-popover-foot">
        <span>全站共享 · 仅用于显示</span>
        {onOpenManager && <button type="button" className="text-action" onClick={onOpenManager}>
          <BookOpen size={12} aria-hidden="true" /> 词典管理
        </button>}
      </footer>
    </div>,
    portalTarget,
  )
})
