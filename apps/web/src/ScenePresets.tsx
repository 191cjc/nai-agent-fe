import { useState } from 'react'
import { observer } from 'mobx-react-lite'
import { Plus, Trash2, X } from 'lucide-react'
import type { ComfyCharacterPreset, ComfyCharacterPresetInput, ComfyLora } from './comfy-api'
import { loraSiblingVariants, loraVariantKind, splitActionTags } from './scene-geometry'
import type { SceneStore } from './scene-store'
import { BODY_PRESETS, bodyPresetLabel, defaultPose3DBody, type Pose3DBodyPreset } from './pose3d'

const EMPTY_CHARACTER: ComfyCharacterPresetInput = {
  name: '', lora_name: null, anima_lora_name: null, anima_negative_lora: null, trigger: '',
  strength: 0.7, anima_strength: 1, anima_negative_strength: -1, positive: '', negative: '',
  pose3d_body: null,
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
  defaults?: Pick<ComfyCharacterPresetInput, 'name' | 'anima_lora_name'>; lockLora?: boolean
  onSaved?: (preset: ComfyCharacterPreset) => void; onDone: () => void
}) {
  const [input, setInput] = useState<ComfyCharacterPresetInput>(preset
    ? {
        name: preset.name, lora_name: preset.lora_name, anima_lora_name: preset.anima_lora_name ?? null,
        anima_negative_lora: preset.anima_negative_lora ?? null,
        trigger: preset.trigger, strength: preset.strength, anima_strength: preset.anima_strength ?? 1,
        anima_negative_strength: preset.anima_negative_strength ?? -1,
        positive: preset.positive, negative: preset.negative,
        pose3d_body: preset.pose3d_body ? { ...preset.pose3d_body } : null,
      }
    : { ...EMPTY_CHARACTER, ...defaults })
  const set = <K extends keyof ComfyCharacterPresetInput>(key: K, value: ComfyCharacterPresetInput[K]) => setInput(current => ({ ...current, [key]: value }))
  const animaLoras = loras.filter(item => item.arch === 'anima')
  const siblings = loraSiblingVariants(input.anima_lora_name, animaLoras).filter(item => item.inLibrary)
  const missingAnima = input.anima_lora_name && !animaLoras.some(item => item.file_name === input.anima_lora_name)
  const missingNeg = input.anima_negative_lora && loras.length > 0 && !loras.some(item => item.file_name === input.anima_negative_lora)
  const found = splitActionTags(input.positive)
  return <form className="scene-character-form" onSubmit={event => {
    event.preventDefault()
    void scene.saveCharacter({ ...input, name: input.name.trim() }, preset?.id).then(saved => { if (saved) { onSaved?.(saved); onDone() } })
  }}>
    <div className="comfy-row">
      <label className="field"><span>名称</span><input required maxLength={200} value={input.name} onChange={event => set('name', event.target.value)} /></label>
      <label className="field"><span>触发词</span><input maxLength={200} value={input.trigger} onChange={event => set('trigger', event.target.value)} /></label>
    </div>
    <div className="comfy-row">
      <label className="field"><span>Anima LoRA</span>
        <select value={input.anima_lora_name ?? ''} disabled={lockLora} onChange={event => set('anima_lora_name', event.target.value || null)}>
          <option value="">无</option>
          {missingAnima && <option disabled value={input.anima_lora_name ?? ''}>原设置 · {input.anima_lora_name}</option>}
          {animaLoras.map(item => <option key={item.sha256} value={item.file_name}>{loraLabel(item)}</option>)}
        </select></label>
      <label className="field"><span>Anima 默认强度</span><input type="number" min={-4} max={4} step={0.05} value={input.anima_strength ?? 1}
        onChange={event => { const value = Number(event.target.value); if (event.target.value !== '' && Number.isFinite(value)) set('anima_strength', value) }} /></label>
    </div>
    {!lockLora && siblings.length > 1 && <div className="lora-variant-bar">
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
    {(missingAnima || missingNeg) && <p className="subtle">⚠ {[missingAnima && input.anima_lora_name, missingNeg && input.anima_negative_lora].filter(Boolean).join('、')} 不在本机 Anima LoRA 库中；仅当远端 GPU 已有该文件时可用。</p>}
    <label className="field comfy-text-field"><span>外观特征词（只写外貌服装，动作写在人物栏）</span>
      <textarea rows={3} maxLength={20000} value={input.positive} onChange={event => set('positive', event.target.value)} /></label>
    {found.actions.length > 0 && <p className="alert">含动作或构图词：{found.actions.join(', ')}
      <button className="text-action" type="button" onClick={() => set('positive', found.features)}>移除这些词</button></p>}
    <label className="field comfy-text-field"><span>角色负向词（可选）</span>
      <textarea rows={2} maxLength={20000} value={input.negative} onChange={event => set('negative', event.target.value)} /></label>
    <div className="scene-stack">
      <div className="scene-sec-head">
        <span className="scene-mini-label">默认 3D 素体体型（单人 3D 姿势切换角色时自动套用）</span>
        {scene.draft.pose3d?.state?.body && (
          <button type="button" className="text-action"
            onClick={() => set('pose3d_body', { ...scene.draft.pose3d!.state!.body })}>
            从当前 3D 素体读取
          </button>
        )}
      </div>
      <div className="scene-seg" role="group" aria-label="角色默认 3D 体型">
        <button type="button" className={!input.pose3d_body ? 'active' : ''}
          onClick={() => set('pose3d_body', null)}>不指定</button>
        {(['petite', 'standard', 'tall'] as const).map(key => (
          <button key={key} type="button" className={input.pose3d_body?.preset === key ? 'active' : ''}
            onClick={() => set('pose3d_body', { ...BODY_PRESETS[key].body })}>{BODY_PRESETS[key].label}</button>
        ))}
        <button type="button" className={input.pose3d_body?.preset === 'custom' ? 'active' : ''}
          onClick={() => set('pose3d_body', { ...(input.pose3d_body ?? defaultPose3DBody()), preset: 'custom' as Pose3DBodyPreset })}>自定义</button>
      </div>
      {input.pose3d_body && (
        <div className="pose3d-axis-grid">
          <label className="pose3d-slider-row"><span>整体缩放</span>
            <input type="range" min={0.8} max={1.15} step={0.01} value={input.pose3d_body.scale}
              onChange={e => set('pose3d_body', { ...input.pose3d_body!, scale: Number(e.target.value), preset: 'custom' })} />
            <small>{input.pose3d_body.scale.toFixed(2)}</small>
          </label>
          <label className="pose3d-slider-row"><span>头部比例</span>
            <input type="range" min={0.85} max={1.15} step={0.01} value={input.pose3d_body.head_scale}
              onChange={e => set('pose3d_body', { ...input.pose3d_body!, head_scale: Number(e.target.value), preset: 'custom' })} />
            <small>{input.pose3d_body.head_scale.toFixed(2)}</small>
          </label>
          <label className="pose3d-slider-row"><span>胸部曲线</span>
            <input type="range" min={-0.02} max={0.055} step={0.002} value={input.pose3d_body.bust}
              onChange={e => set('pose3d_body', { ...input.pose3d_body!, bust: Number(e.target.value), preset: 'custom' })} />
            <small>{input.pose3d_body.bust >= 0 ? '+' : ''}{Math.round(input.pose3d_body.bust * 1000)}</small>
          </label>
          <label className="pose3d-slider-row"><span>腰部纤细</span>
            <input type="range" min={0.84} max={1.08} step={0.01} value={input.pose3d_body.waist}
              onChange={e => set('pose3d_body', { ...input.pose3d_body!, waist: Number(e.target.value), preset: 'custom' })} />
            <small>{input.pose3d_body.waist.toFixed(2)}</small>
          </label>
          <label className="pose3d-slider-row"><span>臀部曲线</span>
            <input type="range" min={0.90} max={1.14} step={0.01} value={input.pose3d_body.hip}
              onChange={e => set('pose3d_body', { ...input.pose3d_body!, hip: Number(e.target.value), preset: 'custom' })} />
            <small>{input.pose3d_body.hip.toFixed(2)}</small>
          </label>
        </div>
      )}
    </div>
    <div className="action-footer">
      <button className="text-action" type="button" onClick={onDone}>取消</button>
      <button className="primary" type="submit" disabled={scene.acting || !input.name.trim()}>保存</button>
    </div>
  </form>
}

export const CharacterPresetManager = observer(({ scene, loras, onClose }: { scene: SceneStore; loras: ComfyLora[]; onClose?: () => void }) => {
  const [editing, setEditing] = useState<{ preset: ComfyCharacterPreset | null } | null>(null)
  return <section className={onClose ? "scene-drawer" : "comfy-card"} aria-label="角色预设">
    <div className="comfy-card-head">
      <div className="card-head-title"><strong>角色预设</strong><span className="subtle">启用 Anima LoRA 时自动添加触发词</span></div>
      <div className="card-head-actions">
        <button className="primary" type="button" onClick={() => setEditing({ preset: null })}><Plus size={14} aria-hidden="true" /> 新建预设</button>
        {onClose && <button className="icon-button" type="button" aria-label="关闭角色预设" onClick={onClose}><X size={16} aria-hidden="true" /></button>}
      </div>
    </div>
    {scene.charactersWithActions.length > 0 && <p className="alert">{scene.charactersWithActions.map(item => `「${item.name}」`).join('')} 的特征里混有动作词。
      <button className="text-action" type="button" disabled={scene.acting} onClick={() => void scene.cleanCharacterActions()}>一键移除</button></p>}
    {editing && !editing.preset && <CharacterForm scene={scene} loras={loras} preset={null} onDone={() => setEditing(null)} />}
    <table className="comfy-table"><thead><tr><th>名称</th><th>Anima LoRA</th><th>触发词</th><th>特征</th><th /></tr></thead><tbody>
      {scene.characters.map(preset => editing?.preset?.id === preset.id
        ? <tr key={preset.id}><td colSpan={5}><CharacterForm scene={scene} loras={loras} preset={preset} onDone={() => setEditing(null)} /></td></tr>
        : <tr key={preset.id}>
            <td><strong>{preset.name}</strong>{preset.pose3d_body && <div><span className="scene-fig-tag">{bodyPresetLabel(preset.pose3d_body)}</span></div>}</td>
            <td title={preset.anima_lora_name ?? undefined}>{preset.anima_lora_name
              ? <>
                  {loraShortName(preset.anima_lora_name, loras)} <small className="subtle">×{preset.anima_strength ?? 1}</small>
                  {loraVariantKind(preset.anima_lora_name) !== 'full' && <> <span className="scene-fig-tag ok">{loraVariantKind(preset.anima_lora_name) === 'combobody' ? '切片' : '×0.2'}</span></>}
                  {preset.anima_negative_lora && <div className="subtle">负权 {loraShortName(preset.anima_negative_lora, loras)} {preset.anima_negative_strength ?? -1}</div>}
                </>
              : <span className="subtle">{scene.animaLoraFor(preset) || '—'}</span>}</td>
            <td><code>{preset.trigger || '—'}</code></td>
            <td className="scene-ellipsis" title={preset.positive}>{splitActionTags(preset.positive).actions.length > 0 && <span className="alert-inline">⚠ </span>}{preset.positive}</td>
            <td className="scene-row-actions"><button className="text-action" type="button" onClick={() => setEditing({ preset })}>编辑</button>
              <button className="icon-button danger" type="button" aria-label={`删除 ${preset.name}`} disabled={scene.acting}
                onClick={() => { if (window.confirm(`删除角色预设「${preset.name}」？使用它的人物会改为无 LoRA。`)) void scene.deleteCharacter(preset.id) }}><Trash2 size={14} aria-hidden="true" /></button></td></tr>)}
    </tbody></table>
    {!scene.characters.length && <p className="subtle">还没有角色预设。</p>}
  </section>
})
