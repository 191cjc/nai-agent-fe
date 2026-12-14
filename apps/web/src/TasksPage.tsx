import { useEffect } from 'react'
import { observer } from 'mobx-react-lite'
import { RefreshCw, X } from 'lucide-react'
import type { AppStore } from './store'
import { PHASES, RUN_STATUS } from './ComfyShared'
import type { ComfyRun, ComfyTraining } from './comfy-api'
import { TRAINING_ACTIVE } from './comfy-api'
import { setMobileTab } from './mobile'

const TRAINING_TEXT: Record<string, string> = {
  preparing: '准备中', uploading: '上传中', training: '训练中', importing: '入库中', succeeded: '完成', failed: '失败', stopped: '已停止',
}
const AUTO_TEXT = { generating: 'NovelAI 生成底图', repainting: '加入重绘队列', completed: '已加入重绘队列', failed: '失败' }
const pct = (done: number, total: number) => `${Math.round(Math.min(1, total ? done / total : 0) * 100)}%`
const ago = (at: number) => {
  const s = Math.max(0, Math.round(Date.now() / 1000 - at))
  return s < 60 ? `${s} 秒前` : s < 3600 ? `${Math.round(s / 60)} 分钟前` : `${Math.round(s / 3600)} 小时前`
}

/** Running work across NovelAI jobs, batch/experiment runs, ComfyUI runs, auto chains and LoRA trainings. */
export function activeTaskCount(store: AppStore): number {
  const comfy = store.comfy
  return (store.generation.activeId ? 1 : 0)
    + store.styleRuns.runs.length
    + comfy.activeRuns.length
    + comfy.activeTrainings.length
    + comfy.scene.autos.filter(chain => chain.status === 'generating' || chain.status === 'repainting').length
}

function Progress({ value }: { value: string }) {
  return <div className="task-progress" aria-hidden="true"><i style={{ width: value }} /></div>
}

