import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { observer } from 'mobx-react-lite'
import { Ban, Check, CheckSquare, FileUp, FlipHorizontal2, RefreshCw, RotateCcw, Save, Square, Trash2, Undo2, X } from 'lucide-react'
import {
  ApiFailure, errorText,
  type ReviewAction, type ReviewDecision, type ReviewDecisionResult, type ReviewDecisionTarget, type ReviewItem,
  type ReviewItemStatus, type ReviewRequestSummary, type ReviewSort,
} from './api'
import { ReviewThumbnailCache } from './review-thumbnail-cache'
import { cleanPatterns, compileTagFilter, splitPatternText, TagPatternError } from './tag-filter'
import { glossTag, loadTagGlossary, type TagGlossary } from './review-tag-gloss'
import type { AppStore } from './store'

/** Tiles per page: bounds preview requests and Blob memory like the training-set grid. */
const PAGE_SIZE = 60
const PREVIEW_CONCURRENCY = 4
const DISCARD_CONCURRENCY = 4
const BUSY_RETRIES = 3
const MAX_FILE_BYTES = 32 * 1024 * 1024
// Original images are retained until explicit deletion; previews never expire by time.
const NO_EXPIRY = Number.MAX_SAFE_INTEGER

const ACTION_LABELS: Record<ReviewAction, string> = {
  discard: '弃置', add_tags: '加训练词', remove_tags: '删训练词', mirror: '镜像',
}
const STATUS_LABELS: Record<ReviewItemStatus, string> = { pending: '待处理', accepted: '已接受', rejected: '已拒绝' }
const FAILURE_LABELS: Record<string, string> = { image_purged: '图片已永久清理', not_found: '条目不存在' }
const IMPORT_REASONS: Record<string, string> = {
  not_found: '图片不存在或不属于你', not_dataset: '不是训练集图片', duplicate: '与前面的条目重复', invalid: '格式不符合要求',
}

function time(seconds: number): string {
  return new Date(seconds * 1000).toLocaleString('zh-CN', { hour12: false })
}

function score(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(3).replace(/0+$/, '')
}

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms)
    signal.addEventListener('abort', () => { clearTimeout(timer); reject(new DOMException('Cancelled', 'AbortError')) }, { once: true })
  })
}

/** Readable import refusal: server message plus the numbered items it names. */
function importProblem(error: unknown): string {
  const base = errorText(error)
  if (!(error instanceof ApiFailure)) return base
  const details = error.details as { items?: unknown; invalid_count?: unknown } | undefined
  const items = Array.isArray(details?.items) ? details.items.flatMap(item => {
    const entry = item as { item_no?: unknown; reason?: unknown }
    return typeof entry?.item_no === 'number' && typeof entry.reason === 'string' ? [entry as { item_no: number; reason: string }] : []
  }) : []
  const count = typeof details?.invalid_count === 'number' ? details.invalid_count : items.length
  const listed = items.slice(0, 20).map(item => `第 ${item.item_no} 条（${IMPORT_REASONS[item.reason] ?? item.reason}）`).join('、')
  const detail = error.code === 'review_request_invalid' ? `\n详情：${error.message}` : ''
  return `${base}${listed ? `\n出错条目：${listed}${count > 20 ? ` 等共 ${count} 条` : ''}` : ''}${detail}`
}

function decisionText(result: ReviewDecisionResult): string {
  const filtered = result.filtered_tags
    ? `（训练词过滤跳过 ${result.filtered_tags} 个词${result.fully_filtered ? `，其中 ${result.fully_filtered} 条的词全部被过滤、不改训练词` : ''}）`
    : ''
  const parts = [
    result.accepted && `接受 ${result.accepted} 条${filtered}`, result.rejected && `拒绝 ${result.rejected} 条`,
    result.reset && `撤销 ${result.reset} 条`, result.unchanged && `${result.unchanged} 条无需改变`,
    result.failed && `${result.failed} 条失败`,
  ].filter(Boolean)
  const failures = result.failures.slice(0, 10).map(item => `第 ${item.item_no} 条：${FAILURE_LABELS[item.code] ?? item.code}`)
  return `${parts.join('，') || '没有条目被处理'}。${failures.length ? `失败：${failures.join('；')}${result.failed > failures.length ? ' 等' : ''}。` : ''}`
}

/** Editor text → validated patterns, or the problem in Chinese. */
function parsePatterns(text: string): { patterns: string[] } | { problem: string } {
  const raw = splitPatternText(text)
  try {
    return { patterns: cleanPatterns(raw) }
  } catch (error) {
    if (error instanceof TagPatternError) {
      return { problem: error.patternNo <= raw.length ? `第 ${error.patternNo} 条规则「${raw[error.patternNo - 1]}」${error.message}。` : `${error.message}。` }
    }
    throw error
  }
}

function filterProblem(error: unknown): string {
  if (error instanceof ApiFailure && error.code === 'tag_filter_invalid') {
    const number = (error.details as { pattern_no?: unknown } | undefined)?.pattern_no
    return `${typeof number === 'number' ? `第 ${number} 条规则：` : ''}${errorText(error)}`
  }
  return errorText(error)
}

