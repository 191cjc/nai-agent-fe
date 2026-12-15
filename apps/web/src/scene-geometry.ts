// Scene builder model and pure geometry, including ComfyScene v1 legacy pose data.
// No imports with runtime effects: this module is loaded directly by `node --test`.

import { normalizePose3D, type ScenePose3D } from './pose3d.ts'
export type { ScenePose3D } from './pose3d.ts'

export type Point = [number, number]
export type Joint = Point | null
export interface Region { x: number; y: number; w: number; h: number }

export interface SceneFigure {
  joints: Joint[]
  region: Region | null
  character_preset: string | null
  /** Optional per-figure LoRA override (e.g. switch between full vs _combobody slice). */
  lora_name?: string | null
  lora_strength: number | null
  /** Per-figure Anima negative style-strip LoRA override: null/absent = inherit, "" = disabled, "*.safetensors" = override. */
  negative_lora?: string | null
  negative_strength?: number | null
  prompt: string
  extra_negative: string
  /** Brush region (NovelAI-base repaints): run lengths on the 8-px grid, see mask-paint.ts. */
  mask: string | null
  /** Inpaint bases only: false = keep this figure exactly as in the base (absent = true). */
  repaint?: boolean
}

export type SceneArchitecture = 'anima' | 'sdxl'
export type AnimaRepaintMode = 'regional' | 'seq_inpaint'
export type RepaintMode = 't4' | 'regional' | 'off'
/**
 * The picture repainted with character LoRAs instead of drawing from the skeleton: a stored NovelAI result
 * (`generation_id`), an owner-uploaded picture (`upload_id`) or a ComfyUI gallery image (`comfy_image_id`,
 * refining; `source_run_id` links back to its run). `inpaint` = only ticked figures redraw inside their boxes.
 */
export interface SceneBase {
  generation_id: string | null; image_index: number; upload_id: string | null
  comfy_image_id?: string | null; source_run_id?: string | null
  denoise: number; upscale: number; upscale_denoise: number; upscale_model: string
  inpaint?: boolean; feather?: number; repaint_mode?: AnimaRepaintMode
}
export type BaseSource = { generation_id: string; image_index: number } | { upload_id: string }
export const DEFAULT_REFINE_DENOISE = 0.45
export const DEFAULT_FEATHER = 0.03
/** Same-origin API path of the base picture (or its thumbnail). */
export function baseImagePath(base: Pick<SceneBase, 'generation_id' | 'image_index' | 'upload_id' | 'comfy_image_id'>, thumbnail = false): string {
  if (base.comfy_image_id) return `/api/comfy/images/${base.comfy_image_id}${thumbnail ? '/thumbnail' : ''}`
  if (base.upload_id) return `/api/comfy/base-uploads/${base.upload_id}/${thumbnail ? 'thumbnail' : 'image'}`
  return `/api/generation-results/${base.generation_id}/images/${base.image_index}${thumbnail ? '/thumbnail' : ''}`
}
export const DEFAULT_BASE_DENOISE = 0.55
export const DEFAULT_UPSCALE_DENOISE = 0.5
export const ANIMA_BASE_DENOISE = 0.5
export const ANIMA_UPSCALE_DENOISE = 0.35
/** Upscale pass: model 4x then scale down (sharper lines); '' = plain interpolation. */
export const DEFAULT_UPSCALE_MODEL = '4x-AnimeSharp.safetensors'
/** Re-draw each detected face with its figure's character LoRA (left-to-right pairing). */
export interface SceneFaceDetail { enabled: boolean; denoise: number; steps: number; threshold: number }
/** Full-auto mode: NovelAI draws the base first (one repaint run per image). */
export const NOVELAI_BASE_MODELS = ['nai-diffusion-5-full', 'nai-diffusion-5-curated', 'nai-diffusion-4-5-full', 'nai-diffusion-4-5-curated'] as const
export interface SceneNovelAi {
  model: typeof NOVELAI_BASE_MODELS[number]; style_prompt: string; negative_prompt: string; steps: number; cfg_scale: number; sampler: string
  quality: boolean; sample_count: number; denoise: number; upscale: number; upscale_denoise: number; upscale_model: string
  repaint_mode?: AnimaRepaintMode
}
export const defaultNovelAi = (arch: SceneArchitecture = 'anima'): SceneNovelAi => ({
  model: 'nai-diffusion-5-full', style_prompt: '', negative_prompt: '', steps: 28, cfg_scale: 5,
  sampler: 'k_euler_ancestral', quality: true, sample_count: 1,
  denoise: arch === 'anima' ? ANIMA_BASE_DENOISE : DEFAULT_BASE_DENOISE, upscale: 1.5,
  upscale_denoise: arch === 'anima' ? ANIMA_UPSCALE_DENOISE : DEFAULT_UPSCALE_DENOISE, upscale_model: DEFAULT_UPSCALE_MODEL,
  ...(arch === 'anima' ? { repaint_mode: 'regional' as const } : {}),
})
export const defaultFaceDetail = (arch: SceneArchitecture = 'anima'): SceneFaceDetail => ({
  enabled: false, denoise: arch === 'anima' ? 0.42 : 0.4, steps: 20, threshold: 0.4,
})
/** Re-draw every detected hand with the scene prompt and style (no character LoRA). */
export interface SceneHandDetail { enabled: boolean; denoise: number; steps: number; threshold: number }
export const defaultHandDetail = (): SceneHandDetail => ({ enabled: false, denoise: 0.4, steps: 20, threshold: 0.3 })
/** NovelAI-base repaints: lock composition and limbs with the base's Canny lines (on by default). */
/** both = both repaint passes follow the base's lines; upscale = first pass free, the upscale pass follows the first pass's lines. */
export type StructurePasses = 'both' | 'upscale'
export interface SceneStructure {
  enabled: boolean; passes: StructurePasses; model: string; strength: number; end: number
  upscale_strength?: number | null; upscale_end?: number | null; low: number; high: number
}
export const DEFAULT_CANNY_CONTROLNET = 'noob_sdxl_controlnet_canny.fp16.safetensors'
export const ANIMA_CHECKPOINT = 'anima-base-v1.0.safetensors'
export const ANIMA_STYLE_LORA = 'aoqistyle_anima_1208.safetensors'
export const ANIMA_LLLITE_ANY = 'anima-lllite-any-test-like-v2.safetensors'
export const ANIMA_QUALITY = 'masterpiece, best quality, score_7, safe'
export const ANIMA_NEGATIVE = 'worst quality, low quality, score_1, score_2, score_3, artist name, blurry, '
  + 'jpeg artifacts, chromatic aberration, bad hands, extra arms, extra legs, bad anatomy'
export const isAnimaCheckpoint = (name: string): boolean => name.trim().toLowerCase().startsWith('anima')

export type LoraVariantKind = 'full' | 'combobody' | 'nostyleleak'
export interface LoraVariantOption {
  kind: LoraVariantKind; label: string; fileName: string; inLibrary: boolean; sha256?: string
}

const VARIANT_LABELS: Record<LoraVariantKind, string> = {
  full: '完整版', combobody: '组合切片', nostyleleak: '去画风×0.2',
}
export const loraVariantLabel = (kind: LoraVariantKind): string => VARIANT_LABELS[kind]

export function loraVariantKind(fileName: string): LoraVariantKind {
  const lower = fileName.trim().toLowerCase()
  if (lower.endsWith('_combobody.safetensors')) return 'combobody'
  if (lower.endsWith('_nostyleleak.safetensors')) return 'nostyleleak'
  return 'full'
}

