import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { observer } from 'mobx-react-lite'
import { Download, Play, Plus, RefreshCw, Server, Square, Trash2, Upload, X } from 'lucide-react'
import {
  MODEL_FOLDERS, comfyErrorText, failureText,
  type ComfyBinding, type ComfyBoundValue, type ComfyCustomNode, type ComfyImage, type ComfyModelFile, type ComfyProfile,
  type ComfyProfileDefinition, type ComfyRunDetail, type ComfyServer, type ComfyServerInput,
  type ComfyTemplate, type ComfyWorkflow, type BindingValue,
} from './comfy-api'
import type { ComfyStore, ComfyTab } from './comfy-store'
import { ActiveRuns, ProvisionJobView, RUN_STATUS, RunLine, time } from './ComfyShared'
import { SceneTab } from './SceneBuilder'
import { normalizeDraft } from './scene-geometry'
import { SkeletonPreview } from './SkeletonEditor'

const TABS: [ComfyTab, string][] = [['scene', '场景'], ['compose', '模板作图'], ['gallery', '图库'], ['servers', '服务器'], ['workflows', '工作流'], ['profiles', '环境配置']]
const ITEM_STATUS: Record<string, string> = { submitting: '提交中', running: '执行中', succeeded: '成功', failed: '失败', outcome_unknown: '结果未知', stopped: '已停止' }
const gib = (bytes: number | null) => bytes === null ? '—' : `${(bytes / 1024 ** 3).toFixed(1)} GiB`
const IMPORT_COMMAND = 'sudo /srv/novelai/current/apps/api/.venv/bin/novelai-admin comfy-import-key /home/ubuntu/.ssh/gpushare_ed25519 --name gpushare --state-dir /var/lib/novelai'

const ComfyImg = observer(({ store, path, alt, className }: { store: ComfyStore; path: string; alt: string; className?: string }) => {
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    setUrl(null); setFailed(false)
    store.imageUrl(path, controller.signal).then(setUrl, () => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [store, path])
  if (failed) return <div className={`comfy-img-missing ${className ?? ''}`}>无预览</div>
  return url ? <img className={className} src={url} alt={alt} /> : <div className={`comfy-img-loading ${className ?? ''}`} aria-label="加载中" />
})

export const ComfyWorkspace = observer(({ store }: { store: ComfyStore }) => {
  const dialogRef = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const dialog = dialogRef.current; dialog?.showModal()
    return () => { dialog?.close(); if (opener?.isConnected) opener.focus({ preventScroll: true }) }
  }, [])
  return createPortal(<dialog ref={dialogRef} className="snapshot-dialog workflow-dialog comfy-dialog" aria-labelledby="comfy-heading"
    onCancel={event => { if (event.target === event.currentTarget) { event.preventDefault(); store.close() } }}
    onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }}>
    <div className="snapshot-dialog-content">
      <header className="snapshot-dialog-header"><h2 id="comfy-heading"><Server size={17} aria-hidden="true" /> ComfyUI 远程作图</h2>
        <div className="comfy-header-actions"><button className="icon-button" type="button" aria-label="刷新" disabled={store.loading} onClick={() => void store.refreshAll()}><RefreshCw size={16} aria-hidden="true" /></button>
          <button className="icon-button" type="button" aria-label="关闭 ComfyUI 页面" onClick={store.close}><X size={18} aria-hidden="true" /></button></div></header>
      <nav className="workflow-steps comfy-tabs" aria-label="ComfyUI 页面">{TABS.map(([tab, label]) => <button key={tab} type="button" className={store.tab === tab ? 'active' : ''}
        aria-current={store.tab === tab ? 'page' : undefined} onClick={() => store.setTab(tab)}>{label}{tab === 'gallery' && store.activeRuns.length ? ` (${store.activeRuns.length})` : ''}</button>)}</nav>
      <div className="comfy-body">
        {store.error && <p className="alert" role="alert">{store.error}</p>}
        {store.notice && <p className="comfy-notice" role="status">{store.notice}</p>}
        {store.loading && <p className="subtle" role="status">正在读取…</p>}
        {store.tab === 'scene' ? <SceneTab store={store} /> : store.tab === 'compose' ? <ComposeTab store={store} /> : store.tab === 'gallery' ? <GalleryTab store={store} />
          : store.tab === 'servers' ? <ServersTab store={store} /> : store.tab === 'workflows' ? <WorkflowsTab store={store} /> : <ProfilesTab store={store} />}
      </div>
    </div>
  </dialog>, document.body)
})

// Compose ------------------------------------------------------------------------------
function BindingField({ binding, value, onChange }: { binding: ComfyBoundValue; value: BindingValue; onChange: (value: BindingValue) => void }) {
  const id = `comfy-binding-${binding.key}`
  if (binding.kind === 'text') return <label className="field comfy-text-field" htmlFor={id}><span>{binding.label}</span>
    <textarea id={id} rows={binding.role === 'positive' ? 6 : 3} value={String(value)} maxLength={20000} onChange={event => onChange(event.target.value)} /></label>
  if (binding.kind === 'bool') return <label className="check-field" htmlFor={id}><input id={id} type="checkbox" checked={Boolean(value)} onChange={event => onChange(event.target.checked)} /><span>{binding.label}</span></label>
  if (binding.kind === 'string') return <label className="field" htmlFor={id}><span>{binding.label}</span><input id={id} value={String(value)} maxLength={20000} onChange={event => onChange(event.target.value)} /></label>
  return <label className="field" htmlFor={id}><span>{binding.label}</span><input id={id} type="number" step={binding.kind === 'int' ? 1 : 'any'} value={String(value)}
    onChange={event => { const number = Number(event.target.value); if (event.target.value !== '' && Number.isFinite(number)) onChange(binding.kind === 'int' ? Math.trunc(number) : number) }} /></label>
}

