/**
 * Data structures, defaults, presets, bone catalog, mirroring, and VRM Pose JSON import/export
 * for single-figure Anima 3D VRM pose control. Pure module (no Three.js / DOM dependencies) so
 * it stays out of the lazy 3D chunk and is directly unit-tested with node:test.
 */

export type Vec3 = [number, number, number]
export type Pose3DModel = 'anima_3dpose_outline_7000.safetensors' | 'anima_3dpose_6200.safetensors'
export type Pose3DBodyPreset = 'petite' | 'standard' | 'tall' | 'custom'
export type Pose3DSource = 'editor' | 'upload'

export const ANIMA_3DPOSE_OUTLINE: Pose3DModel = 'anima_3dpose_outline_7000.safetensors'
export const ANIMA_3DPOSE_0PX: Pose3DModel = 'anima_3dpose_6200.safetensors'
export const POSE3D_MODELS: readonly Pose3DModel[] = [ANIMA_3DPOSE_OUTLINE, ANIMA_3DPOSE_0PX]

export interface ScenePose3DBody {
  preset: Pose3DBodyPreset
  scale: number
  head_scale: number
  bust: number
  waist: number
  hip: number
  color: string
}

export interface ScenePose3DCamera {
  position: Vec3
  target: Vec3
  fov: number
}

export interface ScenePose3DState {
  body: ScenePose3DBody
  camera: ScenePose3DCamera
  root_position: Vec3
  root_rotation: Vec3
  bones: Record<string, Vec3>
  preset_key: string | null
  source: Pose3DSource
}

export interface ScenePose3D {
  enabled: boolean
  model: Pose3DModel
  strength: number
  start: number
  end: number
  render_id: string | null
  source_run_id?: string | null
  state: ScenePose3DState | null
}

export interface ComfyPoseRender {
  id: string
  sha256: string
  width: number
  height: number
  byte_size: number
  created_at: number
}

export interface ComfyPose3DPreset {
  id: string
  key: string | null
  builtin: boolean
  name: string
  aspect_w: number
  aspect_h: number
  action: string
  state: ScenePose3DState
  created_at: number
  updated_at: number
}

export interface ComfyPose3DPresetInput {
  name: string
  aspect_w: number
  aspect_h: number
  action: string
  state: ScenePose3DState
}

export const BODY_PRESETS: Record<Exclude<Pose3DBodyPreset, 'custom'>, { label: string; body: ScenePose3DBody }> = {
  petite: {
    label: '娇小少女',
    body: { preset: 'petite', scale: 0.92, head_scale: 1.04, bust: -0.008, waist: 0.96, hip: 0.98, color: '#5fa2d6' },
  },
  standard: {
    label: '标准二次元',
    body: { preset: 'standard', scale: 1.0, head_scale: 1.0, bust: 0.0, waist: 0.95, hip: 1.0, color: '#5fa2d6' },
  },
  tall: {
    label: '高挑丰满',
    body: { preset: 'tall', scale: 1.03, head_scale: 0.94, bust: 0.044, waist: 0.90, hip: 1.06, color: '#d6a85f' },
  },
}

export const QUICK_CAMERAS: readonly { key: string; label: string; camera: ScenePose3DCamera }[] = [
  { key: 'full', label: '全身正面', camera: { position: [0, 0.92, 2.85], target: [0, 0.86, 0], fov: 36 } },
  { key: 'bust', label: '半身近景', camera: { position: [0.16, 1.28, 1.45], target: [0, 1.22, 0], fov: 34 } },
  { key: 'three_quarter', label: '3/4 视角', camera: { position: [1.55, 0.96, 2.35], target: [0, 0.86, 0], fov: 36 } },
  { key: 'side', label: '正侧面', camera: { position: [2.75, 0.92, 0.05], target: [0, 0.86, 0], fov: 36 } },
  { key: 'high', label: '俯拍', camera: { position: [0.25, 2.15, 2.05], target: [0, 0.85, 0], fov: 38 } },
  { key: 'low', label: '仰拍', camera: { position: [0.22, 0.34, 2.55], target: [0, 0.96, 0], fov: 42 } },
]

export interface BoneDef {
  name: string
  label: string
  group: 'torso' | 'leftArm' | 'rightArm' | 'leftLeg' | 'rightLeg'
}

