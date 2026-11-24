/**
 * Local blur / mosaic regions for the lettering editor.
 *
 * Regions are drawn over the original image and under all lettering. Each region samples
 * the original image (not other regions). Geometry is pure and unit tested; the canvas
 * effect code runs only in the browser.
 */
import type { Point } from './lettering.ts'

export type RegionEffect = 'blur' | 'mosaic'
export type RegionShape = 'rect' | 'ellipse'

export interface BlurRegion {
  id: string
  effect: RegionEffect
  shape: RegionShape
  /** Centre and full size in original-image pixels. */
  x: number
  y: number
  w: number
  h: number
  /** Blur radius or mosaic cell size, image px. */
  strength: number
  /** Soft edge width, image px (0 = hard edge). */
  feather: number
}

export const EFFECT_LABEL: Record<RegionEffect, string> = { blur: '模糊', mosaic: '马赛克' }
export const SHAPE_LABEL: Record<RegionShape, string> = { ellipse: '椭圆', rect: '矩形' }
export const MAX_REGIONS = 30
export const MIN_REGION = 8
export const MAX_STRENGTH = 200
export const MAX_FEATHER = 200

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value))
const finite = (value: unknown, fallback: number) => typeof value === 'number' && Number.isFinite(value) ? value : fallback

export function createRegion(effect: RegionEffect, at: Point, imageW: number, id: string): BlurRegion {
  const side = Math.max(MIN_REGION, Math.round(imageW * 0.25))
  return {
    id, effect, shape: effect === 'blur' ? 'ellipse' : 'rect', x: Math.round(at.x), y: Math.round(at.y), w: side, h: side,
    strength: effect === 'blur' ? Math.max(2, Math.round(imageW / 90)) : Math.max(4, Math.round(imageW / 48)),
    feather: effect === 'blur' ? Math.round(imageW / 60) : 0,
  }
}

export function normalizeRegions(raw: unknown, newId: () => string, taken: Set<string>): BlurRegion[] {
  const regions: BlurRegion[] = []
  for (const entry of Array.isArray(raw) ? raw : []) {
    if (regions.length >= MAX_REGIONS) break
    if (!entry || typeof entry !== 'object') continue
    const value = entry as Record<string, unknown>
    if (value.effect !== 'blur' && value.effect !== 'mosaic') continue
    let id = typeof value.id === 'string' && value.id && value.id.length <= 40 ? value.id : newId()
    if (taken.has(id)) id = newId()
    taken.add(id)
    regions.push({
      id, effect: value.effect, shape: value.shape === 'rect' ? 'rect' : 'ellipse',
      x: finite(value.x, 0), y: finite(value.y, 0),
      w: Math.max(MIN_REGION, finite(value.w, 100)), h: Math.max(MIN_REGION, finite(value.h, 100)),
      strength: clamp(Math.round(finite(value.strength, 8)), 1, MAX_STRENGTH),
      feather: clamp(Math.round(finite(value.feather, 0)), 0, MAX_FEATHER),
    })
  }
  return regions
}

// Geometry ------------------------------------------------------------------------------

export interface Bounds { left: number; top: number; right: number; bottom: number }

export const regionBounds = (region: BlurRegion, grow = 0): Bounds => ({
  left: region.x - region.w / 2 - grow, top: region.y - region.h / 2 - grow,
  right: region.x + region.w / 2 + grow, bottom: region.y + region.h / 2 + grow,
})

/** Integer pixel bounds clipped to the image; null when nothing is visible. */
export function clipBounds(bounds: Bounds, imageW: number, imageH: number): Bounds | null {
  const left = Math.max(0, Math.floor(bounds.left)), top = Math.max(0, Math.floor(bounds.top))
  const right = Math.min(imageW, Math.ceil(bounds.right)), bottom = Math.min(imageH, Math.ceil(bounds.bottom))
  return right > left && bottom > top ? { left, top, right, bottom } : null
}

