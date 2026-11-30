/**
 * Brush regions: a figure's painted cells on an 8-px grid of the canvas (one latent cell),
 * stored as run lengths "unpainted,painted,unpainted,…" (row-major). Mirrors
 * `ComfySceneFigure.mask` / `decode_mask` in the API.
 */
export const MASK_CELL = 8

export function maskGrid(w: number, h: number): { cols: number; rows: number } {
  return { cols: Math.ceil(w / MASK_CELL), rows: Math.ceil(h / MASK_CELL) }
}

export function decodeMask(text: string | null, cols: number, rows: number): Uint8Array {
  const cells = new Uint8Array(cols * rows)
  if (!text) return cells
  let position = 0, painted = false
  for (const part of text.split(',')) {
    const run = Number(part)
    if (!Number.isInteger(run) || run < 0 || position + run > cells.length) return new Uint8Array(cols * rows)
    if (painted) cells.fill(1, position, position + run)
    position += run
    painted = !painted
  }
  return position === cells.length ? cells : new Uint8Array(cols * rows)
}

/** Run lengths, or null when nothing is painted. */
export function encodeMask(cells: Uint8Array): string | null {
  if (!cells.some(value => value)) return null
  const runs: number[] = []
  let current = 0, count = 0
  for (const value of cells) {
    if (value === current) count += 1
    else { runs.push(count); current = value; count = 1 }
  }
  runs.push(count)
  return runs.join(',')
}

/** Set (value 1) or clear (0) a round brush stroke from `from` to `to` (canvas fractions). */
export function strokeCells(cells: Uint8Array, cols: number, rows: number, from: [number, number], to: [number, number],
  radiusCells: number, value: 0 | 1): void {
  const [ax, ay] = [from[0] * cols, from[1] * rows], [bx, by] = [to[0] * cols, to[1] * rows]
  const steps = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / Math.max(0.5, radiusCells / 2)))
  const r2 = radiusCells * radiusCells
  for (let step = 0; step <= steps; step += 1) {
    const cx = ax + (bx - ax) * step / steps, cy = ay + (by - ay) * step / steps
    for (let row = Math.max(0, Math.floor(cy - radiusCells)); row <= Math.min(rows - 1, Math.ceil(cy + radiusCells)); row += 1) {
      for (let col = Math.max(0, Math.floor(cx - radiusCells)); col <= Math.min(cols - 1, Math.ceil(cx + radiusCells)); col += 1) {
        const dx = col + 0.5 - cx, dy = row + 0.5 - cy
        if (dx * dx + dy * dy <= r2) cells[row * cols + col] = value
      }
    }
  }
}

const overlays = new Map<string, string>()

/** A coloured, transparent PNG data URL of a mask (cached; browser only). */
export function maskOverlay(text: string, cols: number, rows: number, color: string): string {
  const key = `${cols}x${rows}:${color}:${text}`
  const cached = overlays.get(key)
  if (cached) return cached
  const canvas = document.createElement('canvas')
  canvas.width = cols; canvas.height = rows
  const context = canvas.getContext('2d')
  if (!context) return ''
  const cells = decodeMask(text, cols, rows)
  const image = context.createImageData(cols, rows)
  const [r, g, b] = [1, 3, 5].map(offset => parseInt(color.slice(offset, offset + 2), 16))
  cells.forEach((value, index) => {
    if (!value) return
    image.data.set([r, g, b, 255], index * 4)
  })
  context.putImageData(image, 0, 0)
  const url = canvas.toDataURL()
  if (overlays.size > 64) overlays.clear()
  overlays.set(key, url)
  return url
}