/** Unified Task Center: renders as a desktop header popover (when onClose is set) or a full mobile page. */
export const TasksPage = observer(({ store, onClose }: { store: AppStore; onClose?: () => void }) => {
  const comfy = store.comfy
  const isPopover = Boolean(onClose)

  useEffect(() => {
    const load = () => {
      void store.styleRuns.refresh()
      void comfy.loadRuns(0).catch(() => undefined)
      void comfy.loadTrainings().catch(() => undefined)
      void comfy.scene.loadAutos()
    }
    load()
    const timer = setInterval(load, 5000)
    return () => clearInterval(timer)
  }, [store, comfy])

  const job = store.generation.job
  const novelai = job && (job.status === 'queued' || job.status === 'running') ? job : null
  const batchRuns = store.styleRuns.runs
  const runs: ComfyRun[] = [...comfy.activeRuns, ...comfy.runs.filter(run => !comfy.activeRuns.includes(run)).slice(0, 5)]
  const trainings: ComfyTraining[] = comfy.trainings.slice(0, 4)
  const autos = comfy.scene.autos.slice(0, 4)
  const empty = !novelai && !batchRuns.length && !runs.length && !trainings.length && !autos.length

  const refreshAll = () => {
    void store.styleRuns.refresh()
    void comfy.loadRuns(0).catch(() => undefined)
    void comfy.loadTrainings().catch(() => undefined)
    void comfy.scene.loadAutos()
  }

  const openRun = (id: string) => {
    onClose?.()
    store.navigate({ section: 'gallery', galleryTab: 'comfy' })
    void comfy.show('gallery').then(() => comfy.selectRun(id))
  }

  const openExperiment = (id: string) => {
    onClose?.()
    void store.savedResults.openExperiment(id)
  }

  const goStudio = () => {
    onClose?.()
    setMobileTab('create')
    store.navigate({ section: 'studio' })
  }

  return <section className={isPopover ? 'tasks-popover' : 'mobile-page tasks-page'} aria-label="任务中心">
    <div className={isPopover ? 'popover-head' : 'mobile-page-head'}>
      {isPopover ? <strong>任务中心</strong> : <h2>任务</h2>}
      <div className="popover-head-actions">
        <button className="icon-button" type="button" title="刷新任务" aria-label="刷新任务" onClick={refreshAll}><RefreshCw size={16} aria-hidden="true" /></button>
        {onClose && <button className="icon-button" type="button" aria-label="关闭任务中心" onClick={onClose}><X size={16} aria-hidden="true" /></button>}
      </div>
    </div>

    <div className={isPopover ? 'tasks-popover-body' : 'tasks-list'}>
      {novelai && <article className="task-card">
        <div className="task-row"><strong>NovelAI 单图生成</strong><span className="task-status run">{novelai.status === 'queued' ? '排队中' : '生成中'}</span></div>
        <p className="subtle">{novelai.parameters.model} · {novelai.parameters.sample_count} 张 · {ago(novelai.created_at)}</p>
        <div className="task-progress indeterminate" aria-hidden="true"><i /></div>
        <div className="task-actions"><button className="secondary" type="button" onClick={goStudio}>查看画布</button></div>
      </article>}

      {batchRuns.map(run => {
        const done = Number(run.processed_count) || 0
        const total = Number(run.total) || 0
        const kindLabel = run.kind === 'dataset' ? '训练集批跑' : run.kind === 'studio_random' ? '随机作图批跑' : run.kind === 'rerun' ? '补跑批次' : '画风实验'
        const stopping = run.status === 'stopping' || store.styleRuns.stoppingIds.includes(run.id)
        return <article key={run.id} className="task-card">
          <div className="task-row">
            <strong>{run.name || kindLabel}</strong>
            <span className="task-status run">{done} / {total}</span>
          </div>
          <p className="subtle">{kindLabel} · {run.status === 'stopping' ? '正在停止' : '运行中'} · {ago(run.created_at)}</p>
          <Progress value={pct(done, total)} />
          <div className="task-actions">
            <button className="secondary" type="button" onClick={() => openExperiment(run.rerun_experiment_id ?? run.id)}>查看结果</button>
            <button className="text-action danger" type="button" disabled={stopping}
              onClick={() => { if (window.confirm(`停止「${run.name || kindLabel}」？已完成的图片会保留。`)) void store.styleRuns.stop(run.id) }}>
              {stopping ? '停止中…' : '停止'}
            </button>
          </div>
        </article>
      })}

      {autos.map(chain => <article key={chain.id} className="task-card">
        <div className="task-row"><strong>{chain.name}</strong><span className={`task-status ${chain.status === 'failed' ? 'bad' : chain.status === 'completed' ? 'ok' : 'run'}`}>{AUTO_TEXT[chain.status]}</span></div>
        <p className="subtle">NovelAI 自动底图 · {chain.image_count} 张{chain.run_ids.length ? ` · ${chain.run_ids.length} 个重绘任务` : ''}{chain.error_message ? ` · ${chain.error_message}` : ''}</p>
      </article>)}

      {runs.map(run => {
        const active = run.status === 'running' || run.status === 'stopping'
        const done = run.succeeded_count + run.failed_count
        return <article key={run.id} className="task-card">
          <div className="task-row"><strong>{run.template_name}</strong>
            <span className={`task-status ${active ? 'run' : run.status === 'completed' ? 'ok' : 'bad'}`}>{active ? `${done} / ${run.count}` : RUN_STATUS[run.status]}</span></div>
          <p className="subtle">ComfyUI · {run.server_name}{active && run.phase ? ` · ${PHASES[run.phase] ?? run.phase}` : ''}{run.server_error ? ` · Colab 暂不可用（${run.server_error}）` : ''} · {ago(run.created_at)}</p>
          {active && <Progress value={pct(done, run.count)} />}
          <div className="task-actions">
            <button className="secondary" type="button" onClick={() => openRun(run.id)}>查看图片（{run.image_count}）</button>
            {active && run.status === 'running' && <button className="text-action danger" type="button" onClick={() => { if (window.confirm('停止这个重绘任务？已完成的图片会保留。')) void comfy.stopRun(run.id) }}>停止</button>}
          </div>
        </article>
      })}

      {trainings.map(item => {
        const active = TRAINING_ACTIVE.includes(item.status)
        return <article key={item.id} className="task-card">
          <div className="task-row"><strong>LoRA 训练 · {item.display_name || item.output_name}</strong>
            <span className={`task-status ${active ? 'run' : item.status === 'succeeded' ? 'ok' : 'bad'}`}>{item.status === 'training' && item.epoch !== null ? `第 ${item.epoch}/${item.params.epochs} 轮` : TRAINING_TEXT[item.status] ?? item.status}</span></div>
          <p className="subtle">{item.arch === 'anima' ? 'Anima' : 'SDXL'} · {item.kind === 'character' ? '角色' : '画风'} · {item.image_count} 张图 · {ago(item.created_at)}{active ? ' · 可关闭页面' : ''}</p>
          {active && item.total_steps ? <Progress value={pct(item.step ?? 0, item.total_steps)} /> : null}
        </article>
      })}

      {empty && <p className="subtle">当前没有进行中的任务。NovelAI 出图、画风实验与批跑、ComfyUI 重绘和自动底图都会集中显示在这里。</p>}
    </div>
  </section>
})
