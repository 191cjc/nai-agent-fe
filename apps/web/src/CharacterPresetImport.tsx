import { useEffect, useState } from 'react'
import { observer } from 'mobx-react-lite'
import type { AppStore } from './store'
import { Modal } from './PromptSections'
import { novelaiFeatures } from './character-import'

/**
 * Fill a NovelAI character from a ComfyUI character preset (feature tags only, editable
 * before import; edits can be written back to the preset). ``characterId`` null = add a
 * new character.
 */
export const ImportCharacterPreset = observer(({ store, characterId, onClose }: {
  store: AppStore; characterId: string | null; onClose: () => void
}) => {
  const scene = store.comfy.scene
  const generation = store.generation
  const [presetId, setPresetId] = useState('')
  const [text, setText] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  useEffect(() => { void scene.loadPresets() }, [scene])
  const preset = scene.characters.find(item => item.id === presetId)

  function choose(id: string) {
    setPresetId(id); setNotice(''); setError('')
    const next = scene.characters.find(item => item.id === id)
    setText(next ? novelaiFeatures(next.positive, next.trigger) : '')
  }

  async function saveBack() {
    if (!preset) return
    setSaving(true); setNotice(''); setError('')
    const { name, lora_name, trigger, strength, negative } = preset
    const saved = await scene.saveCharacter({ name, lora_name, trigger, strength, negative, positive: text.trim() }, preset.id)
    setSaving(false)
    if (saved) setNotice('已保存到角色预设，ComfyUI 场景页也会使用这份特征。')
    else setError(scene.error || '保存失败。')
  }

  function apply() {
    const value = text.trim()
    if (!value) { setError('特征提示词不能为空。'); return }
    if (value.length > 3000) { setError('特征提示词最多 3000 字符。'); return }
    const id = characterId ?? generation.addCharacter()
    if (!id) { setError('人物已满。'); return }
    generation.setSectionText({ scope: 'character', characterId: id, section: 'character' }, value)
    onClose()
    requestAnimationFrame(() => document.getElementById(`prompt-section-character:${id}:character`)?.focus())
  }

  return <Modal title={characterId ? '从角色预设填入人物' : '从角色预设添加人物'} onClose={onClose}>
    <div className="snapshot-dialog-scroll">
      <p className="prompt-hint">只导入角色特征词（发色、瞳色、服装等），不带 LoRA 触发词；权重写法会转换成 NovelAI 格式。导入后写入该人物的「角色」分区{characterId ? '（覆盖原文字）' : ''}。</p>
      <label className="field"><span>角色预设</span><select value={presetId} autoFocus onChange={event => choose(event.target.value)}>
        <option value="">选择角色…</option>
        {scene.characters.map(item => <option key={item.id} value={item.id}>{item.name}{item.lora_name ? ` · ${item.lora_name}` : ''}</option>)}
      </select></label>
      {!scene.characters.length && <p className="prompt-hint">还没有角色预设。可在 ComfyUI → 场景 → 角色预设，或 LoRA 库里给角色 LoRA 填写特征。</p>}
      {preset && <label className="field"><span>特征提示词（可修改）</span>
        <textarea rows={6} maxLength={3000} value={text} onChange={event => { setText(event.target.value); setNotice('') }} /></label>}
      {notice && <p className="prompt-hint" role="status">{notice}</p>}
      {error && <p role="alert" className="alert">{error}</p>}
    </div>
    <footer className="snapshot-dialog-footer"><button className="secondary" type="button" onClick={onClose}>取消</button>
      <button className="secondary" type="button" disabled={!preset || saving || !text.trim()} title="把修改后的特征写回角色预设（ComfyUI 角色重绘也用它）"
        onClick={() => void saveBack()}>保存修改到预设</button>
      <button className="primary" type="button" disabled={!preset || !text.trim()} onClick={apply}>{characterId ? '填入' : '添加人物'}</button></footer>
  </Modal>
})