const ComposeTab = observer(({ store }: { store: ComfyStore }) => {
  const template = store.template
  const server = store.servers.find(item => item.id === store.serverId)
  if (!store.readyServers.length || !store.templates.length) return <div className="workflow-empty">
    <p>开始前需要：{!store.readyServers.length && <button className="text-action" type="button" onClick={() => store.setTab('servers')}>添加并信任一台服务器</button>}
      {!store.templates.length && <button className="text-action" type="button" onClick={() => store.setTab('workflows')}>上传一个 API 格式工作流</button>}</p></div>
  const seed = template?.bindings.find(binding => binding.role === 'seed')
  const ordered = template ? [...template.bindings].sort((a, b) => Number(b.kind === 'text') - Number(a.kind === 'text')) : []
  return <form className="comfy-compose" onSubmit={event => { event.preventDefault(); void store.submit() }}>
    <div className="comfy-row">
      <label className="field"><span>服务器</span><select value={store.serverId} onChange={event => store.setServer(event.target.value)}>
        <option value="">选择服务器</option>{store.readyServers.map(item => <option key={item.id} value={item.id}>{item.name}{item.probe?.comfyui_ready ? ' · 就绪' : ''}</option>)}</select></label>
      <label className="field"><span>工作流</span><select value={store.templateId} onChange={event => void store.selectTemplate(event.target.value)}>
        <option value="">选择工作流</option>{store.templates.map(item => <option key={item.id} value={item.id}>{item.name} · v{item.current_revision}</option>)}</select></label>
    </div>
    {server && !server.probe?.comfyui_ready && <p className="subtle">这台服务器上次检测时 ComfyUI 未就绪；提交后会排队，直到可以连接。可在「服务器」页初始化或启动。</p>}
    {template && <>
      {template.warnings.map(warning => <p key={warning} className="subtle">⚠ {warning}</p>)}
      <p className="subtle">LoRA 触发词直接写在对应提示词的开头（如 aoqibailong、aoqiheilong、aoqistyle）；多人工作流里每个角色区域各有一个提示词框。</p>
      <div className="comfy-bindings">{ordered.filter(binding => binding.role !== 'seed').map(binding =>
        <BindingField key={binding.key} binding={binding} value={store.values[binding.key] ?? binding.default} onChange={value => store.setValue(binding.key, value)} />)}</div>
      <div className="comfy-row">
        {seed && <label className="field"><span>种子方式</span><select value={store.seedMode} onChange={event => store.setSeedMode(event.target.value as typeof store.seedMode)}>
          <option value="random">每张随机</option><option value="increment">从基准递增</option><option value="fixed">固定</option></select></label>}
        {seed && store.seedMode !== 'random' && <BindingField binding={seed} value={store.values[seed.key] ?? seed.default} onChange={value => store.setValue(seed.key, value)} />}
        <label className="field"><span>张数（排队次数）</span><input type="number" min={1} max={500} value={store.count} onChange={event => store.setCount(Number(event.target.value))} /></label>
      </div>
      <div className="comfy-actions">
        <button className="secondary" type="button" disabled={store.acting || !store.serverId} onClick={() => void store.checkRequirements()}>检查服务器环境</button>
        <button className="text-action" type="button" onClick={store.resetValues}>恢复工作流默认值</button>
        <button className="primary" type="submit" disabled={store.acting || !store.serverId || !store.templateId}><Play size={15} aria-hidden="true" /> 开始作图</button>
      </div>
      {store.check && (store.check.ready ? <p className="comfy-notice">✓ 服务器已具备所需节点与模型。</p>
        : <p className="alert">缺少：{[...store.check.missing_nodes, ...store.check.missing_models].join('，')}。请在「环境配置」添加后到「服务器」页重新初始化。</p>)}
    </>}
    <ActiveRuns store={store} />
  </form>
})

// Gallery ------------------------------------------------------------------------------
const GalleryTab = observer(({ store }: { store: ComfyStore }) => {
  const [viewing, setViewing] = useState<ComfyImage | null>(null)
  const run = store.selectedRun
  return <div className="workflow-layout comfy-gallery">
    <aside className="workflow-sidebar" aria-label="作图记录">
      {store.runs.map(item => <button key={item.id} type="button" className={item.id === run?.id ? 'workflow-list-item selected' : 'workflow-list-item'} onClick={() => store.selectRun(item.id)}>
        {item.cover_image_id ? <ComfyImg store={store} className="comfy-cover" alt="" path={`/api/comfy/images/${item.cover_image_id}/thumbnail`} /> : <div className="comfy-cover comfy-img-missing">—</div>}
        <strong>{item.source_kind === 'scene' ? '场景 · ' : ''}{item.template_name}</strong><span>{RUN_STATUS[item.status]} · {item.image_count} 张 · {time(item.created_at)}</span></button>)}
      {!store.runs.length && <p className="subtle">还没有作图记录。</p>}
      {store.runsNext !== null && <button className="text-action" type="button" onClick={() => void store.loadRuns(store.runsNext ?? 0)}>加载更多</button>}
    </aside>
    <div className="workflow-main">{run ? <RunDetailView store={store} run={run} onView={setViewing} /> : <p className="subtle">选择左侧一条记录查看图片。</p>}</div>
    {viewing && run && <ImageViewer store={store} run={run} image={viewing} onClose={() => setViewing(null)} />}
  </div>
})

