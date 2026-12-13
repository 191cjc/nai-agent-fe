import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { observer } from 'mobx-react-lite'
import { AlignHorizontalDistributeCenter, Eraser, Paintbrush, Scan, SquareDashed } from 'lucide-react'
import { baseImagePath, type Point, type Region } from './scene-geometry'
import { webPath } from './api'
import type { RegionHandle, SceneStore } from './scene-store'
import { MASK_CELL, maskGrid, maskOverlay } from './mask-paint'
import { useIsMobile } from './mobile'

const FIGURE_COLORS = ['#f5c26b', '#7dd3fc', '#f9a8d4', '#86efac', '#c4b5fd', '#fca5a5', '#fde68a', '#99f6e4']
export const figureColor = (index: number) => FIGURE_COLORS[index % FIGURE_COLORS.length]

type Drag = { pointerId: number; id: string } & (
  | { kind: 'box'; handle: RegionHandle; start: Point; origin: Point; started: boolean }
  | { kind: 'paint'; last: Point; erase: boolean }
)

function coordinates(region: Region) {
  return `X ${(region.x + region.w / 2).toFixed(3)} · Y ${(region.y + region.h / 2).toFixed(3)}`
}

export const SceneCanvas = observer(({ scene }: { scene: SceneStore }) => {
  const svgRef = useRef<SVGSVGElement>(null)
  const targets = useRef(new Map<string, SVGRectElement>())
  const drag = useRef<Drag | null>(null)
  const [cursor, setCursor] = useState<Point | null>(null)
  const mobile = useIsMobile()
  const { base, figures, canvas: { w, h } } = scene.draft
  const positions = scene.positionsMode
  const selected = scene.selected
  const canBrush = Boolean(base && !base.inpaint)
  const brushOn = canBrush && scene.brushMode !== 'off'
  const painting = brushOn && selected !== null
  const zoom = scene.zoom
  const zoomed = base && zoom.s > 1
  const [pixel, setPixel] = useState(Math.max(w, h) / 480)
  useEffect(() => {
    const svg = svgRef.current
    if (!svg) return
    const observer = new ResizeObserver(([{ contentRect: { width, height } }]) => {
      if (width && height) setPixel(Math.max(w / width, h / height))
    })
    observer.observe(svg)
    return () => observer.disconnect()
  }, [w, h])

  // Two-finger pinch zoom / pan (phones): screen positions of active pointers.
  const touches = useRef(new Map<number, { x: number; y: number }>())
  const pinch = useRef<{ dist: number; mid: { x: number; y: number }; s: number; x: number; y: number } | null>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const pointers = touches.current
    return () => {
      if (drag.current?.kind === 'paint' || drag.current?.started) scene.endGesture()
      drag.current = null
      pointers.clear()
      pinch.current = null
    }
  }, [scene, positions, brushOn, w, h])

  const local = (event: ReactPointerEvent) => {
    const rect = boxRef.current?.getBoundingClientRect()
    return { x: event.clientX - (rect?.left ?? 0), y: event.clientY - (rect?.top ?? 0) }
  }
  const pinchState = () => {
    const [first, second] = [...touches.current.values()]
    return { dist: Math.hypot(first.x - second.x, first.y - second.y) || 1, mid: { x: (first.x + second.x) / 2, y: (first.y + second.y) / 2 } }
  }
  const finishDrag = () => {
    const current = drag.current
    drag.current = null
    return (current?.kind === 'paint' || current?.started) && scene.endGesture()
  }
  const onDownCapture = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!base || event.pointerType !== 'touch') return
    if (touches.current.size >= 2 || (drag.current && !touches.current.has(drag.current.pointerId))) {
      event.stopPropagation()
      return
    }
    event.currentTarget.setPointerCapture(event.pointerId)
    touches.current.set(event.pointerId, local(event))
    if (touches.current.size === 2) {
      // Second finger: abandon the stroke/drag the first finger started and zoom instead.
      event.stopPropagation(); event.preventDefault()
      if (finishDrag()) scene.undo()
      setCursor(null)
      const { dist, mid } = pinchState()
      pinch.current = { dist, mid, ...scene.zoom }
    }
  }
  const onMoveCapture = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!touches.current.has(event.pointerId)) return
    touches.current.set(event.pointerId, local(event))
    const start = pinch.current
    if (!start || touches.current.size < 2) return
    event.stopPropagation()
    const { dist, mid } = pinchState()
    const s = Math.max(1, Math.min(6, start.s * dist / start.dist))
    // Keep the content point under the starting midpoint under the fingers.
    const cx = (start.mid.x - start.x) / start.s, cy = (start.mid.y - start.y) / start.s
    scene.setZoom(s, mid.x - cx * s, mid.y - cy * s)
  }
  const end = (event: ReactPointerEvent<SVGSVGElement>) => {
    touches.current.delete(event.pointerId)
    if (touches.current.size < 2) pinch.current = null
    if (drag.current?.pointerId !== event.pointerId) return
    finishDrag()
    if (event.pointerType === 'touch') setCursor(null)
  }

  const toCanvas = (event: ReactPointerEvent): Point | null => {
    const svg = svgRef.current
    const matrix = svg?.getScreenCTM()
    if (!svg || !matrix) return null
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse())
    return [point.x / w, point.y / h]
  }

  const startBox = (event: ReactPointerEvent<SVGElement>, id: string, handle: RegionHandle = 'move') => {
    if (event.button !== 0 || !event.isPrimary || drag.current || pinch.current) return
    const start = toCanvas(event)
    if (!start) return
    event.stopPropagation(); event.preventDefault()
    svgRef.current?.setPointerCapture(event.pointerId)
    targets.current.get(id)?.focus({ preventScroll: true })
    scene.select(id)
    drag.current = { kind: 'box', id, pointerId: event.pointerId, handle, start, origin: [event.clientX, event.clientY], started: false }
  }

  const startPaint = (event: ReactPointerEvent<SVGRectElement>) => {
    if (!selected || !event.isPrimary || drag.current || pinch.current || (event.button !== 0 && event.button !== 2)) return
    const point = toCanvas(event)
    if (!point) return
    event.preventDefault()
    svgRef.current?.setPointerCapture(event.pointerId)
    const erase = scene.brushMode === 'erase' || event.button === 2
    scene.beginGesture(selected.id)
    drag.current = { kind: 'paint', pointerId: event.pointerId, id: selected.id, last: point, erase }
    scene.paintStroke(selected.id, point, point, erase)
  }

  const moveBox = (id: string, handle: RegionHandle, dx: number, dy: number) => {
    if (positions) scene.dragPosition(id, dx, dy)
    else scene.dragRegion(id, handle, dx, dy)
  }

  const move = (event: ReactPointerEvent<SVGSVGElement>) => {
    const current = drag.current
    if (current && current.pointerId !== event.pointerId) return
    const point = toCanvas(event)
    if (painting) setCursor(point)
    if (!point || !current) return
    if (current.kind === 'paint') {
      scene.paintStroke(current.id, current.last, point, current.erase)
      current.last = point
      return
    }
    if (!current.started) {
      if (Math.hypot(event.clientX - current.origin[0], event.clientY - current.origin[1]) < 3) return
      scene.beginGesture(current.id)
      current.started = true
    }
    moveBox(current.id, current.handle, point[0] - current.start[0], point[1] - current.start[1])
  }

  const adjustBox = (event: KeyboardEvent<SVGRectElement>, id: string) => {
    if (drag.current || pinch.current || event.altKey || event.ctrlKey || event.metaKey) return
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      scene.select(id)
      return
    }
    const step = event.shiftKey ? 0.05 : 0.01
    const dx = event.key === 'ArrowLeft' ? -step : event.key === 'ArrowRight' ? step : 0
    const dy = event.key === 'ArrowUp' ? -step : event.key === 'ArrowDown' ? step : 0
    if (!dx && !dy) return
    event.preventDefault()
    scene.beginGesture(id)
    moveBox(id, 'move', dx, dy)
    scene.endGesture()
  }

  const boxes = brushOn ? [] : figures.flatMap((figure, index) => {
    if (!positions && figures.length === 1 && !base?.inpaint && !figure.region) return []
    const region = positions ? scene.positionRegion(figure) : scene.baseRegion(figure)
    return [{ id: figure.id, index, color: figureColor(index), active: figure.id === selected?.id,
      implicit: !positions && !figure.region, region, left: region.x * w, top: region.y * h, width: region.w * w, height: region.h * h }]
  })
  const active = boxes.find(box => box.active)
  const handles = () => {
    if (!active || positions) return null
    const { left, top, width, height, id, color } = active
    const right = left + width, bottom = top + height, midX = left + width / 2, midY = top + height / 2
    const anchors: [RegionHandle, number, number][] = [['nw', left, top], ['ne', right, top], ['sw', left, bottom], ['se', right, bottom],
      ['n', midX, top], ['s', midX, bottom], ['w', left, midY], ['e', right, midY]]
    const unit = pixel / zoom.s
    return anchors.map(([name, centerX, centerY]) => {
      const edge = name.length === 1
      const size = unit * (edge ? 10 : 13), hit = unit * (mobile ? 34 : 24)
      const px = Math.min(w - size / 2, Math.max(size / 2, centerX)), py = Math.min(h - size / 2, Math.max(size / 2, centerY))
      return <g key={name} className={`scene-handle scene-handle-${name}`}>
        <rect x={px - hit / 2} y={py - hit / 2} width={hit} height={hit} fill="transparent" onPointerDown={event => startBox(event, id, name)} />
        <rect x={px - size / 2} y={py - size / 2} width={size} height={size} rx={edge ? size / 2 : size * 0.2} fill={color} stroke="#171922"
          strokeWidth={unit * 1.5} pointerEvents="none" />
      </g>
    })
  }

  const grid = maskGrid(w, h)
  const paintedCount = figures.filter(figure => Boolean(figure.mask)).length
  return <div className="scene-canvas-wrap">
    {(positions || canBrush || zoomed) && <div className="scene-canvas-tools" role="group" aria-label={positions ? '人物位置' : '选区工具'}>
      {positions && <>
        <span className="scene-tool-hint" aria-live="polite">{active ? <>
          <span className="scene-dot" style={{ background: active.color }} aria-hidden="true" /> 人物 {active.index + 1}
          <span className="scene-position-coordinates">{coordinates(active.region)}</span>
        </> : '人物位置'}</span>
        <span className="scene-tool-gap" />
        <button type="button" className="scene-tool-btn" title="水平等距排列" onClick={() => scene.resetPositions()}>
          <AlignHorizontalDistributeCenter size={16} aria-hidden="true" /> 重置位置
        </button>
      </>}
      {canBrush && <>
        <div className="scene-tool-seg">
          {([['off', '方框', SquareDashed], ['paint', '画笔', Paintbrush], ['erase', '橡皮', Eraser]] as const).map(([mode, label, Icon]) =>
            <button key={mode} type="button" title={label} aria-label={label} className={scene.brushMode === mode ? 'active' : ''}
              disabled={mode !== 'off' && !figures.length} aria-pressed={scene.brushMode === mode} onClick={() => {
                if (mode !== 'off' && !selected) scene.select(figures[0].id)
                scene.setBrush(mode)
              }}><Icon size={16} aria-hidden="true" />{!mobile && label}</button>)}
        </div>
        {brushOn && <label className="scene-tool-size"><span>{scene.brushSize * MASK_CELL * 2}px</span><input type="range" min={1} max={40} value={scene.brushSize} aria-label="笔刷粗细"
          onChange={event => scene.setBrush(scene.brushMode, Number(event.target.value))} /></label>}
        {painting && <span className="scene-tool-hint"><span className="scene-dot" style={{ background: figureColor(scene.selectedIndex) }} aria-hidden="true" />人物 {scene.selectedIndex + 1}</span>}
        {(brushOn || paintedCount > 0) && selected && <button type="button" className="scene-tool-btn" disabled={!selected.mask}
          onClick={() => scene.clearMask(selected.id)}>清除当前</button>}
        {(brushOn || paintedCount > 0) && <button type="button" className="scene-tool-btn danger" disabled={!paintedCount} onClick={() => {
          if (window.confirm('清除所有人物的涂抹选区？（可撤销）')) scene.update(draft => { draft.figures.forEach(figure => { figure.mask = null }) })
        }}>清空涂抹 ({paintedCount})</button>}
      </>}
      {!positions && <span className="scene-tool-gap" />}
      {zoomed && <button type="button" className="scene-tool-btn" aria-label="复位缩放" title="复位缩放" onClick={() => scene.setZoom(1, 0, 0)}><Scan size={16} aria-hidden="true" /></button>}
    </div>}
    <div className="scene-canvas" ref={boxRef}>
      <svg ref={svgRef} viewBox={`0 0 ${w} ${h}`} role="group" aria-label={`${positions ? '人物位置' : '底图选区'} ${w}×${h}`}
        style={zoomed ? { transform: `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.s})`, transformOrigin: '0 0' } : undefined}
        onPointerDownCapture={onDownCapture} onPointerMoveCapture={onMoveCapture} onPointerMove={move}
        onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end} onPointerLeave={() => setCursor(null)}
        onContextMenu={event => { if (painting) event.preventDefault() }}>
        {positions && <g aria-hidden="true" className="scene-position-grid">
          <rect width={w} height={h} />
          {[0.25, 0.5, 0.75].map(fraction => <path key={fraction} d={`M${w * fraction} 0V${h} M0 ${h * fraction}H${w}`} />)}
        </g>}
        {base && <image href={webPath(baseImagePath(base))} width={w} height={h} preserveAspectRatio="none" />}
        {canBrush && figures.map((figure, index) => figure.mask && <image key={`mask-${figure.id}`} href={maskOverlay(figure.mask, grid.cols, grid.rows, figureColor(index))}
          width={grid.cols * MASK_CELL} height={grid.rows * MASK_CELL} preserveAspectRatio="none" opacity={figure.id === selected?.id ? 0.5 : 0.3}
          style={{ imageRendering: 'pixelated' }} pointerEvents="none" />)}
        {boxes.map(box => <g key={box.id}>
          <rect ref={target => { if (target) targets.current.set(box.id, target); else targets.current.delete(box.id) }}
            x={box.left} y={box.top} width={box.width} height={box.height} rx={positions ? pixel * 5 : 0}
            className={positions ? 'scene-position' : 'scene-region-move'} fill={box.color} stroke={box.color}
            strokeDasharray={box.implicit ? '6 4' : undefined} role="button" tabIndex={0} aria-pressed={box.active}
            aria-label={`人物 ${box.index + 1} ${positions ? '位置' : '选区'}，${coordinates(box.region)}`}
            aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp ArrowDown" onKeyDown={event => adjustBox(event, box.id)}
            onPointerDown={event => startBox(event, box.id)} onFocus={() => scene.select(box.id)} onClick={() => scene.select(box.id)} />
          {!positions && <text x={box.left + 16 * pixel / zoom.s} y={box.top + 24 * pixel / zoom.s} fill={box.color}
            className="scene-region-number" fontSize={14 * pixel / zoom.s} pointerEvents="none">{box.index + 1}</text>}
        </g>)}
        {positions && [...boxes].sort((first, second) => Number(first.active) - Number(second.active)).map(box =>
          <g key={box.id} className="scene-position-marker" aria-hidden="true" onPointerDown={event => startBox(event, box.id)}
            transform={`translate(${box.left + box.width / 2} ${box.top + box.height / 2}) scale(${pixel})`}>
            <circle r={13} stroke={box.color} strokeWidth={1.5} fill={box.active ? box.color : '#171922'} />
            <text textAnchor="middle" dy="0.35em" fill={box.active ? '#171922' : box.color}>{box.index + 1}</text>
          </g>)}
        {handles()}
        {painting && <rect width={w} height={h} fill="transparent" className="scene-paint" onPointerDown={startPaint} />}
        {painting && cursor && <circle cx={cursor[0] * w} cy={cursor[1] * h} r={scene.brushSize * MASK_CELL} fill="none"
          stroke={scene.brushMode === 'erase' ? '#fff' : figureColor(scene.selectedIndex)} strokeWidth={2 * pixel / zoom.s} pointerEvents="none" />}
      </svg>
    </div>
  </div>
})