export function loraVariantBase(fileName: string): string {
  const trimmed = fileName.trim()
  const stem = trimmed.toLowerCase().endsWith('.safetensors') ? trimmed.slice(0, -12) : trimmed
  for (const suffix of ['_combobody', '_nostyleleak']) {
    if (stem.toLowerCase().endsWith(suffix)) return stem.slice(0, -suffix.length)
  }
  return stem
}

/** Find full / _combobody / _nostyleleak sibling Anima variants available for a LoRA file name. */
export function loraSiblingVariants<T extends { file_name: string; sha256: string; arch?: string }>(
  baseFileName: string | null | undefined,
  loras: readonly T[],
): LoraVariantOption[] {
  if (!baseFileName) return []
  const base = loraVariantBase(baseFileName)
  const lowerBase = base.toLowerCase()
  const animaLoras = loras.filter(item => !item.arch || item.arch === 'anima')
  const byKind = new Map<LoraVariantKind, T>()
  for (const item of animaLoras) {
    if (loraVariantBase(item.file_name).toLowerCase() === lowerBase) {
      const kind = loraVariantKind(item.file_name)
      if (!byKind.has(kind)) byKind.set(kind, item)
    }
  }
  const currentKind = loraVariantKind(baseFileName)
  const out: LoraVariantOption[] = []
  for (const kind of ['full', 'combobody', 'nostyleleak'] as const) {
    const hit = byKind.get(kind)
    if (hit) {
      out.push({ kind, label: VARIANT_LABELS[kind], fileName: hit.file_name, inLibrary: true, sha256: hit.sha256 })
    } else if (kind === currentKind) {
      out.push({ kind, label: VARIANT_LABELS[kind], fileName: baseFileName, inLibrary: false })
    }
  }
  return out
}
export const defaultStructure = (arch: SceneArchitecture = 'anima'): SceneStructure => arch === 'anima'
  ? { enabled: true, passes: 'both', model: ANIMA_LLLITE_ANY, strength: 0.28, end: 0.45, upscale_strength: 0.45, upscale_end: 0.65, low: 0.17, high: 0.45 }
  : { enabled: true, passes: 'both', model: DEFAULT_CANNY_CONTROLNET, strength: 0.25, end: 0.6, low: 0.4, high: 0.8 }
export type SceneSeedMode = 'random' | 'fixed' | 'increment'
export const UPSCALE_METHODS = ['lanczos', 'bicubic', 'bilinear', 'nearest-exact', 'area'] as const

export type ConflictNegatives = 'auto' | 'off'
/** Most automatic conflict negatives per figure (API feature_conflicts.CONFLICT_LIMIT). */
export const CONFLICT_LIMIT = 24

export interface SceneStyle {
  lora: string | null; strength: number; trigger: string
  negative_lora?: string | null; negative_strength?: number
}

export interface Scene {
  version: 1
  canvas: { w: number; h: number; line_width: number | null }
  quality: string
  style: SceneStyle
  base_prompt: string
  negative: string
  position_hints: boolean
  controlnet: { model: string; strength: number; start: number; end: number }
  sampler: { checkpoint: string; steps: number; cfg: number; name: string; scheduler: string }
  coupling: { base: number; region: number }
  figures: SceneFigure[]
  /** auto = with two or more figures, each region negates the other figures' conflicting features. */
  conflict_negatives: ConflictNegatives
  repaint: { mode: RepaintMode; scale: number; passes: number[]; steps: number; regional_lora_scale: number; character_lora_scale: number; upscale_method: typeof UPSCALE_METHODS[number] }
  base: SceneBase | null
  face_detail: SceneFaceDetail
  hand_detail: SceneHandDetail
  structure: SceneStructure
  novelai: SceneNovelAi | null
  pose3d?: ScenePose3D | null
  keep_first_pass: boolean
  seeds: { mode: SceneSeedMode; value: number | null }
  count: number
}

/** Browser-side figure: the scene figure plus a stable key and the pose action text. */
export interface DraftFigure extends SceneFigure { id: string; action: string }
export interface SceneDraft extends Omit<Scene, 'figures'> { figures: DraftFigure[] }

export const QUALITY = 'masterpiece, best quality, newest, absurdres, highres'
export const DEFAULT_NEGATIVE = 'worst quality, old, early, low quality, lowres, signature, username, bad id, bad hands, '
  + 'mutated hands, extra arms, extra legs, fused bodies, multiple views'
export const DEFAULT_CHECKPOINT = 'NoobAI-XL-v1.1.safetensors'
export const DEFAULT_CONTROLNET = 'noob_openpose_pre.safetensors'
export const DEFAULT_STYLE_LORA = 'aoqistyle.safetensors'
export const JOINTS = 18
export const MAX_FIGURES = 16

// COCO-18 limb table (1-based joint pairs) and colours; identical to scene.py.
export const LIMBS: readonly (readonly [number, number])[] = [
  [2, 3], [2, 6], [3, 4], [4, 5], [6, 7], [7, 8], [2, 9], [9, 10], [10, 11], [2, 12],
  [12, 13], [13, 14], [2, 1], [1, 15], [15, 17], [1, 16], [16, 18],
]
export const COLORS: readonly (readonly [number, number, number])[] = [
  [255, 0, 0], [255, 85, 0], [255, 170, 0], [255, 255, 0], [170, 255, 0], [85, 255, 0],
  [0, 255, 0], [0, 255, 85], [0, 255, 170], [0, 255, 255], [0, 170, 255], [0, 85, 255],
  [0, 0, 255], [85, 0, 255], [170, 0, 255], [255, 0, 255], [255, 0, 170], [255, 0, 85],
]
export const REGION_JOINTS = [0, 1, 2, 5, 8, 9, 11, 12, 14, 15, 16, 17]
export const REGION_PAD_X = 0.07
export const REGION_PAD_TOP = 0.1
export const REGION_PAD_BOTTOM = 0.08
export const DEFAULT_LINE_WIDTH = 1 / 64
export const JOINT_NAMES = ['鼻', '颈', '右肩', '右肘', '右腕', '左肩', '左肘', '左腕', '右髋', '右膝', '右踝',
  '左髋', '左膝', '左踝', '右眼', '左眼', '右耳', '左耳']
/** Left/right joint pairs swapped by a horizontal mirror so the figure keeps facing the viewer. */
export const MIRROR_PAIRS: readonly (readonly [number, number])[] = [[2, 5], [3, 6], [4, 7], [8, 11], [9, 12], [10, 13], [14, 15], [16, 17]]

/** Joints carried along when a joint is dragged in linked mode (COCO-18 indices). */
export const JOINT_CHILDREN: Readonly<Record<number, readonly number[]>> = {
  0: [14, 15, 16, 17], 1: [0, 14, 15, 16, 17],
  2: [3, 4], 3: [4], 5: [6, 7], 6: [7],
  8: [9, 10], 9: [10], 11: [12, 13], 12: [13],
}
/** Pivot for rotate-dragging a joint: the joint it hangs from (null = cannot rotate, it just moves). */
export const JOINT_PARENT: readonly (number | null)[] = [1, null, 1, 2, 3, 1, 5, 6, 1, 8, 9, 1, 11, 12, 0, 0, 0, 0]
export const FACE_JOINTS = [0, 14, 15, 16, 17] as const
export type JointDragMode = 'single' | 'linked' | 'rotate'

const unit = (value: number) => Math.min(1, Math.max(0, value))

/**
 * Joints after dragging `joint` to `point`, starting from the gesture's `base` pose.
 * single: only that joint; linked: its children follow by the same offset (head with the
 * neck, face with the nose, forearm with the elbow...); rotate: the joint and its children
 * swing around the parent joint keeping their lengths (aspect = w / h, pixel-space angles).
 */