const ROLE_LABEL = { final: '终图', first_pass: '第一遍' } as const
/** Images of one item: first pass before final so each pair reads left to right. */
const orderedImages = (images: ComfyImage[]) => [...images].sort((a, b) => Number(a.role !== 'first_pass') - Number(b.role !== 'first_pass') || a.index - b.index)

const RunDetailView = observer(({ store, run, onView }: { store: ComfyStore; run: ComfyRunDetail; onView: (image: ComfyImage) => void }) => {
  const prompt = run.bindings.find(binding => binding.role === 'positive')
  const isScene = run.source_kind === 'scene'
  const paired = (run.items ?? []).some(item => item.images.some(image => image.role === 'first_pass'))
  return <div className="comfy-run-detail">
    <RunLine store={store} run={run} />
    <p className="subtle">{run.server_name} · {isScene ? '场景' : `${run.template_name} v${run.revision ?? '—'}`} · {time(run.created_at)} · 种子：{({ random: '随机', increment: '递增', fixed: '固定' })[run.seed_mode]}{run.base_seed ? `（基准 ${run.base_seed}）` : ''}</p>
    {run.error_code && <p className="alert">{failureText(run.error_code)}{run.error_message ? `：${run.error_message}` : ''}</p>}
    {isScene && run.scene ? <SceneSummary store={store} scene={run.scene} /> : prompt && <p className="comfy-prompt">{String(run.values[prompt.key] ?? '')}</p>}
    <div className="comfy-actions">
      {isScene ? <button className="secondary" type="button" disabled={!run.scene} onClick={() => store.openSceneRun(run)}>在编辑器中打开</button>
        : <button className="secondary" type="button" onClick={() => store.reuse(run)}>用这些参数再作图</button>}
      {run.status === 'running' && <button className="secondary" type="button" disabled={store.acting} onClick={() => void store.stopRun(run.id)}><Square size={14} aria-hidden="true" /> 停止</button>}
      {(run.status !== 'running' && run.status !== 'stopping') && <button className="text-action danger" type="button" disabled={store.acting}
        onClick={() => { if (window.confirm('删除这条记录及其全部图片？此操作不可恢复。')) void store.deleteRun(run.id) }}><Trash2 size={14} aria-hidden="true" /> 删除记录</button>}
    </div>
    {paired && <p className="subtle">每张的「第一遍」（未重绘）与「终图」并排显示。</p>}
    <div className="comfy-grid">{(run.items ?? []).map(item => item.images.length ? orderedImages(item.images).map(image =>
      <button key={image.id} type="button" className={`comfy-tile${image.role === 'first_pass' ? ' comfy-tile-first' : ''}`} onClick={() => onView(image)} title={`第 ${item.ordinal} 张 · 种子 ${item.seed ?? '—'}`}>
        <ComfyImg store={store} path={image.thumbnail_url} alt={`第 ${item.ordinal} 张${paired ? ` ${ROLE_LABEL[image.role ?? 'final']}` : ''}`} />
        <span>#{item.ordinal}{image.index && !paired ? `-${image.index + 1}` : ''}{paired ? ` · ${ROLE_LABEL[image.role ?? 'final']}` : ''}</span></button>)
      : <div key={item.ordinal} className="comfy-tile comfy-tile-empty"><span>#{item.ordinal} {ITEM_STATUS[item.status]}</span>
        {item.error_code && <small>{failureText(item.error_code)}{item.error_message ? `：${item.error_message}` : ''}</small>}</div>)}</div>
  </div>
})

/** Frozen scene of a scene run: skeleton thumbnail, size, figures and their characters. */
const SceneSummary = observer(({ store, scene }: { store: ComfyStore; scene: Record<string, unknown> }) => {
  const draft = normalizeDraft(scene)
  const repaint = { t4: `T4 ×${draft.repaint.scale} · ${draft.repaint.passes.join(' / ')}`, regional: `区域重绘 ×${draft.repaint.scale}`, off: '不修复' }[draft.repaint.mode]
  return <div className="scene-summary">
    <SkeletonPreview className="scene-summary-thumb" scene={draft} />
    <div>
      <p className="subtle">{draft.canvas.w}×{draft.canvas.h} · {draft.figures.length} 人 · {repaint}{draft.style.lora ? ` · 画风 ${draft.style.lora} ${draft.style.strength}` : ''}</p>
      {draft.base_prompt && <p className="comfy-prompt">{draft.base_prompt}</p>}
      {draft.figures.map((figure, index) => <p key={figure.id} className="comfy-prompt"><strong>人物 {index + 1}{figure.character_preset ? ` · ${store.scene.character(figure.character_preset)?.name ?? '角色预设'}` : ''}：</strong>{figure.prompt}</p>)}
    </div>
  </div>
})

const ImageViewer = observer(({ store, run, image, onClose }: { store: ComfyStore; run: ComfyRunDetail; image: ComfyImage; onClose: () => void }) => {
  const item = run.items.find(entry => entry.ordinal === image.ordinal)
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => { let live = true; store.imageUrl(image.url).then(value => { if (live) setUrl(value) }, () => {}); return () => { live = false } }, [store, image.url])
  const extension = image.content_type === 'image/jpeg' ? 'jpg' : image.content_type.split('/')[1]
  return <div className="comfy-viewer" role="dialog" aria-label="查看图片" onKeyDown={event => { if (event.key === 'Escape') { event.stopPropagation(); onClose() } }}>
    <div className="comfy-viewer-bar"><span>#{image.ordinal}{image.role === 'first_pass' ? ' · 第一遍' : ''} · {image.width}×{image.height} · 种子 {item?.seed ?? '—'}</span>
      {url && <a className="text-action" href={url} download={`comfy-${run.id.slice(0, 8)}-${image.ordinal}-${image.index}.${extension}`}><Download size={14} aria-hidden="true" /> 下载原图</a>}
      <button className="text-action danger" type="button" onClick={() => { if (window.confirm('删除这张图片？')) { void store.deleteImage(run.id, image.id); onClose() } }}><Trash2 size={14} aria-hidden="true" /> 删除</button>
      <button className="icon-button" type="button" aria-label="关闭" autoFocus onClick={onClose}><X size={18} aria-hidden="true" /></button></div>
    <div className="comfy-viewer-image" onClick={onClose}>{url ? <img src={url} alt={`第 ${image.ordinal} 张`} onClick={event => event.stopPropagation()} /> : <p className="subtle">加载中…</p>}</div>
  </div>
})

