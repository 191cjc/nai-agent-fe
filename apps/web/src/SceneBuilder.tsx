import { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { observer } from 'mobx-react-lite'
import { useIsMobile } from './mobile'
import {
  Copy, ImageUp, Play, Plus, Redo2, Server, Trash2, Undo2, Users,
} from 'lucide-react'
import { webPath } from './api'
import type { ComfyStore } from './comfy-store'
import { ActiveRuns } from './ComfyShared'
import {
  ANIMA_BASE_DENOISE, ANIMA_UPSCALE_DENOISE, CANVAS_PRESETS, DEFAULT_FEATHER,
  DEFAULT_UPSCALE_MODEL, MAX_FIGURES, NOVELAI_BASE_MODELS,
  baseImagePath, canvasSize, defaultNovelAi, figurePromptLimits, joinPrompt, loraSiblingVariants, loraVariantKind, splitActionTags,
  type AnimaRepaintMode, type DraftFigure, type SceneNovelAi,
} from './scene-geometry'
import type { SceneStore } from './scene-store'
import { CharacterPresetManager, StripModelOptions, loraLabel } from './ScenePresets'
import { SceneCanvas, figureColor } from './SceneCanvas'
import { ScenePromptField } from './ScenePromptField'
import { StylePresetBar } from './StylePresetBar'
import type { ComfySceneAuto, ComfyStyleSettings, NovelAiStyleSettings } from './comfy-api'
import { isAnimaCheckpoint } from './scene-geometry'
import { RecipeQuickRoll } from './RecipeQuickRoll'
import { LazyRecipeEditor } from './dataset-lazy'
import { applySampleToComfyDraft, buildComfySceneVariant, defaultComfyWeightPolicy, type RolledGroupTags } from './recipe-adapter'
import type { PartitionGroup } from './recipe'
import {
  ANIMA_3DPOSE_0PX, ANIMA_3DPOSE_OUTLINE, BODY_PRESETS, defaultPose3D, defaultPose3DState, samePose3DBody,
  type Pose3DBodyPreset, type Pose3DModel,
} from './pose3d'

const LazyPose3DEditor = lazy(() => import('./Pose3DEditor'))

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

type SceneStep = 'people' | 'base' | 'style' | 'run'
const SCENE_STEPS: [SceneStep, string][] = [['people', '人物'], ['base', '底图与重绘'], ['style', '画风与采样'], ['run', '作图']]
type RightTab = 'base' | 'style'

export const SceneTab = observer(({ store, onOpenGpu }: { store: ComfyStore; onOpenGpu?: () => void }) => {
  const scene = store.scene
  const [drawer, setDrawer] = useState(false)
  const [rightTab, setRightTab] = useState<RightTab>('base')
  const [recipeModal, setRecipeModal] = useState<{ open: boolean; initialId?: string; includeGroups?: PartitionGroup[] }>({ open: false })
  const rolledGroupsRef = useRef<RolledGroupTags | undefined>(undefined)
  const [recipeRefresh, setRecipeRefresh] = useState(0)
  const mobile = useIsMobile()
  const [step, setStep] = useState<SceneStep>('people')
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && drawer) { event.preventDefault(); setDrawer(false); return }
      if (!(event.ctrlKey || event.metaKey) || isEditable(event.target)) return
      const key = event.key.toLowerCase()
      if (key === 'z' && !event.shiftKey) { event.preventDefault(); scene.undo() }
      else if ((key === 'z' && event.shiftKey) || key === 'y') { event.preventDefault(); scene.redo() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [scene, drawer])
  const legacy = scene.legacyScene
  if (legacy) return <section className="scene-column" aria-label="旧版场景">
    <DraftConflict scene={scene} />
    <div className="scene-toolbar"><strong>旧版场景</strong><DraftStatus scene={scene} /></div>
    <span className="subtle">{legacy.canvas.w} × {legacy.canvas.h} · {legacy.figures.length} 个人物 · {legacy.sampler.checkpoint}</span>
    <p className="scene-warning">转换会使用 Anima 的底模和 LoRA 设置，保留人物、提示词和底图。原作品不变。</p>
    <div className="comfy-actions">
      <button className="primary" type="button" onClick={() => scene.setArchitecture('anima')}>转为 Anima 编辑</button>
      {scene.legacyPreview ? <button className="secondary" type="button" onClick={scene.dismissLegacyPreview}>返回当前草稿</button>
        : <HistoryButtons scene={scene} />}
    </div>
  </section>
  const hasCanvas = Boolean(scene.draft.base) || scene.positionsMode || scene.pose3dActive
  return <div className="scene-builder" data-mstep={mobile ? step : undefined}>
    {mobile && <nav className="scene-steps" aria-label="设置步骤">{SCENE_STEPS.map(([key, label]) => <button key={key} type="button"
      className={step === key ? 'active' : ''} aria-current={step === key ? 'step' : undefined} onClick={() => setStep(key)}>{label}</button>)}</nav>}
    <aside className="scene-column scene-left" data-step="people" aria-label="人物">
      <FiguresPanel scene={scene} />
      {scene.selected && <FigurePanel key={scene.selected.id} store={store} scene={scene} figure={scene.selected} index={scene.selectedIndex} onCharacters={() => setDrawer(true)} />}
    </aside>
    <div className={`scene-column scene-centre${scene.draft.base ? ' scene-repaint' : ''}`}>
      {scene.error && <p className="alert" role="alert">{scene.error}</p>}
      {scene.notice && <p className="comfy-notice" role="status">{scene.notice}</p>}
      <DraftConflict scene={scene} />
      <CanvasToolbar scene={scene} drawer={drawer} setDrawer={setDrawer} />
      <RecipeQuickRoll
        api={store.client.workspaceApi}
        target="comfy"
        defaultKeepIdentity={scene.draft.figures.some(f => Boolean(f.character_preset || f.prompt.trim()))}
        canvasLocked={Boolean(scene.draft.base) || scene.pose3dActive || (!isAnimaCheckpoint(scene.draft.sampler.checkpoint) && scene.draft.figures.length > 0)}
        canUndo={scene.canUndo}
        disabled={scene.acting}
        refreshToken={recipeRefresh}
        onRollResult={(item, recipe, opts) => {
          const applied = applySampleToComfyDraft(item, recipe, scene.draft, {
            includeGroups: opts.includeGroups,
            weightPolicy: defaultComfyWeightPolicy(scene.draft.sampler.checkpoint),
            includeStyleAdd: true,
            applyNegativeEdits: true,
            autoShape: opts.autoShape,
            targetFigureIndex: Math.max(0, scene.selectedIndex),
            previousRolledByGroup: rolledGroupsRef.current,
          })
          rolledGroupsRef.current = applied.rolledByGroup
          scene.applyRandomDraft(applied.draft)
        }}
        onUndo={() => { rolledGroupsRef.current = undefined; scene.undo() }}
        onOpenEditor={(selectedId, includeGroups) => setRecipeModal({ open: true, initialId: selectedId, includeGroups })}
      />
      {scene.pose3dActive ? (
        <Suspense fallback={<div className="pose3d-loading">正在加载 3D 姿势编辑器…</div>}>
          <LazyPose3DEditor scene={scene} />
        </Suspense>
      ) : hasCanvas ? <SceneCanvas scene={scene} /> : null}
      {!mobile && !hasCanvas && <ScenePrompts store={store} />}
    </div>
    <aside className="scene-column scene-right" aria-label="场景设置与提交">
      {!mobile && <div className="scene-right-head">
        <div className="scene-panel-tabs" role="tablist" aria-label="设置分区">
          <button type="button" role="tab" aria-selected={rightTab === 'base'} className={rightTab === 'base' ? 'active' : ''}
            onClick={() => setRightTab('base')}>底图与重绘</button>
          <button type="button" role="tab" aria-selected={rightTab === 'style'} className={rightTab === 'style' ? 'active' : ''}
            onClick={() => setRightTab('style')}>画风与采样</button>
        </div>
      </div>}
      <div className="scene-right-body">
        {(mobile || rightTab === 'base') && <BaseAndRepaintPanel store={store} scene={scene} />}
        {(mobile || rightTab === 'style') && <>
          {(mobile || hasCanvas) && <ScenePrompts store={store} />}
          <StyleAndSamplerPanel store={store} scene={scene} />
        </>}
      </div>
      <RunFooter store={store} scene={scene} onOpenGpu={onOpenGpu} />
    </aside>
    {drawer && <div className="scene-modal-backdrop" role="presentation" onClick={() => setDrawer(false)}>
      <div className="scene-modal" role="dialog" aria-modal="true" aria-label="角色预设" onClick={event => event.stopPropagation()}>
        <CharacterPresetManager scene={scene} loras={store.loras} onClose={() => setDrawer(false)} />
      </div>
    </div>}
    {recipeModal.open && <Suspense fallback={null}>
      <LazyRecipeEditor
        api={store.client.workspaceApi}
        open={recipeModal.open}
        initialRecipeId={recipeModal.initialId}
        initialIncludeGroups={recipeModal.includeGroups}
        onClose={() => setRecipeModal(prev => ({ ...prev, open: false }))}
        onRecipesChanged={() => setRecipeRefresh(v => v + 1)}
        consumer={{
          kind: 'comfy-scene',
          draft: scene.draft,
          serverReady: Boolean(store.serverId),
          busy: scene.acting || store.acting,
          onApplySingle: (item, recipe, opts) => {
            const applied = applySampleToComfyDraft(item, recipe, scene.draft, { ...opts, previousRolledByGroup: rolledGroupsRef.current })
            rolledGroupsRef.current = applied.rolledByGroup
            scene.applyRandomDraft(applied.draft)
          },
          onSubmitBatch: async (items, recipe, opts, meta) => {
            if (!store.serverId) return false
            const variants = items.map(item => buildComfySceneVariant(item, recipe, scene.draft, opts, meta.recipeRef))
            const run = await scene.runVariants(store.serverId, variants, { name: meta.name, recipeSnapshots: [meta.snapshot] })
            return Boolean(run)
          },
        }}
      />
    </Suspense>}
    {mobile && <div className="scene-runbar">
      <button className="secondary" type="button" onClick={() => setStep('run')}>{scene.draft.count} 张 · {scene.draft.seeds.mode === 'random' ? '随机种子' : '指定种子'}</button>
      <button className="primary" type="button" disabled={scene.acting || store.acting || !store.serverId}
        onClick={() => { if (scene.problems.length) setStep(scene.problems[0].includes('底图') ? 'base' : scene.problems[0].includes('区域') ? 'people' : 'run'); void scene.run(store.serverId) }}><Play size={15} aria-hidden="true" /> 开始作图</button>
    </div>}
  </div>
})