export function dragJointPose(base: Joint[], joint: number, point: Point, mode: JointDragMode, aspect: number): Joint[] {
  const joints = base.map(item => item ? [item[0], item[1]] as Point : null)
  const start = base[joint]
  const target: Point = [unit(point[0]), unit(point[1])]
  if (!start || mode === 'single') { joints[joint] = target; return joints }
  const moved = [joint, ...(JOINT_CHILDREN[joint] ?? [])]
  const pivot = mode === 'rotate' ? (JOINT_PARENT[joint] ?? null) : null
  const anchor = pivot === null ? null : base[pivot]
  if (!anchor) {
    const dx = target[0] - start[0], dy = target[1] - start[1]
    for (const index of moved) {
      const item = base[index]
      if (item) joints[index] = [unit(item[0] + dx), unit(item[1] + dy)]
    }
    return joints
  }
  const angle = (p: Point) => Math.atan2(p[1] - anchor[1], (p[0] - anchor[0]) * aspect)
  const delta = angle(target) - angle(start)
  const cos = Math.cos(delta), sin = Math.sin(delta)
  for (const index of moved) {
    const item = base[index]
    if (!item) continue
    const px = (item[0] - anchor[0]) * aspect, py = item[1] - anchor[1]
    joints[index] = [unit(anchor[0] + (px * cos - py * sin) / aspect), unit(anchor[1] + px * sin + py * cos)]
  }
  return joints
}

export const CANVAS_PRESETS: readonly { w: number; h: number; label: string }[] = [
  { w: 1216, h: 832, label: '1216×832 横' }, { w: 832, h: 1216, label: '832×1216 竖' },
  { w: 1024, h: 1024, label: '1024×1024 方' }, { w: 1536, h: 768, label: '1536×768 宽' },
]

/** Standing pose (built-in "单人站立", 832×1216): x offsets from the centre in canvas-height units. */
const STAND_DX = [0, 0, -0.08500, -0.11, -0.12, 0.08500, 0.11, 0.12, -0.05500, -0.06, -0.06, 0.05500, 0.06, 0.06, -0.018, 0.018, -0.04, 0.04]
const STAND_Y = [0.125, 0.21, 0.22, 0.37, 0.51, 0.22, 0.37, 0.51, 0.54, 0.75, 0.96, 0.54, 0.75, 0.96, 0.11, 0.11, 0.12, 0.12]

// Python-compatible rounding ---------------------------------------------------------------
/** `round(value, digits)` with Python semantics (exact decimal value, ties to even). */
export function pyRound(value: number, digits = 0): number {
  if (!Number.isFinite(value)) return value
  const exact = Math.abs(value).toFixed(100)
  const point = exact.indexOf('.')
  const kept = exact.slice(0, point + 1 + digits)
  const rest = exact.slice(point + 1 + digits)
  let rounded = Number(kept.endsWith('.') ? kept.slice(0, -1) : kept)
  const step = 10 ** -digits
  if (rest[0] > '5' || (rest[0] === '5' && /[1-9]/.test(rest.slice(1)))) rounded += step
  else if (rest[0] === '5') {
    const lastDigit = Number(kept.replace('.', '').slice(-1))
    if (lastDigit % 2 === 1) rounded += step
  }
  return Number((Math.sign(value) * rounded).toFixed(digits))
}

// Geometry ---------------------------------------------------------------------------------
export const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value))
const visible = (joints: Joint[]) => joints.filter((joint): joint is Point => joint !== null)

/** Automatic region box: scene.py `auto_region` (arms excluded, padded, clamped, 4 decimals). */
export function autoRegion(joints: Joint[]): Region | null {
  let points = REGION_JOINTS.map(index => joints[index]).filter((joint): joint is Point => joint != null)
  if (!points.length) points = visible(joints)
  if (!points.length) return null
  const xs = points.map(point => point[0]), ys = points.map(point => point[1])
  const x0 = Math.min(1, Math.max(0, Math.min(...xs) - REGION_PAD_X))
  const x1 = Math.max(0, Math.min(1, Math.max(...xs) + REGION_PAD_X))
  const y0 = Math.min(1, Math.max(0, Math.min(...ys) - REGION_PAD_TOP))
  const y1 = Math.max(0, Math.min(1, Math.max(...ys) + REGION_PAD_BOTTOM))
  if (x1 - x0 < 0.01 || y1 - y0 < 0.01) return null
  return { x: pyRound(x0, 4), y: pyRound(y0, 4), w: pyRound(x1 - x0, 4), h: pyRound(y1 - y0, 4) }
}

export function figureRegion(figure: Pick<SceneFigure, 'joints' | 'region'>): Region | null {
  return figure.region ?? autoRegion(figure.joints)
}

export function positionBox(centerX: number, centerY: number, count: number): Region {
  const width = Math.min(0.18, 0.8 / count)
  return {
    x: pyRound(clamp(centerX, 0.1, 0.9), 3) - width / 2,
    y: pyRound(clamp(centerY, 0.1, 0.9), 3) - 0.1,
    w: width, h: 0.2,
  }
}

export function evenlySpacedPosition(index: number, count: number): Region {
  return positionBox((index + 0.5) / count, 0.5, count)
}

/** Half line width in pixels: `max(4, round(fraction * h))`. */
export function lineWidthPx(canvas: Scene['canvas']): number {
  return Math.max(4, pyRound((canvas.line_width ?? DEFAULT_LINE_WIDTH) * canvas.h))
}

/** Same 36-point ellipse polygon Pillow fills for a limb (pixel coordinates). */
export function limbPolygon(a: Point, b: Point, stroke: number): Point[] {
  const [x1, y1] = a, [x2, y2] = b
  const length = Math.hypot(x2 - x1, y2 - y1)
  const angle = Math.atan2(y2 - y1, x2 - x1)
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2
  const points: Point[] = []
  for (let index = 0; index < 36; index += 1) {
    const t = index * Math.PI / 18
    points.push([
      mx + Math.cos(angle) * length / 2 * Math.cos(t) - Math.sin(angle) * stroke * Math.sin(t),
      my + Math.sin(angle) * length / 2 * Math.cos(t) + Math.cos(angle) * stroke * Math.sin(t),
    ])
  }
  return points
}

/** Limb fill colour: the joint colour at 60 % (`int(c * 0.6)`). */
export function limbColor(limb: number): string {
  const [r, g, b] = COLORS[limb].map(c => Math.trunc(c * 0.6))
  return `rgb(${r},${g},${b})`
}
export function jointColor(index: number): string {
  const [r, g, b] = COLORS[index]
  return `rgb(${r},${g},${b})`
}

/** Centre of the visible joints' bounding box (the pivot for figure transforms). */
export function figureCenter(joints: Joint[]): Point | null {
  const points = visible(joints)
  if (!points.length) return null
  const xs = points.map(point => point[0]), ys = points.map(point => point[1])
  return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2]
}

const JOINT_MIN = -1, JOINT_MAX = 2
const clampJoint = (point: Point): Point => [clamp(point[0], JOINT_MIN, JOINT_MAX), clamp(point[1], JOINT_MIN, JOINT_MAX)]

/** Normalized point transform applied to every joint and to manual region corners. */
type Mapper = (point: Point) => Point

function mapRegion(region: Region | null, map: Mapper): Region | null {
  if (!region) return null
  const corners = [map([region.x, region.y]), map([region.x + region.w, region.y]),
    map([region.x, region.y + region.h]), map([region.x + region.w, region.y + region.h])]
  const xs = corners.map(point => clamp(point[0], 0, 1)), ys = corners.map(point => clamp(point[1], 0, 1))
  const x = Math.min(...xs), y = Math.min(...ys)
  const w = Math.max(...xs) - x, h = Math.max(...ys) - y
  if (w < 0.01 || h < 0.01) return null
  return { x, y, w, h }
}

