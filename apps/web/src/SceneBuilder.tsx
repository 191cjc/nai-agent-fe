import { useEffect, useRef, useState } from 'react'
import { observer } from 'mobx-react-lite'
import { useIsMobile } from './mobile'
import {
  Copy, FlipHorizontal2, Image as ImageIcon, ImageUp, Link2, Play, Plus, Redo2, RotateCcw, RotateCw, Trash2, Undo2, Users, X, ZoomIn, ZoomOut,
} from 'lucide-react'
import { webPath } from './api'
import type { ComfyStore } from './comfy-store'
import { ActiveRuns, ProvisionJobView } from './ComfyShared'
import { CANVAS_PRESETS, CONFLICT_LIMIT, DEFAULT_BASE_DENOISE, DEFAULT_FEATHER, DEFAULT_UPSCALE_DENOISE, DEFAULT_UPSCALE_MODEL, JOINT_NAMES, MAX_FIGURES, NOVELAI_BASE_MODELS, UPSCALE_METHODS, baseImagePath, canvasSize, defaultNovelAi, joinPrompt, splitActionTags, type DraftFigure, type SceneNovelAi } from './scene-geometry'
import type { SceneStore } from './scene-store'
import { CharacterPresetManager, PosePresetDrawer, loraLabel } from './ScenePresets'
import { SkeletonEditor, figureColor } from './SkeletonEditor'
import { StylePresetBar } from './StylePresetBar'
import type { ComfySceneAuto, ComfyStyleSettings, NovelAiStyleSettings } from './comfy-api'

/** Number input that only commits valid in-range values (optionally only on blur/Enter). */
function NumberField({ label, value, min, max, step = 1, integer = false, allowEmpty = false, placeholder, commitOnBlur = false, disabled, onChange }: {
  label: string; value: number | null; min: number; max: number; step?: number; integer?: boolean; allowEmpty?: boolean
  placeholder?: string; commitOnBlur?: boolean; disabled?: boolean; onChange: (value: number | null) => void
}) {
  const [text, setText] = useState<string | null>(null)
  const shown = text ?? (value === null ? '' : String(value))
  const parse = (raw: string): number | null | undefined => {
    if (raw.trim() === '') return allowEmpty ? null : undefined
    const number = Number(raw)
    if (!Number.isFinite(number) || number < min || number > max || (integer && !Number.isInteger(number))) return undefined
    return number
  }
  const commit = (raw: string) => { const parsed = parse(raw); if (parsed !== undefined && parsed !== value) onChange(parsed) }
  return <label className="field"><span>{label}</span>
    <input type="number" min={min} max={max} step={step} value={shown} placeholder={placeholder} disabled={disabled}
      aria-invalid={text !== null && parse(text) === undefined ? true : undefined}
      onFocus={() => setText(shown)}
      onBlur={event => { if (commitOnBlur) commit(event.target.value); setText(null) }}
      onKeyDown={event => { if (commitOnBlur && event.key === 'Enter') { event.preventDefault(); commit(event.currentTarget.value) } }}
      onChange={event => { setText(event.target.value); if (!commitOnBlur) commit(event.target.value) }} /></label>
}

function Check({ label, checked, disabled, onChange }: { label: string; checked: boolean; disabled?: boolean; onChange: (value: boolean) => void }) {
  return <label className="check-field"><input type="checkbox" checked={checked} disabled={disabled} onChange={event => onChange(event.target.checked)} /><span>{label}</span></label>
}

const isEditable = (target: EventTarget | null) => target instanceof HTMLElement
  && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))

type SceneStep = 'people' | 'base' | 'style' | 'repaint' | 'run'
const SCENE_STEPS: [SceneStep, string][] = [['people', '人物'], ['base', '底图'], ['style', '画风'], ['repaint', '重绘'], ['run', '作图']]

export const SceneTab = observer(({ store }: { store: ComfyStore }) => {
  const scene = store.scene
  const [drawer, setDrawer] = useState<'poses' | 'characters' | null>(null)
  const mobile = useIsMobile()
  const [step, setStep] = useState<SceneStep>('people')
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || isEditable(event.target)) return
      const key = event.key.toLowerCase()
      if (key === 'z' && !event.shiftKey) { event.preventDefault(); scene.undo() }
      else if ((key === 'z' && event.shiftKey) || key === 'y') { event.preventDefault(); scene.redo() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [scene])
  return <div className="scene-builder" data-mstep={mobile ? step : undefined}>
    {mobile && <nav className="scene-steps" aria-label="设置步骤">{SCENE_STEPS.map(([key, label]) => <button key={key} type="button"
      className={step === key ? 'active' : ''} aria-current={step === key ? 'step' : undefined} onClick={() => setStep(key)}>{label}</button>)}</nav>}
    <aside className="scene-column scene-left" data-step="people" aria-label="人物">
      <FiguresPanel scene={scene} />
      {scene.selected && <FigurePanel key={scene.selected.id} scene={scene} figure={scene.selected} index={scene.selectedIndex} onCharacters={() => setDrawer('characters')} />}
    </aside>
    <div className="scene-column scene-centre">
      {scene.error && <p className="alert" role="alert">{scene.error}</p>}
      {scene.notice && <p className="comfy-notice" role="status">{scene.notice}</p>}
      <DraftConflict scene={scene} />
      <CanvasToolbar scene={scene} drawer={drawer} setDrawer={setDrawer} />
      {drawer === 'poses' && <PosePresetDrawer scene={scene} onClose={() => setDrawer(null)} />}
      {drawer === 'characters' && <CharacterPresetManager scene={scene} loras={store.loras} onClose={() => setDrawer(null)} />}
      <SkeletonEditor scene={scene} />
      {scene.draft.base ? <p className="subtle">底图模式：背景是底图（骨架已淡化）。用画布上方的「画笔」选中人物后直接涂出他的范围（涂抹时方框会隐藏）；或选中人物，在左侧「区域框」选「手动」，拖动框或四角对准这个人，区域之间尽量不要重叠。</p> : <p className="subtle">拖动彩色关节调整姿势，拖动肢体移动整个人物。「关节联动」开启时拖鼻子会带着双眼双耳一起移动，拖脖子带动整个头，拖肩/肘带动手臂，拖髋/膝带动腿；按住 Alt 只动单个关节，按住 Shift 绕上级关节转动（如歪头、抬手）。选中人物后可缩放、旋转、镜像，并在左侧隐藏被遮挡的关节或改为手动区域框（拖动框或四角）。Ctrl+Z 撤销，Ctrl+Shift+Z 重做。</p>}
      {!scene.draft.base && <PosePreview scene={scene} />}
    </div>
    <aside className="scene-column scene-right" aria-label="服务器与设置">
      <ConnectBox store={store} />
      <SceneSettings store={store} scene={scene} />
    </aside>
    {mobile && <div className="scene-runbar">
      <button className="secondary" type="button" onClick={() => setStep('run')}>{scene.draft.count} 张 · {scene.draft.seeds.mode === 'random' ? '随机种子' : '指定种子'}</button>
      <button className="primary" type="button" disabled={scene.acting || store.acting || !store.serverId}
        onClick={() => { if (scene.problems.length) setStep(scene.problems[0].includes('区域') ? 'people' : 'run'); void scene.run(store.serverId) }}><Play size={15} aria-hidden="true" /> 开始作图</button>
    </div>}
  </div>
})

