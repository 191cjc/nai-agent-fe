/// <reference types="node" />
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  JOINTS, LIMBS, applyPosePreset, baseImagePath, dragJointPose, splitActionTags, autoRegion, canvasForAspect, defaultDraft, defaultHandDetail, featurePrompt, figurePromptLimits, joinPrompt, stripAction, freeSlot, dragRegion, figureCenter,
  limbColor, limbPolygon, lineWidthPx, mirrorFigure, normalizeDraft, pyRound, refitFigure, restoreJoint,
  ANIMA_CHECKPOINT, ANIMA_LLLITE_ANY, ANIMA_STYLE_LORA, DEFAULT_CHECKPOINT, DEFAULT_STYLE_LORA, isAnimaCheckpoint, loraSiblingVariants, loraVariantKind,
  rotateFigure, scaleFigure, standingJoints, switchArchitecture, toScene, translateFigure, withBase, type Joint, type Point, type Region, type SceneDraft,
} from './scene-geometry.ts'

interface ParityCase { name: string; w: number; h: number; line_width: number | null; joints: Joint[]; region: Region | null; stroke: number }
const parity = JSON.parse(readFileSync(new URL('./test-fixtures/scene-parity.json', import.meta.url), 'utf8')) as { cases: ParityCase[] }

const close = (actual: number, expected: number, epsilon = 1e-9) =>
  assert.ok(Math.abs(actual - expected) <= epsilon, `${actual} != ${expected}`)
const closePoint = (actual: Joint, expected: Joint, epsilon = 1e-9) => {
  if (expected === null) { assert.equal(actual, null); return }
  assert.ok(actual)
  close(actual[0], expected[0], epsilon); close(actual[1], expected[1], epsilon)
}

test('auto region and line width match the backend exactly (built-in poses + random fixtures)', () => {
  assert.ok(parity.cases.length > 30)
  for (const item of parity.cases) {
    assert.deepEqual(autoRegion(item.joints), item.region, item.name)
    assert.equal(lineWidthPx({ w: item.w, h: item.h, line_width: item.line_width }), item.stroke, item.name)
  }
})

test('auto region edge cases', () => {
  assert.equal(autoRegion(Array(JOINTS).fill(null)), null)
  // Only arm joints visible: falls back to all visible joints.
  const arms: Joint[] = Array(JOINTS).fill(null)
  arms[3] = [0.4, 0.5]; arms[4] = [0.6, 0.7]
  assert.deepEqual(autoRegion(arms), { x: 0.33, y: 0.4, w: 0.34, h: 0.38 })
  // Arms are excluded when body joints exist.
  const body = standingJoints(1)
  const wide = [...body]; wide[4] = [0.99, 0.5]
  assert.deepEqual(autoRegion(wide), autoRegion(body))
})

test('python-compatible rounding (ties to even on the exact value)', () => {
  assert.equal(pyRound(0.03125, 4), 0.0312)
  assert.equal(pyRound(0.03135, 4), 0.0314) // 0.03135 is slightly above the tie in binary
  assert.equal(pyRound(2.5), 2)
  assert.equal(pyRound(3.5), 4)
  assert.equal(pyRound(-1.5), -2)
  assert.equal(pyRound(0.123456, 4), 0.1235)
})

test('limb polygon and colours follow the OpenPose renderer', () => {
  const polygon = limbPolygon([0, 0], [10, 0], 2)
  assert.equal(polygon.length, 36)
  closePoint(polygon[0], [10, 0]); closePoint(polygon[9], [5, 2]); closePoint(polygon[18], [0, 0]); closePoint(polygon[27], [5, -2])
  assert.equal(LIMBS.length, 17)
  assert.equal(limbColor(0), 'rgb(153,0,0)')
  assert.equal(limbColor(2), 'rgb(153,102,0)')
})

const figure = (joints: Joint[], region: Region | null = null) => ({ joints, region })

test('translate keeps manual regions inside the canvas', () => {
  const moved = translateFigure(figure(standingJoints(1), { x: 0.3, y: 0.1, w: 0.4, h: 0.8 }), 0.5, 0)
  closePoint(moved.joints[1], [1, 0.21])
  assert.deepEqual(moved.region, { x: 0.6, y: 0.1, w: 0.4, h: 0.8 })
  const far = translateFigure(figure(standingJoints(1)), 5, -5)
  assert.ok(far.joints.every(joint => joint && joint[0] <= 2 && joint[1] >= -1))
})

