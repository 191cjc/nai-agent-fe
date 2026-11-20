/// <reference types="node" />
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  JOINTS, LIMBS, applyPosePreset, autoRegion, canvasForAspect, composePrompt, defaultDraft, freeSlot, dragRegion, figureCenter,
  limbColor, limbPolygon, lineWidthPx, mirrorFigure, normalizeDraft, promptWithAction, pyRound, refitFigure, restoreJoint,
  rotateFigure, scaleFigure, standingJoints, toScene, translateFigure, type Joint, type Point, type Region, type SceneDraft,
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

test('prompts compose from preset features and swap pose actions', () => {
  const preset = { positive: 'white hair, yellow eyes' }
  assert.equal(composePrompt(preset, 'waving'), '1girl, white hair, yellow eyes, waving')
  assert.equal(composePrompt(null, ''), '1girl')
  assert.equal(promptWithAction('', preset, '', 'sitting'), '1girl, white hair, yellow eyes, sitting')
  assert.equal(promptWithAction('1girl, white hair, yellow eyes, waving', preset, 'waving', 'hugging'), '1girl, white hair, yellow eyes, hugging')
  assert.equal(promptWithAction('custom, waving, smile', preset, 'waving', 'hugging'), 'custom, hugging, smile')
  assert.equal(promptWithAction('custom tags', preset, '', 'hugging'), 'custom tags, hugging')
  assert.equal(promptWithAction('custom, waving', preset, 'waving', ''), 'custom')
})

test('pose preset load maps characters by index and replaces canvas/figures', () => {
  const draft = defaultDraft()
  draft.figures[0].character_preset = 'heilong'
  draft.figures[0].lora_strength = 0.8
  draft.figures[0].prompt = composePrompt({ positive: 'white hair' }, '')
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
  assert.equal(loaded.figures[0].prompt, '1girl, white hair, waving')
  assert.equal(loaded.figures[1].character_preset, null)
  assert.equal(loaded.figures[1].prompt, '1girl, hands on hips')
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
  assert.deepEqual(Object.keys(scene.figures[0]).sort(), ['character_preset', 'extra_negative', 'joints', 'lora_strength', 'prompt', 'region'])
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
