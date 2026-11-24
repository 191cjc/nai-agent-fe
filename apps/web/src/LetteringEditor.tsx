import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowUpToLine, Copy, Download, Trash2, X } from 'lucide-react'
import {
  KINDS, KIND_LABEL, MAX_ITEMS, MAX_SIZE, MAX_TEXT, MAX_WRAP, MIN_SIZE, canvasMeasure, createItem, hasTail, hitTest,
  loadLettering, newId, renderLettering, saveLettering, type LetterItem, type LetterKind, type Point,
} from './lettering'

interface Props {
  /** Stable key of the stored layout (the gallery image id). */
  imageId: string
  /** Object URL of the original image (same origin, so the export canvas stays untainted). */
  url: string
  /** Base of the downloaded file name, without extension. */
  fileName: string
  onClose: () => void
}

type Drag = { id: string; part: 'body' | 'tail'; dx: number; dy: number; pointer: number }

const storage = () => { try { return window.localStorage } catch { return null } }
/** Selection handle size: a constant 9 CSS px however far the preview is scaled down. */
const handleRadiusOf = (canvas: HTMLCanvasElement | null) => {
  const width = canvas?.getBoundingClientRect().width
  return 9 * (canvas && width ? canvas.width / width : 1)
}
const isField = (target: EventTarget | null) => target instanceof HTMLElement && !!target.closest('input, textarea, select')