// Servers ------------------------------------------------------------------------------
const EMPTY_SERVER: ComfyServerInput = { name: '', host: '', port: 22, username: 'root', key_id: '', install_dir: null, comfy_port: 8188 }

const ServersTab = observer(({ store }: { store: ComfyStore }) => {
  const [editing, setEditing] = useState<{ id?: string; input: ComfyServerInput } | null>(null)
  return <div className="comfy-servers">
    {!store.keys.length && <div className="alert"><p>还没有导入 SSH 密钥。请在本服务器上执行一次（API 读不到你的 home 目录）：</p><code className="comfy-code">{IMPORT_COMMAND}</code></div>}
    <div className="comfy-actions"><button className="secondary" type="button" disabled={!store.keys.length} onClick={() => setEditing({ input: { ...EMPTY_SERVER, key_id: store.keys[0]?.id ?? '' } })}><Plus size={14} aria-hidden="true" /> 添加服务器</button></div>
    {editing && <ServerForm store={store} initial={editing.input} id={editing.id} onDone={() => setEditing(null)} />}
    {store.servers.map(server => <ServerCard key={server.id} store={store} server={server}
      onEdit={() => setEditing({ id: server.id, input: { name: server.name, host: server.host, port: server.port, username: server.username, key_id: server.key_id, install_dir: server.install_dir, comfy_port: server.comfy_port } })} />)}
    {!store.servers.length && <p className="subtle">租到 GPU 服务器后，把本机公钥加入其 authorized_keys，再在这里添加。</p>}
  </div>
})

const ServerForm = observer(({ store, initial, id, onDone }: { store: ComfyStore; initial: ComfyServerInput; id?: string; onDone: () => void }) => {
  const [input, setInput] = useState(initial)
  const set = <K extends keyof ComfyServerInput>(key: K, value: ComfyServerInput[K]) => setInput(current => ({ ...current, [key]: value }))
  return <form className="comfy-card" onSubmit={event => { event.preventDefault(); void store.saveServer(input, id).then(ok => { if (ok) onDone() }) }}>
    <div className="comfy-row">
      <label className="field"><span>名称</span><input required maxLength={80} value={input.name} placeholder="5090-a" onChange={event => set('name', event.target.value)} /></label>
      <label className="field"><span>主机</span><input required value={input.host} placeholder="i-2.gpushare.com" onChange={event => set('host', event.target.value.trim())} /></label>
      <label className="field"><span>SSH 端口</span><input type="number" min={1} max={65535} value={input.port} onChange={event => set('port', Number(event.target.value))} /></label>
      <label className="field"><span>用户</span><input value={input.username} onChange={event => set('username', event.target.value.trim())} /></label>
    </div>
    <div className="comfy-row">
      <label className="field"><span>SSH 密钥</span><select value={input.key_id} onChange={event => set('key_id', event.target.value)}>{store.keys.map(key => <option key={key.id} value={key.id}>{key.name} · {key.fingerprint.slice(0, 20)}…</option>)}</select></label>
      <label className="field"><span>安装目录（留空自动：/hy-tmp/comfyui-nai 或 ~/comfyui-nai）</span><input value={input.install_dir ?? ''} placeholder="自动" onChange={event => set('install_dir', event.target.value.trim() || null)} /></label>
      <label className="field"><span>远端 ComfyUI 端口</span><input type="number" min={1} max={65535} value={input.comfy_port} onChange={event => set('comfy_port', Number(event.target.value))} /></label>
    </div>
    <div className="comfy-actions"><button className="primary" type="submit" disabled={store.acting}>{id ? '保存' : '添加并扫描主机密钥'}</button><button className="text-action" type="button" onClick={onDone}>取消</button></div>
    {id && <p className="subtle">修改主机或端口会清除已信任的主机密钥，需要重新确认。</p>}
  </form>
})

