import { useEffect, useRef, useState } from 'react'
import { Trash2, Upload } from 'lucide-react'
import { ReferenceThumb } from './ReferencePreview'
import { ApiFailure, errorText, type ReferenceImage, type WorkspaceApi } from './api'
import { MAX_REFERENCES } from './dataset-run'

const MAX_UPLOAD_BYTES = 8 * 1024 * 1024

function failureText(error: unknown): string {
  return error instanceof ApiFailure ? errorText(error) : error instanceof Error ? error.message : '操作失败，请重试。'
}

/** Owner reference images with lazily loaded thumbnails; selection is capped at four. */
export function ReferencePicker({ api, selected, onChange, pruneMissing = true }: {
  api: WorkspaceApi; selected: string[]; onChange: (update: (current: string[]) => string[]) => void; pruneMissing?: boolean
}) {
  const [items, setItems] = useState<ReferenceImage[]>([])
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const uploaded = useRef<ReferenceImage[]>([])
  const input = useRef<HTMLInputElement>(null)
  const writes = useRef<AbortController | null>(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; writes.current?.abort() }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    void (async () => {
      try {
        const { items: loaded } = await api.referenceImages(controller.signal)
        if (controller.signal.aborted) return
        const known = new Set(loaded.map(item => item.id))
        const kept = uploaded.current.filter(item => !known.has(item.id))
        setItems([...kept, ...loaded])
        const present = new Set([...known, ...kept.map(item => item.id)])
        if (pruneMissing) onChange(current => current.filter(id => present.has(id)))
      } catch (exception) {
        if (!controller.signal.aborted) setError(failureText(exception))
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    })()
    return () => controller.abort()
    // Reload on explicit refresh only; local actions update the list directly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, reload])

  async function upload(files: FileList | null) {
    const file = files?.[0]
    if (input.current) input.current.value = ''
    if (!file) return
    if (!['image/png', 'image/jpeg'].includes(file.type)) { setError('仅支持 PNG 或 JPEG 图片。'); return }
    if (file.size > MAX_UPLOAD_BYTES) { setError('参考图超过 8 MB。'); return }
    setBusy(true)
    setError('')
    const controller = new AbortController()
    writes.current = controller
    try {
      const created = await api.uploadReferenceImage(file, controller.signal)
      if (!mounted.current || controller.signal.aborted) return
      uploaded.current = [created, ...uploaded.current]
      setItems(current => [created, ...current])
      onChange(current => current.length < MAX_REFERENCES ? [...current, created.id] : current)
    } catch (exception) {
      if (mounted.current && !controller.signal.aborted) setError(failureText(exception))
    } finally {
      if (mounted.current && !controller.signal.aborted) setBusy(false)
    }
  }

  async function remove(item: ReferenceImage) {
    if (!window.confirm('删除这张参考图？工作流或训练集仍在使用的参考图会保留。')) return
    setBusy(true)
    setError('')
    try {
      await api.deleteReferenceImage(item.id)
      if (!mounted.current) return
      setItems(current => current.filter(other => other.id !== item.id))
      uploaded.current = uploaded.current.filter(other => other.id !== item.id)
      onChange(current => current.filter(id => id !== item.id))
    } catch (exception) {
      if (mounted.current) setError(failureText(exception))
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  function toggle(id: string, value: boolean) {
    if (value && selected.length >= MAX_REFERENCES) { setError(`最多选择 ${MAX_REFERENCES} 张参考图。`); return }
    setError('')
    onChange(current => value ? [...current.filter(other => other !== id), id] : current.filter(other => other !== id))
  }

  return <fieldset className="dataset-categories reference-picker" disabled={busy}>
    <legend>参考图（已选 {selected.length} / {MAX_REFERENCES}）</legend>
    <p className="prompt-hint">上传 PNG / JPEG（≤ 8 MB，边长 64–2048），或在历史图片查看器中点「设为参考图」。参考图私有保存，直到你删除。</p>
    <div className="reference-grid">
      {items.map(item => <div key={item.id} className={`reference-tile${selected.includes(item.id) ? ' selected' : ''}`}>
        <ReferenceThumb api={api} id={item.id} label={`参考图 ${item.width}×${item.height}`} />
        <span className="reference-meta">
          <label className="reference-select">
            <input type="checkbox" checked={selected.includes(item.id)} aria-label="选为本次参考图" onChange={event => toggle(item.id, event.target.checked)} />
            {item.width}×{item.height}{item.source === 'result' ? ' · 历史' : ''}
          </label>
          <button className="icon-button" type="button" title="删除参考图" aria-label="删除参考图"
            onClick={event => { event.preventDefault(); void remove(item) }}><Trash2 size={13} /></button>
        </span>
      </div>)}
      <button className="reference-tile reference-upload" type="button" onClick={() => input.current?.click()}>
        <Upload size={18} aria-hidden="true" /><span>{busy ? '处理中...' : '上传参考图'}</span>
      </button>
      <input ref={input} type="file" accept="image/png,image/jpeg" hidden onChange={event => void upload(event.target.files)} />
    </div>
    <button className="text-action" type="button" disabled={loading} onClick={() => setReload(value => value + 1)}>刷新参考图列表</button>
    {loading && <p className="subtle" role="status">正在加载参考图...</p>}
    {error && <p className="alert" role="alert">{error}</p>}
  </fieldset>
}