// Server draft ----------------------------------------------------------------------------
const SYNC_TEXT = { loading: '加载中…', load_error: '加载失败', conflict: '草稿冲突', saving: '保存中…', error: '保存失败', unsaved: '待保存', saved: '已保存' } as const

const DraftStatus = observer(({ scene }: { scene: SceneStore }) => {
  const status = scene.syncStatus
  const failed = status === 'error' || status === 'load_error'
  return <span className={`scene-draft-status${failed || status === 'conflict' ? ' failed' : ''}`} role="status"
    title={failed ? scene.syncError : '场景草稿自动保存在服务器上'}>
    {SYNC_TEXT[status]}
    {failed && <button className="text-action" type="button" onClick={() => void (status === 'error' ? scene.save() : scene.loadDraft())}>重试</button>}
  </span>
})

const DraftConflict = observer(({ scene }: { scene: SceneStore }) => {
  const conflict = scene.conflict
  if (!conflict) return null
  const when = conflict.updated_at ? new Date(conflict.updated_at * 1000).toLocaleString() : ''
  return <div className="alert scene-draft-conflict" role="alert">
    <p>服务器上的场景草稿已在其他设备修改{when ? `（${when}）` : ''}，要使用哪一份？</p>
    <div className="scene-draft-conflict-actions">
      <button className="secondary" type="button" onClick={scene.useServerDraft}>加载服务器版本（可撤销）</button>
      <button className="secondary" type="button" onClick={() => void scene.overwriteServerDraft()}>覆盖服务器</button>
    </div>
  </div>
})

// Canvas toolbar --------------------------------------------------------------------------
const HistoryButtons = observer(({ scene }: { scene: SceneStore }) => <>
  <button className="icon-button" type="button" aria-label="撤销" title="撤销 (Ctrl+Z)" disabled={!scene.canUndo} onClick={scene.undo}><Undo2 size={16} aria-hidden="true" /></button>
  <button className="icon-button" type="button" aria-label="重做" title="重做 (Ctrl+Shift+Z)" disabled={!scene.canRedo} onClick={scene.redo}><Redo2 size={16} aria-hidden="true" /></button>
</>)

const CanvasToolbar = observer(({ scene, drawer, setDrawer }: { scene: SceneStore; drawer: boolean; setDrawer: (value: boolean) => void }) => {
  const { w, h } = scene.draft.canvas
  const preset = CANVAS_PRESETS.find(item => item.w === w && item.h === h)
  const [custom, setCustom] = useState(false)
  const showCustom = custom || !preset
  return <div className="scene-toolbar">
    <strong>Anima</strong>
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
    <HistoryButtons scene={scene} />
    <button className={drawer ? 'primary' : 'secondary'} type="button" aria-expanded={drawer} aria-label="角色预设" title="角色预设" onClick={() => setDrawer(!drawer)}><Users size={14} aria-hidden="true" /><span>角色预设</span></button>
  </div>
})


// Figures (Left column) -------------------------------------------------------------------
const FiguresPanel = observer(({ scene }: { scene: SceneStore }) => <section className="scene-section">
  <div className="scene-sec-head">
    <h3>人物（{scene.draft.figures.length}）</h3>
    <button className="text-action" type="button" disabled={scene.draft.figures.length >= MAX_FIGURES} onClick={scene.addFigure}><Plus size={13} aria-hidden="true" /> 添加</button>
  </div>
  {scene.draft.figures.map((figure, index) => {
    const preset = scene.character(figure.character_preset)
    const lora = scene.figureLora(figure)
    const missingAnima = preset && !lora.name && Boolean(preset.lora_name)
    const vKind = lora.name ? loraVariantKind(lora.name) : null
    return <div key={figure.id} className={`scene-figure-row${figure.id === scene.selectedId ? ' selected' : ''}`}>
      <button type="button" className="scene-figure-select" aria-pressed={figure.id === scene.selectedId} onClick={() => scene.select(figure.id)}>
        <span className="scene-dot" style={{ background: figureColor(index) }} aria-hidden="true" />
        <strong>人物 {index + 1}</strong>
        <span>{preset ? preset.name : figure.character_preset ? '（已删预设）' : '无 LoRA'}</span>
        {missingAnima && <small className="scene-fig-tag warn">预设未绑定 Anima</small>}
        {!missingAnima && lora.name && <small className="scene-fig-tag ok" title={lora.name}>{vKind === 'combobody' ? '切片' : vKind === 'nostyleleak' ? '×0.2' : 'LoRA'}</small>}
        {scene.draft.base?.inpaint && figure.repaint === false && <small className="scene-fig-tag">原样</small>}
      </button>
      <button className="icon-button" type="button" aria-label={`复制人物 ${index + 1}`} title="复制" disabled={scene.draft.figures.length >= MAX_FIGURES} onClick={() => scene.duplicateFigure(figure.id)}><Copy size={13} aria-hidden="true" /></button>
      <button className="icon-button danger" type="button" aria-label={`删除人物 ${index + 1}`} title="删除" onClick={() => scene.removeFigure(figure.id)}><Trash2 size={13} aria-hidden="true" /></button>
    </div>
  })}
  {!scene.draft.figures.length && <p className="subtle">无人物时按纯场景文生图出图。</p>}
</section>)