test('scale is about the figure centre and round-trips', () => {
  const start = figure(standingJoints(1.5, 0.4))
  const center = figureCenter(start.joints)!
  const scaled = scaleFigure(start, 0.5)
  closePoint(figureCenter(scaled.joints), center)
  const back = scaleFigure(scaled, 2)
  start.joints.forEach((joint, index) => closePoint(back.joints[index], joint))
})

test('rotation works in pixel space and keeps limb lengths', () => {
  const aspect = 1216 / 832
  const start = figure(standingJoints(aspect))
  const rotated = rotateFigure(start, 90, aspect)
  const pixel = (point: Joint) => [point![0] * aspect, point![1]] as Point
  const length = (joints: Joint[]) => Math.hypot(pixel(joints[1])[0] - pixel(joints[8])[0], pixel(joints[1])[1] - pixel(joints[8])[1])
  close(length(rotated.joints), length(start.joints))
  // Clockwise on screen: the head (above the centre) moves to the right.
  const center = figureCenter(start.joints)!
  assert.ok(rotated.joints[0]![0] > center[0])
  const back = rotateFigure(rotated, -90, aspect)
  // Pivot moves with the bbox, so compare shapes relative to the neck.
  const relative = (joints: Joint[]) => joints.map(joint => [joint![0] - joints[1]![0], joint![1] - joints[1]![1]] as Point)
  relative(back.joints).forEach((point, index) => closePoint(point, relative(start.joints)[index]))
})

test('mirror flips around the centre and swaps left/right joints', () => {
  const joints = standingJoints(1)
  joints[4] = [0.2, 0.6] // right wrist raised out to the side
  const mirrored = mirrorFigure(figure(joints, { x: 0.1, y: 0.1, w: 0.3, h: 0.8 }))
  const cx = figureCenter(joints)![0]
  closePoint(mirrored.joints[7], [2 * cx - 0.2, 0.6]) // now the left wrist
  closePoint(mirrored.joints[2], [2 * cx - joints[5]![0], joints[5]![1]])
  assert.ok(mirrored.region)
  close(mirrored.region.x, 2 * cx - 0.4)
  const twice = mirrorFigure(mirrored)
  joints.forEach((joint, index) => closePoint(twice.joints[index], joint))
})

test('hidden joints stay hidden through transforms', () => {
  const joints: Joint[] = standingJoints(1); joints[3] = null
  for (const result of [translateFigure(figure(joints), 0.1, 0), scaleFigure(figure(joints), 1.2), rotateFigure(figure(joints), 10, 1), mirrorFigure(figure(joints))]) {
    assert.equal(result.joints.filter(joint => joint === null).length, 1)
  }
})

test('refit keeps pixel proportions when the aspect changes', () => {
  const start = figure(standingJoints(1216 / 832))
  const refit = refitFigure(start, { w: 1216, h: 832 }, { w: 832, h: 1216 })
  standingJoints(832 / 1216).forEach((joint, index) => closePoint(refit.joints[index], joint))
})

test('region drag handles clamp and keep a minimum size', () => {
  const region = { x: 0.2, y: 0.2, w: 0.4, h: 0.4 }
  assert.deepEqual(dragRegion(region, 'move', 0.9, -0.9), { x: 0.6, y: 0, w: 0.4, h: 0.4 })
  const se = dragRegion(region, 'se', 0.1, 0.1)
  close(se.w, 0.5); close(se.h, 0.5)
  const nw = dragRegion(region, 'nw', 0.9, 0.9)
  close(nw.w, 0.02); close(nw.h, 0.02)
})

test('restored joints sit near the neck at the figure scale', () => {
  const joints: Joint[] = standingJoints(1)
  const expected = joints[4]
  joints[4] = null
  closePoint(restoreJoint(joints, 4, 1), expected, 1e-9)
})