const FILTER_HINT = '每行一条（逗号也会分开）。整词匹配，不分大小写，下划线等同空格；* 匹配任意字符，例如「* hair」匹配 white hair、long hair 但不匹配 hair flower，「*horn*」匹配 horns。没有其他通配符。'

interface Filters { action: ReviewAction | ''; status: ReviewItemStatus | ''; sort: ReviewSort; scoreKey: string }
const DEFAULT_FILTERS: Filters = { action: '', status: 'pending', sort: 'item', scoreKey: '' }

/** Full-screen page that imports scorer change requests and lets the owner accept or reject them. */
export const DatasetReviewRequests = observer(({ app }: { app: AppStore }) => {
  const api = app.api
  const store = app.datasetReview
  const dialogRef = useRef<HTMLDialogElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const [requests, setRequests] = useState<ReviewRequestSummary[]>([])
  const [listNext, setListNext] = useState<number | null>(null)
  const [listLoading, setListLoading] = useState(false)
  const [listError, setListError] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [filters, setFilters] = useState<Filters>(DEFAULT_FILTERS)
  const [offset, setOffset] = useState(0)
  const [reload, setReload] = useState(0)
  const [items, setItems] = useState<ReviewItem[] | null>(null)
  const [total, setTotal] = useState(0)
  const [itemsError, setItemsError] = useState('')
  const [chosen, setChosen] = useState<Set<number>>(() => new Set())
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [actionError, setActionError] = useState('')
  const [importing, setImporting] = useState(false)
  const [importError, setImportError] = useState('')
  const [previews, setPreviews] = useState<Record<string, string>>({})
  const [viewer, setViewer] = useState<{ item: ReviewItem; url: string | null; error: string } | null>(null)
  // Tag filter: saved global list (null until loaded) and both editor drafts.
  const [globalFilter, setGlobalFilter] = useState<string[] | null>(null)
  const [globalDraft, setGlobalDraft] = useState('')
  const [requestDraft, setRequestDraft] = useState('')
  const [filterBusy, setFilterBusy] = useState(false)
  const [filterMessage, setFilterMessage] = useState('')
  const [filterError, setFilterError] = useState('')
  const previewCache = useMemo(() => new ReviewThumbnailCache(), [])
  const summary = requests.find(request => request.id === selectedId) ?? null
  // Touch screens cannot hover: tag lists expand on tap, and the viewer shows the details.
  const [expanded, setExpanded] = useState<Set<number>>(() => new Set())
  const [glossary, setGlossary] = useState<TagGlossary | null>(null)
  useEffect(() => {
    let live = true
    loadTagGlossary().then(table => { if (live) setGlossary(table) }).catch(() => { /* glosses are optional */ })
    return () => { live = false }
  }, [])
  useEffect(() => { setExpanded(new Set()) }, [selectedId])
  const toggleExpanded = (itemNo: number) => setExpanded(current => {
    const next = new Set(current)
    if (next.has(itemNo)) next.delete(itemNo); else next.add(itemNo)
    return next
  })
  // The viewer follows the refreshed item after a decision; it falls back to its own copy.
  const viewerItem = viewer ? items?.find(item => item.item_no === viewer.item.item_no) ?? viewer.item : null
  const viewerIndex = viewerItem && items ? items.findIndex(item => item.item_no === viewerItem.item_no) : -1
  const openViewer = (item: ReviewItem) => setViewer({ item, url: null, error: '' })

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const dialog = dialogRef.current; dialog?.showModal()
    return () => { dialog?.close(); if (opener?.isConnected) opener.focus({ preventScroll: true }) }
  }, [])
  useEffect(() => () => previewCache.clear(), [previewCache])

  const loadList = useCallback(async (append: boolean, from = 0) => {
    setListLoading(true)
    setListError('')
    try {
      const page = await api.reviewRequests(from)
      setRequests(current => append ? [...current, ...page.items.filter(item => !current.some(known => known.id === item.id))] : page.items)
      setListNext(page.next_offset)
      if (!append) setSelectedId(current => current ?? page.items[0]?.id ?? null)
    } catch (error) {
      setListError(errorText(error))
    } finally {
      setListLoading(false)
    }
  }, [api])
  useEffect(() => { void loadList(false) }, [loadList])

  useEffect(() => {
    const controller = new AbortController()
    api.reviewTagFilter(controller.signal).then(saved => {
      if (controller.signal.aborted) return
      setGlobalFilter(saved.patterns)
      setGlobalDraft(saved.patterns.join('\n'))
    }).catch(error => {
      if (!controller.signal.aborted) setFilterError(`读取全局训练词过滤失败：${errorText(error)}`)
    })
    return () => controller.abort()
  }, [api])

  // The request's draft follows the selected request (and its saved list).
  const savedRequestFilter = summary?.tag_filter.join('\n') ?? ''
  useEffect(() => { setRequestDraft(savedRequestFilter) }, [selectedId, savedRequestFilter])
  // What accepting would apply now: saved global list ∪ saved request list.
  const filterKey = [...(globalFilter ?? []), ...(summary?.tag_filter ?? [])].join('\n')
  const filtered = useMemo(() => compileTagFilter(filterKey ? filterKey.split('\n') : []), [filterKey])

  const replaceSummary = useCallback((next: ReviewRequestSummary) => {
    setRequests(current => current.map(item => item.id === next.id ? next : item))
  }, [])

  // One item page per selection/filter/offset; late pages of an older query are dropped.
  useEffect(() => {
    if (!selectedId) { setItems(null); return }
    const controller = new AbortController()
    setItemsError('')
    api.reviewItems(selectedId, {
      action: filters.action || null, status: filters.status || null,
      sort: filters.scoreKey ? filters.sort : 'item', scoreKey: filters.scoreKey || null, offset, limit: PAGE_SIZE,
    }, controller.signal).then(page => {
      if (controller.signal.aborted) return
      setItems(page.items)
      setTotal(page.total)
    }).catch(error => {
      if (controller.signal.aborted) return
      setItems([])
      setItemsError(errorText(error))
    })
    api.reviewRequest(selectedId, controller.signal).then(next => {
      if (!controller.signal.aborted) replaceSummary(next)
    }).catch(() => undefined)
    return () => controller.abort()
  }, [api, selectedId, filters, offset, reload, replaceSummary])

  // Compressed previews of the shown page through the shared thumbnail route.
  const pathKey = (items ?? []).map(item => item.image_url).join('\n')
  useEffect(() => {
    const paths = [...new Set(pathKey ? pathKey.split('\n') : [])]
    const controller = new AbortController()
    const transient = new Set<string>()
    previewCache.pin(paths)
    const cached: Record<string, string> = {}
    for (const path of paths) {
      const url = previewCache.get(path, NO_EXPIRY)
      if (url) cached[path] = url
    }
    setPreviews(cached)
    const queue = paths.filter(path => !cached[path])
    async function worker() {
      for (let path = queue.shift(); path && !controller.signal.aborted; path = queue.shift()) {
        for (let attempt = 0; ; attempt += 1) {
          try {
            const blob = await api.thumbnail(path, controller.signal)
            if (controller.signal.aborted) return
            const retained = previewCache.retain(path, blob, NO_EXPIRY)
            if (!retained.cached) transient.add(retained.url)
            const key = path
            setPreviews(current => ({ ...current, [key]: retained.url }))
            break
          } catch (error) {
            if (controller.signal.aborted) return
            if (error instanceof ApiFailure && error.status === 401) { controller.abort(); return }
            if (error instanceof ApiFailure && error.code === 'thumbnail_busy' && attempt < BUSY_RETRIES) {
              await wait(800 * (attempt + 1), controller.signal).catch(() => undefined)
              continue
            }
            const key = path
            setPreviews(current => ({ ...current, [key]: 'error' }))
            break
          }
        }
      }
    }
    void Promise.all(Array.from({ length: PREVIEW_CONCURRENCY }, worker))
    return () => {
      controller.abort()
      transient.forEach(url => URL.revokeObjectURL(url))
    }
  }, [api, pathKey, previewCache])

  // Full image through the existing original route; the Blob URL belongs to the viewer.
  const viewerPath = viewer?.item.image_url ?? null
  useEffect(() => {
    if (!viewerPath) return
    const controller = new AbortController()
    let url: string | null = null
    api.image(viewerPath, controller.signal).then(blob => {
      if (controller.signal.aborted) return
      url = URL.createObjectURL(blob)
      const shown = url
      setViewer(current => current && current.item.image_url === viewerPath ? { ...current, url: shown } : current)
    }).catch(error => {
      if (controller.signal.aborted) return
      setViewer(current => current && current.item.image_url === viewerPath ? { ...current, error: errorText(error) } : current)
    })
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url) }
  }, [api, viewerPath])

  function changeFilters(next: Partial<Filters>) {
    setFilters(current => ({ ...current, ...next }))
    setOffset(0)
    setChosen(new Set())
  }

  function select(id: string) {
    if (id === selectedId) return
    setSelectedId(id)
    setFilters(DEFAULT_FILTERS)
    setOffset(0)
    setItems(null)
    setChosen(new Set())
    setMessage('')
    setActionError('')
    setFilterMessage('')
    setFilterError('')
  }

  async function importFile(files: FileList | null) {
    const file = files?.[0]
    if (fileInput.current) fileInput.current.value = ''
    if (!file) return
    setImportError('')
    setMessage('')
    if (file.size > MAX_FILE_BYTES) { setImportError('文件超过 32 MB，请拆分后分别导入。'); return }
    let body: unknown
    try {
      body = JSON.parse(await file.text())
    } catch {
      setImportError('文件不是有效的 JSON。')
      return
    }
    setImporting(true)
    try {
      const created = await api.createReviewRequest(body)
      setRequests(current => [created, ...current.filter(item => item.id !== created.id)])
      select(created.id)
      setMessage(`已导入「${created.title}」：${created.item_count} 条，全部待处理。`)
    } catch (error) {
      setImportError(importProblem(error))
    } finally {
      setImporting(false)
    }
  }

  async function decide(decision: ReviewDecision, target: ReviewDecisionTarget) {
    if (!selectedId || busy) return
    setBusy(true)
    setMessage('')
    setActionError('')
    try {
      const result = await api.decideReviewItems(selectedId, decision, target)
      // Mark/caption changes affect these sets' review grids and any matching idle result.
      const touched = 'item_nos' in target ? (items ?? []).filter(item => target.item_nos.includes(item.item_no)) : items ?? []
      store.noteChanged(touched.flatMap(item => item.experiment_id ? [item.experiment_id] : []))
      setMessage(decisionText(result))
      setChosen(new Set())
    } catch (error) {
      setActionError(errorText(error))
    } finally {
      setBusy(false)
      setReload(value => value + 1)
    }
  }

  async function saveFilter(scope: 'global' | 'request') {
    if (filterBusy || (scope === 'request' && !summary)) return
    const parsed = parsePatterns(scope === 'global' ? globalDraft : requestDraft)
    setFilterMessage('')
    setFilterError('')
    if ('problem' in parsed) { setFilterError(parsed.problem); return }
    setFilterBusy(true)
    try {
      if (scope === 'global') {
        const saved = await api.setReviewTagFilter(parsed.patterns)
        setGlobalFilter(saved.patterns)
        setGlobalDraft(saved.patterns.join('\n'))
        setFilterMessage(`已保存全局训练词过滤：${saved.patterns.length} 条规则。之后接受的加/删训练词条目会按新规则过滤；已接受的条目不变，要重新应用请先撤销再接受。`)
      } else if (summary) {
        const next = await api.setReviewRequestTagFilter(summary.id, parsed.patterns)
        replaceSummary(next)
        setRequestDraft(next.tag_filter.join('\n'))
        setFilterMessage(`已保存本请求的追加过滤：${next.tag_filter.length} 条规则。已接受的条目不变，要重新应用请先撤销再接受。`)
      }
    } catch (error) {
      setFilterError(`训练词过滤未保存：${filterProblem(error)}`)
    } finally {
      setFilterBusy(false)
    }
  }

  /** Discard or restore the target images through the training set's manual marks. */
  async function setDiscarded(targets: ReviewItem[], discarded: boolean) {
    if (busy) return
    const seen = new Set<string>()
    const images = targets.filter(item => {
      const key = `${item.job_id}:${item.image_index}`
      if (seen.has(key) || item.discarded === discarded) return false
      seen.add(key)
      return true
    })
    const purged = images.filter(item => item.purged)
    const queue = images.filter(item => !item.purged)
    if (!queue.length && !purged.length) {
      setMessage(discarded ? '所选图片都已弃置。' : '所选图片都没有弃置。')
      return
    }
    setBusy(true)
    setMessage('')
    setActionError('')
    const failures: string[] = purged.map(item => `第 ${item.item_no} 条：${FAILURE_LABELS.image_purged}`)
    const changed: ReviewItem[] = []
    async function worker() {
      for (let item = queue.shift(); item; item = queue.shift()) {
        try {
          await api.setImageDiscarded(item.job_id, item.image_index, discarded)
          changed.push(item)
        } catch (error) {
          failures.push(`第 ${item.item_no} 条：${errorText(error)}`)
        }
      }
    }
    try {
      await Promise.all(Array.from({ length: DISCARD_CONCURRENCY }, worker))
      store.noteChanged(changed.flatMap(item => item.experiment_id ? [item.experiment_id] : []))
      const verb = discarded ? '弃置' : '恢复'
      const done = changed.length ? `已${verb} ${changed.length} 张图片（训练集里的手动弃置标记，撤销请求条目不会改变它）。` : ''
      if (done) setMessage(done)
      if (failures.length) setActionError(`${failures.length} 张图片未${verb}：${failures.slice(0, 10).join('；')}${failures.length > 10 ? ' 等' : ''}。`)
    } finally {
      setBusy(false)
      setReload(value => value + 1)
    }
  }

  async function acceptFiltered() {
    if (!summary) return
    const scope = [filters.action ? `动作「${ACTION_LABELS[filters.action]}」` : '全部动作', filters.status ? `状态「${STATUS_LABELS[filters.status]}」` : '全部状态'].join('、')
    const rules = (globalFilter?.length ?? 0) + summary.tag_filter.length
    const filterNote = filters.action === 'discard' || filters.action === 'mirror' ? ''
      : rules ? `\n加/删训练词条目会先应用训练词过滤（全局 ${globalFilter?.length ?? 0} 条 + 本请求 ${summary.tag_filter.length} 条规则），匹配的词不会写入。`
        : '\n当前没有训练词过滤规则，加/删训练词条目会全部写入。'
    if (!window.confirm(`接受当前筛选（${scope}）下的全部 ${total} 条？\n弃置、镜像和训练词修改会立即应用到训练集（之后仍可逐条撤销）。已永久清理的图片会失败并保持待处理。${filterNote}`)) return
    await decide('accept', { filter: { action: filters.action || null, status: filters.status || null } })
  }

  async function deleteRequest() {
    if (!summary || busy) return
    if (!window.confirm(`删除修改请求「${summary.title}」？只删除这份请求，训练集不受影响。`)) return
    setBusy(true)
    setActionError('')
    try {
      await api.deleteReviewRequest(summary.id)
      const remaining = requests.filter(item => item.id !== summary.id)
      setRequests(remaining)
      setSelectedId(remaining[0]?.id ?? null)
      setItems(null)
      setMessage(`已删除修改请求「${summary.title}」。`)
    } catch (error) {
      setActionError(errorText(error))
    } finally {
      setBusy(false)
    }
  }

  function toggle(itemNo: number, value?: boolean) {
    setChosen(current => {
      const next = new Set(current)
      if (value ?? !next.has(itemNo)) next.add(itemNo); else next.delete(itemNo)
      return next
    })
  }

  const chosenItems = (items ?? []).filter(item => chosen.has(item.item_no))
  const globalDirty = globalFilter !== null && globalDraft.trim() !== globalFilter.join('\n')
  const requestDirty = summary !== null && requestDraft.trim() !== summary.tag_filter.join('\n')
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const current = Math.floor(offset / PAGE_SIZE)
  const close = store.close

  function itemActions(item: ReviewItem) {
    return <>
      {item.status !== 'accepted' && <button className="text-action" type="button" disabled={busy} onClick={() => void decide('accept', { item_nos: [item.item_no] })}>接受</button>}
      {item.status === 'pending' && <button className="text-action" type="button" disabled={busy} onClick={() => void decide('reject', { item_nos: [item.item_no] })}>拒绝</button>}
      {item.status !== 'pending' && <button className="text-action" type="button" disabled={busy} onClick={() => void decide('undo', { item_nos: [item.item_no] })}>撤销</button>}
      {(item.action === 'add_tags' || item.action === 'remove_tags') && (item.discarded
        ? <button className="text-action" type="button" disabled={busy || item.purged} title={item.purged ? '图片已永久清理，无法恢复' : '去掉这张图片的弃置标记'}
          onClick={() => void setDiscarded([item], false)}>恢复图片</button>
        : <button className="text-action danger-text" type="button" disabled={busy} title="用训练集的手动弃置标记弃置这张图片（可恢复）"
          onClick={() => void setDiscarded([item], true)}>弃置图片</button>)}
    </>
  }

  return createPortal(<dialog ref={dialogRef} className="snapshot-dialog workflow-dialog review-request-dialog" aria-labelledby="review-request-heading"
    onCancel={event => { if (event.target === event.currentTarget) { event.preventDefault(); if (viewer) setViewer(null); else close() } }}
    onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }}
    onClick={event => { if (event.target === event.currentTarget) close() }}>
    <div className="snapshot-dialog-content"><header className="snapshot-dialog-header"><h2 id="review-request-heading">训练集修改请求</h2>
      <button className="icon-button" type="button" aria-label="关闭修改请求" onClick={close}><X size={18} aria-hidden="true" /></button></header>
      <div className="workflow-layout"><aside className="workflow-sidebar" aria-label="已导入的修改请求">
        <input ref={fileInput} type="file" accept=".json,application/json" hidden onChange={event => void importFile(event.target.files)} />
        <button className="secondary" type="button" disabled={importing} onClick={() => fileInput.current?.click()}>
          <FileUp size={14} aria-hidden="true" /> {importing ? '正在导入…' : '导入 JSON'}</button>
        {importError && <p className="alert review-request-problem" role="alert">{importError}</p>}
        <div className="history-toolbar"><strong>已导入</strong><button className="icon-button" type="button" aria-label="刷新请求列表" disabled={listLoading} onClick={() => void loadList(false)}><RefreshCw size={15} aria-hidden="true" /></button></div>
        {listLoading && <p className="subtle" role="status">正在读取…</p>}
        {listError && <p className="alert" role="alert">{listError}</p>}
        {requests.map(request => <button key={request.id} type="button" className={request.id === selectedId ? 'workflow-list-item selected' : 'workflow-list-item'}
          aria-current={request.id === selectedId ? 'true' : undefined} disabled={busy} onClick={() => select(request.id)}>
          <strong>{request.title}</strong>
          {request.source && <span>{request.source}</span>}
          <span>{request.item_count} 条 · 待处理 {request.pending_count} · 已接受 {request.accepted_count} · 已拒绝 {request.rejected_count}</span>
          <span>{time(request.created_at)}</span>
        </button>)}
        {!requests.length && !listLoading && !listError && <p className="subtle">还没有修改请求。打分 / 打标程序输出的 JSON 可以在这里导入。</p>}
        {listNext !== null && <button className="text-action" type="button" disabled={listLoading} onClick={() => void loadList(true, listNext)}>加载更多</button>}
      </aside><div className="workflow-main review-request-main">
        {message && <p className="subtle" role="status">{message}</p>}
        {actionError && <p className="alert" role="alert">{actionError}</p>}
        {!summary ? <p className="subtle">选择左侧的请求，或先导入一份 JSON。</p> : <>
          <div className="review-request-head">
            <div><h3>{summary.title}</h3>
              <span className="subtle">{summary.source ? `${summary.source} · ` : ''}{time(summary.created_at)} · 共 {summary.item_count} 条</span>
              {Object.keys(summary.thresholds).length > 0 && <span className="subtle">阈值：{Object.entries(summary.thresholds).map(([key, value]) => `${key} ${score(value)}`).join('，')}</span>}
            </div>
            <button className="text-action danger-text" type="button" disabled={busy || summary.accepted_count > 0}
              title={summary.accepted_count > 0 ? '还有已接受的条目，先撤销后才能删除' : '只删除这份请求，训练集不受影响'}
              onClick={() => void deleteRequest()}><Trash2 size={14} aria-hidden="true" /> 删除请求</button>
          </div>
          <details className="review-request-filter">
            <summary>训练词过滤（全局 {globalFilter?.length ?? '…'} 条 · 本请求 {summary.tag_filter.length} 条）{globalDirty || requestDirty ? ' · 有未保存的修改' : ''}</summary>
            <p className="prompt-hint">接受「加训练词」「删训练词」条目时，匹配全局或本请求规则的词会被跳过，只写入剩下的词；词全部被过滤的条目仍算接受，但不改训练词。规则改了不影响已接受的条目，要按新规则重新应用，请先撤销再接受。{FILTER_HINT}</p>
            <div className="review-request-filter-lists">
              <label className="field"><span>全局过滤（所有请求）{globalDirty ? ' · 未保存' : ''}</span>
                <textarea rows={5} value={globalDraft} disabled={globalFilter === null || filterBusy} placeholder={'例如：\n* hair\nthigh strap'}
                  onChange={event => setGlobalDraft(event.target.value)} /></label>
              <label className="field"><span>本请求追加{requestDirty ? ' · 未保存' : ''}</span>
                <textarea rows={5} value={requestDraft} disabled={filterBusy} placeholder="只对这份请求生效"
                  onChange={event => setRequestDraft(event.target.value)} /></label>
            </div>
            <div className="review-request-filter-actions">
              <button className="secondary" type="button" disabled={filterBusy || globalFilter === null || !globalDirty} onClick={() => void saveFilter('global')}><Save size={14} aria-hidden="true" /> 保存全局过滤</button>
              <button className="secondary" type="button" disabled={filterBusy || !requestDirty} onClick={() => void saveFilter('request')}><Save size={14} aria-hidden="true" /> 保存本请求过滤</button>
            </div>
            {filterMessage && <p className="subtle" role="status">{filterMessage}</p>}
            {filterError && <p className="alert" role="alert">{filterError}</p>}
          </details>
          <div className="review-grid-toolbar">
            <label className="field review-grid-filter"><span>动作</span>
              <select value={filters.action} onChange={event => changeFilters({ action: event.target.value as Filters['action'] })}>
                <option value="">全部（{summary.item_count}）</option>
                {(Object.keys(ACTION_LABELS) as ReviewAction[]).filter(action => summary.action_counts[action]).map(action =>
                  <option key={action} value={action}>{ACTION_LABELS[action]}（{summary.action_counts[action]}）</option>)}
              </select></label>
            <label className="field review-grid-filter"><span>状态</span>
              <select value={filters.status} onChange={event => changeFilters({ status: event.target.value as Filters['status'] })}>
                <option value="">全部</option>
                <option value="pending">待处理（{summary.pending_count}）</option>
                <option value="accepted">已接受（{summary.accepted_count}）</option>
                <option value="rejected">已拒绝（{summary.rejected_count}）</option>
              </select></label>
            {summary.score_keys.length > 0 && <label className="field review-grid-filter"><span>排序</span>
              <select value={filters.scoreKey ? `${filters.sort}:${filters.scoreKey}` : 'item'} onChange={event => {
                const value = event.target.value
                if (value === 'item') { changeFilters({ sort: 'item', scoreKey: '' }); return }
                const split = value.indexOf(':')
                changeFilters({ sort: value.slice(0, split) as ReviewSort, scoreKey: value.slice(split + 1) })
              }}>
                <option value="item">按条目顺序</option>
                {summary.score_keys.flatMap(key => [
                  <option key={`a-${key}`} value={`score_asc:${key}`}>{key} 从低到高</option>,
                  <option key={`d-${key}`} value={`score_desc:${key}`}>{key} 从高到低</option>,
                ])}
              </select></label>}
            <span className="subtle" role="status">筛选到 {total} 条</span>
            <button className="text-action" type="button" disabled={busy} onClick={() => setReload(value => value + 1)}><RefreshCw size={14} aria-hidden="true" /> 刷新</button>
            <button className="text-action" type="button" disabled={busy || !total || filters.status === 'accepted'}
              title="接受当前动作和状态筛选下的全部条目（所有页），需要确认" onClick={() => void acceptFiltered()}>
              <Check size={14} aria-hidden="true" /> 接受当前筛选下全部（{total}）</button>
          </div>
          <div className="review-grid-selection" role="group" aria-label="多选">
            <span role="status">已选 <strong>{chosenItems.length}</strong> 条</span>
            <button className="text-action" type="button" disabled={!items?.length || busy} onClick={() => setChosen(new Set((items ?? []).map(item => item.item_no)))}>选择本页</button>
            <button className="text-action" type="button" disabled={!chosen.size || busy} onClick={() => setChosen(new Set())}>清空选择</button>
            <button className="text-action" type="button" disabled={!chosenItems.length || busy} onClick={() => void decide('accept', { item_nos: chosenItems.map(item => item.item_no) })}><Check size={14} aria-hidden="true" /> 接受所选</button>
            <button className="text-action" type="button" disabled={!chosenItems.length || busy} onClick={() => void decide('reject', { item_nos: chosenItems.map(item => item.item_no) })}><X size={14} aria-hidden="true" /> 拒绝所选</button>
            <button className="text-action" type="button" disabled={!chosenItems.length || busy} onClick={() => void decide('undo', { item_nos: chosenItems.map(item => item.item_no) })}><Undo2 size={14} aria-hidden="true" /> 撤销所选</button>
            <button className="text-action danger-text" type="button" disabled={!chosenItems.some(item => !item.discarded) || busy}
              title="用训练集的手动弃置标记弃置所选条目的图片（可恢复；撤销请求条目不会恢复它）" onClick={() => void setDiscarded(chosenItems, true)}><Ban size={14} aria-hidden="true" /> 弃置所选图片</button>
            <button className="text-action" type="button" disabled={!chosenItems.some(item => item.discarded) || busy}
              title="去掉所选条目图片的弃置标记；已永久清理的图片无法恢复" onClick={() => void setDiscarded(chosenItems, false)}><RotateCcw size={14} aria-hidden="true" /> 恢复所选图片</button>
          </div>
          <p className="prompt-hint">接受后才会生效：弃置与镜像沿用训练集的可撤销标记，训练词增删只影响这张图导出和训练时的训练词（触发词与画风前缀不会被删）。拒绝不改训练集；已接受或已拒绝的条目可以撤销回待处理。加/删训练词条目里被删除线划掉的词会被训练词过滤跳过（已接受的条目显示接受时实际写入的词）。看图时可直接「弃置图片」，这是训练集的手动弃置标记，与请求条目的接受/撤销无关。点图片查看原图，点左上角方框选择。已打开的训练集网格请点「刷新」查看新状态。</p>
          {itemsError && <p className="alert" role="alert">{itemsError}</p>}
          {items === null && !itemsError && <p className="subtle" role="status">正在读取条目…</p>}
          {items !== null && !items.length && !itemsError && <p className="subtle" role="status">当前筛选下没有条目。</p>}
          {items !== null && items.length > 0 && <ul className="review-grid-tiles review-request-tiles">{items.map(item => {
            const preview = previews[item.image_url]
            const isChosen = chosen.has(item.item_no)
            const label = `第 ${item.item_no} 条`
            const scores = Object.entries(item.scores)
            return <li key={item.item_no} className={[item.discarded || item.purged ? 'discarded' : '', isChosen ? 'selected' : '', `review-request-${item.status}`].filter(Boolean).join(' ')}>
              <button type="button" className="review-grid-tile" title="查看原图" aria-label={`${label}：查看原图`} onClick={() => openViewer(item)}>
                {preview && preview !== 'error' ? <img src={preview} alt="" loading="lazy" className={item.mirrored ? 'image-mirrored' : undefined} />
                  : <span className="review-grid-empty">{preview === 'error' ? '预览不可用' : '加载中…'}</span>}
                {item.purged ? <span className="review-grid-mark">已永久清理</span>
                  : item.discarded ? <span className="review-grid-mark"><Ban size={18} aria-hidden="true" /> 已弃置</span> : null}
              </button>
              <button className="icon-button review-grid-check" type="button" aria-pressed={isChosen} disabled={busy}
                aria-label={`${isChosen ? '取消选择' : '选择'}${label}`} onClick={() => toggle(item.item_no)}>
                {isChosen ? <CheckSquare size={16} aria-hidden="true" /> : <Square size={16} aria-hidden="true" />}</button>
              <span className={`review-request-badge action-${item.action}`}>{item.action === 'mirror' && <FlipHorizontal2 size={12} aria-hidden="true" />}{ACTION_LABELS[item.action]}</span>
              <span className="review-grid-label">{label} · {STATUS_LABELS[item.status]}{item.ordinal ? ` · 训练集第 ${item.ordinal} 条` : ''} · 图 {item.image_index + 1}{item.mirrored ? ' · 已镜像' : ''}</span>
              {item.tags.length > 0 && (expanded.has(item.item_no)
                ? <div className="review-request-tags-open">
                  <TagChips item={item} filtered={filtered} glossary={glossary} />
                  {(item.reason || scores.length > 0) && <p className="review-request-scores">
                    {[item.reason, ...scores.map(([key, value]) => `${key} ${score(value)}`)].filter(Boolean).join(' · ')}</p>}
                  <button className="text-action" type="button" aria-expanded="true" onClick={() => toggleExpanded(item.item_no)}>收起</button>
                </div>
                : <button type="button" className="review-request-tags-toggle" aria-expanded="false"
                  aria-label={`${label}：展开全部 ${item.tags.length} 个词`} onClick={() => toggleExpanded(item.item_no)}>
                  <TagLine item={item} filtered={filtered} glossary={glossary} />
                  <span className="review-request-tags-more">展开 {item.tags.length} 个词</span>
                </button>)}
              {(item.reason || scores.length > 0) && !(item.tags.length > 0 && expanded.has(item.item_no)) && <span className="review-grid-label" title={scores.map(([key, value]) => `${key}: ${value}`).join('\n')}>
                {[item.reason, ...scores.map(([key, value]) => `${key} ${score(value)}`)].filter(Boolean).join(' · ')}</span>}
              <span className="review-request-actions">{itemActions(item)}</span>
            </li>
          })}</ul>}
          {pages > 1 && <div className="review-grid-pages">
            <button className="secondary" type="button" disabled={current === 0} onClick={() => { setOffset((current - 1) * PAGE_SIZE); setChosen(new Set()) }}>上一页</button>
            <span>第 {current + 1} / {pages} 页 · 共 {total} 条</span>
            <button className="secondary" type="button" disabled={current >= pages - 1} onClick={() => { setOffset((current + 1) * PAGE_SIZE); setChosen(new Set()) }}>下一页</button>
          </div>}
        </>}
      </div></div>
    </div>
    {viewer && viewerItem && <div className="review-request-viewer" role="dialog" aria-label={`第 ${viewerItem.item_no} 条原图`} onClick={event => { if (event.target === event.currentTarget) setViewer(null) }}>
      <div className="review-request-viewer-bar"><span>第 {viewerItem.item_no} 条 · {ACTION_LABELS[viewerItem.action]} · {STATUS_LABELS[viewerItem.status]}{viewerItem.discarded ? ' · 已弃置' : ''}</span>
        <span className="review-request-viewer-nav">
          <button className="secondary" type="button" disabled={viewerIndex <= 0} onClick={() => items && openViewer(items[viewerIndex - 1])}>上一条</button>
          <button className="secondary" type="button" disabled={viewerIndex < 0 || !items || viewerIndex >= items.length - 1} onClick={() => items && openViewer(items[viewerIndex + 1])}>下一条</button>
          <button className="icon-button" type="button" aria-label="关闭原图" onClick={() => setViewer(null)}><X size={18} aria-hidden="true" /></button>
        </span></div>
      <div className="review-request-viewer-body">
        <div className="review-request-viewer-image">
          {viewer.url ? <img src={viewer.url} alt={`第 ${viewerItem.item_no} 条原图`} className={viewerItem.mirrored ? 'image-mirrored' : undefined} />
            : <p className="subtle" role="status">{viewer.error || '正在读取原图…'}</p>}
        </div>
        <aside className="review-request-viewer-panel" aria-label="条目详情">
          {viewerItem.tags.length > 0 && <TagChips item={viewerItem} filtered={filtered} glossary={glossary} />}
          {viewerItem.reason && <p className="review-request-scores">原因：{viewerItem.reason}</p>}
          {Object.keys(viewerItem.scores).length > 0 && <dl className="review-request-score-list">
            {Object.entries(viewerItem.scores).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{score(value)}</dd></div>)}
          </dl>}
          <div className="review-request-actions">{itemActions(viewerItem)}</div>
          {message && <p className="subtle" role="status">{message}</p>}
          {actionError && <p className="alert" role="alert">{actionError}</p>}
        </aside>
      </div>
    </div>}
  </dialog>, document.body)
})

