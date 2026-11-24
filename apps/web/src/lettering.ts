/**
 * Comic lettering: balloons, captions and sound effects drawn over a finished image.
 *
 * Everything is in original-image pixels. Layout and geometry are pure (text width comes
 * from an injected `Measure`) so they can be unit tested; `renderLettering` draws onto any
 * 2D context and is shared by the live preview and the full-resolution PNG export.
 */

import { cornerAt, insideRegion, normalizeRegions, renderRegionSelection, type BlurRegion, type Corner } from './lettering-regions.ts'

export type LetterKind = 'speech' | 'thought' | 'shout' | 'caption' | 'sfx'
export type LetterFont = 'sans' | 'serif'
export interface Point { x: number; y: number }

export interface LetterItem {
  id: string
  kind: LetterKind
  /** Centre of the balloon / text block. */
  x: number
  y: number
  text: string
  size: number
  font: LetterFont
  vertical: boolean
  /** Characters per line (horizontal) or column (vertical) before auto wrap; 0 = no wrap. */
  wrap: number
  /** Absolute tail tip; only speech / thought / shout draw it. */
  tail: Point | null
  /** Degrees; sound effects only. */
  rotation: number
  /** Text colour (sound effects) — balloons always use black text. */
  fill: string
  /** Outline colour (sound effects). */
  stroke: string
}

/** `regions` was added later; layouts stored without it load with no regions. */
export interface Lettering { version: 1; items: LetterItem[]; regions: BlurRegion[] }

export const KIND_LABEL: Record<LetterKind, string> = { speech: '对白', thought: '心声', shout: '喊叫', caption: '旁白', sfx: '拟声' }
export const KINDS = Object.keys(KIND_LABEL) as LetterKind[]
export const hasTail = (kind: LetterKind) => kind === 'speech' || kind === 'thought' || kind === 'shout'

export const MAX_ITEMS = 100
export const MAX_TEXT = 500
export const MIN_SIZE = 8
export const MAX_SIZE = 600
export const MAX_WRAP = 40

const FONT_STACK: Record<LetterFont, string> = {
  sans: '"Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", "WenQuanYi Micro Hei", sans-serif',
  serif: '"Noto Serif CJK SC", "Source Han Serif SC", "Songti SC", "SimSun", serif',
}

export const fontFor = (item: Pick<LetterItem, 'kind' | 'font' | 'size'>) =>
  `${item.kind === 'sfx' ? 900 : item.kind === 'shout' ? 800 : 600} ${item.size}px ${FONT_STACK[item.font]}`

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value))
const finite = (value: unknown, fallback: number) => typeof value === 'number' && Number.isFinite(value) ? value : fallback
const COLOR = /^#[0-9a-f]{6}$/i

export const newId = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4)

/** A fresh element of `kind` centred at `at`, sized for an image of width `imageW`. */
export function createItem(kind: LetterKind, at: Point, imageW: number, id = newId()): LetterItem {
  const size = Math.round(clamp(imageW / (kind === 'sfx' ? 12 : 30), MIN_SIZE, MAX_SIZE))
  return {
    id, kind, x: Math.round(at.x), y: Math.round(at.y),
    text: { speech: '对白', thought: '……', shout: '喂！', caption: '旁白文字', sfx: '咚' }[kind],
    size, font: 'sans', vertical: kind !== 'caption', wrap: kind === 'sfx' ? 0 : 8,
    tail: hasTail(kind) ? { x: Math.round(at.x - size * 3), y: Math.round(at.y + size * 5) } : null,
    rotation: kind === 'sfx' ? -12 : 0, fill: kind === 'sfx' ? '#ffffff' : '#000000', stroke: '#000000',
  }
}

