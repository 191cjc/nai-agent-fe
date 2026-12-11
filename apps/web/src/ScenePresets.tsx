import { useState } from 'react'
import { observer } from 'mobx-react-lite'
import { Plus, Save, Trash2, X } from 'lucide-react'
import type { ComfyCharacterPreset, ComfyCharacterPresetInput, ComfyLora } from './comfy-api'
import { canvasForAspect, loraSiblingVariants, loraVariantKind, splitActionTags } from './scene-geometry'
import type { SceneStore } from './scene-store'
import { SkeletonPreview } from './SkeletonEditor'

/** Built-in and own pose presets: load, save current, overwrite, rename, delete. */
export const PosePresetDrawer = observer(({ scene, onClose }: { scene: SceneStore; onClose: () => void }) => {
  const [name, setName] = useState('')
  const builtins = scene.poses.filter(item => item.builtin)
  const own = scene.poses.filter(item => !item.builtin)
  const card = (preset: typeof scene.poses[number]) => {
    const canvas = { ...canvasForAspect(preset.aspect_w, preset.aspect_h), line_width: preset.line_width }
    return <div key={preset.id} className="scene-pose-card">
      <button type="button" className="scene-pose-load" title="加载：替换骨架、画布比例（与非空的场景提示词）；角色分配按顺序保留"
        onClick={() => { scene.loadPose(preset); onClose() }}>
        <SkeletonPreview className="scene-pose-thumb" scene={{ canvas, figures: preset.figures }} />
        <strong>{preset.name}</strong><span>{preset.figures.length} 人 · {canvas.w}×{canvas.h}</span>
      </button>
      {!preset.builtin && <div className="comfy-actions">
        <button className="text-action" type="button" disabled={scene.acting} onClick={() => {
          const next = window.prompt('新名称', preset.name)?.trim()
          if (next && next !== preset.name) void scene.renamePose(preset.id, next.slice(0, 200))
        }}>重命名</button>
        <button className="text-action" type="button" disabled={scene.acting || !scene.draft.figures.length}
          onClick={() => { if (window.confirm(`用当前骨架覆盖「${preset.name}」？`)) void scene.overwritePose(preset.id) }}>用当前覆盖</button>
        <button className="text-action danger" type="button" disabled={scene.acting}
          onClick={() => { if (window.confirm(`删除姿势「${preset.name}」？`)) void scene.deletePose(preset.id) }}>删除</button>
      </div>}
    </div>
  }
  return <section className="scene-drawer" aria-label="姿势预设">
    <div className="comfy-card-head"><strong>姿势预设</strong><span className="subtle">加载替换骨架与画布比例，保留人物角色分配（可撤销）</span>
      <button className="icon-button" type="button" aria-label="关闭姿势预设" onClick={onClose}><X size={16} aria-hidden="true" /></button></div>
    <form className="comfy-actions" onSubmit={event => { event.preventDefault(); if (name.trim()) void scene.savePose(name.trim()).then(saved => { if (saved) setName('') }) }}>
      <input value={name} maxLength={200} placeholder="新姿势名称" aria-label="新姿势名称" onChange={event => setName(event.target.value)} />
      <button className="secondary" type="submit" disabled={scene.acting || !name.trim() || !scene.draft.figures.length}><Save size={14} aria-hidden="true" /> 保存当前骨架</button>
    </form>
    {own.length > 0 && <><h4>我的姿势</h4><div className="scene-pose-grid">{own.map(card)}</div></>}
    <h4>内置姿势</h4>
    <div className="scene-pose-grid">{builtins.map(card)}</div>
    {!scene.poses.length && <p className="subtle">还没有读取到姿势预设，请点右上角刷新。</p>}
  </section>
})

const EMPTY_CHARACTER: ComfyCharacterPresetInput = {
  name: '', lora_name: null, anima_lora_name: null, anima_negative_lora: null, trigger: '',
  strength: 0.7, anima_strength: 1, anima_negative_strength: -1, positive: '', negative: '',
}

