/// <reference types="node" />
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  DEFAULT_REFINE_DENOISE, baseImagePath, defaultDraft, newFigure, normalizeDraft, toScene, withComfyBase, type SceneDraft,
} from './scene-geometry.ts'

const IMAGE = { id: '00000000-0000-4000-8000-0000000000cc', width: 1824, height: 1248 }
const RUN = '00000000-0000-4000-8000-0000000000dd'

function duo(): SceneDraft {
  const draft = defaultDraft()
  const left = { ...newFigure(1216 / 832, 0.3), character_preset: 'p1', lora_strength: 0.8, prompt: '1girl, black hair' }
  const right = { ...newFigure(1216 / 832, 0.7), region: { x: 0.5, y: 0.1, w: 0.5, h: 0.8 }, prompt: '1girl, white hair' }
  return { ...draft, figures: [left, right], sampler: { ...draft.sampler, name: 'euler_ancestral' } }
}

test('refining a gallery image keeps the figures and boxes them for an inpaint', () => {
  const refined = withComfyBase(duo(), IMAGE, RUN)
  assert.deepEqual(refined.canvas.w, 1824)
  assert.deepEqual(refined.canvas.h, 1248)
  assert.deepEqual(refined.base, {
    generation_id: null, image_index: 0, upload_id: null, comfy_image_id: IMAGE.id, source_run_id: RUN, denoise: DEFAULT_REFINE_DENOISE,
    upscale: 1, upscale_denoise: 0.35, upscale_model: '4x-AnimeSharp.safetensors', inpaint: true, feather: 0.03,
  })
  // Every figure gets an explicit box: the skeleton box, or the box it already had.
  assert.ok(refined.figures[0].region && refined.figures[0].region.w > 0)
  assert.deepEqual(refined.figures[1].region, { x: 0.5, y: 0.1, w: 0.5, h: 0.8 })
  assert.equal(refined.figures[0].lora_strength, 0.8)
  assert.equal(refined.figures[0].character_preset, 'p1')
  assert.equal(refined.sampler.name, 'euler')
  assert.equal(baseImagePath(refined.base!), `/api/comfy/images/${IMAGE.id}`)
  assert.equal(baseImagePath(refined.base!, true), `/api/comfy/images/${IMAGE.id}/thumbnail`)
})

test('kept figures round-trip through the API scene and draft normalisation', () => {
  const refined = withComfyBase(duo(), IMAGE, RUN)
  refined.figures[0] = { ...refined.figures[0], repaint: false }
  const scene = toScene(refined)
  assert.equal(scene.figures[0].repaint, false)
  assert.equal('repaint' in scene.figures[1], false) // absent = repaint
  const back = normalizeDraft(scene)
  assert.equal(back.figures[0].repaint, false)
  assert.equal(back.figures[1].repaint, undefined)
  assert.deepEqual(back.base, refined.base)
})

test('a base needs exactly one valid source', () => {
  const nai = normalizeDraft({ base: { generation_id: RUN.toUpperCase() } }).base
  assert.equal(nai?.generation_id, RUN)
  assert.equal(nai?.inpaint, undefined)
  assert.equal(baseImagePath(nai!), `/api/generation-results/${RUN}/images/0`)
  assert.equal(normalizeDraft({ base: { generation_id: RUN, comfy_image_id: IMAGE.id } }).base, null)
  assert.equal(normalizeDraft({ base: { upload_id: RUN, comfy_image_id: IMAGE.id } }).base, null)
  assert.equal(normalizeDraft({ base: { comfy_image_id: 'not-a-uuid' } }).base, null)
  assert.equal(normalizeDraft({ base: {} }).base, null)
})