/** Validate untrusted stored JSON; anything malformed is dropped or clamped. */
export function normalizeLettering(raw: unknown): Lettering {
  const source = raw && typeof raw === 'object' ? (raw as { items?: unknown }).items : null
  const items: LetterItem[] = []
  const seen = new Set<string>()
  for (const entry of Array.isArray(source) ? source : []) {
    if (items.length >= MAX_ITEMS) break
    if (!entry || typeof entry !== 'object') continue
    const value = entry as Record<string, unknown>
    const kind = KINDS.includes(value.kind as LetterKind) ? value.kind as LetterKind : null
    if (!kind) continue
    let id = typeof value.id === 'string' && value.id && value.id.length <= 40 ? value.id : newId()
    if (seen.has(id)) id = newId()
    seen.add(id)
    const tail = value.tail && typeof value.tail === 'object' ? value.tail as Record<string, unknown> : null
    items.push({
      id, kind,
      x: finite(value.x, 0), y: finite(value.y, 0),
      text: typeof value.text === 'string' ? value.text.slice(0, MAX_TEXT) : '',
      size: clamp(Math.round(finite(value.size, 32)), MIN_SIZE, MAX_SIZE),
      font: value.font === 'serif' ? 'serif' : 'sans',
      vertical: value.vertical === true,
      wrap: clamp(Math.round(finite(value.wrap, 0)), 0, MAX_WRAP),
      tail: hasTail(kind) && tail ? { x: finite(tail.x, 0), y: finite(tail.y, 0) } : null,
      rotation: kind === 'sfx' ? clamp(finite(value.rotation, 0), -180, 180) : 0,
      fill: typeof value.fill === 'string' && COLOR.test(value.fill) ? value.fill : '#000000',
      stroke: typeof value.stroke === 'string' && COLOR.test(value.stroke) ? value.stroke : '#000000',
    })
  }
  const regions = normalizeRegions(raw && typeof raw === 'object' ? (raw as { regions?: unknown }).regions : null, newId, seen)
  return { version: 1, items, regions }
}

// Text layout ---------------------------------------------------------------------------

export type Measure = (text: string, font: string) => number
/** One drawn run, centred at (x, y) relative to the block centre. */
export interface TextRun { text: string; x: number; y: number; rotate: boolean }
export interface TextBlock { w: number; h: number; runs: TextRun[] }

/** Glyphs turned 90° in vertical writing (long marks, dashes, brackets). */
const ROTATED = new Set(Array.from('ー—―…‥～〜~-–_()（）[]［］{}｛｝「」『』【】〔〕〈〉《》<>＜＞=＝'))
/** Punctuation that sits in the upper-right of its cell in vertical writing. */
const CORNER = new Set(Array.from('、。，．,.'))

/** Hard breaks on newlines, then soft-wrap every `wrap` characters (code points). */
export function wrapLines(text: string, wrap: number): string[] {
  const lines: string[] = []
  for (const paragraph of text.replace(/\r\n?/g, '\n').split('\n')) {
    const chars = Array.from(paragraph)
    if (!wrap || chars.length <= wrap) { lines.push(paragraph); continue }
    for (let start = 0; start < chars.length; start += wrap) lines.push(chars.slice(start, start + wrap).join(''))
  }
  return lines
}

export const lineHeight = (size: number) => size * 1.25

export function layoutText(item: Pick<LetterItem, 'text' | 'size' | 'vertical' | 'wrap' | 'kind' | 'font'>, measure: Measure): TextBlock {
  const lines = wrapLines(item.text, item.wrap)
  const size = item.size
  const lead = lineHeight(size)
  const runs: TextRun[] = []
  if (!item.vertical) {
    const font = fontFor(item)
    const w = Math.max(size, ...lines.map(line => measure(line, font)))
    const h = lines.length * lead
    lines.forEach((line, index) => runs.push({ text: line, x: 0, y: -h / 2 + lead * (index + 0.5), rotate: false }))
    return { w, h, runs }
  }
  const advance = size * 1.05
  const columns = lines.map(line => Array.from(line))
  const w = columns.length * lead
  const h = Math.max(1, ...columns.map(column => column.length)) * advance
  columns.forEach((column, index) => {
    // Columns run right to left; characters top to bottom.
    const x = w / 2 - lead * (index + 0.5)
    column.forEach((char, row) => {
      const corner = CORNER.has(char)
      runs.push({ text: char, x: x + (corner ? size * 0.55 : 0), y: -h / 2 + advance * (row + 0.5) - (corner ? size * 0.55 : 0), rotate: ROTATED.has(char) })
    })
  })
  return { w, h, runs }
}