/** Library label shown next to a LoRA file name in pickers. */
export function loraLabel(item: ComfyLora): string {
  const arch = item.arch === 'anima' ? 'Anima' : item.arch === 'sdxl' ? 'SDXL' : '其他'
  return item.display_name ? `[${arch}] ${item.display_name} · ${item.file_name}` : `[${arch}] ${item.file_name}`
}

const loraShortName = (fileName: string | null | undefined, loras: ComfyLora[]) => {
  if (!fileName) return '—'
  return loras.find(item => item.file_name === fileName)?.display_name || fileName
}

const stripModels = [
  ['gpt_style_anima_1210.safetensors', 'GPT 去画风'],
  ['gemini_style_anima_1211.safetensors', 'Gemini 去画风'],
] as const

export function StripModelOptions({ current }: { current?: string | null }) {
  return <>
    {current && !stripModels.some(([name]) => name === current) && <option disabled value={current}>原设置 · {current}</option>}
    {stripModels.map(([name, label]) => <option key={name} value={name}>{label}</option>)}
  </>
}

export function CharacterForm({ scene, loras, preset, defaults, lockLora = false, onSaved, onDone }: {
  scene: SceneStore; loras: ComfyLora[]; preset: ComfyCharacterPreset | null
  defaults?: Partial<ComfyCharacterPresetInput>; lockLora?: boolean | 'anima' | 'sdxl'
  onSaved?: (preset: ComfyCharacterPreset) => void; onDone: () => void
}) {
  const [input, setInput] = useState<ComfyCharacterPresetInput>(preset
    ? {
        name: preset.name, lora_name: preset.lora_name, anima_lora_name: preset.anima_lora_name ?? null,
        anima_negative_lora: preset.anima_negative_lora ?? null,
        trigger: preset.trigger, strength: preset.strength, anima_strength: preset.anima_strength ?? 1,
        anima_negative_strength: preset.anima_negative_strength ?? -1,
        positive: preset.positive, negative: preset.negative,
      }
    : { ...EMPTY_CHARACTER, ...defaults })
  const set = <K extends keyof ComfyCharacterPresetInput>(key: K, value: ComfyCharacterPresetInput[K]) => setInput(current => ({ ...current, [key]: value }))
  const animaLoras = loras.filter(item => item.arch === 'anima')
  const sdxlLoras = loras.filter(item => item.arch !== 'anima')
  const siblings = loraSiblingVariants(input.anima_lora_name, loras)
  const missingAnima = input.anima_lora_name && loras.length > 0 && !loras.some(item => item.file_name === input.anima_lora_name)
  const missingNeg = input.anima_negative_lora && loras.length > 0 && !loras.some(item => item.file_name === input.anima_negative_lora)
  const missingSdxl = input.lora_name && loras.length > 0 && !loras.some(item => item.file_name === input.lora_name)
  const found = splitActionTags(input.positive)
  const lockAnima = lockLora === 'anima'
  const lockSdxl = lockLora === true || lockLora === 'sdxl'
  return <form className="scene-character-form" onSubmit={event => {
    event.preventDefault()
    void scene.saveCharacter({ ...input, name: input.name.trim() }, preset?.id).then(saved => { if (saved) { onSaved?.(saved); onDone() } })
  }}>
    <div className="comfy-row">
      <label className="field"><span>名称</span><input required maxLength={200} value={input.name} onChange={event => set('name', event.target.value)} /></label>
      <label className="field"><span>触发词（两套底模共用）</span><input maxLength={200} value={input.trigger} onChange={event => set('trigger', event.target.value)} /></label>
    </div>
    <div className="comfy-row">
      <label className="field"><span>Anima LoRA（主力，留空＝无）</span>
        <input list="scene-anima-loras" maxLength={160} value={input.anima_lora_name ?? ''} placeholder="无 Anima LoRA" readOnly={lockAnima}
          onChange={event => set('anima_lora_name', event.target.value.trim() || null)} /></label>
      <label className="field"><span>Anima 默认强度</span><input type="number" min={-4} max={4} step={0.05} value={input.anima_strength ?? 1}
        onChange={event => { const value = Number(event.target.value); if (event.target.value !== '' && Number.isFinite(value)) set('anima_strength', value) }} /></label>
    </div>
    {!lockAnima && siblings.length > 1 && <div className="lora-variant-bar">
      <span className="scene-mini-label">默认选用版本（出图时仍可按人物随时切换完整/切片）</span>
      <div className="scene-seg" role="group" aria-label="预设默认 LoRA 版本">
        {siblings.map(opt => <button key={opt.kind} type="button"
          className={input.anima_lora_name === opt.fileName ? 'active' : ''}
          title={opt.fileName}
          onClick={() => setInput(cur => ({
            ...cur, anima_lora_name: opt.fileName,
            ...(opt.kind !== 'full' ? { anima_negative_lora: null } : {}),
          }))}>{opt.label}</button>)}
      </div>
    </div>}
    <div className="comfy-row">
      <label className="field"><span>Anima 专属去画风负权 LoRA（GPT / Gemini，留空＝不用）</span>
        <select value={input.anima_negative_lora ?? ''}
          onChange={event => {
            const val = event.target.value.trim() || null
            setInput(cur => ({ ...cur, anima_negative_lora: val, ...(val && !cur.anima_negative_strength ? { anima_negative_strength: -1 } : {}) }))
          }}><option value="">无</option><StripModelOptions current={input.anima_negative_lora} /></select></label>
      <label className="field"><span>负权强度</span><input type="number" min={-4} max={4} step={0.1}
        disabled={!input.anima_negative_lora} value={input.anima_negative_strength ?? -1}
        onChange={event => { const value = Number(event.target.value); if (event.target.value !== '' && Number.isFinite(value)) set('anima_negative_strength', value) }} /></label>
    </div>
    <div className="comfy-row">
      <label className="field"><span>SDXL / NoobAI LoRA（旧版兼容，留空＝无）</span>
        <input list="scene-sdxl-loras" maxLength={160} value={input.lora_name ?? ''} placeholder="无 SDXL LoRA" readOnly={lockSdxl}
          onChange={event => set('lora_name', event.target.value.trim() || null)} /></label>
      <label className="field"><span>SDXL 默认强度</span><input type="number" min={-4} max={4} step={0.05} value={input.strength}
        onChange={event => { const value = Number(event.target.value); if (event.target.value !== '' && Number.isFinite(value)) set('strength', value) }} /></label>
    </div>
    <datalist id="scene-anima-loras">{(animaLoras.length ? animaLoras : loras).map(item => <option key={item.sha256} value={item.file_name} label={loraLabel(item)} />)}</datalist>
    <datalist id="scene-sdxl-loras">{(sdxlLoras.length ? sdxlLoras : loras).map(item => <option key={item.sha256} value={item.file_name} label={loraLabel(item)} />)}</datalist>
    {(missingAnima || missingNeg || missingSdxl) && <p className="subtle">⚠ {[missingAnima && input.anima_lora_name, missingNeg && input.anima_negative_lora, missingSdxl && input.lora_name].filter(Boolean).join('、')} 不在本机 LoRA 库中；仅当远端 GPU 已有该文件时可用。</p>}
    <label className="field comfy-text-field"><span>外观特征词（Anima / NoobAI 共用，只写外貌服装，动作写在人物栏）</span>
      <textarea rows={3} maxLength={20000} value={input.positive} onChange={event => set('positive', event.target.value)} /></label>
    {found.actions.length > 0 && <p className="alert">含动作或构图词：{found.actions.join(', ')}
      <button className="text-action" type="button" onClick={() => set('positive', found.features)}>移除这些词</button></p>}
    <label className="field comfy-text-field"><span>角色负向词（可选）</span>
      <textarea rows={2} maxLength={20000} value={input.negative} onChange={event => set('negative', event.target.value)} /></label>
    <div className="comfy-actions">
      <button className="primary" type="submit" disabled={scene.acting || !input.name.trim()}>保存</button>
      <button className="text-action" type="button" onClick={onDone}>取消</button>
    </div>
  </form>
}