// Server draft ----------------------------------------------------------------------------
const SYNC_TEXT = { loading: '正在加载草稿…', load_error: '草稿加载失败', conflict: '草稿冲突', saving: '保存中…', error: '保存失败', unsaved: '待保存', saved: '已保存' } as const

/** Small saved/saving/error indicator for the server-side draft. */
const DraftStatus = observer(({ scene }: { scene: SceneStore }) => {
  const status = scene.syncStatus
  const failed = status === 'error' || status === 'load_error'
  return <span className={`scene-draft-status${failed || status === 'conflict' ? ' failed' : ''}`} role="status"
    title={failed ? scene.syncError : '场景草稿保存在服务器上，其他设备打开时继续编辑'}>
    {SYNC_TEXT[status]}
    {failed && <button className="text-action" type="button" onClick={() => void (status === 'error' ? scene.save() : scene.loadDraft())}>重试</button>}
  </span>
})

/** A save found a newer server draft (another device or tab): the user decides which wins. */
const DraftConflict = observer(({ scene }: { scene: SceneStore }) => {
  const conflict = scene.conflict
  if (!conflict) return null
  const when = conflict.updated_at ? new Date(conflict.updated_at * 1000).toLocaleString() : ''
  return <div className="alert scene-draft-conflict" role="alert">
    <p>服务器上的场景草稿已在其他设备或标签页中修改{when ? `（${when}）` : ''}。要使用哪一份？</p>
    <div className="scene-draft-conflict-actions">
      <button className="secondary" type="button" onClick={scene.useServerDraft}>加载服务器版本（可撤销）</button>
      <button className="secondary" type="button" onClick={() => void scene.overwriteServerDraft()}>用当前编辑覆盖服务器</button>
    </div>
  </div>
})

// Canvas toolbar --------------------------------------------------------------------------
const CanvasToolbar = observer(({ scene, drawer, setDrawer }: { scene: SceneStore; drawer: string | null; setDrawer: (value: 'poses' | 'characters' | null) => void }) => {
  const { w, h } = scene.draft.canvas
  const preset = CANVAS_PRESETS.find(item => item.w === w && item.h === h)
  const [custom, setCustom] = useState(false)
  const showCustom = custom || !preset
  return <div className="scene-toolbar">
    <select aria-label="画布尺寸" value={showCustom ? 'custom' : `${w}x${h}`} onChange={event => {
      if (event.target.value === 'custom') { setCustom(true); return }
      const [nw, nh] = event.target.value.split('x').map(Number)
      setCustom(false); scene.setCanvas(nw, nh)
    }}>{CANVAS_PRESETS.map(item => <option key={item.label} value={`${item.w}x${item.h}`}>{item.label}</option>)}<option value="custom">自定义…</option></select>
    {showCustom && <div className="scene-custom-size">
      <NumberField label="宽" value={w} min={256} max={4096} step={8} integer commitOnBlur onChange={value => value !== null && scene.setCanvas(canvasSize(value), h)} />
      <NumberField label="高" value={h} min={256} max={4096} step={8} integer commitOnBlur onChange={value => value !== null && scene.setCanvas(w, canvasSize(value))} />
    </div>}
    <span className="scene-toolbar-gap" />
    <DraftStatus scene={scene} />
    <button className="icon-button" type="button" aria-label="撤销" title="撤销 (Ctrl+Z)" disabled={!scene.canUndo} onClick={scene.undo}><Undo2 size={16} aria-hidden="true" /></button>
    <button className="icon-button" type="button" aria-label="重做" title="重做 (Ctrl+Shift+Z)" disabled={!scene.canRedo} onClick={scene.redo}><Redo2 size={16} aria-hidden="true" /></button>
    <button className="secondary" type="button" disabled={scene.draft.figures.length >= MAX_FIGURES} onClick={scene.addFigure}><Plus size={14} aria-hidden="true" /> 添加人物</button>
    <button className={scene.linkJoints ? 'primary' : 'secondary'} type="button" aria-pressed={scene.linkJoints}
      title="开启后拖动关节会带动下级关节：拖鼻子移动整个脸，拖脖子移动整个头，拖肘带动手腕。按住 Alt 只动单个关节，按住 Shift 绕上级关节转动"
      onClick={() => scene.setLinkJoints(!scene.linkJoints)}><Link2 size={14} aria-hidden="true" /> 关节联动</button>
    <button className={drawer === 'poses' ? 'primary' : 'secondary'} type="button" aria-expanded={drawer === 'poses'} onClick={() => setDrawer(drawer === 'poses' ? null : 'poses')}>姿势预设</button>
    <button className={drawer === 'characters' ? 'primary' : 'secondary'} type="button" aria-expanded={drawer === 'characters'} onClick={() => setDrawer(drawer === 'characters' ? null : 'characters')}><Users size={14} aria-hidden="true" /> 角色预设</button>
    {scene.selected && <div className="scene-transform" role="group" aria-label={`调整人物 ${scene.selectedIndex + 1}`}>
      <span className="subtle">人物 {scene.selectedIndex + 1}</span>
      <button className="icon-button" type="button" aria-label="缩小" title="缩小 10%" onClick={() => scene.scaleSelected(1 / 1.1)}><ZoomOut size={16} aria-hidden="true" /></button>
      <button className="icon-button" type="button" aria-label="放大" title="放大 10%" onClick={() => scene.scaleSelected(1.1)}><ZoomIn size={16} aria-hidden="true" /></button>
      <button className="icon-button" type="button" aria-label="逆时针旋转" title="逆时针 15°" onClick={() => scene.rotateSelected(-15)}><RotateCcw size={16} aria-hidden="true" /></button>
      <button className="icon-button" type="button" aria-label="顺时针旋转" title="顺时针 15°" onClick={() => scene.rotateSelected(15)}><RotateCw size={16} aria-hidden="true" /></button>
      <button className="icon-button" type="button" aria-label="水平镜像" title="水平镜像（左右关节互换）" onClick={scene.mirrorSelected}><FlipHorizontal2 size={16} aria-hidden="true" /></button>
    </div>}
  </div>
})