export function insideRegion(region: BlurRegion, point: Point): boolean {
  const dx = (point.x - region.x) / (region.w / 2), dy = (point.y - region.y) / (region.h / 2)
  return region.shape === 'rect' ? Math.abs(dx) <= 1 && Math.abs(dy) <= 1 : dx * dx + dy * dy <= 1
}

/** Corner handles: 0 = top-left, 1 = top-right, 2 = bottom-right, 3 = bottom-left. */
export type Corner = 0 | 1 | 2 | 3
export function regionCorners(region: BlurRegion): [Point, Point, Point, Point] {
  const { left, top, right, bottom } = regionBounds(region)
  return [{ x: left, y: top }, { x: right, y: top }, { x: right, y: bottom }, { x: left, y: bottom }]
}

export function cornerAt(region: BlurRegion, point: Point, radius: number): Corner | null {
  const index = regionCorners(region).findIndex(corner => Math.hypot(point.x - corner.x, point.y - corner.y) <= radius)
  return index < 0 ? null : index as Corner
}

/** Move one corner to `point`, keeping the opposite corner fixed; corners may cross over. */
export function resizeFromCorner(region: BlurRegion, corner: Corner, point: Point): Pick<BlurRegion, 'x' | 'y' | 'w' | 'h'> {
  const fixed = regionCorners(region)[(corner + 2) % 4]
  const w = Math.max(MIN_REGION, Math.abs(point.x - fixed.x))
  const h = Math.max(MIN_REGION, Math.abs(point.y - fixed.y))
  const sx = point.x >= fixed.x ? 1 : -1, sy = point.y >= fixed.y ? 1 : -1
  return { x: Math.round(fixed.x + sx * w / 2), y: Math.round(fixed.y + sy * h / 2), w: Math.round(w), h: Math.round(h) }
}

/** Mosaic cells aligned to a global grid of `cell` px, covering `bounds` and clipped to the image. */
export function mosaicGrid(bounds: Bounds, cell: number, imageW: number, imageH: number) {
  const left = Math.floor(bounds.left / cell) * cell, top = Math.floor(bounds.top / cell) * cell
  const right = Math.min(imageW, Math.ceil(bounds.right / cell) * cell), bottom = Math.min(imageH, Math.ceil(bounds.bottom / cell) * cell)
  return { left, top, w: right - left, h: bottom - top, cols: Math.ceil((right - left) / cell), rows: Math.ceil((bottom - top) / cell) }
}

// Rendering (browser) -------------------------------------------------------------------

const makeCanvas = (w: number, h: number) => {
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(w)); canvas.height = Math.max(1, Math.round(h))
  return canvas
}

let filterSupport: boolean | null = null
/** Canvas `filter` (blur) support; older Safari lacks it. */
function supportsFilter(): boolean {
  if (filterSupport === null) {
    const ctx = makeCanvas(1, 1).getContext('2d')
    filterSupport = !!ctx && 'filter' in ctx && (() => { ctx.filter = 'blur(1px)'; return ctx.filter === 'blur(1px)' })()
  }
  return filterSupport
}

function shapePath(ctx: CanvasRenderingContext2D, region: BlurRegion) {
  ctx.beginPath()
  if (region.shape === 'rect') ctx.rect(region.x - region.w / 2, region.y - region.h / 2, region.w, region.h)
  else ctx.ellipse(region.x, region.y, region.w / 2, region.h / 2, 0, 0, Math.PI * 2)
}