const FigurePanel = observer(({ store, scene, figure, index, onCharacters }: {
  store: ComfyStore; scene: SceneStore; figure: DraftFigure; index: number; onCharacters: () => void
}) => {
  const preset = scene.character(figure.character_preset)
  const activeLora = scene.figureLora(figure)
  const negInfo = scene.figureNegativeLora(figure)
  const variants = loraSiblingVariants(activeLora.name, store.loras)
  const fullVariant = variants.find(opt => opt.kind === 'full' && opt.inLibrary && opt.sha256)
  const hasCombo = variants.some(opt => opt.kind === 'combobody')
  const otherAnimaLoras = store.loras.filter(item => item.arch === 'anima' && item.kind !== 'style')
  const negSelectValue = figure.negative_lora === '' ? '__off__' : (figure.negative_lora ?? '__inherit__')
  const negDisplayName = (file: string | null) => {
    if (!file) return '无'
    const hit = store.loras.find(item => item.file_name === file)
    return hit?.display_name || file
  }
  const inheritedText = negInfo.inheritedLora
    ? `${negInfo.inheritedSource === 'preset' ? '预设' : '场景'}：${negDisplayName(negInfo.inheritedLora)} (${negInfo.inheritedStrength})`
    : '无'
  const selectVariant = (fileName: string, kind: 'full' | 'combobody' | 'nostyleleak') => {
    scene.updateFigure(figure.id, item => {
      item.lora_name = fileName === activeLora.presetName ? null : fileName
      if (kind !== 'full' && negInfo.inheritedLora) {
        // Sliced LoRA already strips GPT/Gemini style; turn off redundant negative LoRA automatically.
        item.negative_lora = ''
        item.negative_strength = null
      } else if (kind === 'full' && item.negative_lora === '') {
        // Switching back to full LoRA re-inherits preset/scene negative LoRA.
        item.negative_lora = null
        item.negative_strength = null
      }
    })
  }
  const stray = splitActionTags(figure.prompt)
  const limits = figurePromptLimits(figure)
  const movedAction = [figure.action.trim(), ...stray.actions].filter(Boolean).join(', ')
  const canMoveActions = movedAction.length <= 2000 && joinPrompt(stray.features, movedAction).length <= 20000
  return <section className="scene-section" aria-label={`人物 ${index + 1} 设置`}>
    <div className="scene-sec-head">
      <h3><span className="scene-dot" style={{ background: figureColor(index) }} aria-hidden="true" /> 人物 {index + 1}</h3>
      <button className="text-action" type="button" onClick={onCharacters}>管理预设</button>
    </div>
    {scene.draft.base?.inpaint && <Check label="重绘此人物（取消＝保持原图）" checked={figure.repaint !== false}
      onChange={value => scene.updateFigure(figure.id, item => { item.repaint = value })} />}
    <div className={activeLora.name ? 'scene-grid2' : undefined}>
      <label className="field"><span>角色预设</span><select value={figure.character_preset ?? ''} onChange={event => {
        const next = event.target.value || null
        const auto = scene.isPromptAuto(figure)
        const replace = auto || window.confirm('用所选角色的特征标签替换当前特征？\n点“取消”则保留你修改过的特征，只更换角色。')
        scene.assignCharacter(figure.id, next, replace)
      }}>
        <option value="">无 LoRA</option>
        {scene.characters.map(item => {
          const hasLora = scene.characterLora(item).name
          return <option key={item.id} value={item.id}>{item.name}{hasLora ? '（有 Anima LoRA）' : '（无 Anima LoRA）'}</option>
        })}
        {figure.character_preset && !preset && <option value={figure.character_preset}>（已删除的预设）</option>}
      </select></label>
      {activeLora.name && <NumberField label={`强度（默认 ${activeLora.strength}）`} value={figure.lora_strength} min={-4} max={4} step={0.05} allowEmpty
        placeholder={String(activeLora.strength)} onChange={value => scene.updateFigure(figure.id, item => { item.lora_strength = value }, 'strength')} />}
    </div>
    {preset && <label className="field"><span>此人物的 Anima LoRA</span>
      <select value={figure.lora_name ?? ''} onChange={event => {
        const name = event.target.value || null
        scene.updateFigure(figure.id, item => { item.lora_name = name })
      }}>
        <option value="">{activeLora.presetName ? `默认 · ${activeLora.presetName}` : '仅使用角色特征词'}</option>
        {figure.lora_name && !otherAnimaLoras.some(item => item.file_name === figure.lora_name) && <option>{figure.lora_name}</option>}
        {otherAnimaLoras.map(item => <option key={item.sha256} value={item.file_name}>{loraLabel(item)}</option>)}
      </select></label>}
    {activeLora.name && (variants.length > 1 || (fullVariant && !hasCombo)) && <div className="lora-variant-bar">
      <div className="scene-sec-head">
        <span className="scene-mini-label">角色权重版本</span>
        {fullVariant && !hasCombo && <button className="text-action" type="button" disabled={store.acting}
          onClick={() => void store.sliceLora(fullVariant.sha256!, 'combobody').then(created => {
            if (created) selectVariant(created.file_name, 'combobody')
          })}>+ 一键生成组合切片</button>}
      </div>
      <div className="scene-seg" role="group" aria-label="选择完整版或切片版 LoRA">
        {variants.map(opt => <button key={opt.kind} type="button"
          className={activeLora.name === opt.fileName ? 'active' : ''}
          title={opt.fileName}
          onClick={() => selectVariant(opt.fileName, opt.kind)}>{opt.label}</button>)}
      </div>
    </div>}
    {activeLora.name && <div className="scene-grid2">
      <label className="field"><span>此角色去画风负权</span>
        <select value={negSelectValue} onChange={event => {
          const val = event.target.value
          scene.updateFigure(figure.id, item => {
            if (val === '__inherit__') { item.negative_lora = null; item.negative_strength = null }
            else if (val === '__off__') { item.negative_lora = ''; item.negative_strength = null }
            else { item.negative_lora = val; if (item.negative_strength === null || item.negative_strength === undefined) item.negative_strength = -1 }
          })
        }}>
          <option value="__inherit__">跟随默认（{inheritedText}）</option>
          <option value="__off__">不使用（如已用切片版）</option>
          <StripModelOptions current={figure.negative_lora} />
        </select></label>
      <NumberField label="负权强度" value={negInfo.lora ? (figure.negative_strength ?? negInfo.strength) : null}
        min={-4} max={4} step={0.1} allowEmpty placeholder={negInfo.lora ? String(negInfo.strength) : '—'}
        disabled={!negInfo.lora}
        onChange={value => scene.updateFigure(figure.id, item => { item.negative_strength = value }, 'neg-strength')} />
    </div>}
    <ScenePromptField client={store.client} label="外观特征" rows={6} maxLength={limits.prompt} value={figure.prompt} placeholder="留空＝1girl"
      onChange={value => scene.updateFigure(figure.id, item => { item.prompt = value }, 'prompt')} />
    {stray.actions.length > 0 && <p className="scene-warning">⚠ 特征里含动作词：{stray.actions.join(', ')}
      <button className="text-action" type="button" disabled={!canMoveActions} title={canMoveActions ? undefined : '移动后会超过提示词长度限制'} onClick={() => scene.updateFigure(figure.id, item => {
        item.prompt = stray.features
        item.action = movedAction
      }, 'prompt')}>移到动作</button></p>}
    <ScenePromptField client={store.client} label="动作 / 构图" rows={3} maxLength={limits.action} value={figure.action} placeholder="full body, standing, waving"
      onChange={value => scene.updateFigure(figure.id, item => { item.action = value }, 'action')} />
    <details className="scene-subdetails">
      <summary>更多人物选项{figure.extra_negative ? ' · 有负向词' : ''}{scene.draft.base && figure.region ? ' · 手动框' : ''}</summary>
      <p className="subtle scene-final-prompt">最终提示词：{joinPrompt(figure.prompt, figure.action)}</p>
      <ScenePromptField client={store.client} label="区域额外负向" rows={2} maxLength={20000} value={figure.extra_negative}
        onChange={value => scene.updateFigure(figure.id, item => { item.extra_negative = value }, 'negative')} />
      {scene.draft.figures.length > 1 && scene.draft.conflict_negatives === 'auto' && <ConflictNegatives scene={scene} index={index} />}
      {scene.draft.base && <fieldset className="scene-radio"><legend>区域框</legend>
        <label><input type="radio" name={`region-${figure.id}`} checked={figure.region === null} disabled={Boolean(scene.draft.base?.inpaint)} onChange={() => scene.setRegionManual(figure.id, false)} /> 自动</label>
        <label><input type="radio" name={`region-${figure.id}`} checked={figure.region !== null} onChange={() => scene.setRegionManual(figure.id, true)} /> 手动</label>
      </fieldset>}
    </details>
  </section>
})