const PosePreview = observer(({ scene }: { scene: SceneStore }) => {
  const [preview, setPreview] = useState<{ url: string; key: string } | null>(null)
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url) }, [preview])
  const key = JSON.stringify([scene.draft.canvas, scene.draft.figures.map(figure => figure.joints)])
  return <div className="scene-pose-preview">
    <button className="secondary" type="button" disabled={scene.acting} onClick={() => {
      void scene.poseImage().then(blob => { if (blob) setPreview({ url: URL.createObjectURL(blob), key }) })
    }}><ImageIcon size={14} aria-hidden="true" /> 预览骨架图</button>
    {preview && <figure>
      <figcaption className="subtle">服务器生成的 ControlNet 骨架图（{scene.draft.canvas.w}×{scene.draft.canvas.h}）{preview.key !== key ? ' · 已修改，需重新预览' : ''}
        <button className="icon-button" type="button" aria-label="关闭骨架图预览" onClick={() => setPreview(null)}><X size={14} aria-hidden="true" /></button></figcaption>
      <img src={preview.url} alt="ControlNet 骨架图" />
    </figure>}
  </div>
})

// Figures ---------------------------------------------------------------------------------
const FiguresPanel = observer(({ scene }: { scene: SceneStore }) => <section className="scene-section">
  <h3>人物（{scene.draft.figures.length}）</h3>
  {scene.draft.figures.map((figure, index) => <div key={figure.id} className={`scene-figure-row${figure.id === scene.selectedId ? ' selected' : ''}`}>
    <button type="button" className="scene-figure-select" aria-pressed={figure.id === scene.selectedId} onClick={() => scene.select(figure.id)}>
      <span className="scene-dot" style={{ background: figureColor(index) }} aria-hidden="true" />
      <strong>人物 {index + 1}</strong><span>{scene.character(figure.character_preset)?.name ?? (figure.character_preset ? '（预设已删除）' : '无 LoRA')}</span>
    </button>
    <button className="icon-button" type="button" aria-label={`复制人物 ${index + 1}`} title="复制" disabled={scene.draft.figures.length >= MAX_FIGURES} onClick={() => scene.duplicateFigure(figure.id)}><Copy size={14} aria-hidden="true" /></button>
    <button className="icon-button danger" type="button" aria-label={`删除人物 ${index + 1}`} title="删除" onClick={() => scene.removeFigure(figure.id)}><Trash2 size={14} aria-hidden="true" /></button>
  </div>)}
  {!scene.draft.figures.length && <p className="subtle">没有人物时按普通文生图作图（不使用骨架）。</p>}
  {scene.warnings.map(warning => <p key={warning} className="scene-warning">⚠ {warning}</p>)}
</section>)

const FigurePanel = observer(({ scene, figure, index, onCharacters }: { scene: SceneStore; figure: DraftFigure; index: number; onCharacters: () => void }) => {
  const preset = scene.character(figure.character_preset)
  const stray = splitActionTags(figure.prompt)
  return <section className="scene-section" aria-label={`人物 ${index + 1} 设置`}>
    <h3><span className="scene-dot" style={{ background: figureColor(index) }} aria-hidden="true" /> 人物 {index + 1}</h3>
    <label className="field"><span>角色</span><select value={figure.character_preset ?? ''} onChange={event => {
      const next = event.target.value || null
      const auto = scene.isPromptAuto(figure)
      const replace = auto || window.confirm('用所选角色的特征标签替换当前的角色特征？\n选择“取消”会保留你修改过的特征，只更换角色。')
      scene.assignCharacter(figure.id, next, replace)
    }}>
      <option value="">无 LoRA</option>
      {scene.characters.map(item => <option key={item.id} value={item.id}>{item.name}{item.lora_name ? '' : '（无 LoRA）'}</option>)}
      {figure.character_preset && !preset && <option value={figure.character_preset}>（已删除的预设）</option>}
    </select></label>
    <button className="text-action" type="button" onClick={onCharacters}>管理角色预设</button>
    {preset?.lora_name && <NumberField label={`LoRA 强度（留空＝预设默认 ${preset.strength}）`} value={figure.lora_strength} min={-4} max={4} step={0.05} allowEmpty
      placeholder={String(preset.strength)} onChange={value => scene.updateFigure(figure.id, item => { item.lora_strength = value }, 'strength')} />}
    <label className="field comfy-text-field"><span>角色特征（选择角色时自动填入；只写外观）</span>
      <textarea rows={4} maxLength={20000} value={figure.prompt} placeholder="留空＝1girl" onChange={event => { const value = event.target.value; scene.updateFigure(figure.id, item => { item.prompt = value }, 'prompt') }} /></label>
    {stray.actions.length > 0 && <p className="scene-warning">⚠ 特征里有动作/构图词：{stray.actions.join(', ')}
      <button className="text-action" type="button" onClick={() => scene.updateFigure(figure.id, item => {
        item.prompt = stray.features
        item.action = [item.action.trim(), ...stray.actions].filter(Boolean).join(', ')
      }, 'prompt')}>移到动作</button></p>}
    <label className="field comfy-text-field"><span>动作 / 构图（姿势预设带入）</span>
      <textarea rows={2} maxLength={2000} value={figure.action} placeholder="例：full body, standing, waving" onChange={event => { const value = event.target.value; scene.updateFigure(figure.id, item => { item.action = value }, 'action') }} /></label>
    <p className="subtle scene-final-prompt">最终提示词（触发词自动添加）：{joinPrompt(figure.prompt, figure.action)}</p>
    <label className="field comfy-text-field"><span>额外负向（只作用于本人物区域）</span>
      <textarea rows={2} maxLength={20000} value={figure.extra_negative} onChange={event => { const value = event.target.value; scene.updateFigure(figure.id, item => { item.extra_negative = value }, 'negative') }} /></label>
    {scene.draft.figures.length > 1 && scene.draft.conflict_negatives === 'auto' && <ConflictNegatives scene={scene} index={index} />}
    {scene.draft.base?.inpaint && <Check label="重绘这个人物（取消＝保持原样）" checked={figure.repaint !== false}
      onChange={value => scene.updateFigure(figure.id, item => { item.repaint = value })} />}
    <fieldset className="scene-radio"><legend>区域框</legend>
      <label><input type="radio" name={`region-${figure.id}`} checked={figure.region === null} disabled={Boolean(scene.draft.base?.inpaint)} onChange={() => scene.setRegionManual(figure.id, false)} /> 自动（随骨架）</label>
      <label><input type="radio" name={`region-${figure.id}`} checked={figure.region !== null} onChange={() => scene.setRegionManual(figure.id, true)} /> 手动</label>
    </fieldset>
    <details className="scene-joints">
      <summary>关节显示（被遮挡的关节可隐藏）</summary>
      <div className="scene-joint-grid">{JOINT_NAMES.map((name, jointIndex) => <label key={name} className={`check-field${scene.selectedJoint === jointIndex ? ' active' : ''}`}>
        <input type="checkbox" checked={figure.joints[jointIndex] !== null} onChange={() => scene.toggleJoint(figure.id, jointIndex)} /><span>{name}</span></label>)}</div>
    </details>
  </section>
})