// Balloon geometry ----------------------------------------------------------------------

export interface Shape { rx: number; ry: number; block: TextBlock }

export const strokeWidth = (size: number) => Math.max(2, size * 0.09)

/** Half-extents of the balloon body (caption = rectangle, others = ellipse, sfx = text box). */
export function shapeOf(item: LetterItem, measure: Measure): Shape {
  const block = layoutText(item, measure)
  const pad = item.size * 0.45
  if (item.kind === 'sfx') return { rx: block.w / 2 + item.size * 0.12, ry: block.h / 2, block }
  if (item.kind === 'caption') return { rx: block.w / 2 + pad, ry: block.h / 2 + pad * 0.8, block }
  // An ellipse with the content's aspect ratio circumscribes it at √2.
  const grow = item.kind === 'shout' ? 1.55 : 1.42
  return { rx: block.w / 2 * grow + pad, ry: block.h / 2 * grow + pad, block }
}

const ellipsePoint = (item: Point, rx: number, ry: number, angle: number): Point =>
  ({ x: item.x + rx * Math.cos(angle), y: item.y + ry * Math.sin(angle) })

/** Parametric angle of the ellipse point facing `target`. */
export const facingAngle = (centre: Point, rx: number, ry: number, target: Point) =>
  Math.atan2((target.y - centre.y) / Math.max(ry, 1e-6), (target.x - centre.x) / Math.max(rx, 1e-6))

/** Tail tip inside the body draws nothing. */
export function tailVisible(item: LetterItem, shape: Shape): boolean {
  if (!item.tail || !hasTail(item.kind)) return false
  const dx = (item.tail.x - item.x) / shape.rx
  const dy = (item.tail.y - item.y) / shape.ry
  return dx * dx + dy * dy > 1.05
}

/** Tail polygon: two base points on the body edge and the tip. */
export function tailPoints(item: LetterItem, shape: Shape): [Point, Point, Point] | null {
  if (!tailVisible(item, shape) || !item.tail) return null
  const angle = facingAngle(item, shape.rx, shape.ry, item.tail)
  const spread = clamp(item.size * 0.55 / Math.max(shape.rx, shape.ry), 0.08, 0.5)
  // Shout bodies have spikes outside the ellipse; start from just inside the base ellipse.
  const inset = item.kind === 'shout' ? 0.95 : 0.98
  return [ellipsePoint(item, shape.rx * inset, shape.ry * inset, angle - spread), item.tail, ellipsePoint(item, shape.rx * inset, shape.ry * inset, angle + spread)]
}

/** Centres and radii of the shrinking bubbles that form a thought tail. */
export function thoughtBubbles(item: LetterItem, shape: Shape): { x: number; y: number; r: number }[] {
  if (item.kind !== 'thought' || !tailVisible(item, shape) || !item.tail) return []
  const edge = ellipsePoint(item, shape.rx, shape.ry, facingAngle(item, shape.rx, shape.ry, item.tail))
  return [[0.3, 0.42], [0.65, 0.3], [1, 0.18]].map(([t, r]) => ({
    x: edge.x + (item.tail!.x - edge.x) * t, y: edge.y + (item.tail!.y - edge.y) * t, r: item.size * r,
  }))
}

/** Deterministic 0..1 pseudo random from a string seed (shout spikes stay put between renders). */
function seeded(seed: string): () => number {
  let state = 2166136261
  for (const char of seed) state = Math.imul(state ^ char.charCodeAt(0), 16777619)
  return () => {
    state = Math.imul(state ^ (state >>> 15), 2246822507)
    state = Math.imul(state ^ (state >>> 13), 3266489909)
    return ((state ^= state >>> 16) >>> 0) / 4294967296
  }
}