/** List/create/edit/delete character presets (shared features + dual Anima/SDXL LoRA slots). */
export const CharacterPresetManager = observer(({ scene, loras, onClose }: { scene: SceneStore; loras: ComfyLora[]; onClose: () => void }) => {
  const [editing, setEditing] = useState<{ preset: ComfyCharacterPreset | null } | null>(null)
  return <section className="scene-drawer" aria-label="角色预设">
    <div className="comfy-card-head"><strong>角色预设</strong><span className="subtle">一套特征词共用，分别绑定 Anima / SDXL LoRA；触发词在启用 LoRA 时自动添加</span>
      <button className="secondary" type="button" onClick={() => setEditing({ preset: null })}><Plus size={14} aria-hidden="true" /> 新建</button>
      <button className="icon-button" type="button" aria-label="关闭角色预设" onClick={onClose}><X size={16} aria-hidden="true" /></button></div>
    {scene.charactersWithActions.length > 0 && <p className="alert">{scene.charactersWithActions.map(item => `「${item.name}」`).join('')} 的特征里混有动作词。
      <button className="text-action" type="button" disabled={scene.acting} onClick={() => void scene.cleanCharacterActions()}>一键移除</button></p>}
    {editing && !editing.preset && <CharacterForm scene={scene} loras={loras} preset={null} onDone={() => setEditing(null)} />}
    <table className="comfy-table"><thead><tr><th>名称</th><th>Anima LoRA</th><th>SDXL LoRA</th><th>触发词</th><th>特征</th><th /></tr></thead><tbody>
      {scene.characters.map(preset => editing?.preset?.id === preset.id
        ? <tr key={preset.id}><td colSpan={6}><CharacterForm scene={scene} loras={loras} preset={preset} onDone={() => setEditing(null)} /></td></tr>
        : <tr key={preset.id}>
            <td><strong>{preset.name}</strong></td>
            <td title={preset.anima_lora_name ?? undefined}>{preset.anima_lora_name
              ? <>
                  {loraShortName(preset.anima_lora_name, loras)} <small className="subtle">×{preset.anima_strength ?? 1}</small>
                  {loraVariantKind(preset.anima_lora_name) !== 'full' && <> <span className="scene-fig-tag ok">{loraVariantKind(preset.anima_lora_name) === 'combobody' ? '切片' : '×0.2'}</span></>}
                  {preset.anima_negative_lora && <div className="subtle">负权 {loraShortName(preset.anima_negative_lora, loras)} {preset.anima_negative_strength ?? -1}</div>}
                </>
              : <span className="subtle">{scene.animaLoraFor(preset) || '—'}</span>}</td>
            <td title={preset.lora_name ?? undefined}>{preset.lora_name ? <>{loraShortName(preset.lora_name, loras)} <small className="subtle">×{preset.strength}</small></> : <span className="subtle">—</span>}</td>
            <td><code>{preset.trigger || '—'}</code></td>
            <td className="scene-ellipsis" title={preset.positive}>{splitActionTags(preset.positive).actions.length > 0 && <span className="alert-inline">⚠ </span>}{preset.positive}</td>
            <td className="scene-row-actions"><button className="text-action" type="button" onClick={() => setEditing({ preset })}>编辑</button>
              <button className="icon-button danger" type="button" aria-label={`删除 ${preset.name}`} disabled={scene.acting}
                onClick={() => { if (window.confirm(`删除角色预设「${preset.name}」？使用它的人物会改为无 LoRA。`)) void scene.deleteCharacter(preset.id) }}><Trash2 size={14} aria-hidden="true" /></button></td></tr>)}
    </tbody></table>
    {!scene.characters.length && <p className="subtle">还没有角色预设。</p>}
  </section>
})