test('character features and action are kept apart and joined only for the server', () => {
  const preset = { positive: 'white hair, yellow eyes' }
  assert.equal(featurePrompt(preset), '1girl, white hair, yellow eyes')
  assert.equal(featurePrompt(null), '1girl')
  assert.equal(joinPrompt('1girl, white hair', 'full body, standing'), '1girl, white hair, full body, standing')
  assert.equal(joinPrompt('', 'sitting'), '1girl, sitting')
  assert.equal(joinPrompt(' 1girl, white hair, ', ''), '1girl, white hair')
  assert.equal(stripAction('1girl, white hair, full body, standing', 'full body, standing'), '1girl, white hair')
  assert.equal(stripAction('custom, waving, smile', 'waving'), 'custom, smile')
  assert.equal(stripAction('custom tags', ''), 'custom tags')
  // Server drafts store the joined prompt; loading splits the action back out.
  const draft = defaultDraft()
  draft.figures[0].prompt = '1girl, white hair'; draft.figures[0].action = 'full body, standing'
  const scene = toScene(draft)
  assert.equal(scene.figures[0].prompt, '1girl, white hair, full body, standing')
  const back = normalizeDraft({ ...scene, figures: scene.figures.map(figure => ({ ...figure, action: 'full body, standing' })) })
  assert.equal(back.figures[0].prompt, '1girl, white hair')
  assert.equal(back.figures[0].action, 'full body, standing')
})

test('scene weight and lookup fields share the joined figure budget, including the separator', () => {
  const figure = { prompt: 'x'.repeat(19_985), action: '(waving:1.1), ' }
  const limits = figurePromptLimits(figure)
  assert.equal(limits.action, 13)
  assert.equal(limits.prompt, 19_986)
  const prompt = 'x'.repeat(limits.prompt)
  const joined = joinPrompt(prompt, figure.action)
  assert.equal(joined.length, 20_000)
  assert.equal(stripAction(joined, figure.action), prompt)
  assert.equal(figurePromptLimits({ prompt: 'x'.repeat(20_000), action: '' }).action, 0)
  assert.equal(figurePromptLimits({ prompt: '', action: '' }).action, 2_000)
})

test('pose preset load maps characters by index and replaces canvas/figures', () => {
  const draft = defaultDraft()
  draft.figures[0].character_preset = 'heilong'
  draft.figures[0].lora_strength = 0.8
  draft.figures[0].prompt = featurePrompt({ positive: 'white hair' })
  draft.figures[0].extra_negative = 'hat'
  const pose = {
    aspect_w: 832, aspect_h: 1216, line_width: 0.0057, base_prompt: '2girls, park',
    figures: [
      { joints: standingJoints(832 / 1216, 0.3), region: null, action: 'waving' },
      { joints: standingJoints(832 / 1216, 0.7), region: { x: 0.5, y: 0, w: 0.5, h: 1 }, action: 'hands on hips' },
    ],
  }
  const loaded = applyPosePreset(draft, pose, [{ id: 'heilong', positive: 'white hair' }])
  assert.deepEqual(loaded.canvas, { w: 832, h: 1216, line_width: 0.0057 })
  assert.equal(loaded.base_prompt, '2girls, park')
  assert.equal(loaded.figures.length, 2)
  assert.equal(loaded.figures[0].id, draft.figures[0].id)
  assert.equal(loaded.figures[0].character_preset, 'heilong')
  assert.equal(loaded.figures[0].lora_strength, 0.8)
  assert.equal(loaded.figures[0].extra_negative, 'hat')
  assert.equal(loaded.figures[0].prompt, '1girl, white hair')
  assert.equal(loaded.figures[0].action, 'waving')
  assert.equal(loaded.figures[1].character_preset, null)
  assert.equal(loaded.figures[1].prompt, '1girl')
  assert.equal(loaded.figures[1].action, 'hands on hips')
  assert.deepEqual(loaded.figures[1].region, { x: 0.5, y: 0, w: 0.5, h: 1 })
  // An empty preset base prompt keeps the user's own.
  assert.equal(applyPosePreset({ ...draft, base_prompt: 'mine' }, { ...pose, base_prompt: ' ' }, []).base_prompt, 'mine')
})