type TagProps = { item: ReviewItem; filtered: (tag: string) => boolean; glossary: TagGlossary | null }

/** Tags the filter skips: pending items by the current filter, accepted items by what was applied. */
function skippedTags(item: ReviewItem, filtered: (tag: string) => boolean): { skipped: Set<string>; applied: Set<string> | null } {
  const applied = item.status === 'accepted' && item.applied_tags ? new Set(item.applied_tags) : null
  return { skipped: new Set(item.tags.filter(tag => applied ? !applied.has(tag) : filtered(tag))), applied }
}

/** One-line summary inside the tile's expand button (no hover needed); glosses follow each tag. */
function TagLine({ item, filtered, glossary }: TagProps) {
  const { skipped, applied } = skippedTags(item, filtered)
  return <span className="review-request-tags">{item.action === 'add_tags' ? '＋ ' : '－ '}
    {item.tags.map((tag, index) => {
      const zh = glossTag(glossary, tag)
      const text = zh ? `${tag}（${zh}）` : tag
      return <span key={tag}>{index > 0 && ', '}{skipped.has(tag) ? <s className="review-request-tag-filtered">{text}</s> : text}</span>
    })}
    {applied && !applied.size && ' （全部被过滤，未改训练词）'}</span>
}

/** Full tag list as chips: English tag, its Chinese gloss, and struck-through filtered tags. */
function TagChips({ item, filtered, glossary }: TagProps) {
  const { skipped, applied } = skippedTags(item, filtered)
  return <div className="review-request-chips-block">
    <p className="review-request-chips-title">{item.action === 'add_tags' ? '加训练词' : '删训练词'} {item.tags.length} 个
      {skipped.size > 0 && `（${applied ? '接受时已过滤' : '接受时将被过滤'} ${skipped.size} 个，划线显示）`}
      {applied && !applied.size && '（全部被过滤，未改训练词）'}</p>
    <ul className={`review-request-chips action-${item.action}`}>{item.tags.map(tag => {
      const zh = glossTag(glossary, tag)
      return <li key={tag} className={skipped.has(tag) ? 'filtered' : undefined}>
        {skipped.has(tag) ? <s>{tag}</s> : <span>{tag}</span>}
        {zh && <span className="review-request-chip-zh">{zh}</span>}
      </li>
    })}</ul>
  </div>
}
