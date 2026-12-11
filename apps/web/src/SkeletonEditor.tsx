import { useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { observer } from 'mobx-react-lite'
import {
  LIMBS, baseImagePath, figureRegion, jointColor, limbColor, limbPolygon, lineWidthPx,
  type Joint, type Point, type Region, type SceneDraft,
} from './scene-geometry'
import { webPath } from './api'
import type { RegionHandle, SceneStore } from './scene-store'
import { MASK_CELL, maskGrid, maskOverlay } from './mask-paint'
import { useIsMobile } from './mobile'

export const FIGURE_COLORS = ['#f5c26b', '#7dd3fc', '#f9a8d4', '#86efac', '#c4b5fd', '#fca5a5', '#fde68a', '#99f6e4']
export const figureColor = (index: number) => FIGURE_COLORS[index % FIGURE_COLORS.length]

type Drag =
  | { kind: 'joint'; id: string; joint: number }
  | { kind: 'figure'; id: string; start: Point }
  | { kind: 'region'; id: string; handle: RegionHandle; start: Point }
  | { kind: 'paint'; id: string; last: Point; erase: boolean }

const polygonPoints = (points: Point[]) => points.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(' ')

/** Pose drawing in canvas pixels: the same limbs, colours and widths as the server PNG. */
function PoseShapes({ joints, w, h, stroke, onLimbDown }: {
  joints: Joint[]; w: number; h: number; stroke: number; onLimbDown?: (event: ReactPointerEvent<SVGElement>) => void
}) {
  const points = joints.map(joint => joint ? [joint[0] * w, joint[1] * h] as Point : null)
  return <g>
    {LIMBS.map(([a, b], limb) => {
      const start = points[a - 1], end = points[b - 1]
      if (!start || !end) return null
      return <polygon key={limb} points={polygonPoints(limbPolygon(start, end, stroke))} fill={limbColor(limb)}
        className={onLimbDown ? 'scene-limb' : undefined} onPointerDown={onLimbDown} />
    })}
    {points.map((point, index) => point && <circle key={index} cx={point[0]} cy={point[1]} r={stroke} fill={jointColor(index)} pointerEvents="none" />)}
  </g>
}

/** Static preview of a scene's skeletons (gallery, presets). */
export function SkeletonPreview({ scene, className }: { scene: Pick<SceneDraft, 'canvas'> & { figures: { joints: Joint[] }[] }; className?: string }) {
  const { w, h } = scene.canvas
  const stroke = lineWidthPx(scene.canvas)
  return <svg className={className ?? 'scene-preview'} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`骨架预览 ${w}×${h}`}>
    <rect width={w} height={h} fill="#000" />
    {scene.figures.map((figure, index) => <PoseShapes key={index} joints={figure.joints} w={w} h={h} stroke={stroke} />)}
  </svg>
}