test('canvas for aspect keeps valid sizes and approximates others', () => {
  assert.deepEqual(canvasForAspect(1536, 768), { w: 1536, h: 768 })
  const odd = canvasForAspect(16, 9)
  assert.equal(odd.w % 8, 0); assert.equal(odd.h % 8, 0)
  close(odd.w / odd.h, 16 / 9, 0.02)
})

test('scene serialization drops browser fields and normalization repairs input', () => {
  const draft: SceneDraft = defaultDraft()
  draft.figures[0].action = 'waving'
  draft.seeds = { mode: 'random', value: 42 }
  const scene = toScene(draft)
  assert.deepEqual(Object.keys(scene.figures[0]).sort(), ['character_preset', 'extra_negative', 'joints', 'lora_strength', 'mask', 'prompt', 'region'])
  assert.equal(scene.seeds.value, null)
  const repaired = normalizeDraft({ canvas: { w: 1000, h: 99999 }, figures: [{ joints: [[0.1, 0.2]] }, { joints: Array(18).fill([5, 'x']) }],
    repaint: { mode: 'weird', passes: [0, 2, 'x'] }, sampler: { steps: 1000 }, extra: true })
  assert.deepEqual(repaired.canvas, { w: 1000, h: 4096, line_width: null })
  assert.equal(repaired.figures[0].joints.length, 18)
  assert.ok(repaired.figures[1].joints.every(joint => joint === null))
  assert.equal(repaired.repaint.mode, 't4')
  assert.deepEqual(repaired.repaint.passes, [0.01, 1])
  assert.equal(repaired.sampler.steps, 150)
  assert.equal('extra' in repaired, false)
  // A frozen backend scene round-trips unchanged (apart from browser-only fields).
  assert.deepEqual(toScene(normalizeDraft(JSON.parse(JSON.stringify(scene)))), scene)
})

test('new figures go to the free side of the canvas', () => {
  assert.equal(freeSlot([]), 0.5)
  assert.equal(freeSlot([{ joints: standingJoints(1, 0.5) }]), 0.2)
  assert.equal(freeSlot([{ joints: standingJoints(1, 0.3) }]), 0.8)
})

test('linked joint drag carries the face with the nose and the head with the neck', () => {
  const base = standingJoints(1)
  const [nx, ny] = base[0] as Point
  const moved = dragJointPose(base, 0, [nx + 0.05, ny - 0.02], 'linked', 1)
  for (const index of [0, 14, 15, 16, 17]) closePoint(moved[index], [base[index]![0] + 0.05, base[index]![1] - 0.02])
  for (const index of [1, 2, 3, 4, 8]) closePoint(moved[index], base[index])
  const neck = dragJointPose(base, 1, [base[1]![0] + 0.03, base[1]![1]], 'linked', 1)
  for (const index of [0, 1, 14, 15, 16, 17]) close(neck[index]![0], base[index]![0] + 0.03)
  closePoint(neck[2], base[2])
  const single = dragJointPose(base, 0, [nx + 0.05, ny], 'single', 1)
  closePoint(single[14], base[14]); close(single[0]![0], nx + 0.05)
})

test('linked drag moves the forearm with the elbow and skips hidden joints', () => {
  const base: Joint[] = standingJoints(1); base[4] = null
  const moved = dragJointPose(base, 3, [base[3]![0] - 0.04, base[3]![1] + 0.01], 'linked', 1)
  assert.equal(moved[4], null)
  closePoint(moved[2], base[2])
  closePoint(moved[3], [base[3]![0] - 0.04, base[3]![1] + 0.01])
})

test('rotate drag swings a joint and its children around the parent keeping lengths', () => {
  const aspect = 1216 / 832
  const base = standingJoints(aspect)
  const length = (a: Joint, b: Joint) => Math.hypot((a![0] - b![0]) * aspect, a![1] - b![1])
  const shoulder = base[2]!, elbow = base[3]!
  const target: Point = [shoulder[0] - (elbow[1] - shoulder[1]) / aspect, shoulder[1]]  // arm straight out sideways
  const moved = dragJointPose(base, 3, target, 'rotate', aspect)
  closePoint(moved[2], base[2])
  close(length(moved[3], moved[2]), length(base[3], base[2]), 1e-9)
  close(length(moved[4], moved[3]), length(base[4], base[3]), 1e-9)
  close(moved[3]![1], shoulder[1], 1e-9)
  // The neck has no parent: rotate falls back to a linked move.
  const neck = dragJointPose(base, 1, [base[1]![0] + 0.02, base[1]![1]], 'rotate', aspect)
  close(neck[0]![0], base[0]![0] + 0.02)
})

