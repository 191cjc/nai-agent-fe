import { useEffect, useState } from 'react'
import { observer } from 'mobx-react-lite'
import { ArrowLeft, ArrowRight, History, RefreshCw, Trash2 } from 'lucide-react'
import type { AppStore } from './store'
import { webPath } from './api'
import type { ComfyStore } from './comfy-store'
import type { ComfyRun } from './comfy-api'
import { RUN_STATUS } from './ComfyShared'

const STATUS: Record<string, string> = { queued: '排队中', running: '生成中', succeeded: '完成', failed: '失败' }
const day = (at: number) => new Date(at * 1000).toLocaleDateString()

const ComfyCover = observer(({ comfy, imageId }: { comfy: ComfyStore; imageId: string | null }) => {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!imageId) return
    const controller = new AbortController()
    comfy.imageUrl(`/api/comfy/images/${imageId}/thumbnail`, controller.signal).then(setUrl, () => undefined)
    return () => controller.abort()
  }, [comfy, imageId])
  return url ? <img src={url} alt="" loading="lazy" /> : <span className="result-thumb-empty">{imageId ? '加载中' : '无图片'}</span>
})

/** Phone 「结果」 page: NovelAI history and ComfyUI runs as two-column thumbnails. */
export const ResultsPage = observer(({ store, onView, onReuse }: { store: AppStore; onView: () => void; onReuse: () => void }) => {
  const [source, setSource] = useState<'novelai' | 'comfy'>('novelai')
  const history = store.history
  const comfy = store.comfy
  useEffect(() => {
    if (source === 'novelai') void history.load(history.offset)
    else void comfy.loadRuns(0).catch(() => undefined)
  }, [source, history, comfy])
  /** Consecutive items of the same day under one heading. */
  const byDay = <T extends { created_at: number }>(items: T[]): [string, T[]][] => {
    const groups: [string, T[]][] = []
    for (const item of items) {
      const label = day(item.created_at)
      if (groups.at(-1)?.[0] === label) groups.at(-1)![1].push(item)
      else groups.push([label, [item]])
    }
    return groups
  }
  return <div className="mobile-page results-page">
    <div className="mobile-page-head"><h2>结果</h2>
      <button className="icon-button" type="button" aria-label="刷新" onClick={() => source === 'novelai' ? void history.load(history.offset) : void comfy.loadRuns(0)}><RefreshCw size={17} aria-hidden="true" /></button></div>
    <div className="results-seg" role="tablist">
      <button type="button" role="tab" aria-selected={source === 'novelai'} className={source === 'novelai' ? 'active' : ''} onClick={() => setSource('novelai')}>NovelAI</button>
      <button type="button" role="tab" aria-selected={source === 'comfy'} className={source === 'comfy' ? 'active' : ''} onClick={() => setSource('comfy')}>ComfyUI</button>
    </div>
    {source === 'novelai' ? <>
      {history.error && <p className="alert" role="alert">{history.error}</p>}
      {history.loading && !history.items.length && <p className="subtle" role="status">正在加载…</p>}
      {!history.loading && !history.items.length && <p className="subtle">还没有生成记录。</p>}
      {byDay(history.items.filter(item => !item.parameters.preparation)).map(([label, items]) => <section key={label}><h3 className="results-day">{label}</h3>
      <div className="results-grid">{items.map(item => <article key={item.id} className="results-cell">
          <button type="button" className="result-thumb" disabled={item.status !== 'succeeded'}
            onClick={() => { void store.savedResults.openGeneration(item.id); onView() }}>
            {item.status === 'succeeded' ? <img src={webPath(`/api/generation-results/${item.id}/images/0/thumbnail`)} alt="" loading="lazy" />
              : <span className="result-thumb-empty">{STATUS[item.status] ?? item.status}</span>}
            <span className="result-tag">{item.parameters.model.replace('nai-diffusion-', 'V').replace(/-full$/, '')} · {item.parameters.sample_count} 张</span>
          </button>
          <div className="result-actions">
            <button type="button" className="text-action" onClick={() => { store.generation.reuse(item); onReuse() }}><History size={14} aria-hidden="true" /> 复用</button>
            <button type="button" className="icon-button danger" aria-label="删除这条记录" disabled={history.deletingId !== null || item.status === 'queued' || item.status === 'running'}
              onClick={() => { if (window.confirm('删除这条记录及其保存的图片？此操作无法撤销。')) void history.delete(item.id) }}><Trash2 size={15} aria-hidden="true" /></button>
          </div>
        </article>)}</div></section>)}
      <div className="pager">
        <button className="icon-button" type="button" aria-label="上一页" disabled={history.loading || history.offset === 0} onClick={() => void history.load(Math.max(0, history.offset - 20))}><ArrowLeft size={18} /></button>
        <span>第 {Math.floor(history.offset / 20) + 1} 页</span>
        <button className="icon-button" type="button" aria-label="下一页" disabled={history.loading || history.nextOffset === null} onClick={() => { if (history.nextOffset !== null) void history.load(history.nextOffset) }}><ArrowRight size={18} /></button>
      </div>
    </> : <>
      {!comfy.runs.length && <p className="subtle">还没有 ComfyUI 作图记录。</p>}
      {byDay(comfy.runs).map(([label, runs]) => <section key={label}><h3 className="results-day">{label}</h3>
      <div className="results-grid">{runs.map((run: ComfyRun) => <article key={run.id} className="results-cell">
          <button type="button" className="result-thumb" onClick={() => { void comfy.show('gallery').then(() => comfy.selectRun(run.id)) }}>
            <ComfyCover comfy={comfy} imageId={run.cover_image_id} />
            <span className="result-tag">{run.template_name} · {run.image_count} 张</span>
          </button>
          <div className="result-actions"><span className="subtle">{RUN_STATUS[run.status]}</span></div>
        </article>)}</div></section>)}
      {comfy.runsNext !== null && <button className="secondary" type="button" onClick={() => void comfy.loadRuns(comfy.runsNext ?? 0)}>加载更多</button>}
    </>}
  </div>
})