const ServerCard = observer(({ store, server, onEdit }: { store: ComfyStore; server: ComfyServer; onEdit: () => void }) => {
  const [profileId, setProfileId] = useState('')
  const job = store.provisionJobs[server.id]
  const running = job?.status === 'running'
  const probe = server.probe
  const selectedProfile = profileId || store.profiles[0]?.id || ''
  return <section className="comfy-card" aria-label={server.name}>
    <div className="comfy-card-head"><strong>{server.name}</strong><span className="subtle">{server.username}@{server.host}:{server.port} · 密钥 {server.key_name ?? '（缺失）'}</span>
      <span className={`comfy-badge ${probe?.comfyui_ready ? 'ok' : ''}`}>{server.status !== 'ready' ? '待确认主机密钥' : probe?.comfyui_ready ? 'ComfyUI 就绪' : probe?.comfyui_installed ? 'ComfyUI 未运行' : probe ? '未安装 ComfyUI' : '未检测'}</span></div>
    {server.pending_host_key_fingerprint && <div className="comfy-hostkey">
      <p>{server.host_key_fingerprint ? '扫描到的新主机密钥（与已信任的不同）：' : '首次连接，请核对主机密钥指纹：'}<code>{server.pending_host_key_fingerprint}</code></p>
      <button className="secondary" type="button" disabled={store.acting} onClick={() => void store.trustHostKey(server.id, server.pending_host_key_fingerprint!)}>信任此主机密钥</button></div>}
    {server.status === 'host_key_unknown' && <p className="subtle">尚未获取主机密钥（服务器可能未开机）。</p>}
    {probe && <dl className="comfy-probe">
      <div><dt>GPU</dt><dd>{probe.gpu_name ? `${probe.gpu_name} · ${Math.round((probe.gpu_memory_mib ?? 0) / 1024)} GB` : '未检测到'}</dd></div>
      <div><dt>CUDA / 驱动</dt><dd>{probe.cuda_version ?? '—'} / {probe.driver_version ?? '—'}</dd></div>
      <div><dt>Python</dt><dd>{probe.python_version ?? '—'}{probe.git_available ? ' · git' : ' · 无 git'}</dd></div>
      <div><dt>空闲磁盘</dt><dd>{gib(probe.disk_free_bytes)}</dd></div>
      <div><dt>安装目录</dt><dd>{probe.install_dir}</dd></div>
      <div><dt>检测时间</dt><dd>{time(server.probed_at)}</dd></div></dl>}
    <div className="comfy-actions">
      <button className="text-action" type="button" disabled={store.acting} onClick={() => void store.scanHostKey(server.id)}>重新扫描主机密钥</button>
      <button className="secondary" type="button" disabled={store.acting || server.status !== 'ready'} onClick={() => void store.probe(server.id)}>检测环境</button>
      <button className="text-action" type="button" onClick={onEdit}>编辑</button>
      <button className="text-action danger" type="button" disabled={store.acting || running} onClick={() => { if (window.confirm(`删除服务器「${server.name}」？已下载的图片会保留。`)) void store.deleteServer(server.id) }}>删除</button>
    </div>
    {server.status === 'ready' && <div className="comfy-provision">
      <label className="field"><span>环境配置</span><select value={selectedProfile} onChange={event => setProfileId(event.target.value)}>
        {!store.profiles.length && <option value="">先在「环境配置」创建</option>}{store.profiles.map(profile => <option key={profile.id} value={profile.id}>{profile.name}</option>)}</select></label>
      <button className="primary" type="button" disabled={store.acting || running || !selectedProfile} onClick={() => void store.provision(server.id, 'full', selectedProfile)}>初始化（安装缺失项并启动）</button>
      <button className="secondary" type="button" disabled={store.acting || running} onClick={() => void store.provision(server.id, 'start', null)}>仅启动 ComfyUI</button>
      <button className="text-action" type="button" disabled={store.acting || running || !probe?.comfyui_running} onClick={() => void store.stopComfy(server.id)}>停止 ComfyUI</button>
    </div>}
    {job && <ProvisionJobView store={store} serverId={server.id} job={job} />}
  </section>
})

// Workflows ----------------------------------------------------------------------------
function literalInputs(workflow: ComfyWorkflow): { node_id: string; input: string; label: string; kind: ComfyBinding['kind'] }[] {
  const options = []
  for (const [nodeId, node] of Object.entries(workflow)) {
    for (const [input, value] of Object.entries(node.inputs)) {
      const kind = typeof value === 'boolean' ? 'bool' : typeof value === 'number' ? (Number.isInteger(value) ? 'int' : 'float')
        : typeof value === 'string' ? (input === 'text' ? 'text' : 'string') : null
      if (kind) options.push({ node_id: nodeId, input, kind: kind as ComfyBinding['kind'], label: `#${nodeId} ${node._meta?.title ?? node.class_type} · ${input}` })
    }
  }
  return options
}

const WorkflowsTab = observer(({ store }: { store: ComfyStore }) => {
  const [selected, setSelected] = useState<string>('')
  const [uploading, setUploading] = useState(false)
  return <div className="workflow-layout">
    <aside className="workflow-sidebar" aria-label="工作流">
      <button className="secondary" type="button" onClick={() => { setUploading(true); setSelected('') }}><Upload size={14} aria-hidden="true" /> 上传工作流</button>
      {store.templates.map(item => <button key={item.id} type="button" className={item.id === selected ? 'workflow-list-item selected' : 'workflow-list-item'} onClick={() => { setSelected(item.id); setUploading(false) }}>
        <strong>{item.name}</strong><span>v{item.current_revision} · {item.binding_count} 个可调参数</span></button>)}
    </aside>
    <div className="workflow-main">{uploading ? <UploadWorkflow store={store} onDone={id => { setUploading(false); setSelected(id) }} />
      : selected ? <TemplateEditor key={selected} store={store} id={selected} onDeleted={() => setSelected('')} />
        : <div className="workflow-empty"><p>在 ComfyUI 中搭好工作流后，用菜单「导出 (API)」(Export API) 保存 JSON，再上传到这里。工作流保存在本服务器，作图时直接提交给远端，无需复制到 GPU 服务器。</p></div>}</div>
  </div>
})