/** Upload a picture as the repaint base, or pick a recent upload. */
const BaseUploads = observer(({ scene }: { scene: SceneStore }) => {
  const input = useRef<HTMLInputElement>(null)
  const [listed, setListed] = useState(false)
  return <section className="scene-section scene-base-uploads" data-step="base" aria-label="上传图片重绘">
    <h3>上传图片重绘</h3>
    <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={event => {
      const file = event.target.files?.[0]
      event.target.value = ''
      if (file) void scene.uploadBase(file)
    }} />
    <button className="secondary" type="button" disabled={scene.acting} onClick={() => input.current?.click()}><ImageUp size={14} aria-hidden="true" /> 选择图片上传</button>
    <p className="subtle">PNG / JPEG / WebP，最大 20 MB。服务器按原比例缩放到约 100 万像素（如 1216×832），宽高比不能超过 4:1。上传后保留当前人物，区域先从左到右等分。</p>
    <details onToggle={event => { if (event.currentTarget.open && !listed) { setListed(true); void scene.loadBaseUploads() } }}>
      <summary>最近上传{listed ? `（${scene.baseUploads.length}）` : ''}</summary>
      {scene.baseUploads.length > 0 && <div className="scene-upload-grid">{scene.baseUploads.map(item => <figure key={item.id}>
        <button type="button" className="scene-upload-pick" title="用这张图重绘" disabled={scene.acting} onClick={() => scene.useUploadedBase(item)}>
          <img src={webPath(baseImagePath({ upload_id: item.id, generation_id: null, image_index: 0 }, true))} alt={`上传的图片 ${item.width}×${item.height}`} loading="lazy" />
        </button>
        <figcaption>{item.width}×{item.height}
          <button className="icon-button danger" type="button" aria-label={`删除上传的图片 ${item.width}×${item.height}`} title="删除" disabled={scene.acting}
            onClick={() => { if (window.confirm('删除这张上传的图片？已开始的作图任务不受影响，但用它的旧任务不能再重新作图。')) void scene.deleteBaseUpload(item.id) }}>
            <Trash2 size={14} aria-hidden="true" /></button></figcaption>
      </figure>)}</div>}
      {listed && !scene.acting && !scene.baseUploads.length && <p className="subtle">还没有上传过图片。</p>}
    </details>
  </section>
})

/** The automatic conflict negatives of one figure, straight from the server's compile preview. */
const ConflictNegatives = observer(({ scene, index }: { scene: SceneStore; index: number }) => {
  const tags = scene.compiled?.figure_negatives?.[index]
  return <details className="scene-joints">
    <summary>自动负面词{tags ? `（${tags.length}）` : ''}</summary>
    {tags ? <p className="subtle scene-final-prompt">{tags.length ? tags.join(', ') : '没有与其他人物冲突的特征。'}</p>
      : <p className="subtle">修改后需要刷新才能查看。</p>}
    <button className="secondary" type="button" disabled={scene.acting} onClick={() => void scene.checkWorkflow()}>刷新</button>
  </details>
})

// Connect and server -----------------------------------------------------------------------
const ConnectBox = observer(({ store }: { store: ComfyStore }) => {
  const server = store.servers.find(item => item.id === store.connectServerId)
  const job = server ? store.provisionJobs[server.id] : null
  return <section className="scene-section scene-connect" data-step="base" aria-label="连接 GPU 服务器">
    <h3>连接 GPU 服务器</h3>
    {!store.keys.length && <p className="subtle">⚠ 还没有导入 SSH 密钥，请先按「服务器」页的说明导入。</p>}
    <form className="scene-connect-form" onSubmit={event => { event.preventDefault(); void store.connect() }}>
      <input value={store.connectCommand} maxLength={1000} placeholder="ssh -p 26130 root@i-2.gpushare.com" aria-label="粘贴 ssh 登录命令"
        onChange={event => store.setConnectCommand(event.target.value)} />
      <button className="secondary" type="submit" disabled={store.acting || !store.connectCommand.trim()}>连接</button>
    </form>
    {store.connectConfirm && <div className="comfy-hostkey">
      <p>首次连接 {store.connectConfirm.server.host}:{store.connectConfirm.server.port}，请核对主机密钥指纹：<code>{store.connectConfirm.fingerprint}</code></p>
      <button className="primary" type="button" disabled={store.acting} onClick={() => void store.connect(true)}>信任并连接</button>
    </div>}
    {server && <p className="subtle">{server.name} · {server.probe?.comfyui_ready ? 'ComfyUI 就绪' : job?.status === 'running' ? '正在准备…' : server.status === 'ready' ? 'ComfyUI 未就绪' : '待确认主机密钥'}</p>}
    {server && job && <details className="scene-job" open={job.status !== 'succeeded'}><summary>准备进度</summary><ProvisionJobView store={store} serverId={server.id} job={job} /></details>}
    <label className="field"><span>作图服务器</span><select value={store.serverId} onChange={event => store.setServer(event.target.value)}>
      <option value="">选择服务器</option>{store.readyServers.map(item => <option key={item.id} value={item.id}>{item.name}{item.probe?.comfyui_ready ? ' · 就绪' : ''}</option>)}</select></label>
  </section>
})

// NovelAI full-auto -----------------------------------------------------------------------
const NOVELAI_MODEL_LABELS: Record<typeof NOVELAI_BASE_MODELS[number], string> = {
  'nai-diffusion-5-full': 'V5 Full', 'nai-diffusion-5-curated': 'V5 Curated',
  'nai-diffusion-4-5-full': 'V4.5 Full', 'nai-diffusion-4-5-curated': 'V4.5 Curated',
}