/** Effect layer for one region, positioned at `bounds` (image px). */
function regionLayer(source: CanvasImageSource, imageW: number, imageH: number, region: BlurRegion): { canvas: HTMLCanvasElement; bounds: Bounds } | null {
  const bounds = clipBounds(regionBounds(region, region.feather), imageW, imageH)
  if (!bounds) return null
  const layer = makeCanvas(bounds.right - bounds.left, bounds.bottom - bounds.top)
  const ctx = layer.getContext('2d')
  if (!ctx) return null
  ctx.translate(-bounds.left, -bounds.top)
  if (region.effect === 'mosaic') {
    const cell = Math.max(1, region.strength)
    const grid = mosaicGrid(bounds, cell, imageW, imageH)
    const small = makeCanvas(grid.cols, grid.rows)
    const sctx = small.getContext('2d')
    if (!sctx) return null
    sctx.imageSmoothingEnabled = true; sctx.imageSmoothingQuality = 'high'
    sctx.drawImage(source, grid.left, grid.top, grid.w, grid.h, 0, 0, grid.cols, grid.rows)
    ctx.imageSmoothingEnabled = false
    ctx.drawImage(small, 0, 0, grid.cols, grid.rows, grid.left, grid.top, grid.cols * cell, grid.rows * cell)
  } else {
    // Sample a margin around the region so the blur has real pixels to pull in; the sharp
    // copy underneath hides the transparent fade at image borders.
    const margin = clipBounds(regionBounds(region, region.feather + region.strength * 3), imageW, imageH)!
    const sw = margin.right - margin.left, sh = margin.bottom - margin.top
    ctx.drawImage(source, margin.left, margin.top, sw, sh, margin.left, margin.top, sw, sh)
    if (supportsFilter()) {
      ctx.filter = `blur(${region.strength}px)`
      ctx.drawImage(source, margin.left, margin.top, sw, sh, margin.left, margin.top, sw, sh)
      ctx.filter = 'none'
    } else {
      const factor = Math.max(1, region.strength / 2)
      const small = makeCanvas(sw / factor, sh / factor)
      const sctx = small.getContext('2d')
      if (!sctx) return null
      sctx.imageSmoothingQuality = 'high'
      sctx.drawImage(source, margin.left, margin.top, sw, sh, 0, 0, small.width, small.height)
      ctx.imageSmoothingQuality = 'high'
      ctx.drawImage(small, 0, 0, small.width, small.height, margin.left, margin.top, sw, sh)
    }
  }
  // Keep only the region shape, softened by the feather.
  ctx.globalCompositeOperation = 'destination-in'
  if (region.feather > 0 && supportsFilter()) ctx.filter = `blur(${region.feather / 2}px)`
  ctx.fillStyle = '#000'
  shapePath(ctx, region)
  ctx.fill()
  return { canvas: layer, bounds }
}

/** Reuses unchanged layers between preview frames (dragging a balloon must not re-blur). */
export type RegionCache = Map<string, { canvas: HTMLCanvasElement; bounds: Bounds } | null>

export function renderRegions(ctx: CanvasRenderingContext2D, source: CanvasImageSource, imageW: number, imageH: number, regions: BlurRegion[], cache?: RegionCache) {
  const used = new Set<string>()
  for (const region of regions) {
    const key = JSON.stringify([region.effect, region.shape, region.x, region.y, region.w, region.h, region.strength, region.feather])
    used.add(key)
    let layer = cache?.get(key)
    if (layer === undefined) { layer = regionLayer(source, imageW, imageH, region); cache?.set(key, layer) }
    if (layer) ctx.drawImage(layer.canvas, layer.bounds.left, layer.bounds.top)
  }
  if (cache) for (const key of [...cache.keys()]) if (!used.has(key)) cache.delete(key)
}

/** Editor-only outline and corner handles of the selected region. */
export function renderRegionSelection(ctx: CanvasRenderingContext2D, region: BlurRegion, radius: number) {
  ctx.save()
  ctx.setLineDash([radius, radius * 0.7])
  ctx.lineWidth = Math.max(1, radius / 4)
  ctx.strokeStyle = '#f59e0b'
  shapePath(ctx, region); ctx.stroke()
  if (region.shape === 'ellipse') ctx.strokeRect(region.x - region.w / 2, region.y - region.h / 2, region.w, region.h)
  ctx.setLineDash([])
  for (const corner of regionCorners(region)) {
    ctx.beginPath(); ctx.rect(corner.x - radius * 0.8, corner.y - radius * 0.8, radius * 1.6, radius * 1.6)
    ctx.fillStyle = '#f59e0bdd'; ctx.strokeStyle = '#ffffff'; ctx.fill(); ctx.stroke()
  }
  ctx.restore()
}