/** Closed outline of the balloon body as polygon / curve commands. */
export function bodyPath(item: LetterItem, shape: Shape): Path2DLike {
  const path = new PathRecorder()
  const { rx, ry } = shape
  if (item.kind === 'caption') {
    path.rect(item.x - rx, item.y - ry, rx * 2, ry * 2)
  } else if (item.kind === 'thought') {
    const perimeter = Math.PI * (3 * (rx + ry) - Math.sqrt((3 * rx + ry) * (rx + 3 * ry)))
    const bumps = Math.max(8, Math.round(perimeter / (item.size * 1.8)))
    const at = (i: number, scale: number) => ellipsePoint(item, rx * scale, ry * scale, (i / bumps) * Math.PI * 2)
    const start = at(0, 0.94)
    path.moveTo(start.x, start.y)
    for (let i = 0; i < bumps; i += 1) {
      const control = at(i + 0.5, 1.16)
      const end = at(i + 1, 0.94)
      path.quadraticCurveTo(control.x, control.y, end.x, end.y)
    }
    path.closePath()
  } else if (item.kind === 'shout') {
    const random = seeded(item.id)
    const spikes = Math.max(10, Math.round((rx + ry) / (item.size * 0.55)))
    for (let i = 0; i < spikes * 2; i += 1) {
      const outer = i % 2 === 0
      const scale = outer ? 1.12 + random() * 0.22 : 0.9 + random() * 0.05
      const point = ellipsePoint(item, rx * scale, ry * scale, ((i + random() * 0.4 - 0.2) / (spikes * 2)) * Math.PI * 2)
      if (i === 0) path.moveTo(point.x, point.y); else path.lineTo(point.x, point.y)
    }
    path.closePath()
  } else {
    path.ellipse(item.x, item.y, rx, ry)
  }
  return path
}

/** Recorded path commands, replayed onto a canvas context (keeps geometry testable in Node). */
export type PathCommand =
  | ['M' | 'L', number, number]
  | ['Q', number, number, number, number]
  | ['E', number, number, number, number]
  | ['R', number, number, number, number]
  | ['Z']
export interface Path2DLike { commands: PathCommand[] }

class PathRecorder implements Path2DLike {
  commands: PathCommand[] = []
  moveTo(x: number, y: number) { this.commands.push(['M', x, y]) }
  lineTo(x: number, y: number) { this.commands.push(['L', x, y]) }
  quadraticCurveTo(cx: number, cy: number, x: number, y: number) { this.commands.push(['Q', cx, cy, x, y]) }
  ellipse(x: number, y: number, rx: number, ry: number) { this.commands.push(['E', x, y, rx, ry]) }
  rect(x: number, y: number, w: number, h: number) { this.commands.push(['R', x, y, w, h]) }
  closePath() { this.commands.push(['Z']) }
}

function trace(ctx: CanvasRenderingContext2D, path: Path2DLike) {
  ctx.beginPath()
  for (const command of path.commands) {
    switch (command[0]) {
      case 'M': ctx.moveTo(command[1], command[2]); break
      case 'L': ctx.lineTo(command[1], command[2]); break
      case 'Q': ctx.quadraticCurveTo(command[1], command[2], command[3], command[4]); break
      case 'E': ctx.moveTo(command[1] + command[3], command[2]); ctx.ellipse(command[1], command[2], command[3], command[4], 0, 0, Math.PI * 2); break
      case 'R': ctx.rect(command[1], command[2], command[3], command[4]); break
      case 'Z': ctx.closePath(); break
    }
  }
}

// Hit testing ---------------------------------------------------------------------------

/** Rotate `point` around `centre` by -`degrees` (into the item's local frame). */
export function toLocal(point: Point, centre: Point, degrees: number): Point {
  const angle = -degrees * Math.PI / 180
  const dx = point.x - centre.x, dy = point.y - centre.y
  return { x: centre.x + dx * Math.cos(angle) - dy * Math.sin(angle), y: centre.y + dx * Math.sin(angle) + dy * Math.cos(angle) }
}