const NovelAiSettings = observer(({ store, scene }: { store: ComfyStore; scene: SceneStore }) => {
  const nai = scene.draft.novelai
  const set = scene.update
  if (!nai) return null
  const edit = (change: (value: SceneNovelAi) => void, key?: string) => set(draft => { if (draft.novelai) change(draft.novelai) }, key)
  const sizeOk = scene.draft.canvas.w % 64 === 0 && scene.draft.canvas.h % 64 === 0
  return <>
    <p className="subtle">人物提示词用每个人物的提示词（角色特征），位置取骨架/区域的中心；场景提示词作为公共提示词。LoRA 触发词会自动去掉。生成完每张底图各建一个重绘任务，可以关闭页面。</p>
    {!sizeOk && <p className="scene-warning">⚠ 画布宽高需要是 64 的倍数（例如 1216×832、832×1216）。</p>}
    <div className="scene-grid2">
      <label className="field"><span>NovelAI 模型</span><select value={nai.model} onChange={event => { const value = event.target.value as SceneNovelAi['model']; edit(n => { n.model = value }) }}>
        {NOVELAI_BASE_MODELS.map(model => <option key={model} value={model}>{NOVELAI_MODEL_LABELS[model]} · {model}</option>)}</select></label>
      <NumberField label="底图张数" value={nai.sample_count} min={1} max={4} integer onChange={value => edit(n => { n.sample_count = value ?? 1 }, 'nai-count')} />
      <NumberField label="步数" value={nai.steps} min={1} max={50} integer onChange={value => edit(n => { n.steps = value ?? 28 }, 'nai-steps')} />
      <NumberField label="CFG" value={nai.cfg_scale} min={0} max={20} step={0.5} onChange={value => edit(n => { n.cfg_scale = value ?? 5 }, 'nai-cfg')} />
      <label className="field"><span>采样器</span><input value={nai.sampler} maxLength={80} onChange={event => { const value = event.target.value.trim(); edit(n => { n.sampler = value }, 'nai-sampler') }} /></label>
    </div>
    <StylePresetBar<NovelAiStyleSettings> client={store.client} target="novelai" model={nai.model}
      capture={() => ({ kind: 'novelai', style_prompt: nai.style_prompt, negative_prompt: nai.negative_prompt, steps: nai.steps, cfg_scale: nai.cfg_scale, sampler: nai.sampler, quality: nai.quality })}
      apply={settings => edit(n => { n.style_prompt = settings.style_prompt; n.negative_prompt = settings.negative_prompt; n.steps = settings.steps; n.cfg_scale = settings.cfg_scale; n.sampler = settings.sampler; n.quality = settings.quality })} />
    <label className="field comfy-text-field"><span>NovelAI 画风</span>
      <textarea rows={2} maxLength={3000} value={nai.style_prompt} onChange={event => { const value = event.target.value; edit(n => { n.style_prompt = value }, 'nai-style') }} /></label>
    <label className="field comfy-text-field"><span>NovelAI 负面提示词</span>
      <textarea rows={2} maxLength={3000} value={nai.negative_prompt} onChange={event => { const value = event.target.value; edit(n => { n.negative_prompt = value }, 'nai-negative') }} /></label>
    <Check label="NovelAI 质量标签" checked={nai.quality} onChange={value => edit(n => { n.quality = value })} />
    <div className="scene-grid2">
      <NumberField label="重绘强度" value={nai.denoise} min={0.05} max={1} step={0.05} onChange={value => edit(n => { n.denoise = value ?? DEFAULT_BASE_DENOISE }, 'nai-denoise')} />
      <NumberField label="放大倍数（1＝不放大）" value={nai.upscale} min={1} max={2} step={0.05} onChange={value => edit(n => { n.upscale = value ?? 1.5 }, 'nai-upscale')} />
      {nai.upscale > 1 && <NumberField label="放大后重绘强度" value={nai.upscale_denoise} min={0.05} max={1} step={0.05} onChange={value => edit(n => { n.upscale_denoise = value ?? DEFAULT_UPSCALE_DENOISE }, 'nai-upscale-denoise')} />}
      {nai.upscale > 1 && <Check label="AI 放大（4x-AnimeSharp，线条更清晰）" checked={!!nai.upscale_model} onChange={value => edit(n => { n.upscale_model = value ? DEFAULT_UPSCALE_MODEL : '' })} />}
    </div>
  </>
})

const AUTO_STATUS: Record<ComfySceneAuto['status'], string> = {
  generating: 'NovelAI 生成底图中…', repainting: '正在加入 ComfyUI 队列…', completed: '已加入 ComfyUI 队列', failed: '失败',
}

const AutoChains = observer(({ scene }: { scene: SceneStore }) => {
  const recent = scene.autos.slice(0, 5)
  if (!recent.length) return null
  return <ul className="scene-autos" aria-label="NovelAI 自动底图任务">{recent.map(chain => <li key={chain.id}>
    <strong>{chain.name}</strong> · {AUTO_STATUS[chain.status]}
    {chain.status === 'completed' && `（${chain.run_ids.length} 个重绘任务）`}
    {chain.status === 'failed' && chain.error_message && `：${chain.error_message}${chain.error_code ? `（${chain.error_code}）` : ''}`}
  </li>)}</ul>
})

// Brush regions (NovelAI base) -------------------------------------------------------------
const BrushTools = observer(({ scene }: { scene: SceneStore }) => {
  const selected = scene.selected
  const index = scene.selectedIndex
  const painted = scene.draft.figures.filter(figure => figure.mask).length
  return <div className="scene-brush" role="group" aria-label="画笔选区">
    <span className="subtle">选区工具</span>
    <div className="scene-brush-modes">
      {([['off', '方框'], ['paint', '画笔'], ['erase', '橡皮']] as const).map(([mode, label]) =>
        <button key={mode} type="button" className={scene.brushMode === mode ? 'secondary active' : 'secondary'} aria-pressed={scene.brushMode === mode}
          onClick={() => scene.setBrush(mode)}>{label}</button>)}
    </div>
    {scene.brushMode !== 'off' && <>
      <label className="field scene-brush-size"><span>笔刷大小 {scene.brushSize * 16}px</span>
        <input type="range" min={1} max={40} value={scene.brushSize} onChange={event => scene.setBrush(scene.brushMode, Number(event.target.value))} /></label>
      <p className="subtle">{selected ? `正在给人物 ${index + 1} 涂抹选区。` : '先在右侧人物列表或画布上选中一个人物。'}
        右键拖动也是擦除。涂到别人已涂的地方会自动从对方那里移走，选区之间不会重叠。</p>
    </>}
    <p className="subtle">涂过的人物按涂抹区域重绘；没涂的人物用自己的方框，但会让出被别人涂走的部分。脸部细化按每张脸与人物区域的重合度配对。{painted ? `当前 ${painted} 个人物有涂抹。` : ''}</p>
    <div className="scene-brush-actions">
      <button className="text-action" type="button" disabled={!selected?.mask} onClick={() => { if (selected) scene.clearMask(selected.id) }}>清除所选人物的涂抹</button>
      <button className="text-action danger" type="button" disabled={!painted}
        onClick={() => { if (window.confirm('清除所有人物的涂抹选区？（可撤销）')) scene.update(draft => { draft.figures.forEach(figure => { figure.mask = null }) }) }}>清除全部涂抹</button>
    </div>
  </div>
})