export const EDITABLE_BONES: readonly BoneDef[] = [
  { name: 'hips', label: '骨盆', group: 'torso' },
  { name: 'spine', label: '腰部', group: 'torso' },
  { name: 'chest', label: '胸腔', group: 'torso' },
  { name: 'neck', label: '颈部', group: 'torso' },
  { name: 'head', label: '头部', group: 'torso' },
  { name: 'leftShoulder', label: '左肩', group: 'leftArm' },
  { name: 'leftUpperArm', label: '左大臂', group: 'leftArm' },
  { name: 'leftLowerArm', label: '左小臂', group: 'leftArm' },
  { name: 'leftHand', label: '左手腕', group: 'leftArm' },
  { name: 'rightShoulder', label: '右肩', group: 'rightArm' },
  { name: 'rightUpperArm', label: '右大臂', group: 'rightArm' },
  { name: 'rightLowerArm', label: '右小臂', group: 'rightArm' },
  { name: 'rightHand', label: '右手腕', group: 'rightArm' },
  { name: 'leftUpperLeg', label: '左大腿', group: 'leftLeg' },
  { name: 'leftLowerLeg', label: '左小腿', group: 'leftLeg' },
  { name: 'leftFoot', label: '左脚踝', group: 'leftLeg' },
  { name: 'rightUpperLeg', label: '右大腿', group: 'rightLeg' },
  { name: 'rightLowerLeg', label: '右小腿', group: 'rightLeg' },
  { name: 'rightFoot', label: '右脚踝', group: 'rightLeg' },
]

export const BONE_GROUPS: readonly { key: BoneDef['group']; label: string }[] = [
  { key: 'torso', label: '躯干/头' },
  { key: 'leftArm', label: '左臂' },
  { key: 'rightArm', label: '右臂' },
  { key: 'leftLeg', label: '左腿' },
  { key: 'rightLeg', label: '右腿' },
]

export const ALLOWED_POSE3D_BONES = new Set<string>([
  'hips', 'spine', 'chest', 'upperChest', 'neck', 'head',
  'leftEye', 'rightEye', 'jaw',
  'leftShoulder', 'leftUpperArm', 'leftLowerArm', 'leftHand',
  'rightShoulder', 'rightUpperArm', 'rightLowerArm', 'rightHand',
  'leftUpperLeg', 'leftLowerLeg', 'leftFoot', 'leftToes',
  'rightUpperLeg', 'rightLowerLeg', 'rightFoot', 'rightToes',
  'leftThumbMetacarpal', 'leftThumbProximal', 'leftThumbDistal',
  'leftIndexProximal', 'leftIndexIntermediate', 'leftIndexDistal',
  'leftMiddleProximal', 'leftMiddleIntermediate', 'leftMiddleDistal',
  'leftRingProximal', 'leftRingIntermediate', 'leftRingDistal',
  'leftLittleProximal', 'leftLittleIntermediate', 'leftLittleDistal',
  'rightThumbMetacarpal', 'rightThumbProximal', 'rightThumbDistal',
  'rightIndexProximal', 'rightIndexIntermediate', 'rightIndexDistal',
  'rightMiddleProximal', 'rightMiddleIntermediate', 'rightMiddleDistal',
  'rightRingProximal', 'rightRingIntermediate', 'rightRingDistal',
  'rightLittleProximal', 'rightLittleIntermediate', 'rightLittleDistal',
])

export function defaultPose3DBody(): ScenePose3DBody {
  return { ...BODY_PRESETS.standard.body }
}

export function defaultPose3DState(): ScenePose3DState {
  return {
    body: defaultPose3DBody(),
    camera: { position: [0, 0.92, 2.85], target: [0, 0.86, 0], fov: 36 },
    root_position: [0, 0, 0],
    root_rotation: [0, 0.08, 0],
    bones: {
      spine: [0.02, -0.04, 0.03],
      head: [-0.03, -0.05, -0.04],
      leftUpperArm: [0.04, 0, 1.22],
      leftLowerArm: [0, -0.22, 0],
      rightUpperArm: [0.04, 0, -1.22],
      rightLowerArm: [0, 0.22, 0],
      leftUpperLeg: [0.04, 0.05, -0.05],
      leftLowerLeg: [-0.06, 0, 0],
      rightUpperLeg: [-0.03, -0.05, 0.04],
    },
    preset_key: 'standing_relaxed',
    source: 'editor',
  }
}

export function defaultPose3D(enabled = false): ScenePose3D {
  return {
    enabled,
    model: ANIMA_3DPOSE_OUTLINE,
    strength: 1.0,
    start: 0.0,
    end: 1.0,
    render_id: null,
    state: defaultPose3DState(),
  }
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))
const r5 = (v: number) => Math.round(v * 100000) / 100000
const num = (v: unknown, fb: number, lo: number, hi: number) =>
  typeof v === 'number' && Number.isFinite(v) ? clamp(v, lo, hi) : fb

function normVec3(v: unknown, fb: Vec3, bound: number): Vec3 {
  if (!Array.isArray(v) || v.length !== 3) return [...fb]
  return [
    r5(num(v[0], fb[0], -bound, bound)),
    r5(num(v[1], fb[1], -bound, bound)),
    r5(num(v[2], fb[2], -bound, bound)),
  ]
}

