import { useEffect } from 'react'
import { observer } from 'mobx-react-lite'
import { RefreshCw } from 'lucide-react'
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
const ago = (at: number) => { const s = Math.max(0, Math.round(Date.now() / 1000 - at)); return s < 60 ? `${s} 秒前` : s < 3600 ? `${Math.round(s / 60)} 分钟前` : `${Math.round(s / 3600)} 小时前` }

function Progress({ value }: { value: string }) {
  return <div className="task-progress" aria-hidden="true"><i style={{ width: value }} /></div>
}

/** Phone 「任务」 page: everything running or recently finished, one card each. */
export const TasksPage = observer(({ store }: { store: AppStore }) => {
  const comfy = store.comfy
  useEffect(() => {
    const load = () => { void comfy.loadRuns(0).catch(() => undefined); void comfy.loadTrainings().catch(() => undefined); void comfy.scene.loadAutos() }
    load()
    const timer = setInterval(load, 5000)
    return () => clearInterval(timer)
  }, [comfy])
  const job = store.generation.job
  const novelai = job && (job.status === 'queued' || job.status === 'running') ? job : null
  const runs: ComfyRun[] = [...comfy.activeRuns, ...comfy.runs.filter(run => !comfy.activeRuns.includes(run)).slice(0, 5)]
  const trainings: ComfyTraining[] = comfy.trainings.slice(0, 4)
  const autos = comfy.scene.autos.slice(0, 4)
  const openRun = (id: string) => { void comfy.show('gallery').then(() => comfy.selectRun(id)) }
  const empty = !novelai && !runs.length && !trainings.length && !autos.length
  return <div className="mobile-page tasks-page">
    <div className="mobile-page-head"><h2>任务</h2>
      <button className="icon-button" type="button" aria-label="刷新" onClick={() => { void comfy.loadRuns(0); void comfy.loadTrainings(); void comfy.scene.loadAutos() }}><RefreshCw size={17} aria-hidden="true" /></button></div>
    {novelai && <article className="task-card" onClick={() => setMobileTab('create')}>
      <div className="task-row"><strong>NovelAI 出图</strong><span className="task-status run">{novelai.status === 'queued' ? '排队中' : '生成中'}</span></div>
      <p className="subtle">{novelai.parameters.model} · {novelai.parameters.sample_count} 张 · {ago(novelai.created_at)}</p><div className="task-progress indeterminate" aria-hidden="true"><i /></div>
    </article>}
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
        <p className="subtle">ComfyUI · {run.server_name}{active && run.phase ? ` · ${PHASES[run.phase] ?? run.phase}` : ''}{run.server_error ? ` · 服务器暂不可用（${run.server_error}）` : ''} · {ago(run.created_at)}</p>
        {active && <Progress value={pct(done, run.count)} />}
        <div className="task-actions"><button className="secondary" type="button" onClick={() => openRun(run.id)}>查看图片（{run.image_count}）</button>
          {active && run.status === 'running' && <button className="secondary danger" type="button" onClick={() => { if (window.confirm('停止这个重绘任务？已完成的图片会保留。')) void comfy.stopRun(run.id) }}>停止</button>}</div>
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
    {empty && <p className="subtle">现在没有进行中的任务。NovelAI 出图、ComfyUI 重绘、自动底图和 LoRA 训练都会显示在这里。</p>}
  </div>
})