function mapFigure<T extends Pick<SceneFigure, 'joints' | 'region'>>(figure: T, map: Mapper): T {
  return { ...figure, joints: figure.joints.map(joint => joint ? clampJoint(map(joint)) : null), region: mapRegion(figure.region, map) }
}

export function translateFigure<T extends Pick<SceneFigure, 'joints' | 'region'>>(figure: T, dx: number, dy: number): T {
  const moved = mapFigure({ ...figure, region: null }, ([x, y]) => [x + dx, y + dy])
  if (!figure.region) return moved
  const region = figure.region
  return { ...moved, region: { ...region, x: clamp(region.x + dx, 0, 1 - region.w), y: clamp(region.y + dy, 0, 1 - region.h) } }
}

export function scaleFigure<T extends Pick<SceneFigure, 'joints' | 'region'>>(figure: T, factor: number): T {
  const center = figureCenter(figure.joints)
  if (!center) return figure
  const [cx, cy] = center
  return mapFigure(figure, ([x, y]) => [cx + (x - cx) * factor, cy + (y - cy) * factor])
}

/** Rotate in pixel space (aspect = w / h) around the figure centre; positive = clockwise on screen. */
export function rotateFigure<T extends Pick<SceneFigure, 'joints' | 'region'>>(figure: T, degrees: number, aspect: number): T {
  const center = figureCenter(figure.joints)
  if (!center) return figure
  const [cx, cy] = center
  const radians = degrees * Math.PI / 180, cos = Math.cos(radians), sin = Math.sin(radians)
  return mapFigure(figure, ([x, y]) => {
    const px = (x - cx) * aspect, py = y - cy
    return [cx + (px * cos - py * sin) / aspect, cy + px * sin + py * cos]
  })
}

/** Horizontal mirror around the figure centre, swapping left/right joints. */
export function mirrorFigure<T extends Pick<SceneFigure, 'joints' | 'region'>>(figure: T): T {
  const center = figureCenter(figure.joints)
  if (!center) return figure
  const cx = center[0]
  const flipped = mapFigure(figure, ([x, y]) => [2 * cx - x, y])
  const joints = [...flipped.joints]
  for (const [a, b] of MIRROR_PAIRS) [joints[a], joints[b]] = [joints[b], joints[a]]
  return { ...flipped, joints }
}

/** Keep skeleton shapes (relative to canvas height) when the canvas aspect changes. */
export function refitFigure<T extends Pick<SceneFigure, 'joints' | 'region'>>(figure: T, from: { w: number; h: number }, to: { w: number; h: number }): T {
  const factor = (from.w * to.h) / (from.h * to.w)
  if (Math.abs(factor - 1) < 1e-9) return figure
  return mapFigure(figure, ([x, y]) => [0.5 + (x - 0.5) * factor, y])
}

/** Region moved/resized by a drag; `handle` is 'move' or a corner ('nw' | 'ne' | 'sw' | 'se'). */
/** Corner handles move two edges; edge-centre handles ('n'/'s'/'e'/'w') move one. */
export function dragRegion(region: Region, handle: 'move' | 'nw' | 'ne' | 'sw' | 'se' | 'n' | 's' | 'e' | 'w', dx: number, dy: number): Region {
  const min = 0.02
  if (handle === 'move') return { ...region, x: clamp(region.x + dx, 0, 1 - region.w), y: clamp(region.y + dy, 0, 1 - region.h) }
  let x0 = region.x, y0 = region.y, x1 = region.x + region.w, y1 = region.y + region.h
  if (handle.includes('w')) x0 = clamp(x0 + dx, 0, x1 - min)
  else if (handle.includes('e')) x1 = clamp(x1 + dx, x0 + min, 1)
  if (handle.includes('n')) y0 = clamp(y0 + dy, 0, y1 - min)
  else if (handle.includes('s')) y1 = clamp(y1 + dy, y0 + min, 1)
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 }
}

/** Default standing joints centred at `cx` for a canvas of the given aspect (w / h). */
export function standingJoints(aspect: number, cx = 0.5): Point[] {
  return STAND_DX.map((dx, index) => [cx + dx / aspect, STAND_Y[index]])
}

/** Where to put a re-shown joint: its standing-pose offset from the neck, scaled to the figure. */
export function restoreJoint(joints: Joint[], index: number, aspect: number): Point {
  const stand = standingJoints(aspect)
  const neck = joints[1]
  const hips = [joints[8], joints[11]].filter((joint): joint is Point => joint !== null)
  if (neck && index !== 1) {
    let scale = 1
    if (hips.length) {
      const hip: Point = [hips.reduce((s, p) => s + p[0], 0) / hips.length, hips.reduce((s, p) => s + p[1], 0) / hips.length]
      const current = Math.hypot((hip[0] - neck[0]) * aspect, hip[1] - neck[1])
      const standard = STAND_Y[8] - STAND_Y[1]
      if (current > 1e-3) scale = current / standard
    }
    return clampJoint([neck[0] + (stand[index][0] - stand[1][0]) * scale, neck[1] + (stand[index][1] - stand[1][1]) * scale])
  }
  const center = figureCenter(joints)
  if (!center) return stand[index]
  return [center[0] + stand[index][0] - 0.5, center[1] + stand[index][1] - 0.5]
}

/** Horizontal slot for a new figure: the candidate farthest from existing figures (neck, else centre). */
export function freeSlot(figures: Pick<SceneFigure, 'joints'>[]): number {
  const anchors = figures.map(figure => figure.joints[1]?.[0] ?? figureCenter(figure.joints)?.[0]).filter((x): x is number => x !== undefined)
  if (!anchors.length) return 0.5
  let best = 0.5, bestDistance = -1
  for (const candidate of [0.5, 0.3, 0.7, 0.2, 0.8, 0.4, 0.6]) {
    const distance = Math.min(...anchors.map(x => Math.abs(x - candidate)))
    if (distance > bestDistance + 1e-9) { best = candidate; bestDistance = distance }
  }
  return best
}

// Draft model ------------------------------------------------------------------------------
const uid = () => globalThis.crypto.randomUUID()

export function newFigure(aspect: number, cx = 0.5): DraftFigure {
  return { id: uid(), action: '', joints: standingJoints(aspect, cx), region: null, character_preset: null,
    lora_strength: null, prompt: '', extra_negative: '', mask: null }
}

/** T4 repaint keeps the character LoRA at this fraction (GPU tests 2026-11-25; 0 = style only). */
export const DEFAULT_CHARACTER_LORA_SCALE = 0.35

export function defaultDraft(arch: SceneArchitecture = 'anima'): SceneDraft {
  const anima = arch === 'anima'
  return {
    version: 1, canvas: { w: 1216, h: 832, line_width: null }, quality: anima ? ANIMA_QUALITY : QUALITY,
    style: { lora: anima ? ANIMA_STYLE_LORA : DEFAULT_STYLE_LORA, strength: 1, trigger: 'aoqistyle' },
    base_prompt: '', negative: anima ? ANIMA_NEGATIVE : DEFAULT_NEGATIVE,
    position_hints: true, controlnet: { model: DEFAULT_CONTROLNET, strength: 0.6, start: 0, end: 0.6 },
    sampler: anima
      ? { checkpoint: ANIMA_CHECKPOINT, steps: 32, cfg: 4.5, name: 'er_sde', scheduler: 'simple' }
      : { checkpoint: DEFAULT_CHECKPOINT, steps: 28, cfg: 5, name: 'euler_ancestral', scheduler: 'normal' },
    coupling: { base: 0.3, region: 0.7 }, figures: [newFigure(1216 / 832)], conflict_negatives: 'auto',
    repaint: { mode: 't4', scale: 1.5, passes: [0.4, 0.35, 0.3], steps: 20, regional_lora_scale: 0.5, character_lora_scale: DEFAULT_CHARACTER_LORA_SCALE, upscale_method: 'lanczos' },
    base: null, face_detail: defaultFaceDetail(arch), hand_detail: defaultHandDetail(), structure: defaultStructure(arch), novelai: null, keep_first_pass: false, seeds: { mode: 'random', value: null }, count: 1,
  }
}