export function normalizePose3DState(raw: unknown): ScenePose3DState {
  const def = defaultPose3DState()
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return def
  const r = raw as Record<string, unknown>
  const b = (r.body && typeof r.body === 'object' ? r.body : {}) as Record<string, unknown>
  const c = (r.camera && typeof r.camera === 'object' ? r.camera : {}) as Record<string, unknown>
  const preset = b.preset === 'petite' || b.preset === 'standard' || b.preset === 'tall' || b.preset === 'custom'
    ? b.preset : 'standard'
  const color = typeof b.color === 'string' && /^#[0-9a-fA-F]{6}$/.test(b.color) ? b.color : '#5fa2d6'
  const bones: Record<string, Vec3> = {}
  if (r.bones && typeof r.bones === 'object' && !Array.isArray(r.bones)) {
    let count = 0
    for (const [key, val] of Object.entries(r.bones as Record<string, unknown>)) {
      if (!ALLOWED_POSE3D_BONES.has(key) || count >= 64) continue
      bones[key] = normVec3(val, [0, 0, 0], 6.4)
      count++
    }
  } else if (r.bones === undefined) {
    Object.assign(bones, def.bones)
  }
  return {
    body: {
      preset,
      scale: r5(num(b.scale, def.body.scale, 0.75, 1.25)),
      head_scale: r5(num(b.head_scale, def.body.head_scale, 0.8, 1.2)),
      bust: r5(num(b.bust, def.body.bust, -0.03, 0.06)),
      waist: r5(num(b.waist, def.body.waist, 0.8, 1.15)),
      hip: r5(num(b.hip, def.body.hip, 0.85, 1.2)),
      color,
    },
    camera: {
      position: normVec3(c.position, def.camera.position, 50),
      target: normVec3(c.target, def.camera.target, 50),
      fov: r5(num(c.fov, def.camera.fov, 15, 75)),
    },
    root_position: normVec3(r.root_position, def.root_position, 10),
    root_rotation: normVec3(r.root_rotation, def.root_rotation, 6.4),
    bones,
    preset_key: typeof r.preset_key === 'string' ? r.preset_key.slice(0, 80) : null,
    source: r.source === 'upload' ? 'upload' : 'editor',
  }
}

export function normalizePose3D(raw: unknown): ScenePose3D | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const r = raw as Record<string, unknown>
  const start = r5(num(r.start, 0, 0, 1))
  const end = r5(num(r.end, 1, start, 1))
  const model: Pose3DModel = r.model === ANIMA_3DPOSE_0PX ? ANIMA_3DPOSE_0PX : ANIMA_3DPOSE_OUTLINE
  const renderId = typeof r.render_id === 'string' && /^[0-9a-f-]{32,36}$/i.test(r.render_id) ? r.render_id : null
  const sourceRunId = typeof r.source_run_id === 'string' && /^[0-9a-f-]{32,36}$/i.test(r.source_run_id) ? r.source_run_id : null
  return {
    enabled: Boolean(r.enabled),
    model,
    strength: r5(num(r.strength, 1.0, 0, 2)),
    start,
    end,
    render_id: renderId,
    ...(sourceRunId ? { source_run_id: sourceRunId } : {}),
    state: r.state === null ? null : normalizePose3DState(r.state),
  }
}

/** Swap left/right humanoid bone name for mirroring. */
export function swapBoneSide(name: string): string {
  if (name.startsWith('left')) return 'right' + name.slice(4)
  if (name.startsWith('right')) return 'left' + name.slice(5)
  return name
}

/**
 * Mirror a 3D pose horizontally across the YZ plane (character faces +Z, +X = char-left).
 * Swaps left* <-> right* bones and negates Y and Z local Euler angles; also mirrors root & camera X.
 */
export function mirrorPose3DState(state: ScenePose3DState): ScenePose3DState {
  const bones: Record<string, Vec3> = {}
  for (const [name, [rx, ry, rz]] of Object.entries(state.bones)) {
    const target = swapBoneSide(name)
    bones[target] = [r5(rx), r5(-ry), r5(-rz)]
  }
  return {
    ...state,
    root_position: [r5(-state.root_position[0]), state.root_position[1], state.root_position[2]],
    root_rotation: [state.root_rotation[0], r5(-state.root_rotation[1]), r5(-state.root_rotation[2])],
    camera: {
      ...state.camera,
      position: [r5(-state.camera.position[0]), state.camera.position[1], state.camera.position[2]],
      target: [r5(-state.camera.target[0]), state.camera.target[1], state.camera.target[2]],
    },
    bones,
    preset_key: null,
  }
}

