import { useEffect, useRef } from 'react'
import { observer } from 'mobx-react-lite'
import { Square } from 'lucide-react'
import { failureText, type ComfyProvisionJob, type ComfyRun } from './comfy-api'
import type { ComfyStore } from './comfy-store'

export const RUN_STATUS: Record<string, string> = { running: '进行中', stopping: '正在停止', completed: '已完成', stopped: '已停止', failed: '失败' }
export const PHASES: Record<string, string> = { checking: '检查服务器环境', submitting: '提交中', queued: '远端排队', executing: '生成中', collecting: '下载图片' }
export const time = (value: number | null) => value ? new Date(value * 1000).toLocaleString() : '—'

export const RunLine = observer(({ store, run }: { store: ComfyStore; run: ComfyRun }) => {
  const done = run.succeeded_count + run.failed_count
  return <div className="comfy-run-line">
    <button className="text-action" type="button" onClick={() => { store.setTab('gallery'); store.selectRun(run.id) }}>{run.source_kind === 'scene' ? '场景 · ' : ''}{run.template_name}</button>
    <span>{run.server_name} · {RUN_STATUS[run.status]} · {done}/{run.count}{run.failed_count ? `（失败 ${run.failed_count}）` : ''}</span>
    <span className="subtle">{run.server_error ? `连接中断：${failureText(run.server_error)}，自动重试中`
      : run.queue_position ? `排在第 ${run.queue_position + 1} 位` : run.phase ? PHASES[run.phase] ?? run.phase : ''}
      {run.remote_queue_position ? ` · 远端第 ${run.remote_queue_position} 位` : ''}</span>
    {run.status === 'running' && <button className="icon-button" type="button" aria-label="停止任务" disabled={store.acting} onClick={() => void store.stopRun(run.id)}><Square size={14} aria-hidden="true" /></button>}
  </div>
})

export const ActiveRuns = observer(({ store }: { store: ComfyStore }) => store.activeRuns.length > 0
  ? <section className="comfy-active"><h3>进行中的任务</h3>{store.activeRuns.map(run => <RunLine key={run.id} store={store} run={run} />)}</section> : null)

/** Status, step and live log of a provisioning job (servers page and one-line connect). */
export const ProvisionJobView = observer(({ store, serverId, job }: { store: ComfyStore; serverId: string; job: ComfyProvisionJob }) => {
  const logRef = useRef<HTMLPreElement>(null)
  useEffect(() => { if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight }, [job.log])
  return <div className="comfy-job">
    <div className="comfy-card-head"><span>{job.mode === 'full' ? `初始化 · ${job.profile_name ?? ''}` : '启动'} · {({ running: '进行中', succeeded: '完成', failed: '失败', stopped: '已停止' })[job.status]}{job.step ? ` · ${job.step}` : ''}</span>
      {job.error_code && <span className="alert-inline">{failureText(job.error_code)}</span>}
      {job.status === 'running' && <button className="text-action" type="button" onClick={() => void store.stopProvision(serverId)}>停止初始化</button>}
      <span className="subtle">{time(job.created_at)}</span></div>
    <pre ref={logRef} className="comfy-log">{job.log || '（暂无日志）'}</pre></div>
})