/** Switch a draft between Anima v1.0 and legacy NoobAI-XL, replacing model-default fields cleanly. */
export function switchArchitecture(draft: SceneDraft, arch: SceneArchitecture): SceneDraft {
  const currentlyAnima = isAnimaCheckpoint(draft.sampler.checkpoint)
  if (currentlyAnima === (arch === 'anima')) return draft
  const prev = defaultDraft(currentlyAnima ? 'anima' : 'sdxl')
  const next = defaultDraft(arch)
  const swapText = (value: string, oldDefault: string, newDefault: string) =>
    !value.trim() || value.trim() === oldDefault ? newDefault : value
  const style: SceneStyle = draft.style.lora ? next.style : { lora: null, strength: draft.style.strength, trigger: '' }
  const prevBaseDenoise = currentlyAnima ? ANIMA_BASE_DENOISE : DEFAULT_BASE_DENOISE
  const nextBaseDenoise = arch === 'anima' ? ANIMA_BASE_DENOISE : DEFAULT_BASE_DENOISE
  const prevUpDenoise = currentlyAnima ? ANIMA_UPSCALE_DENOISE : DEFAULT_UPSCALE_DENOISE
  const nextUpDenoise = arch === 'anima' ? ANIMA_UPSCALE_DENOISE : DEFAULT_UPSCALE_DENOISE
  const base: SceneBase | null = draft.base ? {
    ...draft.base,
    denoise: draft.base.denoise === prevBaseDenoise ? nextBaseDenoise : draft.base.denoise,
    upscale_denoise: draft.base.upscale_denoise === prevUpDenoise ? nextUpDenoise : draft.base.upscale_denoise,
    ...(arch === 'anima' ? { repaint_mode: draft.base.repaint_mode ?? 'regional' } : {}),
  } : null
  if (base && arch !== 'anima') delete base.repaint_mode
  const novelai: SceneNovelAi | null = draft.novelai ? {
    ...draft.novelai,
    denoise: draft.novelai.denoise === prevBaseDenoise ? nextBaseDenoise : draft.novelai.denoise,
    upscale_denoise: draft.novelai.upscale_denoise === prevUpDenoise ? nextUpDenoise : draft.novelai.upscale_denoise,
    ...(arch === 'anima' ? { repaint_mode: draft.novelai.repaint_mode ?? 'regional' } : {}),
  } : null
  if (novelai && arch !== 'anima') delete novelai.repaint_mode
  return {
    ...draft,
    quality: swapText(draft.quality, prev.quality, next.quality),
    negative: swapText(draft.negative, prev.negative, next.negative),
    style,
    figures: draft.figures.map(figure => ({ ...figure, lora_name: null, lora_strength: null, negative_lora: null, negative_strength: null })),
    sampler: { ...next.sampler, name: arch === 'sdxl' && draft.base ? 'euler' : next.sampler.name },
    structure: { ...next.structure, enabled: draft.structure.enabled, passes: draft.structure.passes },
    face_detail: {
      ...draft.face_detail,
      denoise: draft.face_detail.denoise === prev.face_detail.denoise ? next.face_detail.denoise : draft.face_detail.denoise,
    },
    base,
    novelai,
    ...(draft.pose3d ? { pose3d: arch === 'anima' ? draft.pose3d : { ...draft.pose3d, enabled: false } } : {}),
  }
}

/** Equal vertical strips, left to right (the NovelAI-base default for figure regions). */
export function stripRegions(count: number): Region[] {
  return Array.from({ length: count }, (_value, index) => ({ x: index / count, y: 0, w: 1 / count, h: 1 }))
}

/** Non-overlapping vertical strips split halfway between neighbouring character centres. */
export function midpointRegions(xs: number[]): Region[] {
  const cut = (value: number) => Math.round(value * 10000) / 10000
  const edges = [0, ...xs.slice(1).map((x, index) => cut((xs[index] + x) / 2)), 1]
  return xs.map((_x, index) => ({ x: edges[index], y: 0, w: cut(edges[index + 1] - edges[index]), h: 1 }))
}

/** A NovelAI character for the repaint: centre x (sorted), converted prompt, matched preset. */
export interface BaseFigureSource { x: number; prompt?: string; preset?: string | null }

/**
 * Turn a draft into a NovelAI-base repaint of one stored image: canvas = image size, one
 * figure per NovelAI character (sorted left to right), regions split halfway between the
 * character centres, joints cleared. Characters with a prompt bring it and their matched
 * preset; otherwise presets/prompts already chosen are kept by position.
 */
export function withBase(draft: SceneDraft, base: BaseSource, w: number, h: number,
  characters: BaseFigureSource[] = [], basePrompt?: string): SceneDraft {
  const anima = isAnimaCheckpoint(draft.sampler.checkpoint)
  const sources = characters.slice(0, MAX_FIGURES)
  // An uploaded picture brings no figures: keep the draft's figures (at least one).
  const uploaded = 'upload_id' in base
  const count = uploaded && !sources.length ? Math.max(1, draft.figures.length) : Math.max(1, sources.length)
  const regions = sources.length > 1 ? midpointRegions(sources.map(item => item.x)) : stripRegions(count)
  const figures = Array.from({ length: count }, (_value, index) => {
    const previous = draft.figures[index]
    const source = sources[index]
    const fromNovelAi = source?.prompt !== undefined
    return { ...newFigure(w / h), joints: Array.from({ length: JOINTS }, () => null), region: count > 1 ? regions[index] : null,
      character_preset: fromNovelAi ? source.preset ?? null : previous?.character_preset ?? null,
      lora_name: fromNovelAi ? null : previous?.lora_name ?? null,
      lora_strength: fromNovelAi ? null : previous?.lora_strength ?? null,
      negative_lora: fromNovelAi ? null : previous?.negative_lora ?? null,
      negative_strength: fromNovelAi ? null : previous?.negative_strength ?? null,
      prompt: fromNovelAi ? source.prompt ?? '' : previous?.prompt ?? '', action: fromNovelAi ? '' : previous?.action ?? '',
      extra_negative: fromNovelAi ? '' : previous?.extra_negative ?? '' }
  })
  return {
    ...draft, novelai: null, ...(draft.pose3d ? { pose3d: { ...draft.pose3d, enabled: false } } : {}),
    ...(basePrompt !== undefined ? { base_prompt: basePrompt } : {}), canvas: { ...draft.canvas, w: canvasSize(w), h: canvasSize(h) }, figures,
    // Multi-figure NovelAI bases have small faces; detailing them was the verified fix (11-28).
    face_detail: { ...draft.face_detail, enabled: draft.base ? draft.face_detail.enabled : true },
    sampler: { ...draft.sampler, name: draft.sampler.name.replace(/_ancestral(_cfg_pp)?$/, '') || 'euler' },
    base: { generation_id: uploaded ? null : base.generation_id, image_index: uploaded ? 0 : base.image_index,
      upload_id: uploaded ? base.upload_id : null,
      denoise: draft.base?.denoise ?? (anima ? ANIMA_BASE_DENOISE : DEFAULT_BASE_DENOISE),
      upscale: draft.base?.upscale ?? 1.5,
      upscale_denoise: draft.base?.upscale_denoise ?? (anima ? ANIMA_UPSCALE_DENOISE : DEFAULT_UPSCALE_DENOISE),
      upscale_model: draft.base?.upscale_model ?? DEFAULT_UPSCALE_MODEL,
      ...(draft.base?.repaint_mode ? { repaint_mode: draft.base.repaint_mode } : {}) },
  }
}