const ConflictNegatives = observer(({ scene, index }: { scene: SceneStore; index: number }) => {
  const tags = scene.compiled?.figure_negatives?.[index]
  return <details className="scene-subdetails">
    <summary>自动互斥负面词{tags ? `（${tags.length}）` : ''}</summary>
    {tags ? <p className="subtle scene-final-prompt">{tags.length ? tags.join(', ') : '无冲突特征。'}</p>
      : <p className="subtle">点刷新查看当前生成的冲突负面词。</p>}
    <button className="text-action" type="button" disabled={scene.acting} onClick={() => void scene.checkWorkflow()}>刷新</button>
  </details>
})

// Right Panel A: Base & Repaint -----------------------------------------------------------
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
  return <div className="scene-stack">
    {!sizeOk && <p className="scene-warning">⚠ NovelAI 底图要求画布宽高为 64 的倍数。</p>}
    <div className="scene-grid2">
      <label className="field"><span>NovelAI 模型</span><select value={nai.model} onChange={event => { const value = event.target.value as SceneNovelAi['model']; edit(n => { n.model = value }) }}>
        {NOVELAI_BASE_MODELS.map(model => <option key={model} value={model}>{NOVELAI_MODEL_LABELS[model]}</option>)}</select></label>
      <NumberField label="底图张数" value={nai.sample_count} min={1} max={4} integer onChange={value => edit(n => { n.sample_count = value ?? 1 }, 'nai-count')} />
    </div>
    <StylePresetBar<NovelAiStyleSettings> client={store.client} target="novelai" model={nai.model}
      capture={() => ({ kind: 'novelai', style_prompt: nai.style_prompt, negative_prompt: nai.negative_prompt, steps: nai.steps, cfg_scale: nai.cfg_scale, sampler: nai.sampler, quality: nai.quality })}
      apply={settings => edit(n => { n.style_prompt = settings.style_prompt; n.negative_prompt = settings.negative_prompt; n.steps = settings.steps; n.cfg_scale = settings.cfg_scale; n.sampler = settings.sampler; n.quality = settings.quality })} />
    <ScenePromptField client={store.client} dialect="novelai" label="NovelAI 画风词" rows={3} maxLength={3000} value={nai.style_prompt}
      onChange={value => edit(settings => { settings.style_prompt = value }, 'nai-style')} />
    <ScenePromptField client={store.client} dialect="novelai" label="NovelAI 负向词" rows={3} maxLength={3000} value={nai.negative_prompt}
      onChange={value => edit(settings => { settings.negative_prompt = value }, 'nai-negative')} />
    <details className="scene-subdetails">
      <summary>NovelAI 采样 · {nai.steps}步 · CFG {nai.cfg_scale}</summary>
      <div className="scene-grid2">
        <NumberField label="步数" value={nai.steps} min={1} max={50} integer onChange={value => edit(n => { n.steps = value ?? 28 }, 'nai-steps')} />
        <NumberField label="CFG" value={nai.cfg_scale} min={0} max={20} step={0.5} onChange={value => edit(n => { n.cfg_scale = value ?? 5 }, 'nai-cfg')} />
        <label className="field"><span>采样器</span><input value={nai.sampler} maxLength={80} onChange={event => { const value = event.target.value.trim(); edit(n => { n.sampler = value }, 'nai-sampler') }} /></label>
        <Check label="质量标签" checked={nai.quality} onChange={value => edit(n => { n.quality = value })} />
      </div>
    </details>
  </div>
})

const BaseUploadPicker = observer(({ scene }: { scene: SceneStore }) => {
  const input = useRef<HTMLInputElement>(null)
  const [listed, setListed] = useState(false)
  return <div className="scene-stack">
    <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={event => {
      const file = event.target.files?.[0]
      event.target.value = ''
      if (file) void scene.uploadBase(file)
    }} />
    <button className="secondary" type="button" disabled={scene.acting} onClick={() => input.current?.click()}><ImageUp size={14} aria-hidden="true" /> 选择图片上传底图</button>
    <p className="subtle">支持 PNG / JPEG / WebP（最大 20 MB，自动缩至约 100 万像素）。</p>
    <details className="scene-subdetails" onToggle={event => { if (event.currentTarget.open && !listed) { setListed(true); void scene.loadBaseUploads() } }}>
      <summary>最近上传{listed ? `（${scene.baseUploads.length}）` : ''}</summary>
      {scene.baseUploads.length > 0 && <div className="scene-upload-grid">{scene.baseUploads.map(item => <figure key={item.id}>
        <button type="button" className="scene-upload-pick" title="用这张图重绘" disabled={scene.acting} onClick={() => scene.useUploadedBase(item)}>
          <img src={webPath(baseImagePath({ upload_id: item.id, generation_id: null, image_index: 0 }, true))} alt={`上传的图片 ${item.width}×${item.height}`} loading="lazy" />
        </button>
        <figcaption>{item.width}×{item.height}
          <button className="icon-button danger" type="button" aria-label="删除上传图片" title="删除" disabled={scene.acting}
            onClick={() => { if (window.confirm('删除这张上传的图片？')) void scene.deleteBaseUpload(item.id) }}>
            <Trash2 size={13} aria-hidden="true" /></button></figcaption>
      </figure>)}</div>}
      {listed && !scene.acting && !scene.baseUploads.length && <p className="subtle">还没有上传过图片。</p>}
    </details>
  </div>
})