function BindingEditor({ workflow, bindings, onChange }: { workflow: ComfyWorkflow; bindings: ComfyBinding[]; onChange: (bindings: ComfyBinding[]) => void }) {
  const options = literalInputs(workflow).filter(option => !bindings.some(binding => binding.node_id === option.node_id && binding.input === option.input))
  const [adding, setAdding] = useState('')
  const update = (index: number, patch: Partial<ComfyBinding>) => onChange(bindings.map((binding, i) => i === index ? { ...binding, ...patch } : binding))
  return <div className="comfy-binding-editor">
    <table><thead><tr><th>显示名称</th><th>节点输入</th><th>类型</th><th /></tr></thead><tbody>
      {bindings.map((binding, index) => <tr key={`${binding.node_id}:${binding.input}`}>
        <td><input value={binding.label} maxLength={80} aria-label="显示名称" onChange={event => update(index, { label: event.target.value })} /></td>
        <td>#{binding.node_id} {workflow[binding.node_id]?.class_type} · {binding.input}</td><td>{binding.role !== 'other' ? binding.role : binding.kind}</td>
        <td><button className="icon-button" type="button" aria-label="移除参数" onClick={() => onChange(bindings.filter((_, i) => i !== index))}><X size={14} aria-hidden="true" /></button></td></tr>)}
    </tbody></table>
    <div className="comfy-row"><select value={adding} aria-label="添加可调参数" onChange={event => setAdding(event.target.value)}><option value="">添加可调参数…</option>
      {options.map(option => <option key={`${option.node_id}:${option.input}`} value={`${option.node_id}\u0000${option.input}`}>{option.label}</option>)}</select>
      <button className="secondary" type="button" disabled={!adding} onClick={() => {
        const option = options.find(item => `${item.node_id}\u0000${item.input}` === adding)
        if (!option) return
        let key = option.input.toLowerCase().replace(/[^a-z0-9_]/g, '_').replace(/^[^a-z]+/, '') || 'param'
        while (bindings.some(binding => binding.key === key)) key = `${key}_${option.node_id}`.slice(0, 40).replace(/[^a-z0-9_]/g, '_')
        onChange([...bindings, { key, label: option.input, role: 'other', kind: option.kind, node_id: option.node_id, input: option.input }]); setAdding('')
      }}>添加</button></div>
  </div>
}

const strip = (bindings: ComfyBoundValue[]): ComfyBinding[] => bindings.map(({ key, label, role, kind, node_id, input }) => ({ key, label, role, kind, node_id, input }))

const UploadWorkflow = observer(({ store, onDone }: { store: ComfyStore; onDone: (id: string) => void }) => {
  const [name, setName] = useState('')
  const [workflow, setWorkflow] = useState<ComfyWorkflow | null>(null)
  const [bindings, setBindings] = useState<ComfyBinding[]>([])
  const [warnings, setWarnings] = useState<string[]>([])
  const [parseError, setParseError] = useState('')
  async function load(text: string, fileName?: string) {
    setParseError(''); setWorkflow(null)
    let parsed: unknown
    try { parsed = JSON.parse(text) } catch { setParseError('不是有效的 JSON 文件。'); return }
    const analysis = await store.api.analyze(parsed).catch(error => { setParseError(comfyErrorText(error)); return null })
    if (!analysis) return
    setWorkflow(parsed as ComfyWorkflow); setBindings(strip(analysis.bindings)); setWarnings(analysis.warnings)
    if (!name && fileName) setName(fileName.replace(/\.json$/i, '').slice(0, 80))
  }
  return <div className="comfy-upload">
    <label className="field"><span>选择导出 (API) 的 JSON 文件</span><input type="file" accept=".json,application/json" onChange={event => {
      const file = event.target.files?.[0]; if (file) void file.text().then(text => load(text, file.name)) }} /></label>
    {parseError && <p className="alert">{parseError}</p>}
    {workflow && <>
      <label className="field"><span>名称</span><input value={name} maxLength={80} onChange={event => setName(event.target.value)} /></label>
      {warnings.map(warning => <p key={warning} className="subtle">⚠ {warning}</p>)}
      <p className="subtle">已自动识别以下可在网页上修改的参数，可增删或改名：</p>
      <BindingEditor workflow={workflow} bindings={bindings} onChange={setBindings} />
      <div className="comfy-actions"><button className="primary" type="button" disabled={store.acting || !name.trim()} onClick={() => void store.createTemplate(name.trim(), workflow, bindings).then(template => { if (template) onDone(template.id) })}>保存工作流</button></div>
    </>}
  </div>
})