// Settings and run -------------------------------------------------------------------------
const SceneSettings = observer(({ store, scene }: { store: ComfyStore; scene: SceneStore }) => {
  const d = scene.draft
  const set = scene.update
  const repaint = d.repaint
  const base = d.base
  return <>
    {base && <section className="scene-section scene-base" data-step="base" aria-label={base.comfy_image_id ? '精修底图' : base.upload_id ? '上传的底图' : 'NovelAI 底图'}>
      <h3>{base.comfy_image_id ? '精修底图' : base.upload_id ? '上传的底图' : 'NovelAI 底图'}</h3>
      <img src={webPath(baseImagePath(base, true))} alt={base.comfy_image_id ? '精修底图' : base.upload_id ? '上传的底图' : 'NovelAI 底图'} />
      {base.comfy_image_id
        ? <p className="subtle">精修这张图：沿用原任务的人物、角色预设、LoRA 强度和提示词。勾选「只重绘勾选的人物」时，只在勾选人物的区域框里重绘，框外和未勾选的人物保持原样；在左侧选中人物可以取消勾选或调整框。</p>
        : base.upload_id
          ? <p className="subtle">用这张图重绘：上传的图没有提示词，请为每个人物选择角色、填写特征，并用区域框或画笔对准每个人；每个人物只在自己的区域用自己的角色 LoRA 和提示词重绘，再整体加画风。人物顺序 = 从左到右。画布尺寸 {d.canvas.w}×{d.canvas.h} 跟随底图。</p>
          : <p className="subtle">用这张图重绘：原图的场景提示词和人物提示词已带入，角色预设按特征自动匹配；每个人物只在自己的区域（按 NovelAI 人物位置从中间分开）用自己的角色 LoRA 和提示词重绘，再整体加画风。人物顺序 = 从左到右。</p>}
      <Check label="只重绘勾选的人物（框外保持原图不变）" checked={Boolean(base.inpaint)} onChange={value => scene.setInpaint(value)} />
      <div className="scene-grid2">
        <NumberField label="重绘强度" value={base.denoise} min={0.05} max={1} step={0.05} onChange={value => set(draft => { if (draft.base) draft.base.denoise = value ?? DEFAULT_BASE_DENOISE }, 'base-denoise')} />
        <NumberField label="放大倍数（1＝不放大）" value={base.upscale} min={1} max={2} step={0.05} onChange={value => set(draft => { if (draft.base) draft.base.upscale = value ?? 1.5 }, 'base-upscale')} />
        {base.inpaint && <NumberField label="框边缘羽化（占短边比例）" value={base.feather ?? DEFAULT_FEATHER} min={0} max={0.2} step={0.01} onChange={value => set(draft => { if (draft.base) draft.base.feather = value ?? DEFAULT_FEATHER }, 'base-feather')} />}
        {base.upscale > 1 && <NumberField label="放大后重绘强度" value={base.upscale_denoise} min={0.05} max={1} step={0.05} onChange={value => set(draft => { if (draft.base) draft.base.upscale_denoise = value ?? DEFAULT_UPSCALE_DENOISE }, 'base-upscale-denoise')} />}
        {base.upscale > 1 && <Check label="AI 放大（4x-AnimeSharp，线条更清晰）" checked={!!base.upscale_model} onChange={value => set(draft => { if (draft.base) draft.base.upscale_model = value ? DEFAULT_UPSCALE_MODEL : '' })} />}
      </div>
      {!base.inpaint && <BrushTools scene={scene} />}
      <p className="subtle">重绘强度越低越像 NovelAI 原图，越高角色 LoRA 和画风越明显；放大后再重绘能让多人图的小脸和眼睛更清楚。</p>
      <button className="text-action" type="button" onClick={() => { if (window.confirm('移除底图，回到按骨架作图？')) scene.clearBase() }}>移除底图</button>
    </section>}
    {!base && <BaseUploads scene={scene} />}
    {!base && <section className="scene-section" data-step="base" aria-label="NovelAI 自动底图">
      <h3>NovelAI 自动底图</h3>
      <Check label="先用 NovelAI 按人物和位置生成底图，再自动用角色 LoRA 重绘" checked={d.novelai !== null}
        onChange={value => set(draft => { draft.novelai = value ? draft.novelai ?? defaultNovelAi() : null; if (value) draft.face_detail.enabled = true })} />
      {d.novelai && <NovelAiSettings store={store} scene={scene} />}
    </section>}
    {(base || d.novelai) && <section className="scene-section" data-step="base" aria-label="结构锁定">
      <h3>结构锁定</h3>
      <Check label="从底图提取线稿锁住构图和肢体（重绘和放大后重绘都锁）" checked={d.structure.enabled} onChange={value => set(draft => { draft.structure.enabled = value })} />
      {d.structure.enabled && <>
        <label className="field"><span>锁哪几遍</span><select value={d.structure.passes}
          onChange={event => { const value = event.target.value as 'both' | 'upscale'; set(draft => { draft.structure.passes = value }) }}>
          <option value="both">两遍都锁原底图线稿（最贴原图）</option>
          <option value="upscale">第一遍不锁，放大后那遍锁第一遍结果的线稿（画风和角色可改细节）</option>
        </select></label>
        {d.structure.passes === 'upscale' && (base?.upscale ?? 1.5) <= 1 && <p className="scene-warning">⚠ 没有放大时只有一遍重绘，这个设置下不会锁线稿。</p>}
        <div className="scene-grid2">
          <NumberField label="锁定强度" value={d.structure.strength} min={0} max={2} step={0.05} onChange={value => set(draft => { draft.structure.strength = value ?? 0.25 }, 'structure-strength')} />
          <NumberField label="作用结束（采样进度）" value={d.structure.end} min={0} max={1} step={0.05} onChange={value => set(draft => { draft.structure.end = value ?? 0.6 }, 'structure-end')} />
        </div>
        <p className="subtle">强度越高越贴原图，角色发型和衣服越难改；结束越早，后段越自由。需要服务器装有 NoobAI 线稿 ControlNet（自定义镜像一键连接会自动补齐）。</p>
        <details>
          <summary>高级</summary>
          <div className="scene-grid2">
            <NumberField label="线稿低阈值" value={d.structure.low} min={0.01} max={0.99} step={0.05} onChange={value => set(draft => { draft.structure.low = value ?? 0.4; draft.structure.high = Math.max(draft.structure.high, draft.structure.low) }, 'structure-low')} />
            <NumberField label="线稿高阈值" value={d.structure.high} min={0.01} max={0.99} step={0.05} onChange={value => set(draft => { draft.structure.high = value ?? 0.8; draft.structure.low = Math.min(draft.structure.low, draft.structure.high) }, 'structure-high')} />
          </div>
          <p className="subtle">阈值越低提取的线越多越细（锁得更紧），越高只保留主要轮廓。</p>
        </details>
      </>}
    </section>}
    <section className="scene-section" data-step="style" aria-label="画风与提示词">
      <h3>画风与提示词</h3>
      <div className="scene-grid2">
        <label className="field"><span>画风 LoRA（留空＝不用）</span><input list="scene-style-loras" value={d.style.lora ?? ''} maxLength={160}
          onChange={event => { const value = event.target.value.trim() || null; set(draft => { draft.style.lora = value }, 'style-lora') }} /></label>
        <NumberField label="画风强度" value={d.style.strength} min={-4} max={4} step={0.05} onChange={value => set(draft => { draft.style.strength = value ?? 1 }, 'style-strength')} />
      </div>
      <StylePresetBar<ComfyStyleSettings> client={store.client} target="comfy" model={d.sampler.checkpoint}
        capture={() => ({ kind: 'comfy', lora: d.style.lora, strength: d.style.strength, trigger: d.style.trigger, quality: d.quality,
          negative: d.negative, steps: d.sampler.steps, cfg: d.sampler.cfg, sampler: d.sampler.name, scheduler: d.sampler.scheduler })}
        apply={settings => set(draft => {
          draft.style = { lora: settings.lora, strength: settings.strength, trigger: settings.trigger }
          draft.quality = settings.quality; draft.negative = settings.negative
          draft.sampler.steps = settings.steps; draft.sampler.cfg = settings.cfg; draft.sampler.scheduler = settings.scheduler
          // NovelAI-base repaints need a non-ancestral sampler (RegionalSampler).
          draft.sampler.name = draft.base ? settings.sampler.replace(/_ancestral(_cfg_pp)?$/, '') || 'euler' : settings.sampler
        })} />
      <datalist id="scene-style-loras">{store.loras.map(item => <option key={item.sha256} value={item.file_name} label={loraLabel(item)} />)}</datalist>
      <label className="field"><span>画风触发词</span><input value={d.style.trigger} maxLength={200} onChange={event => { const value = event.target.value; set(draft => { draft.style.trigger = value }, 'trigger') }} /></label>
      <label className="field comfy-text-field"><span>场景提示词（人数、背景等；可用 {'{positions}'} 指定位置提示插入处）</span>
        <textarea rows={3} maxLength={20000} value={d.base_prompt} placeholder="2girls, simple background" onChange={event => { const value = event.target.value; set(draft => { draft.base_prompt = value }, 'base') }} /></label>
      <label className="field comfy-text-field"><span>负向提示词</span>
        <textarea rows={3} maxLength={20000} value={d.negative} onChange={event => { const value = event.target.value; set(draft => { draft.negative = value }, 'negative') }} /></label>
      {!base && <Check label="自动位置提示（如 white hair girl on left）" checked={d.position_hints} onChange={value => set(draft => { draft.position_hints = value })} />}
      <Check label="冲突特征自动互斥（多人时，把其他人物与本人物冲突的特征加入本人物区域的负面词）" checked={d.conflict_negatives === 'auto'}
        onChange={value => set(draft => { draft.conflict_negatives = value ? 'auto' : 'off' })} />
      {d.conflict_negatives === 'auto' && <p className="subtle">按优先级挑词：发色、瞳色、发长、肤色不同时加重否定（1.3）；角、兽耳、尾巴、翅膀、印记、发型等对方独有的部件连同部件本身一起否定；服装配饰轻度否定（0.8）。人数、质量、画风、体型词不加；每人最多 {CONFLICT_LIMIT} 个，超出先减服装。各人物卡片里可查看。</p>}
    </section>
    <details className="scene-section" data-step="style">
      <summary>{base ? '采样' : 'ControlNet 与采样'}</summary>
      <div className="scene-grid2">
        {!base && <><NumberField label="骨架强度" value={d.controlnet.strength} min={0} max={2} step={0.05} onChange={value => set(draft => { draft.controlnet.strength = value ?? 0.6 }, 'cn-strength')} />
        <NumberField label="骨架作用结束" value={d.controlnet.end} min={d.controlnet.start} max={1} step={0.05} onChange={value => set(draft => { draft.controlnet.end = value ?? 0.6 }, 'cn-end')} /></>}
        <NumberField label="步数" value={d.sampler.steps} min={1} max={150} integer onChange={value => set(draft => { draft.sampler.steps = value ?? 28 }, 'steps')} />
        <NumberField label="CFG" value={d.sampler.cfg} min={0} max={30} step={0.5} onChange={value => set(draft => { draft.sampler.cfg = value ?? 5 }, 'cfg')} />
        <label className="field"><span>采样器</span><input value={d.sampler.name} maxLength={64} onChange={event => { const value = event.target.value.trim(); set(draft => { draft.sampler.name = value }, 'sampler') }} /></label>
        <label className="field"><span>调度器</span><input value={d.sampler.scheduler} maxLength={64} onChange={event => { const value = event.target.value.trim(); set(draft => { draft.sampler.scheduler = value }, 'scheduler') }} /></label>
      </div>
      <label className="field"><span>底模</span><input value={d.sampler.checkpoint} maxLength={200} onChange={event => { const value = event.target.value.trim(); set(draft => { draft.sampler.checkpoint = value }, 'checkpoint') }} /></label>
    </details>
    <section className="scene-section" data-step="repaint" aria-label="脸部细化">
      <h3>脸部细化</h3>
      <Check label="检测每张脸，用对应人物的角色 LoRA 和提示词重画（改善多人图眼睛模糊）" checked={d.face_detail.enabled} onChange={value => set(draft => { draft.face_detail.enabled = value })} />
      {d.face_detail.enabled && <>
        <div className="scene-grid2">
          <NumberField label="细化强度" value={d.face_detail.denoise} min={0.05} max={1} step={0.05} onChange={value => set(draft => { draft.face_detail.denoise = value ?? 0.4 }, 'face-denoise')} />
          <NumberField label="细化步数" value={d.face_detail.steps} min={1} max={150} integer onChange={value => set(draft => { draft.face_detail.steps = value ?? 20 }, 'face-steps')} />
          <NumberField label="检测阈值" value={d.face_detail.threshold} min={0.05} max={0.95} step={0.05} onChange={value => set(draft => { draft.face_detail.threshold = value ?? 0.4 }, 'face-threshold')} />
        </div>
        <p className="subtle">每个人物只细化落在自己区域里的那张脸（重合度最高、面积最大的一张），区域里没有脸（如 POV 只露手的人物）就跳过，不会把 LoRA 配到别人脸上。需要服务器装有 Impact Subpack 和 face_yolov8m 人脸模型（自定义镜像一键连接会自动补齐）。</p>
      </>}
    </section>
    <section className="scene-section" data-step="repaint" aria-label="手部细化">
      <h3>手部细化</h3>
      <Check label="检测所有的手，用场景提示词和画风重画（不挂角色 LoRA）" checked={d.hand_detail.enabled} onChange={value => set(draft => { draft.hand_detail.enabled = value })} />
      {d.hand_detail.enabled && <>
        <div className="scene-grid2">
          <NumberField label="细化强度" value={d.hand_detail.denoise} min={0.05} max={1} step={0.05} onChange={value => set(draft => { draft.hand_detail.denoise = value ?? 0.4 }, 'hand-denoise')} />
          <NumberField label="细化步数" value={d.hand_detail.steps} min={1} max={150} integer onChange={value => set(draft => { draft.hand_detail.steps = value ?? 20 }, 'hand-steps')} />
          <NumberField label="检测阈值" value={d.hand_detail.threshold} min={0.05} max={0.95} step={0.05} onChange={value => set(draft => { draft.hand_detail.threshold = value ?? 0.3 }, 'hand-threshold')} />
        </div>
        <p className="subtle">在脸部细化之后进行。需要服务器装有 hand_yolov8s 手部检测模型（自定义镜像一键连接会自动补齐）。</p>
      </>}
    </section>
    {!base && !d.novelai && <section className="scene-section" data-step="repaint" aria-label="修复">
      <h3>修复</h3>
      <label className="field"><span>修复方式</span><select value={repaint.mode} onChange={event => { const value = event.target.value as typeof repaint.mode; set(draft => { draft.repaint.mode = value }) }}>
        <option value="t4">T4 画风重绘（放大 + 画风多遍，可保留少量角色 LoRA）</option><option value="regional">区域重绘（保留减弱的角色 LoRA）</option><option value="off">关闭</option></select></label>
      {repaint.mode !== 'off' && <>
        <div className="scene-grid2">
          <NumberField label="放大倍数" value={repaint.scale} min={1} max={2} step={0.05} onChange={value => set(draft => { draft.repaint.scale = value ?? 1.5 }, 'scale')} />
          <NumberField label="每遍步数" value={repaint.steps} min={1} max={150} integer onChange={value => set(draft => { draft.repaint.steps = value ?? 20 }, 'repaint-steps')} />
          <label className="field"><span>放大算法</span><select value={repaint.upscale_method} onChange={event => { const value = event.target.value as typeof repaint.upscale_method; set(draft => { draft.repaint.upscale_method = value }) }}>
            {UPSCALE_METHODS.map(method => <option key={method}>{method}</option>)}</select></label>
          {repaint.mode === 't4' && <NumberField label="角色 LoRA 保留比例" value={repaint.character_lora_scale} min={0} max={1} step={0.05}
            onChange={value => set(draft => { draft.repaint.character_lora_scale = value ?? 0 }, 'character-scale')} />}
          {repaint.mode === 'regional' && <NumberField label="角色 LoRA 保留比例" value={repaint.regional_lora_scale} min={0} max={1} step={0.05}
            onChange={value => set(draft => { draft.repaint.regional_lora_scale = value ?? 0.5 }, 'regional-scale')} />}
        </div>
        <div className="scene-passes" role="group" aria-label="重绘遍数（重绘幅度）">
          <span className="subtle">重绘遍数 · 幅度</span>
          {repaint.passes.map((denoise, passIndex) => <div key={passIndex} className="scene-pass">
            <NumberField label={`第 ${passIndex + 1} 遍`} value={denoise} min={0.01} max={1} step={0.05} onChange={value => set(draft => { draft.repaint.passes[passIndex] = value ?? 0.3 }, `pass-${passIndex}`)} />
            <button className="icon-button" type="button" aria-label={`移除第 ${passIndex + 1} 遍`} disabled={repaint.passes.length <= 1} onClick={() => set(draft => { draft.repaint.passes.splice(passIndex, 1) })}><X size={14} aria-hidden="true" /></button>
          </div>)}
          <button className="text-action" type="button" disabled={repaint.passes.length >= 6} onClick={() => set(draft => { draft.repaint.passes.push(draft.repaint.passes.at(-1) ?? 0.3) })}><Plus size={14} aria-hidden="true" /> 添加一遍</button>
        </div>
        <Check label="同时保存第一遍（未重绘）图片" checked={d.keep_first_pass} onChange={value => set(draft => { draft.keep_first_pass = value })} />
      </>}
    </section>}
    <section className="scene-section" data-step="run" aria-label="作图">
      <h3>作图</h3>
      <div className="scene-grid2">
        <label className="field"><span>种子方式</span><select value={d.seeds.mode} onChange={event => { const value = event.target.value as typeof d.seeds.mode; set(draft => { draft.seeds.mode = value }) }}>
          <option value="random">每张随机</option><option value="increment">从基准递增</option><option value="fixed">固定</option></select></label>
        {d.seeds.mode !== 'random' && <NumberField label="种子" value={d.seeds.value} min={0} max={Number.MAX_SAFE_INTEGER} integer allowEmpty placeholder="随机生成"
          onChange={value => set(draft => { draft.seeds.value = value }, 'seed')} />}
        <NumberField label="张数" value={d.count} min={1} max={500} integer onChange={value => set(draft => { draft.count = value ?? 1 }, 'count')} />
      </div>
      {[...scene.problems, ...scene.warnings].map(text => <p key={text} className="scene-warning">⚠ {text}</p>)}
      {scene.compiled?.warnings.map(text => <p key={`compiled-${text}`} className="scene-warning">⚠ {text}</p>)}
      <div className="comfy-actions">
        <button className="secondary" type="button" disabled={scene.acting} onClick={() => void scene.checkWorkflow()}>检查工作流</button>
        <button className="primary" type="button" disabled={scene.acting || store.acting || !store.serverId} onClick={() => void scene.run(store.serverId)}><Play size={15} aria-hidden="true" /> 开始作图</button>
        <button className="text-action danger" type="button" onClick={() => { if (window.confirm('清空场景，恢复全部默认设置？（可撤销）')) scene.resetDraft() }}>恢复默认</button>
      </div>
      {!store.serverId && <p className="subtle">先连接或选择一台就绪的服务器。</p>}
      <AutoChains scene={scene} />
      <ActiveRuns store={store} />
    </section>
  </>
})