export function insideBody(item: LetterItem, shape: Shape, point: Point): boolean {
  const local = toLocal(point, item, item.rotation)
  const dx = (local.x - item.x) / shape.rx, dy = (local.y - item.y) / shape.ry
  if (item.kind === 'caption' || item.kind === 'sfx') return Math.abs(dx) <= 1 && Math.abs(dy) <= 1
  return dx * dx + dy * dy <= 1.1
}

export type Hit = { id: string; part: 'body' | 'tail' } | { id: string; part: 'corner'; corner: Corner } | { id: string; part: 'region' }

/**
 * Element under `point`: the selected region's corner or element's tail handle first, then
 * lettering topmost first, then blur regions (always below lettering) topmost first.
 */
export function hitTest(items: LetterItem[], measure: Measure, point: Point, handleRadius: number, selectedId: string | null, regions: BlurRegion[] = []): Hit | null {
  const region = regions.find(entry => entry.id === selectedId)
  const corner = region ? cornerAt(region, point, handleRadius) : null
  if (region && corner !== null) return { id: region.id, part: 'corner', corner }
  const selected = items.find(item => item.id === selectedId)
  if (selected?.tail && hasTail(selected.kind) && Math.hypot(point.x - selected.tail.x, point.y - selected.tail.y) <= handleRadius) return { id: selected.id, part: 'tail' }
  for (let index = items.length - 1; index >= 0; index -= 1) {
    const item = items[index]
    if (insideBody(item, shapeOf(item, measure), point)) return { id: item.id, part: 'body' }
  }
  for (let index = regions.length - 1; index >= 0; index -= 1) if (insideRegion(regions[index], point)) return { id: regions[index].id, part: 'region' }
  return null
}

// Rendering -----------------------------------------------------------------------------

export const canvasMeasure = (ctx: CanvasRenderingContext2D): Measure => (text, font) => { ctx.font = font; return ctx.measureText(text).width }

function drawText(ctx: CanvasRenderingContext2D, item: LetterItem, block: TextBlock, outline: number) {
  ctx.font = fontFor(item)
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  const each = (draw: (text: string) => void) => {
    for (const run of block.runs) {
      ctx.save()
      ctx.translate(item.x + run.x, item.y + run.y)
      if (run.rotate) ctx.rotate(Math.PI / 2)
      draw(run.text)
      ctx.restore()
    }
  }
  if (outline > 0) {
    ctx.lineJoin = 'round'
    ctx.lineWidth = outline
    ctx.strokeStyle = item.stroke
    each(text => ctx.strokeText(text, 0, 0))
  }
  ctx.fillStyle = item.kind === 'sfx' ? item.fill : '#000000'
  each(text => ctx.fillText(text, 0, 0))
}

export function renderItem(ctx: CanvasRenderingContext2D, item: LetterItem, measure: Measure) {
  const shape = shapeOf(item, measure)
  ctx.save()
  if (item.kind === 'sfx') {
    ctx.translate(item.x, item.y); ctx.rotate(item.rotation * Math.PI / 180); ctx.translate(-item.x, -item.y)
    drawText(ctx, item, shape.block, item.size * 0.28)
    ctx.restore()
    return
  }
  const line = strokeWidth(item.size)
  ctx.lineWidth = line
  ctx.lineJoin = 'round'
  ctx.strokeStyle = '#000000'
  ctx.fillStyle = '#ffffff'
  const body = bodyPath(item, shape)
  const tail = item.kind === 'thought' ? null : tailPoints(item, shape)
  const tailPath = (points: [Point, Point, Point]) => {
    ctx.beginPath(); ctx.moveTo(points[0].x, points[0].y); ctx.lineTo(points[1].x, points[1].y); ctx.lineTo(points[2].x, points[2].y)
  }
  // Stroke both, then fill both so each fill hides the other's outline at the joint.
  if (tail) { tailPath(tail); ctx.stroke() }
  trace(ctx, body); ctx.stroke(); ctx.fill()
  if (tail) { tailPath(tail); ctx.closePath(); ctx.fill() }
  for (const bubble of thoughtBubbles(item, shape)) {
    ctx.beginPath(); ctx.arc(bubble.x, bubble.y, bubble.r, 0, Math.PI * 2); ctx.fill(); ctx.stroke()
  }
  drawText(ctx, item, shape.block, 0)
  ctx.restore()
}