const Pose3DSettingsPanel = observer(({ scene }: { scene: SceneStore }) => {
  const pose3d = scene.draft.pose3d ?? defaultPose3D(true)
  const state = pose3d.state ?? defaultPose3DState()
  const [presetName, setPresetName] = useState('')
  const [resizeOnPreset, setResizeOnPreset] = useState(true)

  useEffect(() => {
    if (!scene.poses3d.length) void scene.loadPose3DPresets()
  }, [scene])

  const activePreset = scene.poses3d.find(
    item => (item.key && item.key === state.preset_key) || item.id === state.preset_key,
  ) ?? null
  const primaryFigure = scene.draft.figures.length === 1 ? scene.draft.figures[0] : null
  const boundCharacter = primaryFigure ? scene.character(primaryFigure.character_preset) ?? null : null
  const bodyMatchesCharacter = Boolean(boundCharacter?.pose3d_body && samePose3DBody(boundCharacter.pose3d_body, state.body))

  const applyBodyPreset = (key: Exclude<Pose3DBodyPreset, 'custom'>) => {
    scene.updatePose3DState(s => { s.body = { ...BODY_PRESETS[key].body } })
  }

  return <div className="scene-stack pose3d-panel">
    <div className="scene-stack">
      <div className="scene-sec-head">
        <span className="scene-mini-label">3D 姿势预设</span>
        <label className="pose3d-mini-check">
          <input type="checkbox" checked={resizeOnPreset} onChange={e => setResizeOnPreset(e.target.checked)} />
          <span>套用画幅</span>
        </label>
      </div>
      <div className="pose3d-preset-row">
        <select aria-label="选择 3D 姿势预设" value={activePreset?.id ?? ''}
          onChange={e => {
            const id = e.target.value
            const picked = scene.poses3d.find(item => item.id === id)
            if (picked) scene.applyPose3DPreset(picked, { resizeCanvas: resizeOnPreset, applyAction: false })
          }}>
          <option value="">选择内置或已存 3D 姿势…</option>
          {scene.poses3d.filter(p => p.builtin).map(p => (
            <option key={p.id} value={p.id}>[内置] {p.name} ({p.aspect_w}×{p.aspect_h})</option>
          ))}
          {scene.poses3d.filter(p => !p.builtin).map(p => (
            <option key={p.id} value={p.id}>[我的] {p.name} ({p.aspect_w}×{p.aspect_h})</option>
          ))}
        </select>
        {activePreset && !activePreset.builtin && (
          <button type="button" className="text-action danger" title="删除此自定义 3D 姿势"
            onClick={() => { if (window.confirm(`删除 3D 姿势「${activePreset.name}」？`)) { void scene.deletePose3DPreset(activePreset.id) } }}>
            <Trash2 size={14} aria-hidden="true" />
          </button>
        )}
      </div>
      <div className="pose3d-save-row">
        <input type="text" placeholder="新姿势名称…" maxLength={80} value={presetName}
          onChange={e => setPresetName(e.target.value)} />
        <button type="button" className="secondary" disabled={scene.acting || !presetName.trim()}
          onClick={async () => {
            const saved = await scene.savePose3DPreset(presetName)
            if (saved) setPresetName('')
          }}>保存</button>
      </div>
    </div>

    <div className="scene-stack">
      <div className="scene-sec-head">
        <span className="scene-mini-label">素体体型</span>
        {boundCharacter && (bodyMatchesCharacter
          ? <small className="scene-fig-tag ok">已同步「{boundCharacter.name}」默认</small>
          : <button type="button" className="text-action" disabled={scene.acting}
              onClick={() => void scene.savePose3DBodyToCharacter(boundCharacter.id, state.body)}>
              存为「{boundCharacter.name}」默认
            </button>)}
      </div>
      <div className="scene-seg" role="group" aria-label="素体体型预设">
        {(['petite', 'standard', 'tall'] as const).map(key => (
          <button key={key} type="button" className={state.body.preset === key ? 'active' : ''}
            onClick={() => applyBodyPreset(key)}>{BODY_PRESETS[key].label}</button>
        ))}
      </div>
    </div>

    <div className="scene-grid2">
      <NumberField label="姿势控制强度" value={pose3d.strength} min={0} max={2} step={0.05}
        onChange={value => scene.updatePose3D(p => { p.strength = value ?? 1.0 }, 'pose3d-strength')} />
      <NumberField label="结束时机" value={pose3d.end} min={pose3d.start} max={1} step={0.05}
        onChange={value => scene.updatePose3D(p => { p.end = Math.max(p.start, value ?? 1.0) }, 'pose3d-end')} />
    </div>

    <details className="scene-subdetails">
      <summary>体型微调与高级 3D 设置</summary>
      <div className="scene-stack">
        <label className="pose3d-slider-row"><span>整体缩放</span>
          <input type="range" min={0.8} max={1.15} step={0.01} value={state.body.scale}
            onChange={e => scene.updatePose3DState(s => { s.body.scale = Number(e.target.value); s.body.preset = 'custom' }, 'pose3d-body-scale')} />
          <small>{state.body.scale.toFixed(2)}</small>
        </label>
        <label className="pose3d-slider-row"><span>头部比例</span>
          <input type="range" min={0.85} max={1.15} step={0.01} value={state.body.head_scale}
            onChange={e => scene.updatePose3DState(s => { s.body.head_scale = Number(e.target.value); s.body.preset = 'custom' }, 'pose3d-body-head')} />
          <small>{state.body.head_scale.toFixed(2)}</small>
        </label>
        <label className="pose3d-slider-row"><span>胸部曲线</span>
          <input type="range" min={-0.02} max={0.055} step={0.002} value={state.body.bust}
            onChange={e => scene.updatePose3DState(s => { s.body.bust = Number(e.target.value); s.body.preset = 'custom' }, 'pose3d-body-bust')} />
          <small>{state.body.bust >= 0 ? '+' : ''}{Math.round(state.body.bust * 1000)}</small>
        </label>
        <label className="pose3d-slider-row"><span>腰部纤细</span>
          <input type="range" min={0.84} max={1.08} step={0.01} value={state.body.waist}
            onChange={e => scene.updatePose3DState(s => { s.body.waist = Number(e.target.value); s.body.preset = 'custom' }, 'pose3d-body-waist')} />
          <small>{state.body.waist.toFixed(2)}</small>
        </label>
        <label className="pose3d-slider-row"><span>臀部曲线</span>
          <input type="range" min={0.90} max={1.14} step={0.01} value={state.body.hip}
            onChange={e => scene.updatePose3DState(s => { s.body.hip = Number(e.target.value); s.body.preset = 'custom' }, 'pose3d-body-hip')} />
          <small>{state.body.hip.toFixed(2)}</small>
        </label>
        <label className="pose3d-slider-row"><span>镜头焦距</span>
          <input type="range" min={20} max={65} step={1} value={Math.round(state.camera.fov)}
            onChange={e => scene.updatePose3DState(s => { s.camera.fov = Number(e.target.value) }, 'pose3d-fov')} />
          <small>{Math.round(state.camera.fov)}°</small>
        </label>
        <div className="scene-grid2">
          <label className="field"><span>3D 控制模型</span>
            <select value={pose3d.model} onChange={e => scene.updatePose3D(p => { p.model = e.target.value as Pose3DModel })}>
              <option value={ANIMA_3DPOSE_OUTLINE}>outline_7000（4px 轮廓，推荐）</option>
              <option value={ANIMA_3DPOSE_0PX}>6200（无轮廓）</option>
            </select>
          </label>
          <NumberField label="开始时机" value={pose3d.start} min={0} max={pose3d.end} step={0.05}
            onChange={value => scene.updatePose3D(p => { p.start = Math.min(p.end, value ?? 0) }, 'pose3d-start')} />
        </div>
      </div>
    </details>
  </div>
})