/**
 * Refine a ComfyUI gallery image: canvas = image size, the scene's figures keep their
 * presets/prompts/LoRA strengths and get explicit boxes (from the skeleton or equal strips),
 * every figure is ticked for an inpaint repaint at a lower strength without a new upscale.
 */
export function withComfyBase(draft: SceneDraft, image: { id: string; width: number; height: number }, sourceRunId: string | null): SceneDraft {
  const anima = isAnimaCheckpoint(draft.sampler.checkpoint)
  const strips = stripRegions(Math.max(1, draft.figures.length))
  const figures = draft.figures.map((figure, index) => ({ ...figure, region: figureRegion(figure) ?? strips[index], mask: null, repaint: true }))
  return {
    ...draft, canvas: { ...draft.canvas, w: canvasSize(image.width), h: canvasSize(image.height) }, figures, novelai: null,
    ...(draft.pose3d ? { pose3d: { ...draft.pose3d, enabled: false } } : {}),
    sampler: { ...draft.sampler, name: draft.sampler.name.replace(/_ancestral(_cfg_pp)?$/, '') || 'euler' },
    base: { generation_id: null, image_index: 0, upload_id: null, comfy_image_id: image.id, source_run_id: sourceRunId,
      denoise: DEFAULT_REFINE_DENOISE, upscale: 1,
      upscale_denoise: draft.base?.upscale_denoise ?? (anima ? ANIMA_UPSCALE_DENOISE : DEFAULT_UPSCALE_DENOISE),
      upscale_model: draft.base?.upscale_model ?? DEFAULT_UPSCALE_MODEL, inpaint: true, feather: DEFAULT_FEATHER,
      ...(draft.base?.repaint_mode ? { repaint_mode: draft.base.repaint_mode } : {}) },
  }
}

export function withoutBase(draft: SceneDraft): SceneDraft {
  const { canvas, figures } = draft
  return {
    ...draft, base: null, novelai: null,
    figures: figures.map((figure, index) => {
      const next = { ...figure, mask: null }
      delete next.repaint
      if (draft.base) {
        next.region = null
        next.joints = standingJoints(canvas.w / canvas.h, (index + 0.5) / figures.length)
      }
      return next
    }),
  }
}

/** The API scene (extra browser fields removed). */
export function toScene(draft: SceneDraft): Scene {
  const copy = JSON.parse(JSON.stringify(draft)) as SceneDraft
  if (!copy.pose3d) delete copy.pose3d
  if (!copy.style.negative_lora && !copy.style.negative_strength) {
    delete copy.style.negative_lora
    delete copy.style.negative_strength
  }
  return {
    ...copy,
    seeds: { mode: copy.seeds.mode, value: copy.seeds.mode === 'random' ? null : copy.seeds.value },
    figures: copy.figures.map(({ joints, region, character_preset, lora_name, lora_strength, negative_lora, negative_strength, prompt, action, extra_negative, mask, repaint }) => ({
      joints, region, character_preset,
      ...(lora_name ? { lora_name } : {}),
      lora_strength,
      ...(negative_lora !== undefined && negative_lora !== null ? { negative_lora } : {}),
      ...(negative_strength !== undefined && negative_strength !== null ? { negative_strength } : {}),
      prompt: joinPrompt(prompt, action), extra_negative, mask: copy.base ? mask ?? null : null,
      ...(copy.base && repaint === false ? { repaint } : {}),
    })),
  }
}

// Normalization of untrusted drafts (localStorage, frozen runs) -----------------------------
type Raw = Record<string, unknown>
const obj = (value: unknown): Raw => value && typeof value === 'object' && !Array.isArray(value) ? value as Raw : {}
const num = (value: unknown, fallback: number, low: number, high: number) =>
  typeof value === 'number' && Number.isFinite(value) ? clamp(value, low, high) : fallback
const int = (value: unknown, fallback: number, low: number, high: number) => Math.round(num(value, fallback, low, high))
const str = (value: unknown, fallback: string, max = 20000) => typeof value === 'string' ? value.slice(0, max) : fallback
const bool = (value: unknown, fallback: boolean) => typeof value === 'boolean' ? value : fallback
const pick = <T extends string>(value: unknown, options: readonly T[], fallback: T): T =>
  options.includes(value as T) ? value as T : fallback
const nullableNum = (value: unknown, low: number, high: number) =>
  typeof value === 'number' && Number.isFinite(value) ? clamp(value, low, high) : null
export const canvasSize = (value: number) => clamp(Math.round(value / 8) * 8, 256, 4096)

const upscaleModel = (value: unknown) =>
  typeof value === 'string' && (value === '' || /^[A-Za-z0-9][A-Za-z0-9._+-]{0,199}$/.test(value)) ? value : DEFAULT_UPSCALE_MODEL

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const uuidOrNull = (value: unknown) => typeof value === 'string' && UUID.test(value) ? value.toLowerCase() : null
function normalizeBase(value: unknown, arch: SceneArchitecture): SceneBase | null {
  const raw = obj(value)
  const generation = uuidOrNull(raw.generation_id), upload = uuidOrNull(raw.upload_id), comfy = uuidOrNull(raw.comfy_image_id)
  if (Number(Boolean(generation)) + Number(Boolean(upload)) + Number(Boolean(comfy)) !== 1) return null
  const defaultDenoise = arch === 'anima' ? ANIMA_BASE_DENOISE : DEFAULT_BASE_DENOISE
  const defaultUpDenoise = arch === 'anima' ? ANIMA_UPSCALE_DENOISE : DEFAULT_UPSCALE_DENOISE
  const common = {
    image_index: generation ? int(raw.image_index, 0, 0, 7) : 0,
    denoise: num(raw.denoise, comfy ? DEFAULT_REFINE_DENOISE : defaultDenoise, 0.05, 1),
    upscale: num(raw.upscale, comfy ? 1 : 1.5, 1, 2),
    upscale_denoise: num(raw.upscale_denoise, defaultUpDenoise, 0.05, 1),
    upscale_model: upscaleModel(raw.upscale_model),
    // Optional fields stay absent unless set, so older drafts keep their exact shape.
    ...(typeof raw.inpaint === 'boolean' ? { inpaint: raw.inpaint } : {}),
    ...(typeof raw.feather === 'number' ? { feather: num(raw.feather, DEFAULT_FEATHER, 0, 0.2) } : {}),
    ...(raw.repaint_mode === 'regional' || raw.repaint_mode === 'seq_inpaint' ? { repaint_mode: raw.repaint_mode as AnimaRepaintMode } : {}),
  }
  return comfy ? { generation_id: null, upload_id: null, comfy_image_id: comfy, source_run_id: uuidOrNull(raw.source_run_id), ...common }
    : { generation_id: generation, upload_id: upload, ...common }
}