test('preset feature tags: pose and framing words are split out, appearance is kept', () => {
  const text = 'white hair, very long hair, full body, standing, leg ribbon, arm strap, hair between eyes, single thighhigh, '
    + 'looking at viewer, (cowboy shot:1.2), hands on own hips, arms crossed, simple background, side braids, hand fan, from_side, on chair'
  const { features, actions } = splitActionTags(text)
  assert.equal(features, 'white hair, very long hair, leg ribbon, arm strap, hair between eyes, single thighhigh, side braids, hand fan')
  assert.deepEqual(actions, ['full body', 'standing', 'looking at viewer', '(cowboy shot:1.2)', 'hands on own hips', 'arms crossed',
    'simple background', 'from_side', 'on chair'])
  assert.deepEqual(splitActionTags('blonde hair, green eyes').actions, [])
})

test('T4 character LoRA ratio defaults to 0.35, keeps saved values and clamps', () => {
  assert.equal(defaultDraft().repaint.character_lora_scale, 0.35)
  const legacy = { ...defaultDraft(), repaint: { mode: 't4', scale: 1.5, passes: [0.4], steps: 20, regional_lora_scale: 0.5, upscale_method: 'lanczos' } }
  assert.equal(normalizeDraft(legacy).repaint.character_lora_scale, 0.35)
  assert.equal(normalizeDraft({ ...legacy, repaint: { ...legacy.repaint, character_lora_scale: 0 } }).repaint.character_lora_scale, 0)
  assert.equal(normalizeDraft({ ...legacy, repaint: { ...legacy.repaint, character_lora_scale: 3 } }).repaint.character_lora_scale, 1)
  assert.equal(toScene(defaultDraft()).repaint.character_lora_scale, 0.35)
})

test('withBase sizes the canvas to the image and splits figures left to right', () => {
  const draft = defaultDraft()
  draft.figures[0].character_preset = 'preset-a'
  const based = withBase(draft, { generation_id: '00000000-0000-4000-8000-0000000000aa', image_index: 1 }, 1216, 832, [{ x: 0.3 }, { x: 0.7 }])
  assert.deepEqual([based.canvas.w, based.canvas.h], [1216, 832])
  assert.equal(based.figures.length, 2)
  assert.deepEqual(based.figures.map(figure => figure.region), [{ x: 0, y: 0, w: 0.5, h: 1 }, { x: 0.5, y: 0, w: 0.5, h: 1 }])
  assert.equal(based.figures[0].character_preset, 'preset-a')
  assert.ok(based.figures.every(figure => figure.joints.every(joint => joint === null)))
  assert.equal(based.sampler.name, 'er_sde')
  assert.deepEqual(based.base, { generation_id: '00000000-0000-4000-8000-0000000000aa', image_index: 1, upload_id: null, denoise: 0.5, upscale: 1.5, upscale_denoise: 0.35, upscale_model: '4x-AnimeSharp.safetensors' })
  // Legacy SDXL draft still strips _ancestral and uses SDXL base defaults.
  const sdxlBased = withBase(defaultDraft('sdxl'), { generation_id: '00000000-0000-4000-8000-0000000000aa', image_index: 1 }, 1216, 832, [{ x: 0.3 }, { x: 0.7 }])
  assert.equal(sdxlBased.sampler.name, 'euler')
  assert.equal(sdxlBased.base?.denoise, 0.55)
  assert.equal(sdxlBased.base?.upscale_denoise, 0.5)
  const restored = normalizeDraft(JSON.parse(JSON.stringify(toScene(based))))
  assert.deepEqual(restored.base, based.base)
  assert.equal(normalizeDraft({ ...toScene(based), base: { generation_id: 'not-a-uuid' } }).base, null)
  const plain = normalizeDraft({ ...toScene(based), base: { ...based.base, upscale_model: '' } })
  assert.equal(plain.base?.upscale_model, '')
  const legacy = { ...based.base } as Record<string, unknown>
  delete legacy.upscale_model
  assert.equal(normalizeDraft({ ...toScene(based), base: legacy }).base?.upscale_model, '4x-AnimeSharp.safetensors')
  assert.equal(normalizeDraft({ ...toScene(based), base: { ...based.base, upscale_model: '../x.pth' } }).base?.upscale_model, '4x-AnimeSharp.safetensors')
})

