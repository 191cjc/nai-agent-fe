/** Asset-library management page for the site-wide shared tag glossary and built-in dictionary. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { observer } from 'mobx-react-lite'
import {
  Check, ChevronLeft, ChevronRight, Download, FileUp, Languages, Pencil,
  Plus, RefreshCw, RotateCcw, Search, Trash2, X,
} from 'lucide-react'
import { errorText, type TagCandidate, type WorkspaceApi } from './api'
import {
  MAX_GLOSSARY_IMPORT,
  MAX_GLOSSARY_TAG_LENGTH,
  MAX_GLOSSARY_ZH_LENGTH,
  formatGlossaryExportJson,
  formatGlossaryExportTsv,
  ownGet,
  parseGlossaryImport,
  validateGlossaryTag,
  validateGlossaryZh,
  type GlossaryImportMode,
} from './glossary'
import type { GlossaryStore } from './glossary-store'

type Scope = 'custom' | 'builtin' | 'all'
type SortMode = 'recent' | 'alpha'

interface DisplayRow {
  tag: string
  zh: string
  source: 'custom' | 'override' | 'builtin'
  builtinZh: string | null
  updatedAt: number
}

const PAGE_SIZE = 50

function downloadText(content: string, filename: string, mime: string): void {
  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function formatTime(epochSeconds: number): string {
  if (!epochSeconds) return '—'
  return new Date(epochSeconds * 1000).toLocaleString()
}

export const GlossaryPage = observer(({ store, api }: {
  store: GlossaryStore
  api: Pick<WorkspaceApi, 'search'>
}) => {
  const [scope, setScope] = useState<Scope>('custom')
  const [sort, setSort] = useState<SortMode>('recent')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)

  const [newTag, setNewTag] = useState('')
  const [newZh, setNewZh] = useState('')
  const [addBusy, setAddBusy] = useState(false)
  const [addError, setAddError] = useState('')
  const [addStatus, setAddStatus] = useState('')
  const [searching, setSearching] = useState(false)
  const [candidates, setCandidates] = useState<TagCandidate[] | null>(null)
  const searchAbort = useRef<AbortController | null>(null)

  const [editing, setEditing] = useState<{ tag: string; draft: string; error: string } | null>(null)
  const [rowBusy, setRowBusy] = useState<string | null>(null)
  const [rowError, setRowError] = useState('')

  const [importText, setImportText] = useState('')
  const [importMode, setImportMode] = useState<GlossaryImportMode>('merge')
  const [importBusy, setImportBusy] = useState(false)
  const [importError, setImportError] = useState('')
  const [importStatus, setImportStatus] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => { void store.ensureReady() }, [store])
  useEffect(() => () => searchAbort.current?.abort(), [])
  useEffect(() => { setPage(0) }, [scope, sort, query])

  const parsedImport = useMemo(() => parseGlossaryImport(importText), [importText])

  const rows = useMemo<DisplayRow[]>(() => {
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
    const matches = (tag: string, zh: string, builtinZh: string | null) => {
      if (!terms.length) return true
      const haystack = `${tag}\n${zh}\n${builtinZh ?? ''}`.toLowerCase()
      return terms.every(term => haystack.includes(term))
    }
    const list: DisplayRow[] = []
    if (scope === 'custom' || scope === 'all') {
      for (const entry of store.entries) {
        const builtinZh = ownGet(store.builtin, entry.tag)
        if (!matches(entry.tag, entry.zh, builtinZh)) continue
        list.push({
          tag: entry.tag,
          zh: entry.zh,
          source: builtinZh !== null ? 'override' : 'custom',
          builtinZh,
          updatedAt: entry.updated_at,
        })
      }
    }
    if ((scope === 'builtin' || scope === 'all') && store.builtin) {
      for (const [tag, builtinZh] of Object.entries(store.builtin)) {
        const customZh = ownGet(store.customMap, tag)
        if (scope === 'all' && customZh !== null) continue
        if (!matches(tag, customZh ?? builtinZh, builtinZh)) continue
        list.push({
          tag,
          zh: customZh ?? builtinZh,
          source: customZh !== null ? 'override' : 'builtin',
          builtinZh,
          updatedAt: 0,
        })
      }
    }
    if (scope === 'custom') {
      if (sort === 'alpha') list.sort((a, b) => a.tag.localeCompare(b.tag))
      else list.sort((a, b) => (b.updatedAt - a.updatedAt) || a.tag.localeCompare(b.tag))
    } else if (sort === 'alpha') {
      list.sort((a, b) => a.tag.localeCompare(b.tag))
    } else if (scope === 'all') {
      list.sort((a, b) => {
        const aCustom = a.source === 'builtin' ? 0 : 1
        const bCustom = b.source === 'builtin' ? 0 : 1
        if (aCustom !== bCustom) return bCustom - aCustom
        if (a.updatedAt !== b.updatedAt) return b.updatedAt - a.updatedAt
        return a.tag.localeCompare(b.tag)
      })
    }
    return list
  }, [scope, sort, query, store.entries, store.customMap, store.builtin])

  const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages - 1)
  const pageRows = rows.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE)

  async function addEntry() {
    if (addBusy) return
    setAddError('')
    setAddStatus('')
    const tagCheck = validateGlossaryTag(newTag)
    if (!tagCheck.ok) { setAddError(tagCheck.error); return }
    const zhCheck = validateGlossaryZh(newZh)
    if (!zhCheck.ok) { setAddError(zhCheck.error); return }
    setAddBusy(true)
    try {
      const existed = ownGet(store.customMap, tagCheck.tag) !== null
      const saved = await store.save(tagCheck.tag, zhCheck.zh)
      setNewTag('')
      setNewZh('')
      setCandidates(null)
      setAddStatus(`${existed ? '已更新' : '已添加'}「${saved.tag}」→ ${saved.zh}`)
    } catch (failure) {
      setAddError(errorText(failure))
    } finally {
      setAddBusy(false)
    }
  }

  async function searchDanbooru() {
    const q = (newTag.trim() || newZh.trim())
    if (!q) return
    searchAbort.current?.abort()
    const controller = new AbortController()
    searchAbort.current = controller
    setSearching(true)
    setAddError('')
    try {
      const response = await api.search(q, controller.signal)
      if (!controller.signal.aborted) setCandidates(response.results.slice(0, 10))
    } catch (failure) {
      if (!controller.signal.aborted) setAddError(errorText(failure))
    } finally {
      if (searchAbort.current === controller) {
        searchAbort.current = null
        setSearching(false)
      }
    }
  }

  async function saveEdit() {
    if (!editing || rowBusy) return
    const check = validateGlossaryZh(editing.draft)
    if (!check.ok) { setEditing({ ...editing, error: check.error }); return }
    setRowBusy(editing.tag)
    setRowError('')
    try {
      await store.save(editing.tag, check.zh)
      setEditing(null)
    } catch (failure) {
      setEditing({ ...editing, error: errorText(failure) })
    } finally {
      setRowBusy(null)
    }
  }

  async function removeEntry(row: DisplayRow) {
    if (rowBusy) return
    setRowBusy(row.tag)
    setRowError('')
    try {
      await store.remove(row.tag)
      if (editing?.tag === row.tag) setEditing(null)
    } catch (failure) {
      setRowError(errorText(failure))
    } finally {
      setRowBusy(null)
    }
  }

  async function runImport() {
    if (importBusy || !parsedImport.items.length || parsedImport.errors.length > 0) return
    if (parsedImport.items.length > MAX_GLOSSARY_IMPORT) {
      setImportError(`单次最多导入 ${MAX_GLOSSARY_IMPORT} 条，请分批导入。`)
      return
    }
    setImportBusy(true)
    setImportError('')
    setImportStatus('')
    try {
      const result = await store.importEntries(parsedImport.items, importMode)
      setImportStatus(`导入完成：新增 ${result.added} 条，更新 ${result.updated} 条，跳过 ${result.skipped} 条（当前共 ${result.count} 条）。`)
      setImportText('')
    } catch (failure) {
      setImportError(errorText(failure))
    } finally {
      setImportBusy(false)
    }
  }

  return <div className="page-scroll"><div className="page-container glossary-page">
    <section className="glossary-card">
      <div className="glossary-head">
        <div>
          <h2>翻译词典</h2>
          <p className="recipe-help">
            全站登录账号共享；中文释义仅用于界面显示，不会发送给生图模型，也不写入导出 caption。
            优先级：配方词典（仅配方内） &gt; 全站共享词典 &gt; 内置词典。
          </p>
        </div>
        <div className="glossary-head-controls">
          <button type="button" className={store.showInline ? 'secondary active-toggle' : 'secondary'}
            aria-pressed={store.showInline} onClick={store.toggleShowInline}>
            <Languages size={14} aria-hidden="true" />
            作图卡片显译：{store.showInline ? '开' : '关'}
          </button>
          <button type="button" className="icon-button" aria-label="刷新词典" title="刷新词典"
            disabled={store.loading} onClick={() => void store.ensureLoaded(true)}>
            <RefreshCw size={16} aria-hidden="true" />
          </button>
        </div>
      </div>
      <div className="glossary-stats">
        <span>共享词条：<strong>{store.entries.length}</strong> / {store.limit}</span>
        <span>内置词条：<strong>{store.builtinLoading ? '加载中…' : store.builtinCount}</strong></span>
      </div>
      {store.loadError && <p className="alert" role="alert">共享词典加载失败：{store.loadError}</p>}
      {store.builtinError && <p className="alert" role="alert">{store.builtinError}</p>}
    </section>

    <section className="glossary-card" aria-label="新增或更新词条">
      <h3>新增 / 覆盖词条</h3>
      <div className="glossary-add-row">
        <input type="text" value={newTag} maxLength={MAX_GLOSSARY_TAG_LENGTH} disabled={addBusy}
          aria-label="英文标签" placeholder="英文标签（自动统一小写与空格，如 white_hair）"
          onChange={event => { setNewTag(event.target.value); setAddError(''); setAddStatus('') }}
          onKeyDown={event => { if (event.key === 'Enter' && !event.nativeEvent.isComposing && newTag.trim() && newZh.trim()) void addEntry() }} />
        <input type="text" value={newZh} maxLength={MAX_GLOSSARY_ZH_LENGTH} disabled={addBusy}
          aria-label="中文释义" placeholder="中文释义"
          onChange={event => { setNewZh(event.target.value); setAddError(''); setAddStatus('') }}
          onKeyDown={event => { if (event.key === 'Enter' && !event.nativeEvent.isComposing && newTag.trim() && newZh.trim()) void addEntry() }} />
        <button type="button" className="primary" disabled={addBusy || !newTag.trim() || !newZh.trim()} onClick={() => void addEntry()}>
          <Plus size={14} aria-hidden="true" />{addBusy ? '保存中…' : '保存'}
        </button>
        <button type="button" className="secondary" disabled={searching || (!newTag.trim() && !newZh.trim())} onClick={() => void searchDanbooru()}>
          <Search size={14} aria-hidden="true" />{searching ? '查询中…' : 'Danbooru 查词'}
        </button>
      </div>
      {addError && <p className="alert" role="alert">{addError}</p>}
      {addStatus && <p className="subtle" role="status">{addStatus}</p>}
      {candidates && <div className="glossary-candidates inline">
        <div className="glossary-candidates-head">
          <span className="subtle">查询候选（{candidates.length}）</span>
          <button type="button" className="text-action" onClick={() => setCandidates(null)}>收起</button>
        </div>
        {candidates.length === 0 && <span className="subtle">没有匹配的 Danbooru 标签。</span>}
        {candidates.map((item, index) => <div key={`${item.tag}-${index}`} className="glossary-candidate-row">
          <div className="glossary-candidate-text">
            <code>{item.tag}</code>
            <span>{item.cn_name ?? '无中文'}</span>
          </div>
          <button type="button" className="text-action" onClick={() => {
            setNewTag(item.tag.replace(/_/g, ' '))
            if (item.cn_name) setNewZh(item.cn_name)
            setAddError('')
          }}>填入</button>
        </div>)}
      </div>}
    </section>

    <section className="glossary-card" aria-label="浏览与编辑词典">
      <div className="glossary-list-toolbar">
        <div className="glossary-scope-tabs" role="tablist" aria-label="词典来源筛选">
          {([
            ['custom', `共享词典（${store.entries.length}）`],
            ['builtin', `内置词典（${store.builtinCount}）`],
            ['all', '全部'],
          ] as const).map(([id, label]) => <button key={id} type="button" role="tab"
            aria-selected={scope === id} className={scope === id ? 'glossary-scope-tab active' : 'glossary-scope-tab'}
            onClick={() => setScope(id)}>{label}</button>)}
        </div>
        <div className="glossary-search-box">
          <input type="search" value={query} aria-label="搜索词典" placeholder="搜索英文或中文（空格分隔多词）"
            onChange={event => setQuery(event.target.value)} />
          {scope !== 'builtin' && <select value={sort} aria-label="排序方式" onChange={event => setSort(event.target.value as SortMode)}>
            <option value="recent">最近更新</option>
            <option value="alpha">按标签 A–Z</option>
          </select>}
        </div>
      </div>

      {rowError && <p className="alert" role="alert">{rowError}</p>}

      {store.loading && !store.loaded && scope === 'custom'
        ? <p className="subtle" role="status">正在加载共享词典…</p>
        : pageRows.length === 0
          ? <p className="subtle">{query.trim() ? '没有匹配的词条。' : scope === 'custom' ? '还没有自定义词条。可在上方新增，或在作图页点击标签直接补录。' : '内置词典加载中或为空。'}</p>
          : <div className="glossary-table-wrap">
            <table className="recipe-table glossary-table">
              <thead><tr>
                <th>英文标签</th>
                <th>中文释义</th>
                <th className="glossary-col-source">来源</th>
                {scope !== 'builtin' && <th className="glossary-col-time">更新时间</th>}
                <th className="glossary-col-actions">操作</th>
              </tr></thead>
              <tbody>
                {pageRows.map(row => {
                  const isEditing = editing?.tag === row.tag
                  const isBusy = rowBusy === row.tag
                  return <tr key={row.tag}>
                    <td><code>{row.tag}</code></td>
                    <td>
                      {isEditing ? <div className="glossary-inline-edit">
                        <input type="text" value={editing.draft} maxLength={MAX_GLOSSARY_ZH_LENGTH} autoFocus disabled={isBusy}
                          aria-label={`修改 ${row.tag} 的中文释义`}
                          onChange={event => setEditing({ ...editing, draft: event.target.value, error: '' })}
                          onKeyDown={event => {
                            if (event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); void saveEdit() }
                            else if (event.key === 'Escape') { event.preventDefault(); setEditing(null) }
                          }} />
                        <button type="button" className="icon-button primary" aria-label="保存修改" disabled={isBusy} onClick={() => void saveEdit()}><Check size={14} aria-hidden="true" /></button>
                        <button type="button" className="icon-button" aria-label="取消修改" disabled={isBusy} onClick={() => setEditing(null)}><X size={14} aria-hidden="true" /></button>
                        {editing.error && <span className="prompt-weight-error">{editing.error}</span>}
                      </div> : <div>
                        <span>{row.zh}</span>
                        {row.source === 'override' && row.builtinZh && <span className="glossary-builtin-ref">内置：{row.builtinZh}</span>}
                      </div>}
                    </td>
                    <td className="glossary-col-source">
                      <span className={`glossary-badge ${row.source === 'builtin' ? 'builtin' : 'custom'}`}>
                        {row.source === 'override' ? '已覆盖' : row.source === 'custom' ? '共享' : '内置'}
                      </span>
                    </td>
                    {scope !== 'builtin' && <td className="glossary-col-time subtle">{formatTime(row.updatedAt)}</td>}
                    <td className="glossary-col-actions">
                      <div className="glossary-row-actions">
                        <button type="button" className="text-action" disabled={isBusy || isEditing}
                          onClick={() => setEditing({ tag: row.tag, draft: row.zh, error: '' })}>
                          <Pencil size={12} aria-hidden="true" />{row.source === 'builtin' ? '覆盖' : '编辑'}
                        </button>
                        {row.source !== 'builtin' && <button type="button" className="text-action danger" disabled={isBusy}
                          onClick={() => void removeEntry(row)}>
                          {row.source === 'override' ? <RotateCcw size={12} aria-hidden="true" /> : <Trash2 size={12} aria-hidden="true" />}
                          {row.source === 'override' ? '恢复内置' : '删除'}
                        </button>}
                      </div>
                    </td>
                  </tr>
                })}
              </tbody>
            </table>
          </div>}

      {rows.length > PAGE_SIZE && <div className="pager glossary-pager">
        <button type="button" className="icon-button" aria-label="上一页" disabled={currentPage === 0}
          onClick={() => setPage(p => Math.max(0, p - 1))}><ChevronLeft size={16} aria-hidden="true" /></button>
        <span>第 {currentPage + 1} / {totalPages} 页（共 {rows.length} 条）</span>
        <button type="button" className="icon-button" aria-label="下一页" disabled={currentPage + 1 >= totalPages}
          onClick={() => setPage(p => Math.min(totalPages - 1, p + 1))}><ChevronRight size={16} aria-hidden="true" /></button>
      </div>}
    </section>

    <details className="glossary-card glossary-transfer">
      <summary>批量导入 / 导出（共享词典）</summary>
      <div className="glossary-transfer-body">
        <div className="recipe-toolbar">
          <button type="button" className="secondary" disabled={!store.entries.length}
            onClick={() => downloadText(formatGlossaryExportJson(store.entries), 'tag-glossary.json', 'application/json;charset=utf-8')}>
            <Download size={14} aria-hidden="true" /> 导出 JSON
          </button>
          <button type="button" className="secondary" disabled={!store.entries.length}
            onClick={() => downloadText(formatGlossaryExportTsv(store.entries), 'tag-glossary.tsv', 'text/tab-separated-values;charset=utf-8')}>
            <Download size={14} aria-hidden="true" /> 导出 TSV
          </button>
          <input ref={fileRef} type="file" accept=".json,.txt,.tsv,.csv,application/json,text/plain" hidden
            onChange={async event => {
              const file = event.target.files?.[0]
              if (file) {
                setImportText(await file.text())
                setImportError('')
                setImportStatus('')
              }
              event.target.value = ''
            }} />
          <button type="button" className="secondary" onClick={() => fileRef.current?.click()}>
            <FileUp size={14} aria-hidden="true" /> 从文件读取
          </button>
        </div>
        <p className="recipe-help">
          支持导出的 JSON、<code>{`{"tag": "中文"}`}</code> 对象、<code>{`[{"tag","zh"}]`}</code> 数组，或逐行文本（Tab、<code>=</code>、逗号、冒号分隔；<code>#</code> / <code>//</code> 开头视为注释）。
        </p>
        <textarea rows={7} value={importText} spellCheck={false} disabled={importBusy}
          aria-label="批量导入词典内容" placeholder={'white hair, 白发\nsmile\t微笑\nblue eyes = 蓝眼'}
          onChange={event => { setImportText(event.target.value); setImportError(''); setImportStatus('') }} />
        <div className="glossary-import-controls">
          <label className="glossary-import-mode">
            <span>已存在词条：</span>
            <select value={importMode} disabled={importBusy} onChange={event => setImportMode(event.target.value as GlossaryImportMode)}>
              <option value="merge">覆盖已有释义</option>
              <option value="skip_existing">跳过已有词条</option>
            </select>
          </label>
          <span className="subtle">
            {importText.trim()
              ? `解析到 ${parsedImport.items.length} 条有效${parsedImport.errors.length ? `，${parsedImport.errors.length} 条格式错误` : ''}`
              : '单次最多 5,000 条'}
          </span>
          <button type="button" className="primary"
            disabled={importBusy || !parsedImport.items.length || parsedImport.errors.length > 0 || parsedImport.items.length > MAX_GLOSSARY_IMPORT}
            onClick={() => void runImport()}>
            {importBusy ? '正在导入…' : `导入 ${parsedImport.items.length} 条`}
          </button>
        </div>
        {parsedImport.errors.length > 0 && <ul className="glossary-import-errors" role="alert">
          {parsedImport.errors.slice(0, 10).map((err, idx) => <li key={idx}>第 {err.line} 项：{err.reason}（<code>{err.text}</code>）</li>)}
          {parsedImport.errors.length > 10 && <li>其余 {parsedImport.errors.length - 10} 条错误已省略。</li>}
        </ul>}
        {importError && <p className="alert" role="alert">{importError}</p>}
        {importStatus && <p className="subtle" role="status">{importStatus}</p>}
      </div>
    </details>
  </div></div>
})