export const SkeletonEditor = observer(({ scene }: { scene: SceneStore }) => {
  const svgRef = useRef<SVGSVGElement>(null)
  const drag = useRef<Drag | null>(null)
  const [cursor, setCursor] = useState<Point | null>(null)
  const mobile = useIsMobile()
  // Two-finger pinch zoom / pan (phones): screen positions of active pointers.
  const touches = useRef(new Map<number, { x: number; y: number }>())
  const pinch = useRef<{ dist: number; mid: { x: number; y: number }; s: number; x: number; y: number } | null>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const local = (event: ReactPointerEvent) => {
    const rect = boxRef.current?.getBoundingClientRect()
    return { x: event.clientX - (rect?.left ?? 0), y: event.clientY - (rect?.top ?? 0) }
  }
  const pinchState = () => {
    const [a, b] = [...touches.current.values()]
    return { dist: Math.hypot(a.x - b.x, a.y - b.y) || 1, mid: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } }
  }
  const onDownCapture = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (event.pointerType !== 'touch') return
    touches.current.set(event.pointerId, local(event))
    if (touches.current.size === 2) {
      // Second finger: abandon the stroke/drag the first finger started and zoom instead.
      event.stopPropagation(); event.preventDefault()
      if (drag.current) { drag.current = null; if (scene.endGesture()) scene.undo() }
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
  const onUpCapture = (event: ReactPointerEvent<SVGSVGElement>) => {
    touches.current.delete(event.pointerId)
    if (touches.current.size < 2) pinch.current = null
  }
  const { w, h } = scene.draft.canvas
  const stroke = lineWidthPx(scene.draft.canvas)
  const hit = Math.max(stroke * 1.8, Math.max(w, h) / 70)

  const toCanvas = (event: ReactPointerEvent): Point | null => {
    const svg = svgRef.current
    const matrix = svg?.getScreenCTM()
    if (!svg || !matrix) return null
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse())
    return [point.x / w, point.y / h]
  }

  const begin = (event: ReactPointerEvent<SVGElement>, next: Drag) => {
    if (event.button !== 0 && !(next.kind === 'paint' && event.button === 2)) return
    event.stopPropagation(); event.preventDefault()
    svgRef.current?.setPointerCapture(event.pointerId)
    scene.beginGesture(next.id)
    drag.current = next
  }

  const move = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (painting) setCursor(toCanvas(event))
    const current = drag.current
    if (!current) return
    const point = toCanvas(event)
    if (!point) return
    if (current.kind === 'paint') {
      scene.paintStroke(current.id, current.last, point, current.erase)
      current.last = point
      return
    }
    if (current.kind === 'joint') {
      // Alt: this joint only; Shift: swing around its parent joint; otherwise the linked setting.
      const mode = event.altKey ? 'single' : event.shiftKey ? 'rotate' : scene.linkJoints ? 'linked' : 'single'
      scene.dragJoint(current.id, current.joint, point, mode)
    }
    else if (current.kind === 'figure') scene.dragFigure(current.id, point[0] - current.start[0], point[1] - current.start[1])
    else scene.dragRegion(current.id, current.handle, point[0] - current.start[0], point[1] - current.start[1])
  }

  const end = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!drag.current) return
    drag.current = null
    scene.endGesture()
    if (svgRef.current?.hasPointerCapture(event.pointerId)) svgRef.current.releasePointerCapture(event.pointerId)
  }

  const regionBox = (region: Region, index: number, selected: boolean, manual: boolean, id: string) => {
    const x = region.x * w, y = region.y * h, rw = region.w * w, rh = region.h * h
    const color = figureColor(index)
    const handle = Math.max(w, h) / 90
    const corners: [RegionHandle, number, number][] = [['nw', x, y], ['ne', x + rw, y], ['sw', x, y + rh], ['se', x + rw, y + rh],
      ['n', x + rw / 2, y], ['s', x + rw / 2, y + rh], ['w', x, y + rh / 2], ['e', x + rw, y + rh / 2]]
    return <g key={`region-${id}`} className="scene-region">
      <rect x={x} y={y} width={rw} height={rh} fill={selected && manual ? `${color}14` : 'none'} stroke={color}
        strokeOpacity={selected ? 0.95 : 0.45} strokeWidth={Math.max(w, h) / 400} strokeDasharray={manual ? undefined : `${handle} ${handle * 0.7}`}
        pointerEvents={selected && manual ? 'all' : 'none'} className={selected && manual ? 'scene-region-move' : undefined}
        onPointerDown={event => { const start = toCanvas(event); if (start) begin(event, { kind: 'region', id, handle: 'move', start }) }} />
      <text x={x + handle * 0.6} y={y + handle * 2.2} fill={color} fontSize={handle * 2} pointerEvents="none">{index + 1}{manual ? '' : ' 自动'}</text>
      {selected && manual && corners.map(([name, cx, cy]) => {
        // Large, easy-to-grab corner handles, kept inside the canvas (full-height strips
        // have their corners on the canvas edge); the hit area is wider than the visual.
        const edge = name.length === 1
        const size = handle * (edge ? 3.8 : 4.5), hit = handle * 8
        const px = Math.min(w - size / 2, Math.max(size / 2, cx)), py = Math.min(h - size / 2, Math.max(size / 2, cy))
        const down = (event: ReactPointerEvent<SVGRectElement>) => { const start = toCanvas(event); if (start) begin(event, { kind: 'region', id, handle: name, start }) }
        return <g key={name} className={`scene-handle scene-handle-${name}`}>
          <rect x={px - hit / 2} y={py - hit / 2} width={hit} height={hit} fill="transparent" onPointerDown={down} />
          <rect x={px - size / 2} y={py - size / 2} width={size} height={size} rx={edge ? size / 2 : size * 0.2} fill={color} stroke="#fff"
            strokeWidth={handle * 0.5} pointerEvents="none" />
        </g>
      })}
    </g>
  }

  const figures = scene.draft.figures
  const selected = scene.selected
  const canBrush = Boolean(scene.draft.base) && !scene.draft.base?.inpaint
  const painting = Boolean(canBrush && selected && scene.brushMode !== 'off')
  const grid = maskGrid(w, h)
  const startPaint = (event: ReactPointerEvent<SVGRectElement>) => {
    const point = toCanvas(event)
    if (!point || !selected) return
    const erase = scene.brushMode === 'erase' || event.button === 2
    begin(event, { kind: 'paint', id: selected.id, last: point, erase })
    scene.paintStroke(selected.id, point, point, erase)
  }
  const zoom = scene.zoom
  const brushOn = canBrush && scene.brushMode !== 'off'
  const paintedCount = figures.filter(figure => Boolean(figure.mask)).length
  return <div className="scene-canvas-wrap">
    {(canBrush || mobile || zoom.s > 1) && <div className="scene-canvas-tools" role="toolbar" aria-label="选区工具">
      {canBrush && <>
        <div className="scene-tool-seg">
          {([['off', '方框'], ['paint', '画笔'], ['erase', '橡皮']] as const).map(([mode, label]) => <button key={mode} type="button"
            className={scene.brushMode === mode ? 'active' : ''} aria-pressed={scene.brushMode === mode} onClick={() => scene.setBrush(mode)}>{label}</button>)}
        </div>
        {brushOn && <label className="scene-tool-size"><span>{scene.brushSize * 16}px</span><input type="range" min={1} max={40} value={scene.brushSize} aria-label="笔刷粗细"
          onChange={event => scene.setBrush(scene.brushMode, Number(event.target.value))} /></label>}
        {brushOn && <span className="scene-tool-hint">{selected
          ? <><span className="scene-dot" style={{ background: figureColor(scene.selectedIndex) }} aria-hidden="true" /> 涂人物 {scene.selectedIndex + 1}（右键擦除）</>
          : '先选中一个人物'}</span>}
        {selected?.mask && <button type="button" className="scene-tool-btn" onClick={() => scene.clearMask(selected.id)}>清除当前</button>}
        {paintedCount > 0 && <button type="button" className="scene-tool-btn danger" onClick={() => {
          if (window.confirm('清除所有人物的涂抹选区？（可撤销）')) scene.update(draft => { draft.figures.forEach(figure => { figure.mask = null }) })
        }}>清空涂抹 ({paintedCount})</button>}
      </>}
      <span className="scene-tool-gap" />
      {mobile && <button type="button" className="scene-tool-btn" disabled={!scene.canUndo} onClick={() => scene.undo()}>撤销</button>}
      {zoom.s > 1 && <button type="button" className="scene-tool-btn" onClick={() => scene.setZoom(1, 0, 0)}>复位缩放</button>}
    </div>}
    <div className="scene-canvas" ref={boxRef}>
    <svg ref={svgRef} viewBox={`0 0 ${w} ${h}`} style={zoom.s > 1 ? { transform: `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.s})`, transformOrigin: '0 0' } : undefined}
      onPointerDownCapture={onDownCapture} onPointerMoveCapture={onMoveCapture} onPointerUpCapture={onUpCapture} onPointerCancelCapture={onUpCapture} role="application" aria-label={`骨架编辑器 ${w}×${h}：拖动关节或身体，选中人物后可调整区域框`}
      onPointerMove={move} onPointerUp={end} onPointerCancel={end} onLostPointerCapture={() => { if (drag.current) { drag.current = null; scene.endGesture() } }}
      onPointerDown={event => { if (event.target === event.currentTarget || (event.target as Element).classList.contains('scene-background')) scene.select(null) }}>
      <rect className="scene-background" width={w} height={h} fill="#000" />
      {scene.draft.base && <image className="scene-background" href={webPath(baseImagePath(scene.draft.base))}
        width={w} height={h} preserveAspectRatio="none" />}
      {figures.map(figure => <g key={figure.id} opacity={(scene.draft.base ? 0.3 : 1) * (selected && selected.id !== figure.id ? 0.75 : 1)}>
        <PoseShapes joints={figure.joints} w={w} h={h} stroke={stroke}
          onLimbDown={event => { const start = toCanvas(event); if (start) begin(event, { kind: 'figure', id: figure.id, start }) }} />
      </g>)}
      {scene.draft.base && figures.map((figure, index) => figure.mask && <image key={`mask-${figure.id}`} href={maskOverlay(figure.mask, grid.cols, grid.rows, figureColor(index))}
        width={grid.cols * MASK_CELL} height={grid.rows * MASK_CELL} preserveAspectRatio="none" opacity={figure.id === selected?.id ? 0.5 : 0.3}
        style={{ imageRendering: 'pixelated' }} pointerEvents="none" />)}
      {figures.map((figure, index) => {
        const region = figureRegion(figure)
        // Painting hides the boxes: the brush overlay is what counts then.
        return region && !brushOn ? regionBox(region, index, figure.id === selected?.id, figure.region !== null, figure.id) : null
      })}
      {figures.map((figure, index) => <g key={`joints-${figure.id}`}>
        {figure.joints.map((joint, jointIndex) => joint && <circle key={jointIndex} cx={joint[0] * w} cy={joint[1] * h} r={hit}
          className={`scene-joint${figure.id === selected?.id ? ' selected-figure' : ''}${figure.id === selected?.id && scene.selectedJoint === jointIndex ? ' active' : ''}`}
          stroke={figure.id === selected?.id ? figureColor(index) : 'transparent'} strokeWidth={Math.max(w, h) / 500}
          onPointerDown={event => { begin(event, { kind: 'joint', id: figure.id, joint: jointIndex }); scene.selectJoint(jointIndex) }} />)}
      </g>)}
      {painting && <rect width={w} height={h} fill="transparent" className="scene-paint" onPointerDown={startPaint}
        onPointerLeave={() => setCursor(null)} onContextMenu={event => event.preventDefault()} />}
      {painting && cursor && <circle cx={cursor[0] * w} cy={cursor[1] * h} r={scene.brushSize * MASK_CELL} fill="none"
        stroke={scene.brushMode === 'erase' ? '#fff' : figureColor(scene.selectedIndex)} strokeWidth={Math.max(w, h) / 400} pointerEvents="none" />}
    </svg>
    </div>
  </div>
})