test('face detail defaults off, turns on with a NovelAI base and survives normalization', () => {
  const draft = defaultDraft()
  assert.equal(draft.face_detail.enabled, false)
  const based = withBase(draft, { generation_id: '00000000-0000-4000-8000-0000000000aa', image_index: 0 }, 1216, 832, [{ x: 0.3 }, { x: 0.7 }])
  assert.equal(based.face_detail.enabled, true)
  const kept = withBase({ ...based, face_detail: { ...based.face_detail, enabled: false } },
    { generation_id: '00000000-0000-4000-8000-0000000000bb', image_index: 0 }, 1216, 832, [{ x: 0.5 }])
  assert.equal(kept.face_detail.enabled, false)
  assert.deepEqual(normalizeDraft({ face_detail: { enabled: true, denoise: 9, steps: 'x' } }).face_detail,
    { enabled: true, denoise: 1, steps: 20, threshold: 0.4 })
  assert.deepEqual(normalizeDraft({}).face_detail, { enabled: false, denoise: 0.42, steps: 20, threshold: 0.4 })
  assert.deepEqual(normalizeDraft({ sampler: { checkpoint: DEFAULT_CHECKPOINT } }).face_detail, { enabled: false, denoise: 0.4, steps: 20, threshold: 0.4 })
  assert.equal(toScene(based).face_detail.enabled, true)
})

test('hand detail defaults off and survives normalization', () => {
  assert.deepEqual(defaultDraft().hand_detail, { enabled: false, denoise: 0.4, steps: 20, threshold: 0.3 })
  assert.deepEqual(normalizeDraft({}).hand_detail, defaultDraft().hand_detail)
  assert.deepEqual(normalizeDraft({ hand_detail: { enabled: true, denoise: 0, steps: 500, threshold: 'x' } }).hand_detail,
    { enabled: true, denoise: 0.05, steps: 150, threshold: 0.3 })
  assert.equal(toScene({ ...defaultDraft(), hand_detail: { ...defaultHandDetail(), enabled: true } }).hand_detail.enabled, true)
})

test('structure lock defaults on, survives normalization and keeps thresholds ordered', () => {
  const draft = defaultDraft()
  assert.deepEqual(draft.structure, {
    enabled: true, passes: 'both', model: ANIMA_LLLITE_ANY, strength: 0.28, end: 0.45,
    upscale_strength: 0.45, upscale_end: 0.65, low: 0.17, high: 0.45,
  })
  assert.deepEqual(normalizeDraft({}).structure, draft.structure)
  const custom = normalizeDraft({ structure: { enabled: false, strength: 5, end: 0.3, low: 0.9, high: 0.5, model: '' } }).structure
  assert.deepEqual(custom, {
    enabled: false, passes: 'both', model: ANIMA_LLLITE_ANY, strength: 2, end: 0.3,
    upscale_strength: 0.45, upscale_end: 0.65, low: 0.9, high: 0.9,
  })
  // Legacy SDXL checkpoint still normalizes to SDXL Canny ControlNet defaults.
  const sdxl = normalizeDraft({ sampler: { checkpoint: DEFAULT_CHECKPOINT } }).structure
  assert.deepEqual(sdxl, { enabled: true, passes: 'both', model: 'noob_sdxl_controlnet_canny.fp16.safetensors', strength: 0.25, end: 0.6, low: 0.4, high: 0.8 })
  assert.deepEqual(normalizeDraft(JSON.parse(JSON.stringify(toScene({ ...draft, structure: { ...draft.structure, strength: 0.3 } })))).structure.strength, 0.3)
  assert.equal(normalizeDraft({ structure: { passes: 'upscale' } }).structure.passes, 'upscale')
  assert.equal(normalizeDraft({ structure: { passes: 'bogus' } }).structure.passes, 'both')
})