export interface RenderOptions { selectedId?: string | null; handleRadius?: number; regions?: BlurRegion[] }

/** Draw all elements (bottom first); with `selectedId`, add editor-only selection marks. */
export function renderLettering(ctx: CanvasRenderingContext2D, items: LetterItem[], options: RenderOptions = {}) {
  const measure = canvasMeasure(ctx)
  for (const item of items) renderItem(ctx, item, measure)
  const radius = options.handleRadius ?? 8
  const region = options.regions?.find(entry => entry.id === options.selectedId)
  if (region) renderRegionSelection(ctx, region, radius)
  const selected = items.find(item => item.id === options.selectedId)
  if (!selected) return
  const shape = shapeOf(selected, measure)
  ctx.save()
  ctx.translate(selected.x, selected.y); ctx.rotate(selected.rotation * Math.PI / 180)
  ctx.setLineDash([radius, radius * 0.7])
  ctx.lineWidth = Math.max(1, radius / 4)
  ctx.strokeStyle = '#3b82f6'
  const margin = radius * 0.8
  ctx.strokeRect(-shape.rx - margin, -shape.ry - margin, (shape.rx + margin) * 2, (shape.ry + margin) * 2)
  ctx.restore()
  if (selected.tail && hasTail(selected.kind)) {
    ctx.save()
    ctx.beginPath(); ctx.arc(selected.tail.x, selected.tail.y, radius, 0, Math.PI * 2)
    ctx.fillStyle = '#3b82f6cc'; ctx.strokeStyle = '#ffffff'; ctx.lineWidth = Math.max(1, radius / 4)
    ctx.fill(); ctx.stroke()
    ctx.restore()
  }
}

// Browser storage -----------------------------------------------------------------------

export interface KeyValueStorage { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void }

const KEY_PREFIX = 'comic-lettering:'
const INDEX_KEY = 'comic-lettering-index'
export const MAX_STORED = 40

function readIndex(storage: KeyValueStorage): { id: string; at: number }[] {
  try {
    const value = JSON.parse(storage.getItem(INDEX_KEY) ?? '[]') as unknown
    return Array.isArray(value) ? value.filter((entry): entry is { id: string; at: number } =>
      !!entry && typeof entry.id === 'string' && typeof entry.at === 'number') : []
  } catch { return [] }
}

export function loadLettering(storage: KeyValueStorage, imageId: string): Lettering {
  try { return normalizeLettering(JSON.parse(storage.getItem(KEY_PREFIX + imageId) ?? 'null')) } catch { return { version: 1, items: [], regions: [] } }
}

/** Persist one image's layout; keep only the newest `MAX_STORED` layouts. Empty layouts are removed. */
export function saveLettering(storage: KeyValueStorage, imageId: string, layout: Pick<Lettering, 'items' | 'regions'>, now = Date.now()) {
  const index = readIndex(storage).filter(entry => entry.id !== imageId)
  if (layout.items.length || layout.regions.length) {
    storage.setItem(KEY_PREFIX + imageId, JSON.stringify({ version: 1, items: layout.items, regions: layout.regions } satisfies Lettering))
    index.unshift({ id: imageId, at: now })
  } else {
    storage.removeItem(KEY_PREFIX + imageId)
  }
  index.sort((a, b) => b.at - a.at)
  for (const stale of index.splice(MAX_STORED)) storage.removeItem(KEY_PREFIX + stale.id)
  storage.setItem(INDEX_KEY, JSON.stringify(index))
}
