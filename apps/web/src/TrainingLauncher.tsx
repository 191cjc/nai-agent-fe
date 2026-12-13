import { useEffect, useRef, useState } from 'react'
import { Cpu, X } from 'lucide-react'
import { ApiFailure, type GenerationView, type WorkspaceApi } from './api'
import {
  ComfyApi, DEFAULT_ANIMA_TRAINING_PARAMS, DEFAULT_TRAINING_PARAMS, comfyErrorText,
  type ComfyServer, type ComfyTrainingArch, type ComfyTrainingParams, type ComfyTrainingSet,
} from './comfy-api'
import { isColabServer } from './comfy-server-memory.ts'
import { trainingItems } from './dataset-export'

const TRIGGER = /^[A-Za-z0-9][A-Za-z0-9_]{1,39}$/
const OUTPUT = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,60}$/
const PARAM_FIELDS: [keyof ComfyTrainingParams, string, number, number, number][] = [
  ['epochs', '轮数', 1, 60, 1], ['save_every', '每几轮存档', 1, 60, 1], ['repeats', '每张重复次数', 1, 50, 1],
  ['batch_size', 'batch', 1, 8, 1], ['resolution', '分辨率', 512, 1536, 64], ['network_dim', 'dim', 4, 128, 1],
  ['network_alpha', 'alpha', 1, 128, 1], ['unet_lr', 'UNet / DiT 学习率', 0.000001, 0.01, 0.00001],
  ['text_encoder_lr', '文本编码器学习率（0＝不训练）', 0, 0.01, 0.00001], ['seed', '随机种子', 0, 2147483647, 1],
]

/** Where the pictures and captions come from. */
export type TrainingSource =
  | { kind: 'dataset'; trigger: string; prefix: string; characterStyle: boolean; loadJobs: (signal: AbortSignal) => Promise<GenerationView[]> }
  | { kind: 'upload'; set: ComfyTrainingSet }