test('edge-centre region handles move one edge only', () => {
  const region = { x: 0.2, y: 0.2, w: 0.4, h: 0.4 }
  const near = (a: { x: number; y: number; w: number; h: number }, b: typeof a) =>
    (['x', 'y', 'w', 'h'] as const).forEach(key => assert.ok(Math.abs(a[key] - b[key]) < 1e-9, `${key}: ${a[key]} vs ${b[key]}`))
  near(dragRegion(region, 'e', 0.1, 0.3), { x: 0.2, y: 0.2, w: 0.5, h: 0.4 })
  near(dragRegion(region, 'w', -0.1, 0.3), { x: 0.1, y: 0.2, w: 0.5, h: 0.4 })
  near(dragRegion(region, 'n', 0.3, -0.1), { x: 0.2, y: 0.1, w: 0.4, h: 0.5 })
  near(dragRegion(region, 's', 0.3, 0.1), { x: 0.2, y: 0.2, w: 0.4, h: 0.5 })
})

test('conflict negatives default to auto and legacy cross_negatives=false stays off', () => {
  const draft = defaultDraft()
  assert.equal(draft.conflict_negatives, 'auto')
  assert.equal('cross_negatives' in toScene(draft), false)
  const legacy: Record<string, unknown> = { ...toScene(draft) }
  delete legacy.conflict_negatives
  assert.equal(normalizeDraft({ ...legacy, cross_negatives: false }).conflict_negatives, 'off')
  assert.equal(normalizeDraft({ ...legacy, cross_negatives: true }).conflict_negatives, 'auto')
  assert.equal(normalizeDraft(legacy).conflict_negatives, 'auto')
  assert.equal(normalizeDraft({ ...legacy, cross_negatives: false, conflict_negatives: 'auto' }).conflict_negatives, 'auto')
  assert.equal(normalizeDraft({ ...legacy, conflict_negatives: 'bogus' }).conflict_negatives, 'auto')
  const based = withBase({ ...draft, conflict_negatives: 'off' }, { generation_id: '00000000-0000-4000-8000-0000000000aa', image_index: 0 }, 1216, 832, [{ x: 0.3 }, { x: 0.7 }])
  assert.equal(based.conflict_negatives, 'off')
})

test('bases from an upload: withBase keeps figures, normalizeBase and image paths', () => {
  const upload = '00000000-0000-4000-8000-0000000000bb'
  const draft = { ...defaultDraft(), figures: [defaultDraft().figures[0], { ...defaultDraft().figures[0], id: 'f2', prompt: 'black hair' }] }
  const based = withBase(draft, { upload_id: upload }, 1256, 840)
  assert.deepEqual(based.base && [based.base.upload_id, based.base.generation_id, based.base.image_index], [upload, null, 0])
  assert.equal(based.figures.length, 2)
  assert.equal(based.figures[1].prompt, 'black hair')
  assert.equal(baseImagePath(based.base!), `/api/comfy/base-uploads/${upload}/image`)
  assert.equal(baseImagePath(based.base!, true), `/api/comfy/base-uploads/${upload}/thumbnail`)
  const restored = normalizeDraft(JSON.parse(JSON.stringify(toScene(based))))
  assert.deepEqual(restored.base, based.base)
  // A NovelAI base keeps its old shape; conflicting or missing ids -> no base.
  const nai = withBase(draft, { generation_id: '00000000-0000-4000-8000-0000000000aa', image_index: 2 }, 1216, 832, [])
  assert.equal(nai.base?.upload_id, null)
  assert.equal(baseImagePath(nai.base!), '/api/generation-results/00000000-0000-4000-8000-0000000000aa/images/2')
  assert.equal(normalizeDraft({ ...toScene(nai), base: { ...nai.base, upload_id: upload } }).base, null)
  assert.equal(normalizeDraft({ ...toScene(nai), base: { upload_id: 'x' } }).base, null)
  const legacy = normalizeDraft({ ...toScene(nai), base: { generation_id: '00000000-0000-4000-8000-0000000000aa', image_index: 1 } })
  assert.deepEqual(legacy.base && [legacy.base.upload_id, legacy.base.image_index], [null, 1])
})