function normalizeNovelAi(value: unknown, arch: SceneArchitecture): SceneNovelAi | null {
  if (!value || typeof value !== 'object') return null
  const raw = obj(value), base = defaultNovelAi(arch)
  const sampler = str(raw.sampler, base.sampler, 80).trim()
  return { model: pick(raw.model, NOVELAI_BASE_MODELS, base.model), style_prompt: str(raw.style_prompt, '', 3000),
    negative_prompt: str(raw.negative_prompt, '', 3000), steps: int(raw.steps, 28, 1, 50), cfg_scale: num(raw.cfg_scale, 5, 0, 20),
    sampler: /^[A-Za-z0-9_+.-]{1,80}$/.test(sampler) ? sampler : base.sampler, quality: bool(raw.quality, true),
    sample_count: int(raw.sample_count, 1, 1, 4), denoise: num(raw.denoise, base.denoise, 0.05, 1),
    upscale: num(raw.upscale, 1.5, 1, 2), upscale_denoise: num(raw.upscale_denoise, base.upscale_denoise, 0.05, 1),
    upscale_model: upscaleModel(raw.upscale_model),
    ...(raw.repaint_mode === 'regional' || raw.repaint_mode === 'seq_inpaint' ? { repaint_mode: raw.repaint_mode as AnimaRepaintMode } : {}) }
}

function normalizeRegion(value: unknown): Region | null {
  if (!value || typeof value !== 'object') return null
  const raw = obj(value)
  const x = num(raw.x, 0, 0, 1), y = num(raw.y, 0, 0, 1)
  const w = num(raw.w, 1, 0, 1 - x), h = num(raw.h, 1, 0, 1 - y)
  return w > 0 && h > 0 ? { x, y, w, h } : null
}

export function normalizeJoints(value: unknown, aspect: number): Joint[] {
  if (!Array.isArray(value) || value.length !== JOINTS) return standingJoints(aspect)
  return value.map(joint => Array.isArray(joint) && joint.length === 2 && joint.every(c => typeof c === 'number' && Number.isFinite(c))
    ? clampJoint([joint[0], joint[1]]) : null)
}

/** Repair any stored or frozen scene into a complete draft (unknown fields dropped). */
export function normalizeDraft(value: unknown): SceneDraft {
  const raw = obj(value)
  const canvas = obj(raw.canvas), style = obj(raw.style), cn = obj(raw.controlnet), sampler = obj(raw.sampler)
  const rawCheckpoint = str(sampler.checkpoint, '', 200).trim()
  const arch: SceneArchitecture = rawCheckpoint ? (isAnimaCheckpoint(rawCheckpoint) ? 'anima' : 'sdxl') : 'anima'
  const base = defaultDraft(arch)
  const imageBase = normalizeBase(raw.base, arch)
  const coupling = obj(raw.coupling), repaint = obj(raw.repaint), seeds = obj(raw.seeds), face = obj(raw.face_detail)
  const hand = obj(raw.hand_detail), lock = obj(raw.structure)
  const low = num(lock.low, base.structure.low, 0.01, 0.99)
  const w = canvasSize(num(canvas.w, base.canvas.w, 256, 4096)), h = canvasSize(num(canvas.h, base.canvas.h, 256, 4096))
  const start = num(cn.start, 0, 0, 1)
  const passes = Array.isArray(repaint.passes) ? repaint.passes.filter((p): p is number => typeof p === 'number' && Number.isFinite(p))
    .map(p => clamp(p, 0.01, 1)).slice(0, 6) : []
  const figures = Array.isArray(raw.figures) ? raw.figures.slice(0, MAX_FIGURES).map(item => {
    const figure = obj(item)
    return {
      id: typeof figure.id === 'string' && figure.id ? figure.id : uid(),
      action: str(figure.action, '', 2000),
      joints: normalizeJoints(figure.joints, w / h),
      region: normalizeRegion(figure.region),
      character_preset: typeof figure.character_preset === 'string' && figure.character_preset ? figure.character_preset : null,
      ...(typeof figure.lora_name === 'string' && figure.lora_name.trim() ? { lora_name: figure.lora_name.trim().slice(0, 160) } : {}),
      lora_strength: nullableNum(figure.lora_strength, -4, 4),
      ...(typeof figure.negative_lora === 'string'
        ? { negative_lora: figure.negative_lora.trim() ? figure.negative_lora.trim().slice(0, 160) : '' }
        : {}),
      ...(nullableNum(figure.negative_strength, -4, 4) !== null ? { negative_strength: nullableNum(figure.negative_strength, -4, 4) } : {}),
      prompt: stripAction(str(figure.prompt, ''), str(figure.action, '', 2000)), extra_negative: str(figure.extra_negative, ''),
      mask: imageBase && typeof figure.mask === 'string' && figure.mask.length <= 400000 && /^\d+(,\d+)*$/.test(figure.mask) ? figure.mask : null,
      ...(imageBase && figure.repaint === false ? { repaint: false } : {}),
    }
  }) : base.figures
  const seedValue = nullableNum(seeds.value, 0, Number.MAX_SAFE_INTEGER)
  const negLora = style.negative_lora === null ? null : str(style.negative_lora, '', 160).trim() || null
  const negStrength = num(style.negative_strength, 0, -4, 4)
  const upStrength = lock.upscale_strength === null
    ? null
    : typeof lock.upscale_strength === 'number'
      ? num(lock.upscale_strength, base.structure.upscale_strength ?? 0.45, 0, 2)
      : base.structure.upscale_strength
  const upEnd = lock.upscale_end === null
    ? null
    : typeof lock.upscale_end === 'number'
      ? num(lock.upscale_end, base.structure.upscale_end ?? 0.65, 0, 1)
      : base.structure.upscale_end
  return {
    version: 1,
    canvas: { w, h, line_width: nullableNum(canvas.line_width, 0.001, 0.05) },
    quality: str(raw.quality, base.quality, 2000),
    style: { lora: style.lora === null ? null : str(style.lora, base.style.lora ?? '', 160) || null,
      strength: num(style.strength, 1, -4, 4), trigger: str(style.trigger, base.style.trigger, 200),
      ...(negLora || negStrength ? { negative_lora: negLora, negative_strength: negStrength } : {}) },
    base_prompt: str(raw.base_prompt, ''), negative: str(raw.negative, base.negative),
    position_hints: bool(raw.position_hints, true),
    controlnet: { model: str(cn.model, base.controlnet.model, 200) || base.controlnet.model, strength: num(cn.strength, 0.6, 0, 2),
      start, end: num(cn.end, 0.6, start, 1) },
    sampler: { checkpoint: rawCheckpoint || base.sampler.checkpoint,
      steps: int(sampler.steps, base.sampler.steps, 1, 150), cfg: num(sampler.cfg, base.sampler.cfg, 0, 30),
      name: str(sampler.name, base.sampler.name, 64) || base.sampler.name, scheduler: str(sampler.scheduler, base.sampler.scheduler, 64) || base.sampler.scheduler },
    coupling: { base: num(coupling.base, 0.3, 0, 1), region: num(coupling.region, 0.7, 0, 1) },
    figures,
    // Drafts saved before conflict_negatives: an explicit cross_negatives=false stays off (same rule as the API).
    conflict_negatives: raw.conflict_negatives === undefined && raw.cross_negatives === false ? 'off'
      : pick(raw.conflict_negatives, ['auto', 'off'] as const, 'auto'),
    repaint: { mode: pick(repaint.mode, ['t4', 'regional', 'off'] as const, 't4'), scale: num(repaint.scale, 1.5, 1, 2),
      passes: passes.length ? passes : base.repaint.passes, steps: int(repaint.steps, 20, 1, 150),
      regional_lora_scale: num(repaint.regional_lora_scale, 0.5, 0, 1),
      character_lora_scale: num(repaint.character_lora_scale, DEFAULT_CHARACTER_LORA_SCALE, 0, 1),
      upscale_method: pick(repaint.upscale_method, UPSCALE_METHODS, 'lanczos') },
    base: imageBase,
    novelai: normalizeNovelAi(raw.novelai, arch),
    ...(raw.pose3d ? { pose3d: normalizePose3D(raw.pose3d) } : {}),
    face_detail: { enabled: bool(face.enabled, false), denoise: num(face.denoise, base.face_detail.denoise, 0.05, 1), steps: int(face.steps, 20, 1, 150),
      threshold: num(face.threshold, 0.4, 0.05, 0.95) },
    hand_detail: { enabled: bool(hand.enabled, false), denoise: num(hand.denoise, 0.4, 0.05, 1), steps: int(hand.steps, 20, 1, 150),
      threshold: num(hand.threshold, 0.3, 0.05, 0.95) },
    structure: { enabled: bool(lock.enabled, true), passes: pick(lock.passes, ['both', 'upscale'] as const, 'both'), model: str(lock.model, base.structure.model, 200) || base.structure.model,
      strength: num(lock.strength, base.structure.strength, 0, 2), end: num(lock.end, base.structure.end, 0, 1),
      ...(upStrength !== undefined ? { upscale_strength: upStrength } : {}),
      ...(upEnd !== undefined ? { upscale_end: upEnd } : {}),
      low, high: Math.max(low, num(lock.high, base.structure.high, 0.01, 0.99)) },
    keep_first_pass: bool(raw.keep_first_pass, false),
    seeds: { mode: pick(seeds.mode, ['random', 'fixed', 'increment'] as const, 'random'), value: seedValue === null ? null : Math.round(seedValue) },
    count: int(raw.count, 1, 1, 500),
  }
}

