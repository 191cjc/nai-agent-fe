import { useCallback, useEffect, useState } from 'react'
import { comfyErrorText, type ComfyApi, type StylePreset, type StyleSettings, type StyleTarget } from './comfy-api'

/**
 * Pick / save / overwrite / delete style presets of one model. Presets of other models are
 * hidden (a style tuned for V4.5 looks different on V5 or another checkpoint).
 */
export function StylePresetBar<Settings extends StyleSettings>({ client, target, model, capture, apply }: {
  client: ComfyApi; target: StyleTarget & Settings['kind']; model: string
  capture: () => Settings; apply: (settings: Settings) => void
}) {
  const [items, setItems] = useState<StylePreset[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const modelKey = model.trim()

  const load = useCallback(async () => {
    try { setItems(await client.stylePresets(target)) } catch (caught) { setError(comfyErrorText(caught)) }
  }, [client, target])
  useEffect(() => { void load() }, [load])

  const mine = items.filter(item => item.model === modelKey)
  const others = items.length - mine.length
  const selected = mine.find(item => item.id === selectedId)

  async function act(work: () => Promise<string>) {
    setBusy(true); setError(''); setMessage('')
    try { setMessage(await work()) } catch (caught) { setError(comfyErrorText(caught)) } finally { setBusy(false) }
  }

  function choose(id: string) {
    setSelectedId(id); setError('')
    const preset = mine.find(item => item.id === id)
    if (preset && preset.settings.kind === target) {
      apply(preset.settings as Settings)
      setMessage(`已应用「${preset.name}」。`)
    } else setMessage('')
  }

  const saveNew = () => act(async () => {
    const name = window.prompt(`为 ${modelKey} 保存画风预设，名称：`)?.trim()
    if (!name) return ''
    const preset = await client.createStylePreset({ name, target, model: modelKey, settings: capture() })
    setItems(current => [...current, preset]); setSelectedId(preset.id)
    return `已保存「${preset.name}」。`
  })

  const overwrite = () => act(async () => {
    if (!selected || !window.confirm(`用当前设置覆盖「${selected.name}」？`)) return ''
    const preset = await client.updateStylePreset(selected.id, { name: selected.name, target, model: modelKey, settings: capture() })
    setItems(current => current.map(item => item.id === preset.id ? preset : item))
    return `已更新「${preset.name}」。`
  })

  const remove = () => act(async () => {
    if (!selected || !window.confirm(`删除画风预设「${selected.name}」？`)) return ''
    await client.deleteStylePreset(selected.id)
    setItems(current => current.filter(item => item.id !== selected.id)); setSelectedId('')
    return '已删除。'
  })

  return <div className="style-preset-bar">
    <label className="field"><span>画风预设 · {modelKey || '未填写模型'}</span>
      <select value={selected ? selectedId : ''} disabled={busy || !modelKey} onChange={event => choose(event.target.value)}>
        <option value="">{mine.length ? '选择预设以应用…' : '这个模型还没有预设'}</option>
        {mine.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
    <div className="style-preset-actions">
      <button className="text-action" type="button" disabled={busy || !modelKey} onClick={() => void saveNew()}>保存为新预设</button>
      <button className="text-action" type="button" disabled={busy || !selected} onClick={() => void overwrite()}>覆盖所选</button>
      <button className="text-action danger" type="button" disabled={busy || !selected} onClick={() => void remove()}>删除</button>
    </div>
    <p className="prompt-hint">{target === 'novelai' ? '保存画风、负面提示词、步数、CFG、采样器和质量标签开关。' : '保存画风 LoRA、强度、触发词、质量词、负向词和采样设置。'}
      预设按模型分开{others > 0 ? `，其他模型还有 ${others} 个` : ''}。</p>
    {message && <p className="prompt-hint" role="status">{message}</p>}
    {error && <p className="alert" role="alert">{error}</p>}
  </div>
}