/** Convert unit quaternion [x, y, z, w] to intrinsic XYZ Euler angles (matches Three.js default). */
export function quatToEulerXYZ(qx: number, qy: number, qz: number, qw: number): Vec3 {
  const len = Math.hypot(qx, qy, qz, qw) || 1
  const x = qx / len, y = qy / len, z = qz / len, w = qw / len
  const m11 = 1 - 2 * (y * y + z * z)
  const m12 = 2 * (x * y - z * w)
  const m13 = 2 * (x * z + y * w)
  const m22 = 1 - 2 * (x * x + z * z)
  const m23 = 2 * (y * z - x * w)
  const m32 = 2 * (y * z + x * w)
  const m33 = 1 - 2 * (x * x + y * y)
  const ey = Math.asin(clamp(m13, -1, 1))
  let ex: number, ez: number
  if (Math.abs(m13) < 0.9999999) {
    ex = Math.atan2(-m23, m33)
    ez = Math.atan2(-m12, m11)
  } else {
    ex = Math.atan2(m32, m22)
    ez = 0
  }
  return [r5(ex), r5(ey), r5(ez)]
}

/**
 * Parse an imported JSON pose into ScenePose3DState.
 * Accepts:
 *  1) Our own exported ScenePose3DState JSON (`{ body, camera, bones, ... }`)
 *  2) Standard `@pixiv/three-vrm` VRMPose JSON (`{ hips: { rotation: [x,y,z,w] }, ... }` or `{ vrmPose: ... }`)
 */
export function parseImportedPoseJson(text: string, fallback: ScenePose3DState): ScenePose3DState {
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    throw new Error('JSON 格式无效，请检查导入文件。')
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('姿势 JSON 必须是对象。')
  }
  const obj = parsed as Record<string, unknown>
  if ('state' in obj && obj.state && typeof obj.state === 'object') {
    return { ...normalizePose3DState(obj.state), source: 'editor', preset_key: null }
  }
  if ('bones' in obj && obj.bones && typeof obj.bones === 'object') {
    return { ...normalizePose3DState(obj), source: 'editor', preset_key: null }
  }
  const sourceMap = (obj.vrmPose && typeof obj.vrmPose === 'object' ? obj.vrmPose : obj) as Record<string, unknown>
  const bones: Record<string, Vec3> = {}
  let matched = 0
  for (const [key, val] of Object.entries(sourceMap)) {
    if (!ALLOWED_POSE3D_BONES.has(key) || !val || typeof val !== 'object') continue
    const entry = val as Record<string, unknown>
    const rot = entry.rotation
    if (Array.isArray(rot) && rot.length === 4 && rot.every(n => typeof n === 'number' && Number.isFinite(n))) {
      bones[key] = quatToEulerXYZ(rot[0], rot[1], rot[2], rot[3])
      matched++
    } else if (Array.isArray(rot) && rot.length === 3 && rot.every(n => typeof n === 'number' && Number.isFinite(n))) {
      bones[key] = [r5(rot[0]), r5(rot[1]), r5(rot[2])]
      matched++
    }
  }
  if (matched === 0) {
    throw new Error('未在 JSON 中找到可识别的 VRM 人形骨骼数据。')
  }
  return {
    ...fallback,
    bones,
    preset_key: null,
    source: 'editor',
  }
}

/** Deterministic key representing everything that affects the rendered 3D pose PNG pixels. */
export function pose3DRenderSignature(pose3d: ScenePose3D, w: number, h: number): string {
  const s = pose3d.state
  return JSON.stringify({
    w, h,
    outline: pose3d.model === ANIMA_3DPOSE_OUTLINE ? 4 : 0,
    source: s?.source ?? 'editor',
    body: s?.body ?? null,
    camera: s?.camera ?? null,
    root_position: s?.root_position ?? null,
    root_rotation: s?.root_rotation ?? null,
    bones: s?.bones ?? null,
  })
}

export const radToDeg = (r: number) => Math.round((r * 180) / Math.PI)
export const degToRad = (d: number) => r5((d * Math.PI) / 180)

export function bodyPresetLabel(body: ScenePose3DBody | null | undefined): string {
  if (!body) return '未指定'
  if (body.preset === 'custom') return '自定义体型'
  return BODY_PRESETS[body.preset]?.label ?? '标准二次元'
}

export function samePose3DBody(a: ScenePose3DBody | null | undefined, b: ScenePose3DBody | null | undefined): boolean {
  if (!a || !b) return !a && !b
  return a.preset === b.preset
    && Math.abs(a.scale - b.scale) < 1e-4
    && Math.abs(a.head_scale - b.head_scale) < 1e-4
    && Math.abs(a.bust - b.bust) < 1e-4
    && Math.abs(a.waist - b.waist) < 1e-4
    && Math.abs(a.hip - b.hip) < 1e-4
    && a.color.toLowerCase() === b.color.toLowerCase()
}
