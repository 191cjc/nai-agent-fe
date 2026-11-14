import { memo, useMemo, useState } from 'react'
import { Search, X } from 'lucide-react'
import { ALL_DRAW_SCOPES, drawIdentity, findDrawGroups, type DrawCatalog } from './review-draws'

const OPTIONS_PER_PAGE = 80
const GROUPS_PER_PAGE = 40

/** Inspect one compact group at a time; full zero-hit slot products are never expanded. */
export const ReviewDrawPanel = memo(function ReviewDrawPanel({ catalog, scope, filter, complete, hideDiscarded, onScope, onToggle, onClear }: {
  catalog: DrawCatalog
  scope: string
  filter: ReadonlyMap<string, ReadonlySet<string>>
  complete: boolean
  hideDiscarded: boolean
  onScope: (scope: string) => void
  onToggle: (scope: string, group: string, key: string) => void
  onClear: () => void
}) {
  const [query, setQuery] = useState('')
  const [groupId, setGroupId] = useState('')
  const [page, setPage] = useState(0)
  const matches = useMemo(() => findDrawGroups(catalog, scope, query), [catalog, scope, query])
  const active = matches.find(match => match.group.id === groupId) ?? matches[0]
  const choices = useMemo(() => {
    if (!active || scope === ALL_DRAW_SCOPES) return []
    const group = active.group
    return (active.keys ? active.keys.map(key => group.choices.get(key)!) : [...group.choices.values()])
      .sort((left, right) => (catalog.counts.get(drawIdentity(scope, group.group, right.key)) ?? 0)
        - (catalog.counts.get(drawIdentity(scope, group.group, left.key)) ?? 0) || left.label.localeCompare(right.label))
  }, [active, catalog.counts, scope])
  const selected = useMemo(() => {
    const labels = new Map<string, string>()
    for (const group of catalog.groups) {
      if (group.scope !== scope) continue
      for (const key of filter.get(group.group) ?? []) {
        const item = group.choices.get(key)
        if (item) labels.set(drawIdentity(scope, group.group, key), `${group.label}：${item.label}`)
      }
    }
    return [...filter].flatMap(([group, keys]) => [...keys].map(key => ({ group, key, label: labels.get(drawIdentity(scope, group, key)) ?? `${group}：${key}` })))
  }, [catalog.groups, scope, filter])
  const allTemplates = scope === ALL_DRAW_SCOPES
  const pageSize = allTemplates ? GROUPS_PER_PAGE : OPTIONS_PER_PAGE
  const total = allTemplates ? matches.length : choices.length
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const current = Math.min(page, pages - 1)
  const scoped = allTemplates ? catalog.scopes : catalog.scopes.filter(item => item.id === scope)
  const selectScope = (next: string) => { setGroupId(''); setPage(0); onScope(next) }
  return <div className="review-draw-filter" role="group" aria-label="模板命中统计与筛选">
    <div className="review-draw-controls">
      <label className="field"><span>生成时的模板</span><select value={scope} onChange={event => selectScope(event.target.value)}>
        <option value={ALL_DRAW_SCOPES}>全部模板：选择一个查看完整选项</option>
        {!allTemplates && !catalog.scopes.some(item => item.id === scope) && <option value={scope}>正在读取所选模板…</option>}
        {catalog.scopes.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>
      <label className="field review-draw-search"><span>查找模板选项</span><span className="review-grid-search-input"><Search size={14} aria-hidden="true" />
        <input type="search" value={query} maxLength={200} spellCheck={false} placeholder="分区、选项、英文词或属性值"
          onChange={event => { setQuery(event.target.value); setPage(0) }} /></span></label>
      <button className="text-action" type="button" disabled={allTemplates && !selected.length} onClick={onClear}>清除模板与词筛选</button>
    </div>
    <p className="prompt-hint" role="status">{complete ? '统计已读取完整' : '部分统计：记录尚未读取完整，数字仍会变化'}。命中数为{hideDiscarded ? '未弃置的' : ''}成功保留图片数，包含重跑，同图同一选项或属性只计一次；失败和排队条目不计。统计不受分类、训练词搜索和下方选词条件影响。</p>
    <p className="prompt-hint">选模板后，按分区查看选项并点击筛图；同一分区内任选其一，不同分区须同时满足。切换分区保留已选条件，切换模板会清除条件。这里按生成时的抽取记录匹配，手动改词后的最终训练词可能不同。0 次选项可能仍有失败或排队条目。</p>
    {scoped.some(item => !item.complete) && <p className="prompt-hint">部分条目只有抽取记录，没有完整模板；对应目录只包含记录过的选项。</p>}
    {selected.length > 0 && <div className="review-draw-selected" aria-label="已选模板条件">
      <strong>已选条件</strong>{selected.map(item => <button key={JSON.stringify([item.group, item.key])} className="recipe-chip only" type="button"
        onClick={() => onToggle(scope, item.group, item.key)} aria-label={`移除条件 ${item.label}`}>{item.label}<X size={12} aria-hidden="true" /></button>)}
    </div>}
    {allTemplates && !query.trim() ? <div className="review-draw-template-list">
      {catalog.scopes.map(item => <button className="secondary" type="button" key={item.id} onClick={() => selectScope(item.id)}>{item.label}</button>)}
      <p className="prompt-hint">选择模板查看全部选项（包含 0 次），或先搜索以定位分区和属性。</p>
    </div> : allTemplates ? <div className="review-draw-options">
      {matches.slice(current * pageSize, (current + 1) * pageSize).map(match => <button className="review-draw-choice" type="button" key={match.group.id}
        onClick={() => { onScope(match.group.scope); setGroupId(match.group.id); setPage(0) }}>
        <span><b>{match.group.scopeLabel} · {match.group.diagnostic ? '抽取说明 · ' : ''}{match.group.label}</b></span>
        <span className="review-draw-count">{match.count} 个选项</span>
      </button>)}
    </div> : <>
      <label className="field review-draw-group-picker"><span>查看分区或属性（切换不影响已选条件）</span>
        <select value={active?.group.id ?? ''} onChange={event => { setGroupId(event.target.value); setPage(0) }}>
          {!matches.length && <option value="">没有匹配分区</option>}
          {matches.map(match => <option value={match.group.id} key={match.group.id}>{match.group.diagnostic ? '抽取说明 · ' : ''}{match.group.label}（{match.count} 个选项）</option>)}
        </select></label>
      <div className="review-draw-options">
        {choices.slice(current * pageSize, (current + 1) * pageSize).map(item => {
          const group = active!.group
          const pressed = filter.get(group.group)?.has(item.key) ?? false
          const count = catalog.counts.get(drawIdentity(scope, group.group, item.key)) ?? 0
          return <button key={item.key} type="button" className={`review-draw-choice ${pressed ? 'active' : ''}`} aria-pressed={pressed}
            title={`${group.group} / ${item.key}${item.tags ? `\n${item.tags}` : ''}`} onClick={() => onToggle(scope, group.group, item.key)}>
            <span><b>{item.label}</b>{item.disabled && <small>模板中已禁用</small>}{item.tags && item.tags !== item.label && <small>{item.tags}</small>}</span>
            <span className="review-draw-count">{complete ? '' : '已读 '}{count} 张</span>
          </button>
        })}
      </div>
    </>}
    {query.trim() && !matches.length && <p className="subtle">没有匹配的模板选项。可修改查找词或清除模板筛选。</p>}
    {(!allTemplates || query.trim()) && <div className="review-draw-pages">
      <span className="subtle">{total} 个{allTemplates ? '匹配分区或属性' : '选项'} · 第 {current + 1} / {pages} 页</span>
      <button className="text-action" type="button" disabled={current === 0} onClick={() => setPage(current - 1)}>上一页</button>
      <button className="text-action" type="button" disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}>下一页</button>
    </div>}
  </div>
})
