import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowUpToLine, Copy, Download, Trash2, X } from 'lucide-react'
import {
  KINDS, KIND_LABEL, MAX_ITEMS, MAX_SIZE, MAX_TEXT, MAX_WRAP, MIN_SIZE, canvasMeasure, createItem, hasTail, hitTest,
  loadLettering, newId, renderLettering, saveLettering, type LetterItem, type LetterKind, type Point,
} from './lettering'
import {
  EFFECT_LABEL, MAX_FEATHER, MAX_REGIONS, MAX_STRENGTH, SHAPE_LABEL, createRegion, renderRegions, resizeFromCorner,
  type BlurRegion, type Corner, type RegionCache, type RegionEffect, type RegionShape,
} from './lettering-regions'

interface Props {
  /** Stable key of the stored layout (the gallery image id). */
  imageId: string
  /** Object URL of the original image (same origin, so the export canvas stays untainted). */
  url: string
  /** Base of the downloaded file name, without extension. */
  fileName: string
  onClose: () => void
}

type Drag = { id: string; part: 'body' | 'tail' | 'region' | 'corner'; corner?: Corner; dx: number; dy: number; pointer: number }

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
  const [initial] = useState(() => { const store = storage(); return store ? loadLettering(store, imageId) : { items: [], regions: [] } })
  const [items, setItems] = useState<LetterItem[]>(initial.items)
  const [regions, setRegions] = useState<BlurRegion[]>(initial.regions)
  const regionCache = useRef<RegionCache>(new Map())
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const drag = useRef<Drag | null>(null)
  const latest = useRef({ items, regions })
  latest.current = { items, regions }
  const selected = items.find(item => item.id === selectedId) ?? null
  const selectedRegion = regions.find(region => region.id === selectedId) ?? null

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
    const timer = window.setTimeout(() => { const store = storage(); if (store) saveLettering(store, imageId, { items, regions }) }, 400)
    return () => window.clearTimeout(timer)
  }, [imageId, items, regions])
  useEffect(() => () => { const store = storage(); if (store) saveLettering(store, imageId, latest.current) }, [imageId])

  const handleRadius = () => handleRadiusOf(canvasRef.current)

  const draw = useCallback(() => {
    const canvas = canvasRef.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx || !image) return
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(image, 0, 0)
    renderRegions(ctx, image, image.naturalWidth, image.naturalHeight, regions, regionCache.current)
    renderLettering(ctx, items, { selectedId, handleRadius: handleRadiusOf(canvas), regions })
  }, [image, items, regions, selectedId])
  useEffect(draw, [draw, fontsReady])
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const observer = new ResizeObserver(() => draw())
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [draw])

  const update = (id: string, patch: Partial<LetterItem>) => setItems(list => list.map(item => item.id === id ? { ...item, ...patch } : item))
  const updateRegion = (id: string, patch: Partial<BlurRegion>) => setRegions(list => list.map(region => region.id === id ? { ...region, ...patch } : region))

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
  const addRegion = (effect: RegionEffect) => {
    if (!image || regions.length >= MAX_REGIONS) return
    const offset = (regions.length % 6) * image.naturalWidth * 0.03
    const region = createRegion(effect, { x: image.naturalWidth / 2 + offset, y: image.naturalHeight / 2 + offset }, image.naturalWidth, newId())
    setRegions(list => [...list, region])
    setSelectedId(region.id)
  }
  const remove = (id: string) => {
    setItems(list => list.filter(item => item.id !== id)); setRegions(list => list.filter(region => region.id !== id)); setSelectedId(null)
  }
  const duplicateRegion = (source: BlurRegion) => {
    if (regions.length >= MAX_REGIONS) return
    const copy = { ...source, id: newId(), x: source.x + source.w * 0.15, y: source.y + source.h * 0.15 }
    setRegions(list => [...list, copy]); setSelectedId(copy.id)
  }
  const regionToFront = (id: string) => setRegions(list => [...list.filter(region => region.id !== id), ...list.filter(region => region.id === id)])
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
    const hit = hitTest(items, canvasMeasure(ctx), point, handleRadius() * 1.4, selectedId, regions)
    setSelectedId(hit?.id ?? null)
    if (!hit) return
    if (hit.part === 'region' || hit.part === 'corner') {
      const region = regions.find(entry => entry.id === hit.id)!
      drag.current = hit.part === 'corner'
        ? { id: hit.id, part: 'corner', corner: hit.corner, dx: 0, dy: 0, pointer: event.pointerId }
        : { id: hit.id, part: 'region', dx: point.x - region.x, dy: point.y - region.y, pointer: event.pointerId }
    } else {
      const item = items.find(entry => entry.id === hit.id)!
      const anchor = hit.part === 'tail' && item.tail ? item.tail : item
      drag.current = { id: hit.id, part: hit.part, dx: point.x - anchor.x, dy: point.y - anchor.y, pointer: event.pointerId }
    }
    event.currentTarget.setPointerCapture(event.pointerId)
    event.preventDefault()
  }
  const onPointerMove = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const active = drag.current
    if (!active || active.pointer !== event.pointerId || !image) return
    const point = toImage(event)
    if (active.part === 'corner' && active.corner !== undefined) {
      const region = regions.find(entry => entry.id === active.id)
      if (region) updateRegion(active.id, resizeFromCorner(region, active.corner, point))
      return
    }
    const x = Math.round(Math.min(image.naturalWidth, Math.max(0, point.x - active.dx)))
    const y = Math.round(Math.min(image.naturalHeight, Math.max(0, point.y - active.dy)))
    if (active.part === 'region') updateRegion(active.id, { x, y })
    else update(active.id, active.part === 'tail' ? { tail: { x, y } } : { x, y })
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
      renderRegions(ctx, image, image.naturalWidth, image.naturalHeight, regions)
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
      <span>镶字 · 拖动元素移动，拖动蓝点调整尾巴、橙色方块调整区域大小</span>
      <div className="lettering-add" role="group" aria-label="添加元素">{KINDS.map(kind =>
        <button key={kind} className="secondary" type="button" disabled={!image || items.length >= MAX_ITEMS} onClick={() => add(kind)}>+ {KIND_LABEL[kind]}</button>)}</div>
      <div className="lettering-add" role="group" aria-label="添加区域效果">{(['blur', 'mosaic'] as const).map(effect =>
        <button key={effect} className="secondary" type="button" disabled={!image || regions.length >= MAX_REGIONS} onClick={() => addRegion(effect)}>+ {EFFECT_LABEL[effect]}</button>)}</div>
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
          : selectedRegion ? <RegionFields region={selectedRegion} onChange={patch => updateRegion(selectedRegion.id, patch)}
            onDelete={() => remove(selectedRegion.id)} onDuplicate={() => duplicateRegion(selectedRegion)} onFront={() => regionToFront(selectedRegion.id)} />
          : <p className="subtle">点击上方按钮添加对白、心声、喊叫、旁白、拟声词，或局部模糊 / 马赛克区域；点击画面中的元素进行编辑。
            {items.length + regions.length ? `当前 ${items.length} 个文字元素、${regions.length} 个区域。` : ''}</p>}
        {items.length + regions.length > 0 && <button className="text-action danger" type="button" onClick={() => {
          if (window.confirm('清空这张图的全部镶字和模糊区域？')) { setItems([]); setRegions([]); setSelectedId(null) } }}>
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

function RegionFields({ region, onChange, onDelete, onDuplicate, onFront }: {
  region: BlurRegion; onChange: (patch: Partial<BlurRegion>) => void; onDelete: () => void; onDuplicate: () => void; onFront: () => void
}) {
  return <div className="lettering-fields">
    <div className="lettering-row">
      <label className="field"><span>效果</span><select value={region.effect} onChange={event => onChange({ effect: event.target.value as RegionEffect })}>
        {(['blur', 'mosaic'] as const).map(effect => <option key={effect} value={effect}>{EFFECT_LABEL[effect]}</option>)}</select></label>
      <label className="field"><span>形状</span><select value={region.shape} onChange={event => onChange({ shape: event.target.value as RegionShape })}>
        {(['ellipse', 'rect'] as const).map(shape => <option key={shape} value={shape}>{SHAPE_LABEL[shape]}</option>)}</select></label>
    </div>
    <label className="field"><span>{region.effect === 'blur' ? `模糊半径 ${region.strength} px` : `马赛克格子 ${region.strength} px`}</span>
      <input type="range" min={1} max={region.effect === 'blur' ? 80 : MAX_STRENGTH} value={region.strength} onChange={event => onChange({ strength: Number(event.target.value) })} /></label>
    <label className="field"><span>边缘羽化 {region.feather} px（0 为硬边）</span>
      <input type="range" min={0} max={MAX_FEATHER} value={region.feather} onChange={event => onChange({ feather: Number(event.target.value) })} /></label>
    <p className="subtle">尺寸 {region.w}×{region.h} · 拖动区域移动，拖动四角的橙色方块调整大小。区域总是在文字下面。</p>
    <div className="comfy-actions">
      <button className="secondary" type="button" onClick={onFront}><ArrowUpToLine size={14} aria-hidden="true" /> 置顶</button>
      <button className="secondary" type="button" onClick={onDuplicate}><Copy size={14} aria-hidden="true" /> 复制</button>
      <button className="text-action danger" type="button" onClick={onDelete}><Trash2 size={14} aria-hidden="true" /> 删除</button>
    </div>
  </div>
}