const TemplateEditor = observer(({ store, id, onDeleted }: { store: ComfyStore; id: string; onDeleted: () => void }) => {
  const [template, setTemplate] = useState<ComfyTemplate | null>(null)
  const [name, setName] = useState('')
  const [bindings, setBindings] = useState<ComfyBinding[]>([])
  useEffect(() => { let live = true; void store.api.template(id).then(value => { if (live) { setTemplate(value); setName(value.name); setBindings(strip(value.bindings)) } }); return () => { live = false } }, [store, id])
  if (!template) return <p className="subtle">正在读取…</p>
  return <div className="comfy-upload">
    <label className="field"><span>名称</span><input value={name} maxLength={80} onChange={event => setName(event.target.value)} /></label>
    <p className="subtle">版本 v{template.current_revision} · {Object.keys(template.workflow).length} 个节点 · 输出节点 {template.output_nodes.join(', ') || '无'}。修改参数会保存为新版本，已完成的作图记录保留各自使用的版本。</p>
    <BindingEditor workflow={template.workflow} bindings={bindings} onChange={setBindings} />
    <label className="field"><span>替换为新导出的工作流 JSON（会重新识别参数，生成新版本）</span><input type="file" accept=".json,application/json" onChange={event => {
      const file = event.target.files?.[0]; if (!file) return
      void file.text().then(text => {
        let workflow: unknown
        try { workflow = JSON.parse(text) } catch { window.alert('不是有效的 JSON 文件。'); return }
        void store.updateTemplate(id, name.trim(), null, workflow).then(value => { if (value) { setTemplate(value); setBindings(strip(value.bindings)) } })
      })
    }} /></label>
    <div className="comfy-actions">
      <button className="primary" type="button" disabled={store.acting || !name.trim()} onClick={() => void store.updateTemplate(id, name.trim(), bindings).then(value => { if (value) setTemplate(value) })}>保存</button>
      <button className="text-action danger" type="button" disabled={store.acting} onClick={() => { if (window.confirm('删除这个工作流？已完成的作图记录和图片会保留。')) void store.deleteTemplate(id).then(onDeleted) }}><Trash2 size={14} aria-hidden="true" /> 删除</button>
    </div>
  </div>
})

// Profiles -----------------------------------------------------------------------------
const emptyModel = (): ComfyModelFile => ({ folder: 'loras', file_name: '', source: '', sha256: null, size: null })
const emptyNode = (): ComfyCustomNode => ({ name: '', git_url: '', ref: null })

const LORA_IMPORT = 'sudo /srv/novelai/current/apps/api/.venv/bin/novelai-admin comfy-import-lora <文件.safetensors> --state-dir /var/lib/novelai'

const LoraLibrary = observer(({ store }: { store: ComfyStore }) => <section className="comfy-card" aria-label="本机 LoRA 库">
  <div className="comfy-card-head"><strong>本机 LoRA 库</strong><span className="subtle">{store.loras.length} 个 · 保存在本服务器，初始化新 GPU 服务器时自动上传并校验</span></div>
  {store.loras.length ? <table className="comfy-table"><thead><tr><th>文件名（ComfyUI 中的 lora_name）</th><th>大小</th><th>SHA-256</th><th /></tr></thead><tbody>
    {store.loras.map(item => <tr key={item.sha256}><td>{item.file_name}</td><td>{(item.bytes / 1024 ** 2).toFixed(0)} MiB</td><td><code>{item.sha256.slice(0, 16)}…</code></td>
      <td><button className="text-action danger" type="button" disabled={store.acting} onClick={() => { if (window.confirm(`从本机库删除 ${item.file_name}？已上传到 GPU 服务器的副本不受影响。`)) void store.deleteLora(item.sha256) }}>删除</button></td></tr>)}
  </tbody></table> : <p className="subtle">库为空。训练完成的 LoRA 会自动入库；其他文件可用：</p>}
  <code className="comfy-code">{LORA_IMPORT}</code>
</section>)

const ProfilesTab = observer(({ store }: { store: ComfyStore }) => {
  const [selected, setSelected] = useState<string>('')
  const profile = store.profiles.find(item => item.id === selected)
  return <div className="workflow-layout">
    <aside className="workflow-sidebar" aria-label="环境配置">
      <strong>从预设创建</strong>
      {store.presets.map(preset => <button key={preset.key} className="workflow-list-item" type="button" title={preset.description} disabled={store.acting}
        onClick={() => void store.saveProfile(uniqueName(store.profiles, preset.name), preset.definition).then(created => { if (created) setSelected(created.id) })}>
        <strong>{preset.name}</strong><span>{preset.description}</span></button>)}
      <strong>已保存</strong>
      {store.profiles.map(item => <button key={item.id} type="button" className={item.id === selected ? 'workflow-list-item selected' : 'workflow-list-item'} onClick={() => setSelected(item.id)}>
        <strong>{item.name}</strong><span>{item.definition.models.length} 个模型 · {item.definition.custom_nodes.length} 个节点</span></button>)}
    </aside>
    <div className="workflow-main"><LoraLibrary store={store} />{profile ? <ProfileEditor key={profile.id + profile.updated_at} store={store} profile={profile} onDeleted={() => setSelected('')} />
      : <div className="workflow-empty"><p>环境配置描述一台新服务器需要准备的东西：ComfyUI、自定义节点、模型和本机 LoRA。大模型由 GPU 服务器自己下载（默认走 hf-mirror）；勾选的本机 LoRA 在初始化时从本服务器上传。</p></div>}</div>
  </div>
})

function uniqueName(profiles: ComfyProfile[], base: string): string {
  let name = base, index = 2
  while (profiles.some(profile => profile.name === name)) name = `${base} (${index++})`
  return name.slice(0, 80)
}