/** Full-screen manga lettering editor over one gallery image; layouts are kept in this browser only. */
export function LetteringEditor({ imageId, url, fileName, onClose }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const textRef = useRef<HTMLTextAreaElement>(null)
  const [image, setImage] = useState<HTMLImageElement | null>(null)
  const [failed, setFailed] = useState(false)
  const [fontsReady, setFontsReady] = useState(false)
  const [items, setItems] = useState<LetterItem[]>(() => { const store = storage(); return store ? loadLettering(store, imageId).items : [] })
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const drag = useRef<Drag | null>(null)
  const latest = useRef(items)
  latest.current = items
  const selected = items.find(item => item.id === selectedId) ?? null

  useEffect(() => {
    let live = true
    const element = new Image()
    element.src = url
    element.decode().then(() => { if (live) setImage(element) }, () => { if (live) setFailed(true) })
    void document.fonts?.ready.then(() => { if (live) setFontsReady(true) })
    return () => { live = false }
  }, [url])

  // Autosave (debounced) and once more on close.
  useEffect(() => {
    const timer = window.setTimeout(() => { const store = storage(); if (store) saveLettering(store, imageId, items) }, 400)
    return () => window.clearTimeout(timer)
  }, [imageId, items])
  useEffect(() => () => { const store = storage(); if (store) saveLettering(store, imageId, latest.current) }, [imageId])

  const handleRadius = () => handleRadiusOf(canvasRef.current)

  const draw = useCallback(() => {
    const canvas = canvasRef.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx || !image) return
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(image, 0, 0)
    renderLettering(ctx, items, { selectedId, handleRadius: handleRadiusOf(canvas) })
  }, [image, items, selectedId])
  useEffect(draw, [draw, fontsReady])
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const observer = new ResizeObserver(() => draw())
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [draw])

  const update = (id: string, patch: Partial<LetterItem>) => setItems(list => list.map(item => item.id === id ? { ...item, ...patch } : item))

  const toImage = (event: { clientX: number; clientY: number }): Point => {
    const canvas = canvasRef.current!
    const rect = canvas.getBoundingClientRect()
    return { x: (event.clientX - rect.left) * canvas.width / rect.width, y: (event.clientY - rect.top) * canvas.height / rect.height }
  }

  const add = (kind: LetterKind) => {
    if (!image || items.length >= MAX_ITEMS) return
    const offset = (items.length % 6) * image.naturalWidth * 0.03
    const item = createItem(kind, { x: image.naturalWidth / 2 + offset, y: image.naturalHeight / 3 + offset }, image.naturalWidth)
    setItems(list => [...list, item])
    setSelectedId(item.id)
    requestAnimationFrame(() => { textRef.current?.focus(); textRef.current?.select() })
  }
  const remove = (id: string) => { setItems(list => list.filter(item => item.id !== id)); setSelectedId(null) }
  const duplicate = (source: LetterItem) => {
    if (items.length >= MAX_ITEMS) return
    const shift = source.size * 1.5
    const copy = { ...source, id: newId(), x: source.x + shift, y: source.y + shift, tail: source.tail && { x: source.tail.x + shift, y: source.tail.y + shift } }
    setItems(list => [...list, copy]); setSelectedId(copy.id)
  }
  const toFront = (id: string) => setItems(list => [...list.filter(item => item.id !== id), ...list.filter(item => item.id === id)])

  const onPointerDown = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const ctx = canvasRef.current?.getContext('2d')
    if (!ctx || event.button !== 0) return
    const point = toImage(event)
    const hit = hitTest(items, canvasMeasure(ctx), point, handleRadius() * 1.4, selectedId)
    setSelectedId(hit?.id ?? null)
    if (!hit) return
    const item = items.find(entry => entry.id === hit.id)!
    const anchor = hit.part === 'tail' && item.tail ? item.tail : item
    drag.current = { id: hit.id, part: hit.part, dx: point.x - anchor.x, dy: point.y - anchor.y, pointer: event.pointerId }
    event.currentTarget.setPointerCapture(event.pointerId)
    event.preventDefault()
  }
  const onPointerMove = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const active = drag.current
    if (!active || active.pointer !== event.pointerId || !image) return
    const point = toImage(event)
    const x = Math.round(Math.min(image.naturalWidth, Math.max(0, point.x - active.dx)))
    const y = Math.round(Math.min(image.naturalHeight, Math.max(0, point.y - active.dy)))
    update(active.id, active.part === 'tail' ? { tail: { x, y } } : { x, y })
  }
  const endDrag = () => { drag.current = null }

  const exportPng = async () => {
    if (!image) return
    setExporting(true)
    try {
      const canvas = document.createElement('canvas')
      canvas.width = image.naturalWidth; canvas.height = image.naturalHeight
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('canvas')
      ctx.drawImage(image, 0, 0)
      renderLettering(ctx, items)
      const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/png'))
      if (!blob) throw new Error('encode')
      const href = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = href; link.download = `${fileName}-lettered.png`
      document.body.append(link); link.click(); link.remove()
      window.setTimeout(() => URL.revokeObjectURL(href), 10_000)
    } catch {
      window.alert('导出失败，请重试。')
    } finally {
      setExporting(false)
    }
  }

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.stopPropagation(); event.preventDefault()
      if (isField(event.target)) (event.target as HTMLElement).blur()
      else if (selectedId) setSelectedId(null)
      else onClose()
    } else if ((event.key === 'Delete' || event.key === 'Backspace') && selectedId && !isField(event.target)) {
      event.preventDefault(); remove(selectedId)
    }
  }

  return <div className="lettering" role="dialog" aria-label="镶字编辑" onKeyDown={onKeyDown}>
    <div className="comfy-viewer-bar lettering-bar">
      <span>镶字 · 拖动元素移动，拖动蓝点调整尾巴</span>
      <div className="lettering-add" role="group" aria-label="添加元素">{KINDS.map(kind =>
        <button key={kind} className="secondary" type="button" disabled={!image || items.length >= MAX_ITEMS} onClick={() => add(kind)}>+ {KIND_LABEL[kind]}</button>)}</div>
      <button className="secondary" type="button" disabled={!image || exporting} onClick={() => void exportPng()}><Download size={14} aria-hidden="true" /> {exporting ? '导出中…' : '导出 PNG'}</button>
      <button className="icon-button" type="button" aria-label="关闭镶字" onClick={onClose}><X size={18} aria-hidden="true" /></button>
    </div>
    <div className="lettering-body">
      <div className="lettering-stage">
        {failed ? <p className="subtle">图片加载失败，请关闭后重试。</p> : !image ? <p className="subtle">加载中…</p> : null}
        {image && <canvas ref={canvasRef} width={image.naturalWidth} height={image.naturalHeight} aria-label="镶字画布"
          onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={endDrag} onPointerCancel={endDrag}
          onDoubleClick={() => textRef.current?.focus()} />}
      </div>
      <aside className="lettering-panel" aria-label="元素属性">
        {selected ? <ItemFields item={selected} textRef={textRef} onChange={patch => update(selected.id, patch)}
          onDelete={() => remove(selected.id)} onDuplicate={() => duplicate(selected)} onFront={() => toFront(selected.id)} />
          : <p className="subtle">点击上方按钮添加对白、心声、喊叫、旁白或拟声词，点击画面中的元素进行编辑。{items.length ? `当前 ${items.length} 个元素。` : ''}</p>}
        {items.length > 0 && <button className="text-action danger" type="button" onClick={() => { if (window.confirm('清空这张图的全部镶字？')) { setItems([]); setSelectedId(null) } }}>
          <Trash2 size={14} aria-hidden="true" /> 全部清空</button>}
        <p className="subtle lettering-note">排版只保存在本浏览器，原图不会被修改；导出为原图分辨率的 PNG。</p>
      </aside>
    </div>
  </div>
}