export function TrainingLauncher({ api, client, source, onClose, onStarted }: {
  api?: WorkspaceApi; client?: ComfyApi; source: TrainingSource; onClose: () => void; onStarted?: () => void
}) {
  const comfy = useRef(client ?? new ComfyApi(api!)).current
  // Uploaded sets have no dataset trigger setting: the operator types it here.
  const [typedTrigger, setTypedTrigger] = useState('')
  const trigger = source.kind === 'dataset' ? source.trigger : typedTrigger
  const [servers, setServers] = useState<ComfyServer[] | null>(null)
  const [serverId, setServerId] = useState('')
  const [arch, setArch] = useState<ComfyTrainingArch>('anima')
  const [kind, setKind] = useState<'character' | 'style'>('character')
  const [displayName, setDisplayName] = useState('')
  const [outputName, setOutputName] = useState('')
  const [stopComfy, setStopComfy] = useState(true)
  const [params, setParams] = useState<ComfyTrainingParams>(DEFAULT_ANIMA_TRAINING_PARAMS)
  const [running, setRunning] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])
  useEffect(() => {
    void comfy.servers().then(items => {
      const ready = items.filter(server => server.status === 'ready' && !isColabServer(server))
        .sort((a, b) => (b.probed_at ?? 0) - (a.probed_at ?? 0))
      setServers(ready)
      setServerId(current => current || ready[0]?.id || '')
    }).catch(() => setServers([]))
  }, [comfy])
  const switchArch = (next: ComfyTrainingArch) => {
    setArch(next)
    setParams(next === 'anima' ? DEFAULT_ANIMA_TRAINING_PARAMS : DEFAULT_TRAINING_PARAMS)
  }
  const suffix = arch === 'anima' ? '_anima_v1' : '_v1'
  const name = outputName.trim() || (trigger.trim() ? `${trigger.trim()}${suffix}` : '')
  const problem = !TRIGGER.test(trigger.trim()) ? `触发词必填：2–40 个字母、数字或下划线${source.kind === 'dataset' ? '（上方「触发词」）' : ''}。`
    : !OUTPUT.test(name) ? '输出文件名只能用字母、数字、下划线、点和短横线。'
      : !serverId ? '需要一台已就绪的 GPU 服务器（ComfyUI → 服务器）。' : ''

  async function start() {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    setRunning(true); setError(''); setMessage('')
    try {
      const common = { server_id: serverId, arch, kind, trigger: trigger.trim(), output_name: name, display_name: displayName.trim(), stop_comfyui: stopComfy, params }
      if (source.kind === 'upload') {
        const created = await comfy.createTraining({ ...common, training_set_id: source.set.id })
        setMessage(`已开始（${arch === 'anima' ? 'Anima' : 'SDXL'}）：${created.image_count} 张图片。进度见下方训练记录；完成后「${created.display_name || created.output_name}」会自动入库并绑定角色预设。`)
        onStarted?.()
        return
      }
      const jobs = await source.loadJobs(current.signal)
      const { items, discarded, skipped } = trainingItems(jobs, trigger.trim(), source.prefix, source.characterStyle)
      if (!items.length) { setError('没有可训练的图片（都已弃置、失败或过期）。'); return }
      if (items.length > 5000) { setError(`图片太多（${items.length} 张，上限 5000），请减少条目。`); return }
      const created = await comfy.createTraining({ ...common, items })
      setMessage(`已开始（${arch === 'anima' ? 'Anima' : 'SDXL'}）：${items.length} 张图片（弃置 ${discarded} 张${skipped ? `，跳过 ${skipped} 张不可用` : ''}）。进度在 ComfyUI → LoRA 训练里查看；完成后「${created.display_name || created.output_name}」会自动入库。`)
      onStarted?.()
    } catch (exception) {
      if (!current.signal.aborted) setError(exception instanceof ApiFailure ? comfyErrorText(exception) : '提交训练失败，请重试。')
    } finally {
      if (controller.current === current) { controller.current = null; setRunning(false) }
    }
  }

  const fields = arch === 'anima' ? PARAM_FIELDS.filter(([key]) => key !== 'text_encoder_lr') : PARAM_FIELDS
  return <div className="dataset-export training-launcher" role="group" aria-label="发送到 GPU 服务器训练">
    <strong>{source.kind === 'upload' ? `训练「${source.set.name}」（${source.set.image_count} 张）` : '发送到 GPU 服务器训练 LoRA'}</strong>
    <div className="scene-seg" role="group" aria-label="目标底模">
      <button type="button" className={arch === 'anima' ? 'active' : ''} disabled={running} onClick={() => switchArch('anima')}>Anima v1.0（主力）</button>
      <button type="button" className={arch === 'sdxl' ? 'active' : ''} disabled={running} onClick={() => switchArch('sdxl')}>NoobAI-XL / SDXL（旧版）</button>
    </div>
    {source.kind === 'upload'
      ? <p className="prompt-hint">使用 zip 里的描述词，触发词自动加在最前面；Anima 角色训练完成后会自动绑定到同触发词的已有角色预设（不重复新建）。</p>
      : <p className="prompt-hint">使用当前训练集描述词与镜像标记（自动去元数据）。Anima 角色训练完成后会自动绑定到同触发词的角色预设。</p>}
    {servers === null ? <p className="subtle">读取服务器…</p> : !servers.length
      ? <p className="alert">没有已就绪的 GPU 服务器。请先在 ComfyUI → 服务器里连接并初始化。</p>
      : <label className="field"><span>GPU 服务器</span><select value={serverId} disabled={running} onChange={event => setServerId(event.target.value)}>
        {servers.map(server => <option key={server.id} value={server.id}>{server.name} · {server.host}:{server.port} · 上次检测 {server.probed_at ? new Date(server.probed_at * 1000).toLocaleString() : '从未'}</option>)}</select></label>}
    <div className="comfy-row">
      {source.kind === 'upload' && <label className="field"><span>触发词</span><input maxLength={40} value={typedTrigger} disabled={running} placeholder="aoqixxx" spellCheck={false}
        onChange={event => setTypedTrigger(event.target.value)} /></label>}
      <label className="field"><span>类型</span><select value={kind} disabled={running} onChange={event => setKind(event.target.value as 'character' | 'style')}>
        <option value="character">角色 LoRA（完成后自动绑定预设）</option><option value="style">画风 LoRA</option></select></label>
      <label className="field"><span>中文名 / 显示名</span><input maxLength={80} value={displayName} disabled={running} placeholder="例如 黄金" onChange={event => setDisplayName(event.target.value)} /></label>
      <label className="field"><span>输出文件名（不含 .safetensors）</span><input maxLength={61} value={outputName} disabled={running} placeholder={name || `aoqixxx${suffix}`} spellCheck={false} onChange={event => setOutputName(event.target.value)} /></label>
    </div>
    <details><summary>{arch === 'anima'
      ? '训练参数（Anima 默认：12 轮 × 3 重复、dim 32/16、DiT lr 1e-4、sigmoid、batch 4、1024）'
      : '训练参数（SDXL 默认：12 轮、dim 48/24、UNet 1e-4、TE 5e-5、batch 4、1024）'}</summary>
      <div className="comfy-row training-params">{fields.map(([key, label, min, max, step]) =>
        <label key={key} className="field"><span>{label}</span><input type="number" min={min} max={max} step={step} value={params[key]} disabled={running}
          onChange={event => { const value = Number(event.target.value); if (event.target.value !== '' && Number.isFinite(value)) setParams(current => ({ ...current, [key]: value })) }} /></label>)}</div>
      <button className="text-action" type="button" disabled={running} onClick={() => setParams(arch === 'anima' ? DEFAULT_ANIMA_TRAINING_PARAMS : DEFAULT_TRAINING_PARAMS)}>恢复默认</button>
    </details>
    <label className="history-select"><input type="checkbox" checked={stopComfy} disabled={running} onChange={event => setStopComfy(event.target.checked)} /> 训练前停止这台服务器上的 ComfyUI（推荐：显存不够同时跑两者）。</label>
    {message && <p className="experiment-note" role="status">{message}</p>}
    {(error || (problem && !message)) && <p className="alert" role="alert">{error || problem}</p>}
    <div className="experiment-config-actions">
      <button className="primary" type="button" disabled={running || !!problem || !!message} onClick={() => void start()}><Cpu size={14} aria-hidden="true" /> 开始训练</button>
      <button className="text-action" type="button" disabled={running} onClick={onClose}><X size={14} aria-hidden="true" /> 收起</button>
    </div>
  </div>
}