const BaseAndRepaintPanel = observer(({ store, scene }: { store: ComfyStore; scene: SceneStore }) => {
  const d = scene.draft
  const set = scene.update
  const base = d.base
  const nai = d.novelai
  const [noBaseMode, setNoBaseMode] = useState<'upload' | 'direct'>('direct')
  const replaceInput = useRef<HTMLInputElement>(null)
  const activeMode = base ? 'loaded' : nai ? 'novelai' : d.figures.length > 1 ? 'upload' : scene.pose3dActive ? 'pose3d' : noBaseMode
  const activeRepaint = base ?? nai
  const animaRoute: AnimaRepaintMode = activeRepaint?.repaint_mode ?? 'regional'

  const switchBaseMode = (mode: 'upload' | 'novelai' | 'direct' | 'pose3d') => {
    if (mode === 'pose3d') {
      scene.usePose3DMode(index => window.confirm(`切换到 3D 姿势单人直出？将只保留人物 ${index + 1}，移除其他人物（可撤销）。`))
      return
    }
    if (mode === 'direct') {
      if (scene.useDirectMode(index => window.confirm(`切换到单人直出？将只保留人物 ${index + 1}，移除其他人物（可撤销）。`))) setNoBaseMode('direct')
      return
    }
    scene.clearMessages()
    if (mode === 'novelai') {
      if (!d.novelai || d.pose3d?.enabled) set(draft => {
        if (!draft.novelai) { draft.novelai = defaultNovelAi(); draft.face_detail.enabled = true }
        if (draft.pose3d?.enabled) draft.pose3d.enabled = false
      })
    } else {
      setNoBaseMode('upload')
      if (d.novelai || d.pose3d?.enabled) set(draft => {
        draft.novelai = null
        if (draft.pose3d?.enabled) draft.pose3d.enabled = false
      })
    }
  }

  return <>
    <section className="scene-section" data-step="base" aria-label="底图来源">
      <div className="scene-sec-head"><h3>底图来源</h3></div>
      {base ? <div className="scene-base-card">
        <img src={webPath(baseImagePath(base, true))} alt="当前底图" />
        <div className="scene-base-card-info">
          <strong>{base.comfy_image_id ? '精修底图' : base.upload_id ? '上传底图' : 'NovelAI 底图'}</strong>
          <span className="subtle">{d.canvas.w}×{d.canvas.h}{base.inpaint ? ' · 局部精修' : ''}</span>
          <div className="comfy-actions">
            <input ref={replaceInput} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={event => {
              const file = event.target.files?.[0]; event.target.value = ''; if (file) void scene.uploadBase(file)
            }} />
            <button className="text-action" type="button" disabled={scene.acting} onClick={() => replaceInput.current?.click()}>更换图片</button>
            <button className="text-action danger" type="button" onClick={() => { if (window.confirm('移除底图？')) scene.clearBase() }}>移除底图</button>
          </div>
        </div>
      </div> : <>
        <div className="scene-seg" role="group" aria-label="作图模式">
          <button type="button" className={activeMode === 'upload' ? 'active' : ''} onClick={() => switchBaseMode('upload')}>上传底图</button>
          <button type="button" className={activeMode === 'novelai' ? 'active' : ''} onClick={() => switchBaseMode('novelai')}>NovelAI 自动</button>
          <button type="button" className={activeMode === 'direct' ? 'active' : ''} onClick={() => switchBaseMode('direct')}>单人直出</button>
          <button type="button" className={activeMode === 'pose3d' ? 'active' : ''} onClick={() => switchBaseMode('pose3d')}>3D 姿势</button>
        </div>
        {activeMode === 'upload' && <BaseUploadPicker scene={scene} />}
        {activeMode === 'novelai' && <NovelAiSettings store={store} scene={scene} />}
        {activeMode === 'pose3d' && <Pose3DSettingsPanel scene={scene} />}
      </>}
    </section>

    {activeRepaint && <section className="scene-section" data-step="base" aria-label="重绘与细化">
      <h3>重绘与细化</h3>
      {!base?.inpaint && d.figures.length > 1 && <div className="scene-stack">
        <span className="scene-mini-label">Anima 多人路线</span>
        <div className="scene-seg" role="group" aria-label="Anima 重绘路线">
          <button type="button" className={animaRoute === 'regional' ? 'active' : ''} onClick={() => set(draft => {
            if (draft.base) draft.base.repaint_mode = 'regional'
            else if (draft.novelai) draft.novelai.repaint_mode = 'regional'
          })}>区域轻锁（推荐）</button>
          <button type="button" className={animaRoute === 'seq_inpaint' ? 'active' : ''} onClick={() => set(draft => {
            if (draft.base) draft.base.repaint_mode = 'seq_inpaint'
            else if (draft.novelai) draft.novelai.repaint_mode = 'seq_inpaint'
          })}>逐人局部重绘</button>
        </div>
      </div>}
      <div className="scene-grid2">
        <NumberField label="重绘强度" value={activeRepaint.denoise} min={0.05} max={1} step={0.05} onChange={value => set(draft => {
          if (draft.base) draft.base.denoise = value ?? ANIMA_BASE_DENOISE
          else if (draft.novelai) draft.novelai.denoise = value ?? ANIMA_BASE_DENOISE
        }, 'base-denoise')} />
        <NumberField label="放大倍数（1＝不放大）" value={activeRepaint.upscale} min={1} max={2} step={0.05} onChange={value => set(draft => {
          if (draft.base) draft.base.upscale = value ?? 1.5
          else if (draft.novelai) draft.novelai.upscale = value ?? 1.5
        }, 'base-upscale')} />
        {activeRepaint.upscale > 1 && <NumberField label="放大后重绘强度" value={activeRepaint.upscale_denoise} min={0.05} max={1} step={0.05} onChange={value => set(draft => {
          if (draft.base) draft.base.upscale_denoise = value ?? ANIMA_UPSCALE_DENOISE
          else if (draft.novelai) draft.novelai.upscale_denoise = value ?? ANIMA_UPSCALE_DENOISE
        }, 'base-upscale-denoise')} />}
      </div>
      <div className="scene-toggle-grid">
        {activeRepaint.upscale > 1 && <Check label="AI 放大 (4x-AnimeSharp)" checked={!!activeRepaint.upscale_model} onChange={value => set(draft => {
          const model = value ? DEFAULT_UPSCALE_MODEL : ''
          if (draft.base) draft.base.upscale_model = model
          else if (draft.novelai) draft.novelai.upscale_model = model
        })} />}
        <Check label="脸部细化" checked={d.face_detail.enabled} onChange={value => set(draft => { draft.face_detail.enabled = value })} />
        <Check label="手部细化" checked={d.hand_detail.enabled} onChange={value => set(draft => { draft.hand_detail.enabled = value })} />
        {base && <Check label="局部精修（框外原图不变）" checked={Boolean(base.inpaint)} onChange={value => scene.setInpaint(value)} />}
      </div>
      <details className="scene-subdetails">
        <summary>
          结构锁与细化参数 · {d.structure.enabled ? `锁 ${d.structure.strength}→${d.structure.upscale_strength ?? 0.45}` : '锁关'} · {d.face_detail.enabled ? '修脸开' : '修脸关'}
        </summary>
        <div className="scene-stack">
          <Check label="LLLite 线稿轻锁" checked={d.structure.enabled} onChange={value => set(draft => { draft.structure.enabled = value })} />
          {d.structure.enabled && <>
            <label className="field"><span>锁定阶段</span><select value={d.structure.passes}
              onChange={event => { const value = event.target.value as 'both' | 'upscale'; set(draft => { draft.structure.passes = value }) }}>
              <option value="both">两遍都锁（最贴底图）</option>
              <option value="upscale">仅放大遍锁（初遍更自由）</option>
            </select></label>
            <div className="scene-grid2">
              <NumberField label="初遍锁强度" value={d.structure.strength} min={0} max={2} step={0.02} onChange={value => set(draft => { draft.structure.strength = value ?? 0.28 }, 'structure-strength')} />
              <NumberField label="初遍锁结束" value={d.structure.end} min={0} max={1} step={0.05} onChange={value => set(draft => { draft.structure.end = value ?? 0.45 }, 'structure-end')} />
              <NumberField label="放大遍锁强度" value={d.structure.upscale_strength ?? 0.45} min={0} max={2} step={0.05} onChange={value => set(draft => { draft.structure.upscale_strength = value ?? 0.45 }, 'structure-up-strength')} />
              <NumberField label="放大遍锁结束" value={d.structure.upscale_end ?? 0.65} min={0} max={1} step={0.05} onChange={value => set(draft => { draft.structure.upscale_end = value ?? 0.65 }, 'structure-up-end')} />
              <NumberField label="Canny 低阈值" value={d.structure.low} min={0.01} max={0.99} step={0.02} onChange={value => set(draft => { draft.structure.low = value ?? 0.17; draft.structure.high = Math.max(draft.structure.high, draft.structure.low) }, 'structure-low')} />
              <NumberField label="Canny 高阈值" value={d.structure.high} min={0.01} max={0.99} step={0.02} onChange={value => set(draft => { draft.structure.high = value ?? 0.45; draft.structure.low = Math.min(draft.structure.low, draft.structure.high) }, 'structure-high')} />
            </div>
          </>}
          {activeRepaint.upscale > 1 && <Check label="同时保存放大前第一遍结果" checked={d.keep_first_pass} onChange={value => set(draft => { draft.keep_first_pass = value })} />}
          {base?.inpaint && <NumberField label="精修边缘羽化" value={base.feather ?? DEFAULT_FEATHER} min={0} max={0.2} step={0.01}
            onChange={value => set(draft => { if (draft.base) draft.base.feather = value ?? DEFAULT_FEATHER }, 'base-feather')} />}
          {d.face_detail.enabled && <div className="scene-grid3">
            <NumberField label="修脸强度" value={d.face_detail.denoise} min={0.05} max={1} step={0.02} onChange={value => set(draft => { draft.face_detail.denoise = value ?? 0.42 }, 'face-denoise')} />
            <NumberField label="修脸步数" value={d.face_detail.steps} min={1} max={150} integer onChange={value => set(draft => { draft.face_detail.steps = value ?? 20 }, 'face-steps')} />
            <NumberField label="检测阈值" value={d.face_detail.threshold} min={0.05} max={0.95} step={0.05} onChange={value => set(draft => { draft.face_detail.threshold = value ?? 0.4 }, 'face-threshold')} />
          </div>}
          {d.hand_detail.enabled && <div className="scene-grid3">
            <NumberField label="修手强度" value={d.hand_detail.denoise} min={0.05} max={1} step={0.05} onChange={value => set(draft => { draft.hand_detail.denoise = value ?? 0.4 }, 'hand-denoise')} />
            <NumberField label="修手步数" value={d.hand_detail.steps} min={1} max={150} integer onChange={value => set(draft => { draft.hand_detail.steps = value ?? 20 }, 'hand-steps')} />
            <NumberField label="检测阈值" value={d.hand_detail.threshold} min={0.05} max={0.95} step={0.05} onChange={value => set(draft => { draft.hand_detail.threshold = value ?? 0.3 }, 'hand-threshold')} />
          </div>}
        </div>
      </details>
    </section>}

    {!activeRepaint && d.figures.length <= 1 && <section className="scene-section" data-step="base" aria-label="直出放大与细化">
      <h3>放大与细化</h3>
      <div className="scene-toggle-grid">
        <Check label="1.5× AI 放大重绘" checked={d.repaint.mode !== 'off'} onChange={value => set(draft => { draft.repaint.mode = value ? 't4' : 'off' })} />
        <Check label="脸部细化" checked={d.face_detail.enabled} onChange={value => set(draft => { draft.face_detail.enabled = value })} />
        <Check label="手部细化" checked={d.hand_detail.enabled} onChange={value => set(draft => { draft.hand_detail.enabled = value })} />
        {d.repaint.mode !== 'off' && <Check label="保留放大前原图" checked={d.keep_first_pass} onChange={value => set(draft => { draft.keep_first_pass = value })} />}
      </div>
      {d.repaint.mode !== 'off' && <div className="scene-grid2">
        <NumberField label="放大倍数" value={d.repaint.scale} min={1} max={2} step={0.05} onChange={value => set(draft => { draft.repaint.scale = value ?? 1.5 }, 'scale')} />
        <NumberField label="放大重绘强度" value={d.repaint.passes[0] ?? 0.35} min={0.05} max={1} step={0.05} onChange={value => set(draft => { draft.repaint.passes = [value ?? 0.35] }, 'pass-0')} />
      </div>}
    </section>}

  </>
})