function ItemFields({ item, textRef, onChange, onDelete, onDuplicate, onFront }: {
  item: LetterItem; textRef: React.RefObject<HTMLTextAreaElement | null>
  onChange: (patch: Partial<LetterItem>) => void; onDelete: () => void; onDuplicate: () => void; onFront: () => void
}) {
  const int = (value: string, min: number, max: number) => Math.min(max, Math.max(min, Math.round(Number(value) || 0)))
  const setKind = (kind: LetterKind) => onChange({
    kind,
    tail: hasTail(kind) ? item.tail ?? { x: Math.round(item.x - item.size * 3), y: Math.round(item.y + item.size * 5) } : null,
    rotation: kind === 'sfx' ? item.rotation : 0,
    fill: kind === 'sfx' && item.fill === '#000000' ? '#ffffff' : item.fill,
  })
  return <div className="lettering-fields">
    <label className="field"><span>类型</span><select value={item.kind} onChange={event => setKind(event.target.value as LetterKind)}>
      {KINDS.map(kind => <option key={kind} value={kind}>{KIND_LABEL[kind]}</option>)}</select></label>
    <label className="field"><span>文字（回车换行 / 换列）</span>
      <textarea ref={textRef} rows={4} maxLength={MAX_TEXT} value={item.text} onChange={event => onChange({ text: event.target.value })} /></label>
    <div className="lettering-row">
      <label className="field"><span>字号</span><input type="number" min={MIN_SIZE} max={MAX_SIZE} value={item.size}
        onChange={event => onChange({ size: int(event.target.value, MIN_SIZE, MAX_SIZE) })} /></label>
      <label className="field"><span>每行字数（0 不折行）</span><input type="number" min={0} max={MAX_WRAP} value={item.wrap}
        onChange={event => onChange({ wrap: int(event.target.value, 0, MAX_WRAP) })} /></label>
    </div>
    <div className="lettering-row">
      <label className="field"><span>字体</span><select value={item.font} onChange={event => onChange({ font: event.target.value === 'serif' ? 'serif' : 'sans' })}>
        <option value="sans">黑体</option><option value="serif">宋体</option></select></label>
      <label className="field"><span>方向</span><select value={item.vertical ? 'v' : 'h'} onChange={event => onChange({ vertical: event.target.value === 'v' })}>
        <option value="v">竖排</option><option value="h">横排</option></select></label>
    </div>
    {hasTail(item.kind) && <label className="check-field"><input type="checkbox" checked={item.tail !== null}
      onChange={event => onChange({ tail: event.target.checked ? { x: Math.round(item.x - item.size * 3), y: Math.round(item.y + item.size * 5) } : null })} /><span>显示尾巴</span></label>}
    {item.kind === 'sfx' && <>
      <label className="field"><span>旋转 {item.rotation}°</span><input type="range" min={-180} max={180} value={item.rotation}
        onChange={event => onChange({ rotation: Number(event.target.value) })} /></label>
      <div className="lettering-row">
        <label className="field"><span>文字颜色</span><input type="color" value={item.fill} onChange={event => onChange({ fill: event.target.value })} /></label>
        <label className="field"><span>描边颜色</span><input type="color" value={item.stroke} onChange={event => onChange({ stroke: event.target.value })} /></label>
      </div>
    </>}
    <div className="comfy-actions">
      <button className="secondary" type="button" onClick={onFront}><ArrowUpToLine size={14} aria-hidden="true" /> 置顶</button>
      <button className="secondary" type="button" onClick={onDuplicate}><Copy size={14} aria-hidden="true" /> 复制</button>
      <button className="text-action danger" type="button" onClick={onDelete}><Trash2 size={14} aria-hidden="true" /> 删除</button>
    </div>
  </div>
}
