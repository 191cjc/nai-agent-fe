import { Suspense, useCallback, useEffect, useState } from 'react'
import { observer } from 'mobx-react-lite'
import { ArrowLeft, ArrowRight, Download, History, Image as ImageIcon, Layers, RefreshCw, Shuffle, Trash2 } from 'lucide-react'
import { ApiFailure, errorText, webPath, type ExperimentSummary } from './api'
import type { AppStore } from './store'
import { PromptSummary } from './PromptSummary'
import { DatasetExportPanel } from './dataset-lazy'

const STATUS_TEXT: Record<string, string> = { queued: '排队中', running: '生成中', succeeded: '已完成', failed: '失败' }

type GalleryViewMode = 'single' | 'random-batch'

/** Unified NovelAI generation history gallery (single history + random batch runs + batch dataset export). */
export const NovelAiGallery = observer(({ store, onReuse, onResume }: {
  store: AppStore
  onReuse: () => void
  onResume: () => void
}) => {
  const history = store.history
  const activeExperimentIds = store.styleRuns.activeIds
  const [mode, setMode] = useState<GalleryViewMode>('single')
  const [selecting, setSelecting] = useState(false)
  const [selected, setSelected] = useState<readonly string[]>([])
  const [exporting, setExporting] = useState(false)

  // Random-batch list state (normal drawing batches, isolated from LoRA training sets)
  const [batches, setBatches] = useState<ExperimentSummary[]>([])
  const [batchOffset, setBatchOffset] = useState(0)
  const [batchNext, setBatchNext] = useState<number | null>(null)
  const [batchLoading, setBatchLoading] = useState(false)
  const [batchError, setBatchError] = useState('')
  const [deletingBatchId, setDeletingBatchId] = useState<string | null>(null)

  const loadBatches = useCallback(async (offset = 0) => {
    setBatchLoading(true)
    setBatchError('')
    try {
      const page = await store.api.experiments(offset, 20, undefined, 'studio_random')
      setBatches(page.items)
      setBatchOffset(offset)
      setBatchNext(page.next_offset)
    } catch (failure) {
      setBatchError(errorText(failure))
    } finally {
      setBatchLoading(false)
    }
  }, [store.api])

  useEffect(() => {
    if (mode === 'single' && !history.items.length && !history.loading && !history.error) {
      void history.load(history.offset)
    } else if (mode === 'random-batch') {
      void loadBatches(0)
    }
  }, [mode, history, loadBatches])

  async function deleteBatch(id: string) {
    setDeletingBatchId(id)
    setBatchError('')
    try {
      await store.api.deleteExperiment(id)
      await loadBatches(batchOffset)
    } catch (failure) {
      setBatchError(errorText(failure))
    } finally {
      setDeletingBatchId(null)
    }
  }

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
        <div className="gallery-mode-tabs" role="tablist" aria-label="记录视图">
          <button type="button" role="tab" aria-selected={mode === 'single'}
            className={mode === 'single' ? 'active' : ''} onClick={() => setMode('single')}>
            单次记录
          </button>
          <button type="button" role="tab" aria-selected={mode === 'random-batch'}
            className={mode === 'random-batch' ? 'active' : ''} onClick={() => { endSelection(); setMode('random-batch') }}>
            <Shuffle size={13} aria-hidden="true" /> 随机批跑
          </button>
        </div>
        <span className="subtle">
          {mode === 'single'
            ? '已保存的 NovelAI 生成记录（私有保存，删除记录会同步删除图片）。'
            : '通过随机配方在出图页提交的批量随机作图记录（与 LoRA 训练集分开管理）。'}
        </span>
      </div>
      <div className="action-row">
        {mode === 'random-batch' ? (
          <button className="secondary" type="button" disabled={batchLoading} onClick={() => void loadBatches(batchOffset)}>
            <RefreshCw size={14} aria-hidden="true" /> 刷新批跑
          </button>
        ) : selecting ? <>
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

    {mode === 'random-batch' ? <>
      {batchError && <p className="alert" role="alert">{batchError}</p>}
      {batchLoading && !batches.length && <p className="subtle" role="status">正在加载随机批跑记录…</p>}
      {!batchLoading && !batchError && batches.length === 0 && (
        <div className="workspace-empty">
          <p className="subtle">暂无随机作图批跑记录。可在「出图」页打开「配方 / 批量…」提交一批随机作图。</p>
        </div>
      )}
      <div className="novelai-gallery-grid">
        {batches.map(batch => {
          const active = activeExperimentIds.includes(batch.id)
          return <article className="gallery-card" key={batch.id}>
            <button type="button" className="gallery-card-thumb"
              onClick={() => { void store.savedResults.openExperiment(batch.id) }}>
              {batch.cover_job_id
                ? <img src={webPath(`/api/generation-results/${batch.cover_job_id}/images/0/thumbnail`)} alt="" loading="lazy" />
                : <span className="result-thumb-empty">{active ? '进行中…' : '暂无缩略图'}</span>}
              <span className="result-tag">随机批跑 · {batch.image_count} 张</span>
            </button>
            <div className="gallery-card-body">
              <div className="history-top">
                <strong>{batch.name || '未命名随机批跑'}</strong>
                <span className={`status status-${active ? 'running' : 'succeeded'}`}>{active ? '进行中' : '已完成'}</span>
              </div>
              <div className="history-meta">
                {batch.completed_count} / {batch.total} 组 · 共 {batch.image_count} 张 · {new Date(batch.created_at * 1000).toLocaleString()}
              </div>
            </div>
            <div className="gallery-card-actions">
              <button className="primary" type="button" onClick={() => { void store.savedResults.openExperiment(batch.id) }}>
                <ImageIcon size={14} aria-hidden="true" /> 浏览与筛选
              </button>
              <span className="action-spacer" />
              <button className="icon-button danger" type="button"
                title={active ? '批跑进行中或排队中，停止后可删除' : '删除这批随机作图记录'}
                aria-label={`删除 ${batch.name || '随机批跑'}`}
                disabled={active || deletingBatchId !== null}
                onClick={() => { if (window.confirm('确定删除这批随机作图记录及其保存的图片？此操作无法撤销。')) void deleteBatch(batch.id) }}>
                <Trash2 size={15} aria-hidden="true" />
              </button>
            </div>
          </article>
        })}
      </div>
      {(batchOffset > 0 || batchNext !== null) && <div className="pager">
        <button className="icon-button" type="button" title="上一页" aria-label="上一页"
          disabled={batchLoading || batchOffset === 0}
          onClick={() => void loadBatches(Math.max(0, batchOffset - 20))}><ArrowLeft size={18} /></button>
        <span>第 {Math.floor(batchOffset / 20) + 1} 页</span>
        <button className="icon-button" type="button" title="下一页" aria-label="下一页"
          disabled={batchLoading || batchNext === null}
          onClick={() => { if (batchNext !== null) void loadBatches(batchNext) }}><ArrowRight size={18} /></button>
      </div>}
    </> : <>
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
    </>}
  </div></div>
})