// Right Panel B: Style & Sampler ----------------------------------------------------------
const ScenePrompts = observer(({ store }: { store: ComfyStore }) => {
  const scene = store.scene
  const wide = !scene.positionsMode && !scene.draft.base && !scene.pose3dActive
  return <section className="scene-section" data-step="style" aria-label="场景与负向提示词">
    <ScenePromptField client={store.client} label="场景提示词" rows={wide ? 7 : 4} maxLength={20000} value={scene.draft.base_prompt} placeholder="2girls, outdoors, sunset..."
      onChange={value => scene.update(draft => { draft.base_prompt = value }, 'base')} />
    <ScenePromptField client={store.client} label="负向提示词" rows={wide ? 8 : 5} maxLength={20000} value={scene.draft.negative}
      onChange={value => scene.update(draft => { draft.negative = value }, 'negative')} />
    {scene.draft.figures.length > 1 && <Check label="多人特征自动互斥" checked={scene.draft.conflict_negatives === 'auto'}
      onChange={value => scene.update(draft => { draft.conflict_negatives = value ? 'auto' : 'off' })} />}
  </section>
})

const StyleAndSamplerPanel = observer(({ store, scene }: { store: ComfyStore; scene: SceneStore }) => {
  const d = scene.draft
  const set = scene.update
  const styleOptions = store.loras.filter(item => item.arch === 'anima' && item.kind !== 'character')
  const styleTrigger = (name: string | null) => /^aoqistyle(?:[_.-]|$)/i.test(name ?? '') ? 'aoqistyle' : ''
  const suggestedTrigger = styleTrigger(d.style.lora)
  return <section className="scene-section" data-step="style" aria-label="画风与提示词">
    <StylePresetBar<ComfyStyleSettings> client={store.client} target="comfy" model={d.sampler.checkpoint}
      capture={() => ({
        kind: 'comfy', lora: d.style.lora, strength: d.style.strength, trigger: d.style.trigger,
        negative_lora: d.style.negative_lora ?? null, negative_strength: d.style.negative_strength ?? 0,
        quality: d.quality, negative: d.negative, steps: d.sampler.steps, cfg: d.sampler.cfg, sampler: d.sampler.name, scheduler: d.sampler.scheduler,
      })}
      apply={settings => set(draft => {
        draft.style = {
          lora: settings.lora, strength: settings.strength, trigger: settings.trigger,
          ...(settings.negative_lora ? { negative_lora: settings.negative_lora, negative_strength: settings.negative_strength ?? 0 } : {}),
        }
        draft.quality = settings.quality; draft.negative = settings.negative
        draft.sampler.steps = settings.steps; draft.sampler.cfg = settings.cfg; draft.sampler.scheduler = settings.scheduler
        draft.sampler.name = draft.base ? settings.sampler.replace(/_ancestral(_cfg_pp)?$/, '') || 'euler' : settings.sampler
      })} />
    <div className="scene-grid2">
      <label className="field"><span>画风 LoRA</span><select value={d.style.lora ?? ''} onChange={event => {
        const name = event.target.value || null
        set(draft => { draft.style.lora = name; draft.style.trigger = styleTrigger(name) }, 'style-lora')
      }}>
        <option value="">无</option>
        {d.style.lora && !styleOptions.some(item => item.file_name === d.style.lora) && <option value={d.style.lora}>{d.style.lora}</option>}
        {styleOptions.map(item => <option key={item.sha256} value={item.file_name}>{loraLabel(item)}</option>)}
      </select></label>
      <NumberField label="画风强度" value={d.style.strength} min={-4} max={4} step={0.05} onChange={value => set(draft => { draft.style.strength = value ?? 1 }, 'style-strength')} />
    </div>
    <label className="field"><span>画风触发词</span><input value={d.style.trigger} maxLength={200} onChange={event => { const value = event.target.value; set(draft => { draft.style.trigger = value }, 'trigger') }} /></label>
    {d.style.lora && <small className="subtle" aria-live="polite">{suggestedTrigger ? `推荐触发词：${suggestedTrigger}（可修改）` : '触发词未登记，可按模型说明填写。'}</small>}
    <div className="scene-grid2">
      <label className="field"><span>全局默认去画风负权（可选，角色未单独设时生效）</span>
        <select value={d.style.negative_lora ?? ''}
          onChange={event => {
            const value = event.target.value.trim() || null
            set(draft => {
              draft.style.negative_lora = value
              if (value && !draft.style.negative_strength) draft.style.negative_strength = -1
              if (!value) draft.style.negative_strength = 0
            }, 'neg-lora')
          }}><option value="">无</option><StripModelOptions current={d.style.negative_lora} /></select></label>
      <NumberField label="负权强度" value={d.style.negative_strength ?? 0} min={-4} max={4} step={0.1} disabled={!d.style.negative_lora}
        onChange={value => set(draft => { draft.style.negative_strength = value ?? 0 }, 'neg-strength')} />
    </div>
    <details className="scene-subdetails">
      <summary>采样与底模 · {d.sampler.steps}步 · CFG {d.sampler.cfg} · {d.sampler.name}</summary>
      <div className="scene-stack">
        <div className="scene-grid2">
          <NumberField label="步数" value={d.sampler.steps} min={1} max={150} integer onChange={value => set(draft => { draft.sampler.steps = value ?? 32 }, 'steps')} />
          <NumberField label="CFG" value={d.sampler.cfg} min={0} max={30} step={0.5} onChange={value => set(draft => { draft.sampler.cfg = value ?? 4.5 }, 'cfg')} />
          <label className="field"><span>采样器</span><input value={d.sampler.name} maxLength={64} onChange={event => { const value = event.target.value.trim(); set(draft => { draft.sampler.name = value }, 'sampler') }} /></label>
          <label className="field"><span>调度器</span><input value={d.sampler.scheduler} maxLength={64} onChange={event => { const value = event.target.value.trim(); set(draft => { draft.sampler.scheduler = value }, 'scheduler') }} /></label>
        </div>
        <ScenePromptField client={store.client} label="质量词" rows={3} maxLength={2000} value={d.quality}
          onChange={value => set(draft => { draft.quality = value }, 'quality')} />
        <span className="subtle">{d.sampler.checkpoint}</span>
      </div>
    </details>
  </section>
})

