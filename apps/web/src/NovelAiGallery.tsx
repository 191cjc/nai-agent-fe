import { Suspense, useEffect, useState } from 'react'
import { observer } from 'mobx-react-lite'
import { ArrowLeft, ArrowRight, Download, History, Image as ImageIcon, Layers, RefreshCw, Trash2 } from 'lucide-react'
import { ApiFailure, errorText, webPath } from './api'
import type { AppStore } from './store'
import { PromptSummary } from './PromptSummary'
import { DatasetExportPanel } from './dataset-lazy'

const STATUS_TEXT: Record<string, string> = { queued: '排队中', running: '生成中', succeeded: '已完成', failed: '失败' }

/** Unified NovelAI generation history gallery (desktop grid + mobile responsive, with batch dataset export). */
export const NovelAiGallery = observer(({ store, onReuse, onResume }: {
  store: AppStore
  onReuse: () => void
  onResume: () => void
}) => {
  const history = store.history
  const activeExperimentIds = store.styleRuns.activeIds
  const [selecting, setSelecting] = useState(false)
  const [selected, setSelected] = useState<readonly string[]>([])
  const [exporting, setExporting] = useState(false)

  useEffect(() => {
    if (!history.items.length && !history.loading && !history.error) void history.load(history.offset)
  }, [history])

  function toggleSelected(id: string, value: boolean) {
    setSelected(current => value ? [...current.filter(item => item !== id), id] : current.filter(item => item !== id))
  }

  function endSelection() {
    setSelecting(false)
    setExporting(false)
    setSelected([])
  }

  return <div className="page-scroll"><div className="page-container gallery-container">
    <div className="gallery-toolbar">
      <div className="gallery-toolbar-info">
        <span className="subtle">已保存的 NovelAI 生成记录（私有保存，删除记录会同步删除图片）。</span>
      </div>
      <div className="action-row">
        {selecting ? <>
          <span className="subtle">已选 {selected.length} 条</span>
          <button className="text-action" type="button" onClick={endSelection}>取消选择</button>
          <button className="primary" type="button" disabled={!selected.length || exporting} onClick={() => setExporting(true)}>
            <Download size={14} aria-hidden="true" /> 导出训练集
          </button>
        </> : <button className="secondary" type="button" onClick={() => setSelecting(true)}>
          <Layers size={14} aria-hidden="true" /> 批量导出训练集
        </button>}
      </div>
    </div>

    {selecting && exporting && <Suspense fallback={null}>
      <DatasetExportPanel key={selected.join(',')} api={store.api} source={{ kind: 'selection', ids: selected }} onClose={() => setExporting(false)} />
    </Suspense>}

    {history.error && <p className="alert" role="alert">{history.error}</p>}
    {history.loading && !history.items.length && <p className="subtle" role="status">正在加载历史记录…</p>}
    {!history.loading && !history.error && history.items.length === 0 && <div className="workspace-empty"><p className="subtle">暂无生成记录。</p></div>}

    <div className="novelai-gallery-grid">
      {history.items.map(item => {
        const isPrep = Boolean(item.parameters.preparation)
        const lockedDelete = isPrep || history.deletingId !== null || item.status === 'queued' || item.status === 'running'
          || (Boolean(item.parameters.experiment) && activeExperimentIds.includes(item.parameters.experiment!.id))
        const canResume = !isPrep && (item.status === 'queued' || item.status === 'running')
        return <article className={`gallery-card${selecting && selected.includes(item.id) ? ' selected' : ''}`} key={item.id}>
          {selecting && item.status === 'succeeded' && !isPrep && <label className="gallery-card-select">
            <input type="checkbox" checked={selected.includes(item.id)} disabled={exporting}
              onChange={event => toggleSelected(item.id, event.target.checked)} />
            <span>选入训练集</span>
          </label>}

          <button type="button" className="gallery-card-thumb" disabled={item.status !== 'succeeded' || isPrep}
            onClick={() => { void store.savedResults.openGeneration(item.id) }}>
            {item.status === 'succeeded' && !isPrep
              ? <img src={webPath(`/api/generation-results/${item.id}/images/0/thumbnail`)} alt="" loading="lazy" />
              : <span className="result-thumb-empty">{isPrep ? '三视图准备图' : STATUS_TEXT[item.status] ?? item.status}</span>}
            <span className="result-tag">{item.parameters.model.replace('nai-diffusion-', 'V').replace(/-full$/, '')} · {item.parameters.sample_count} 张</span>
          </button>

          <div className="gallery-card-body">
            <div className="history-top">
              <time dateTime={new Date(item.created_at * 1000).toISOString()}>{new Date(item.created_at * 1000).toLocaleString()}</time>
              <span className={`status status-${item.status}`}>{STATUS_TEXT[item.status] ?? item.status}</span>
            </div>
            <PromptSummary parameters={item.parameters} />
            {item.parameters.negative_prompt && <p className="history-negative">排除：{item.parameters.negative_prompt}</p>}
            <div className="history-meta">{item.parameters.width}×{item.parameters.height} · {item.parameters.steps} 步 · CFG {item.parameters.cfg_scale} · 种子 {item.effective_seed}</div>
            {item.error_code && <p className="history-negative">{errorText(new ApiFailure(0, item.error_code, '生成失败，请检查服务状态。'))}</p>}
          </div>

          <div className="gallery-card-actions">
            {isPrep && <button className="secondary" type="button" onClick={() => void store.characterWorkflows.show(item.parameters.preparation!.workflow_id)}>
              <Layers size={14} aria-hidden="true" /> 打开工作流
            </button>}
            {item.status === 'succeeded' && !isPrep && <button className="secondary" type="button" onClick={() => void store.savedResults.openGeneration(item.id)}>
              <ImageIcon size={14} aria-hidden="true" /> 查看
            </button>}
            {!isPrep && <button className="text-action" type="button" onClick={() => { store.generation.reuse(item); onReuse() }}>
              <History size={14} aria-hidden="true" /> 复用
            </button>}
            {canResume && <button className="text-action" type="button"
              disabled={store.generation.experimentRunning || store.generation.operationLocked || store.generation.activeId !== null || store.generation.busy || store.generation.submitUncertain}
              onClick={() => { store.generation.resume(item.id); onResume() }}>
              <RefreshCw size={14} aria-hidden="true" /> 查看状态
            </button>}
            <span className="action-spacer" />
            <button className="icon-button danger" type="button"
              title={item.parameters.experiment && activeExperimentIds.includes(item.parameters.experiment.id) ? '实验结束或停止后可删除' : item.status === 'queued' || item.status === 'running' ? '任务完成后可删除' : '删除历史记录'}
              aria-label={`删除 ${new Date(item.created_at * 1000).toLocaleString()} 的历史记录`}
              disabled={lockedDelete}
              onClick={() => { if (window.confirm('确定删除这条记录及其保存的图片？此操作无法撤销。')) void history.delete(item.id) }}>
              <Trash2 size={15} aria-hidden="true" />
            </button>
          </div>
        </article>
      })}
    </div>

    <div className="pager">
      <button className="icon-button" type="button" title="上一页历史" aria-label="上一页历史"
        disabled={history.loading || history.deletingId !== null || history.offset === 0}
        onClick={() => void history.load(Math.max(0, history.offset - 20))}><ArrowLeft size={18} /></button>
      <span>第 {Math.floor(history.offset / 20) + 1} 页</span>
      <button className="icon-button" type="button" title="下一页历史" aria-label="下一页历史"
        disabled={history.loading || history.deletingId !== null || history.nextOffset === null}
        onClick={() => { if (history.nextOffset !== null) void history.load(history.nextOffset) }}><ArrowRight size={18} /></button>
    </div>
  </div></div>
})
