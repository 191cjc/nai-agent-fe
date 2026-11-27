import { useState } from 'react'
import { observer } from 'mobx-react-lite'
import { Plus, Save, Trash2, X } from 'lucide-react'
import type { ComfyCharacterPreset, ComfyCharacterPresetInput, ComfyLora } from './comfy-api'
import { canvasForAspect, splitActionTags } from './scene-geometry'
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
    <div className="comfy-card-head"><strong>姿势预设</strong><span className="subtle">加载会替换骨架与画布比例，角色分配按人物顺序保留，并把姿势动作写入提示词（可撤销）。</span>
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

const EMPTY_CHARACTER: ComfyCharacterPresetInput = { name: '', lora_name: null, trigger: '', strength: 0.7, positive: '', negative: '' }

/** Library label shown next to a LoRA file name in pickers. */
export function loraLabel(item: ComfyLora): string {
  return item.display_name ? `${item.display_name} · ${item.file_name}` : item.file_name
}

export function CharacterForm({ scene, loras, preset, defaults, lockLora = false, onSaved, onDone }: {
  scene: SceneStore; loras: ComfyLora[]; preset: ComfyCharacterPreset | null
  defaults?: Partial<ComfyCharacterPresetInput>; lockLora?: boolean
  onSaved?: (preset: ComfyCharacterPreset) => void; onDone: () => void
}) {
  const [input, setInput] = useState<ComfyCharacterPresetInput>(preset
    ? { name: preset.name, lora_name: preset.lora_name, trigger: preset.trigger, strength: preset.strength, positive: preset.positive, negative: preset.negative }
    : { ...EMPTY_CHARACTER, ...defaults })
  const set = <K extends keyof ComfyCharacterPresetInput>(key: K, value: ComfyCharacterPresetInput[K]) => setInput(current => ({ ...current, [key]: value }))
  const missing = input.lora_name && loras.length > 0 && !loras.some(item => item.file_name === input.lora_name)
  const found = splitActionTags(input.positive)
  return <form className="scene-character-form" onSubmit={event => {
    event.preventDefault()
    void scene.saveCharacter({ ...input, name: input.name.trim() }, preset?.id).then(saved => { if (saved) { onSaved?.(saved); onDone() } })
  }}>
    <div className="comfy-row">
      <label className="field"><span>名称</span><input required maxLength={200} value={input.name} onChange={event => set('name', event.target.value)} /></label>
      <label className="field"><span>LoRA 文件（本机库中选择或直接输入，留空＝无 LoRA）</span>
        <input list="scene-lora-names" maxLength={160} value={input.lora_name ?? ''} placeholder="无 LoRA" readOnly={lockLora} onChange={event => set('lora_name', event.target.value.trim() || null)} /></label>
      <label className="field"><span>触发词</span><input maxLength={200} value={input.trigger} onChange={event => set('trigger', event.target.value)} /></label>
      <label className="field"><span>默认强度</span><input type="number" min={-4} max={4} step={0.05} value={input.strength}
        onChange={event => { const value = Number(event.target.value); if (event.target.value !== '' && Number.isFinite(value)) set('strength', value) }} /></label>
    </div>
    <datalist id="scene-lora-names">{loras.map(item => <option key={item.sha256} value={item.file_name} label={loraLabel(item)} />)}</datalist>
    {missing && <p className="subtle">⚠ 这个文件不在本机 LoRA 库中；只有 GPU 服务器上已有该文件时才能使用。</p>}
    <label className="field comfy-text-field"><span>特征标签（只写外观：发型发色、眼睛、服装、体型等；动作和构图写在人物的「动作」里）</span>
      <textarea rows={3} maxLength={20000} value={input.positive} onChange={event => set('positive', event.target.value)} /></label>
    {found.actions.length > 0 && <p className="alert">这些是动作或构图词，不属于角色特征：{found.actions.join(', ')}
      <button className="text-action" type="button" onClick={() => set('positive', found.features)}>移除这些词</button></p>}
    <label className="field comfy-text-field"><span>负向标签（总是作为该人物的 NegPiP 负权重）</span>
      <textarea rows={2} maxLength={20000} value={input.negative} onChange={event => set('negative', event.target.value)} /></label>
    <div className="comfy-actions">
      <button className="primary" type="submit" disabled={scene.acting || !input.name.trim()}>保存</button>
      <button className="text-action" type="button" onClick={onDone}>取消</button>
    </div>
  </form>
}

/** List/create/edit/delete character presets (LoRA, trigger, strength, feature and negative tags). */
export const CharacterPresetManager = observer(({ scene, loras, onClose }: { scene: SceneStore; loras: ComfyLora[]; onClose: () => void }) => {
  const [editing, setEditing] = useState<{ preset: ComfyCharacterPreset | null } | null>(null)
  return <section className="scene-drawer" aria-label="角色预设">
    <div className="comfy-card-head"><strong>角色预设</strong><span className="subtle">触发词只在使用 LoRA 时自动加入；人物提示词里不必再写。</span>
      <button className="secondary" type="button" onClick={() => setEditing({ preset: null })}><Plus size={14} aria-hidden="true" /> 新建</button>
      <button className="icon-button" type="button" aria-label="关闭角色预设" onClick={onClose}><X size={16} aria-hidden="true" /></button></div>
    {scene.charactersWithActions.length > 0 && <p className="alert">{scene.charactersWithActions.map(item => `「${item.name}」`).join('')} 的特征标签里混有动作或构图词（如 full body、standing）。
      <button className="text-action" type="button" disabled={scene.acting} onClick={() => void scene.cleanCharacterActions()}>一键移除</button></p>}
    {editing && !editing.preset && <CharacterForm scene={scene} loras={loras} preset={null} onDone={() => setEditing(null)} />}
    <table className="comfy-table"><thead><tr><th>名称</th><th>LoRA</th><th>触发词</th><th>强度</th><th>特征</th><th /></tr></thead><tbody>
      {scene.characters.map(preset => editing?.preset?.id === preset.id
        ? <tr key={preset.id}><td colSpan={6}><CharacterForm scene={scene} loras={loras} preset={preset} onDone={() => setEditing(null)} /></td></tr>
        : <tr key={preset.id}><td>{preset.name}</td><td title={preset.lora_name ?? undefined}>{preset.lora_name ? (loras.find(item => item.file_name === preset.lora_name)?.display_name || preset.lora_name) : '无'}</td><td>{preset.trigger || '—'}</td><td>{preset.strength}</td>
          <td className="scene-ellipsis" title={preset.positive}>{splitActionTags(preset.positive).actions.length > 0 && <span className="alert-inline">⚠ 含动作词 </span>}{preset.positive}</td>
          <td className="scene-row-actions"><button className="text-action" type="button" onClick={() => setEditing({ preset })}>编辑</button>
            <button className="icon-button danger" type="button" aria-label={`删除 ${preset.name}`} disabled={scene.acting}
              onClick={() => { if (window.confirm(`删除角色预设「${preset.name}」？使用它的人物会改为无 LoRA。`)) void scene.deleteCharacter(preset.id) }}><Trash2 size={14} aria-hidden="true" /></button></td></tr>)}
    </tbody></table>
    {!scene.characters.length && <p className="subtle">还没有角色预设。</p>}
  </section>
})