// Prompts and pose presets -------------------------------------------------------------------
export interface CharacterLike { id: string; positive: string }

const tagText = (part: string) => part.trim().replace(/^,+|,+$/g, '').trim()

/** Default character-features text for a figure: `1girl, <preset features>` (appearance only). */
export function featurePrompt(preset: Pick<CharacterLike, 'positive'> | null | undefined): string {
  return ['1girl', preset?.positive ?? ''].map(tagText).filter(Boolean).join(', ')
}

/** Final figure prompt sent to the server: features, then the action (empty features = `1girl`). */
export function joinPrompt(features: string, action: string): string {
  return [tagText(features) || '1girl', tagText(action)].filter(Boolean).join(', ')
}

export function figurePromptLimits(figure: Pick<DraftFigure, 'prompt' | 'action'>) {
  const action = tagText(figure.action)
  return {
    prompt: 20_000 - (action ? action.length + 2 : 0),
    action: clamp(20_000 - joinPrompt(figure.prompt, '').length - 2, 0, 2_000),
  }
}

/** Features part of a stored prompt that was composed as `features, action` (older drafts too). */
export function stripAction(prompt: string, action: string): string {
  const old = tagText(action)
  const at = old ? prompt.lastIndexOf(old) : -1
  if (at < 0) return prompt
  return `${prompt.slice(0, at)}${prompt.slice(at + old.length)}`.replace(/,\s*,/g, ',').replace(/^\s*,|,\s*$/g, '').trim()
}

export interface PoseFigureLike { joints: Joint[]; region: Region | null; action: string }
export interface PosePresetLike { aspect_w: number; aspect_h: number; line_width: number | null; base_prompt: string; figures: PoseFigureLike[] }

/** Canvas for a pose aspect: exact when it is a valid size, else ~1 MP with sides in multiples of 8. */
export function canvasForAspect(aspectW: number, aspectH: number): { w: number; h: number } {
  const valid = (v: number) => Number.isInteger(v) && v % 8 === 0 && v >= 256 && v <= 4096
  if (valid(aspectW) && valid(aspectH)) return { w: aspectW, h: aspectH }
  const ratio = aspectW / aspectH
  const area = 1216 * 832
  return { w: canvasSize(Math.sqrt(area * ratio)), h: canvasSize(Math.sqrt(area / ratio)) }
}


/**
 * Replace skeletons and canvas with a pose preset. Character assignment, LoRA strength and
 * extra negatives stay with the figure at the same index; prompts receive the new action.
 */
export function applyPosePreset(draft: SceneDraft, preset: PosePresetLike, characters: CharacterLike[]): SceneDraft {
  const canvas = canvasForAspect(preset.aspect_w, preset.aspect_h)
  const figures = preset.figures.slice(0, MAX_FIGURES).map((pose, index): DraftFigure => {
    const previous = draft.figures[index]
    const character = previous?.character_preset ? characters.find(item => item.id === previous.character_preset) : undefined
    const action = pose.action ?? ''
    return {
      id: previous?.id ?? uid(), action,
      joints: normalizeJoints(pose.joints, canvas.w / canvas.h), region: pose.region ? { ...pose.region } : null,
      character_preset: previous?.character_preset ?? null, lora_strength: previous?.lora_strength ?? null,
      prompt: previous?.prompt ?? featurePrompt(character),
      extra_negative: previous?.extra_negative ?? '', mask: null,
    }
  })
  return {
    ...draft, canvas: { w: canvas.w, h: canvas.h, line_width: preset.line_width ?? null },
    base_prompt: preset.base_prompt.trim() ? preset.base_prompt : draft.base_prompt, figures,
  }
}

// Character presets hold appearance only; pose/framing/camera/background tags belong to the
// figure's action. Exact tags plus narrow patterns so features such as "leg ribbon",
// "arm strap" or "hair between eyes" are never matched.
const ACTION_TAGS = new Set([
  'full body', 'upper body', 'lower body', 'cowboy shot', 'portrait', 'close-up', 'face focus', 'feet out of frame',
  'head out of frame', 'hands and feet in frame', 'standing', 'sitting', 'lying', 'kneeling', 'squatting', 'crouching',
  'walking', 'running', 'jumping', 'dancing', 'seiza', 'wariza', 'all fours', 'on back', 'on stomach', 'on side',
  'leaning forward', 'leaning back', 'contrapposto', 'stretching', 'waving', 'peace sign', 'v', 'salute', 'pointing',
  'crossed legs', 'knees up', 'spread legs', 'feet together', 'feet apart', 'one knee bent', 'weight on one leg',
  'looking at viewer', 'looking away', 'looking back', 'looking up', 'looking down', 'looking ahead', 'looking to the side',
  'front view', 'from side', 'from behind', 'from above', 'from below', 'from front', 'three-quarter view', 'profile',
  'side view', 'back view', 'dutch angle', 'pov', 'head tilt', 'turning around', 'simple background', 'white background',
  'grey background', 'gray background', 'black background', 'transparent background', 'outdoors', 'indoors', 'solo',
])
const ACTION_PATTERNS = [
  /^arms? (up|down|raised|crossed|behind (back|head)|at sides?|outstretched|spread|on |around |over |under )/,
  /^legs? (up|apart|together|crossed|raised|lifted|spread)$/,
  /^hands? (on|in|behind|together|up|down|raised|between|over|under|to) /, /^hands? (up|together|raised)$/,
  /^(holding|carrying|hugging|reaching|own hands) /, /^on (a )?(chair|floor|bed|couch|bench|ground|stairs|grass|sofa)$/,
]
const tagKey = (tag: string) => tag.trim().toLowerCase().replace(/_/g, ' ').replace(/\s+/g, ' ')
export const isActionTag = (tag: string) => {
  const key = tagKey(tag).replace(/^\(+|\)+$/g, '').replace(/:[-\d.]+$/, '')
  return ACTION_TAGS.has(key) || ACTION_PATTERNS.some(pattern => pattern.test(key))
}

/** Split preset feature text into appearance tags and the pose/framing tags found in it. */
export function splitActionTags(text: string): { features: string; actions: string[] } {
  const tags = text.split(',').map(tag => tag.trim()).filter(Boolean)
  const actions = tags.filter(isActionTag)
  return { features: tags.filter(tag => !isActionTag(tag)).join(', '), actions }
}