test('Anima defaults, architecture switching, negative LoRA and repaint_mode round-trip', () => {
  assert.equal(isAnimaCheckpoint(ANIMA_CHECKPOINT), true)
  assert.equal(isAnimaCheckpoint(DEFAULT_CHECKPOINT), false)
  const anima = defaultDraft()
  assert.equal(anima.sampler.checkpoint, ANIMA_CHECKPOINT)
  assert.equal(anima.style.lora, ANIMA_STYLE_LORA)
  assert.deepEqual([anima.sampler.steps, anima.sampler.cfg, anima.sampler.name, anima.sampler.scheduler], [32, 4.5, 'er_sde', 'simple'])
  const withOpts: SceneDraft = {
    ...withBase(anima, { upload_id: '00000000-0000-4000-8000-0000000000ee' }, 1216, 832),
    style: { ...anima.style, negative_lora: 'gpt_style.safetensors', negative_strength: -1 },
  }
  withOpts.base!.repaint_mode = 'seq_inpaint'
  const roundTripped = normalizeDraft(JSON.parse(JSON.stringify(toScene(withOpts))))
  assert.equal(roundTripped.style.negative_lora, 'gpt_style.safetensors')
  assert.equal(roundTripped.style.negative_strength, -1)
  assert.equal(roundTripped.base?.repaint_mode, 'seq_inpaint')

  const sdxl = switchArchitecture(withOpts, 'sdxl')
  assert.equal(sdxl.sampler.checkpoint, DEFAULT_CHECKPOINT)
  assert.equal(sdxl.style.lora, DEFAULT_STYLE_LORA)
  assert.equal(sdxl.style.negative_lora, undefined)
  assert.equal(sdxl.sampler.name, 'euler')
  assert.equal(sdxl.base?.denoise, 0.55)
  assert.equal(sdxl.base?.upscale_denoise, 0.5)
  assert.equal(sdxl.base?.repaint_mode, undefined)
  assert.equal(sdxl.structure.model, 'noob_sdxl_controlnet_canny.fp16.safetensors')

  const backToAnima = switchArchitecture(sdxl, 'anima')
  assert.equal(backToAnima.sampler.checkpoint, ANIMA_CHECKPOINT)
  assert.equal(backToAnima.style.lora, ANIMA_STYLE_LORA)
  assert.equal(backToAnima.base?.denoise, 0.5)
  assert.equal(backToAnima.base?.upscale_denoise, 0.35)
  assert.equal(backToAnima.base?.repaint_mode, 'regional')
  assert.equal(backToAnima.structure.model, ANIMA_LLLITE_ANY)
})

test('loraSiblingVariants discovers full / combobody / nostyleleak siblings and round-trips figure overrides', () => {
  const loras = [
    { file_name: 'hj_anima.safetensors', sha256: '1', arch: 'anima' },
    { file_name: 'hj_anima_combobody.safetensors', sha256: '2', arch: 'anima' },
    { file_name: 'hj_anima_nostyleleak.safetensors', sha256: '3', arch: 'anima' },
    { file_name: 'other_sdxl.safetensors', sha256: '4', arch: 'sdxl' },
  ]
  const opts = loraSiblingVariants('hj_anima_combobody.safetensors', loras)
  assert.deepEqual(opts.map(o => [o.kind, o.fileName]), [
    ['full', 'hj_anima.safetensors'],
    ['combobody', 'hj_anima_combobody.safetensors'],
    ['nostyleleak', 'hj_anima_nostyleleak.safetensors'],
  ])
  assert.equal(loraVariantKind('hj_anima_combobody.safetensors'), 'combobody')
  const draft = defaultDraft('anima')
  draft.figures[0].lora_name = 'hj_anima_combobody.safetensors'
  draft.figures[0].negative_lora = ''
  const scene = toScene(draft)
  assert.equal(scene.figures[0].lora_name, 'hj_anima_combobody.safetensors')
  assert.equal(scene.figures[0].negative_lora, '')
  const restored = normalizeDraft(scene)
  assert.equal(restored.figures[0].lora_name, 'hj_anima_combobody.safetensors')
  assert.equal(restored.figures[0].negative_lora, '')
})