// Sticky Run Footer -----------------------------------------------------------------------
const AUTO_STATUS: Record<ComfySceneAuto['status'], string> = {
  generating: 'NovelAI 生成底图中…', repainting: '加入 ComfyUI 队列…', completed: '已加入队列', failed: '失败',
}

const AutoChains = observer(({ scene }: { scene: SceneStore }) => {
  const recent = scene.autos.slice(0, 3)
  if (!recent.length) return null
  return <ul className="scene-autos" aria-label="NovelAI 自动底图任务">{recent.map(chain => <li key={chain.id}>
    <strong>{chain.name}</strong> · {AUTO_STATUS[chain.status]}
    {chain.status === 'completed' && `（${chain.run_ids.length} 个）`}
    {chain.status === 'failed' && chain.error_message && `：${chain.error_message}`}
  </li>)}</ul>
})

const RunFooter = observer(({ store, scene, onOpenGpu }: { store: ComfyStore; scene: SceneStore; onOpenGpu?: () => void }) => {
  const d = scene.draft
  const set = scene.update
  const missing = scene.serverCheck && !scene.serverCheck.ready
    ? [`服务器缺少：${[...scene.serverCheck.missing_nodes, ...scene.serverCheck.missing_models].join('、')}`]
    : []
  const alerts = [...scene.problems, ...scene.warnings, ...(scene.compiled?.warnings ?? []), ...missing]
  return <footer className="scene-right-footer" data-step="run" aria-label="提交作图">
    {alerts.length > 0 && <div className="scene-footer-alerts">{alerts.map((text, idx) => <p key={idx} className="scene-warning">⚠ {text}</p>)}</div>}
    <AutoChains scene={scene} />
    <ActiveRuns store={store} />
    <div className="scene-footer-params">
      <NumberField label="张数" value={d.count} min={1} max={500} integer onChange={value => set(draft => { draft.count = value ?? 1 }, 'count')} />
      <label className="field"><span>种子</span><select value={d.seeds.mode} onChange={event => { const value = event.target.value as typeof d.seeds.mode; set(draft => { draft.seeds.mode = value }) }}>
        <option value="random">随机</option><option value="increment">递增</option><option value="fixed">固定</option></select></label>
      {d.seeds.mode !== 'random' && <NumberField label="基准值" value={d.seeds.value} min={0} max={Number.MAX_SAFE_INTEGER} integer allowEmpty placeholder="随机"
        onChange={value => set(draft => { draft.seeds.value = value }, 'seed')} />}
    </div>
    <div className="scene-footer-actions">
      <button className="text-action danger" type="button" title="恢复默认设置（可撤销）"
        onClick={() => { if (window.confirm('清空场景，恢复全部默认设置？（可撤销）')) scene.resetDraft() }}>重置</button>
      <span className="action-spacer" />
      <button className="secondary" type="button" disabled={scene.acting} onClick={() => void scene.checkWorkflow(store.serverId || undefined)}
        title={store.serverId ? '检查工作流并核对 Colab 节点和模型是否就绪' : '静态编译检查节点和提示词'}>检查</button>
      {store.serverId
        ? <button className="primary scene-go-btn" type="button" disabled={scene.acting || store.acting} onClick={() => void scene.run(store.serverId)}>
            <Play size={15} aria-hidden="true" /> 开始作图
          </button>
        : <button className="primary scene-go-btn" type="button" onClick={() => onOpenGpu?.()}>
            <Server size={15} aria-hidden="true" /> 先连接 Colab GPU
          </button>}
    </div>
  </footer>
})