const ProfileEditor = observer(({ store, profile, onDeleted }: { store: ComfyStore; profile: ComfyProfile; onDeleted: () => void }) => {
  const [name, setName] = useState(profile.name)
  const [definition, setDefinition] = useState<ComfyProfileDefinition>(profile.definition)
  const set = <K extends keyof ComfyProfileDefinition>(key: K, value: ComfyProfileDefinition[K]) => setDefinition(current => ({ ...current, [key]: value }))
  const setModel = (index: number, patch: Partial<ComfyModelFile>) => set('models', definition.models.map((model, i) => i === index ? { ...model, ...patch } : model))
  const setNode = (index: number, patch: Partial<ComfyCustomNode>) => set('custom_nodes', definition.custom_nodes.map((node, i) => i === index ? { ...node, ...patch } : node))
  return <form className="comfy-upload" onSubmit={event => { event.preventDefault(); void store.saveProfile(name.trim(), definition, profile.id) }}>
    <label className="field"><span>名称</span><input value={name} maxLength={80} onChange={event => setName(event.target.value)} /></label>
    <div className="comfy-row">
      <label className="field"><span>HuggingFace 地址</span><input value={definition.hf_endpoint} onChange={event => set('hf_endpoint', event.target.value)} /></label>
      <label className="field"><span>pip 镜像（留空＝使用服务器自带配置）</span><input value={definition.pip_index_url ?? ''} onChange={event => set('pip_index_url', event.target.value || null)} /></label>
      <label className="field"><span>PyTorch 源（仅缺少 CUDA 版 torch 时使用）</span><input value={definition.torch_index_url} onChange={event => set('torch_index_url', event.target.value)} /></label>
      <label className="field"><span>GitHub 加速前缀（可空，以 / 结尾）</span><input value={definition.github_proxy ?? ''} placeholder="https://ghproxy.example/" onChange={event => set('github_proxy', event.target.value || null)} /></label>
      <label className="field"><span>ComfyUI 版本（分支/标签，可空=最新）</span><input value={definition.comfyui_ref ?? ''} onChange={event => set('comfyui_ref', event.target.value || null)} /></label>
    </div>
    <h3>模型</h3>
    <p className="subtle">来源写 hf:作者/仓库/文件路径（自动走上面的 HF 地址），或任意 https 直链。填写 SHA-256 和大小可校验并断点续传。</p>
    <table className="comfy-table"><thead><tr><th>目录</th><th>文件名</th><th>来源</th><th>SHA-256</th><th>字节数</th><th /></tr></thead><tbody>
      {definition.models.map((model, index) => <tr key={index}>
        <td><select value={model.folder} aria-label="目录" onChange={event => setModel(index, { folder: event.target.value as ComfyModelFile['folder'] })}>{MODEL_FOLDERS.map(folder => <option key={folder}>{folder}</option>)}</select></td>
        <td><input value={model.file_name} aria-label="文件名" onChange={event => setModel(index, { file_name: event.target.value.trim() })} /></td>
        <td><input value={model.source} aria-label="来源" onChange={event => setModel(index, { source: event.target.value.trim() })} /></td>
        <td><input value={model.sha256 ?? ''} aria-label="SHA-256" onChange={event => setModel(index, { sha256: event.target.value.trim() || null })} /></td>
        <td><input type="number" min={1} value={model.size ?? ''} aria-label="字节数" onChange={event => setModel(index, { size: event.target.value ? Number(event.target.value) : null })} /></td>
        <td><button className="icon-button" type="button" aria-label="移除模型" onClick={() => set('models', definition.models.filter((_, i) => i !== index))}><X size={14} aria-hidden="true" /></button></td></tr>)}
    </tbody></table>
    <button className="text-action" type="button" onClick={() => set('models', [...definition.models, emptyModel()])}><Plus size={14} aria-hidden="true" /> 添加模型</button>
    <h3>本机 LoRA（初始化时上传）</h3>
    {store.loras.length ? <div className="comfy-lora-picks">{store.loras.map(item => <label key={item.sha256} className="check-field">
      <input type="checkbox" checked={(definition.library_loras ?? []).includes(item.sha256)} onChange={event => set('library_loras', event.target.checked
        ? [...(definition.library_loras ?? []), item.sha256] : (definition.library_loras ?? []).filter(sha => sha !== item.sha256))} />
      <span>{item.file_name} · {(item.bytes / 1024 ** 2).toFixed(0)} MiB</span></label>)}</div> : <p className="subtle">本机 LoRA 库为空。</p>}
    {(definition.library_loras ?? []).some(sha => !store.loras.some(item => item.sha256 === sha)) && <p className="alert">有已勾选的 LoRA 已不在本机库中，初始化会失败；请取消勾选。</p>}
    <h3>自定义节点</h3>
    <table className="comfy-table"><thead><tr><th>目录名</th><th>Git 地址</th><th>分支/标签</th><th /></tr></thead><tbody>
      {definition.custom_nodes.map((node, index) => <tr key={index}>
        <td><input value={node.name} aria-label="目录名" onChange={event => setNode(index, { name: event.target.value.trim() })} /></td>
        <td><input value={node.git_url} aria-label="Git 地址" onChange={event => setNode(index, { git_url: event.target.value.trim() })} /></td>
        <td><input value={node.ref ?? ''} aria-label="分支或标签" onChange={event => setNode(index, { ref: event.target.value.trim() || null })} /></td>
        <td><button className="icon-button" type="button" aria-label="移除节点" onClick={() => set('custom_nodes', definition.custom_nodes.filter((_, i) => i !== index))}><X size={14} aria-hidden="true" /></button></td></tr>)}
    </tbody></table>
    <button className="text-action" type="button" onClick={() => set('custom_nodes', [...definition.custom_nodes, emptyNode()])}><Plus size={14} aria-hidden="true" /> 添加节点</button>
    <div className="comfy-actions">
      <button className="primary" type="submit" disabled={store.acting || !name.trim()}>保存</button>
      <button className="text-action danger" type="button" disabled={store.acting} onClick={() => { if (window.confirm('删除这个环境配置？')) void store.deleteProfile(profile.id).then(onDeleted) }}><Trash2 size={14} aria-hidden="true" /> 删除</button>
    </div>
  </form>
})
