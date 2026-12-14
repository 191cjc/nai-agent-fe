import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  applySampleToComfyDraft,
  applySampleToStudioDraft,
  buildComfySceneVariant,
  buildStudioRandomItem,
  convertPromptForComfy,
  convertTagForComfy,
  defaultComfyWeightPolicy,
  mergeComfyRunVariantScene,
  shapeCanvasForTier,
} from './recipe-adapter.ts'
import { emptyCharacterSections, emptySharedSections } from './prompt-sections.ts'
import { ANIMA_CHECKPOINT, defaultDraft } from './scene-geometry.ts'
import type { Recipe, SampleItem } from './recipe.ts'

const RECIPE: Recipe = {
  version: 1,
  draw_order: ['subject', 'hair-color', 'framing', 'outfit', 'bottom', 'expression', 'pose', 'scene'],
  partitions: [
    { id: 'subject', label: '主体', group: 'identity', options: [{ id: 'a', tags: '1girl, solo', weight: 1 }] },
    { id: 'hair-color', label: '发色', group: 'identity', options: [{ id: 'b', tags: '3::black hair::', weight: 1 }] },
    { id: 'framing', label: '景别', group: 'pose', options: [{ id: 'f', tags: 'full body', weight: 1, size: 'portrait' }] },
    { id: 'outfit', label: '上装', group: 'outfit', options: [{ id: 'o', tags: 'white blouse', weight: 1 }] },
    { id: 'bottom', label: '下装', group: 'outfit', options: [{ id: 'bt', tags: 'blue skirt', weight: 1 }] },
    { id: 'expression', label: '表情', group: 'pose', options: [{ id: 'e', tags: 'smile', weight: 1 }] },
    { id: 'pose', label: '动作', group: 'pose', options: [{ id: 'p', tags: 'standing', weight: 1 }] },
    { id: 'scene', label: '背景', group: 'scene', options: [{ id: 's', tags: 'park, sunset', weight: 1 }] },
  ],
}

const SAMPLE: SampleItem = {
  id: 'r42-0001',
  prompt: '1girl, solo, 3::black hair::, full body, white blouse, blue skirt, smile, standing, park, sunset',
  shape: 'portrait',
  draws: [
    { partition: 'framing', option: 'f', label: '全身' },
    { partition: 'outfit', option: 'o', label: '白衬衫' },
    { partition: 'scene', option: 's', label: '公园' },
  ],
  style_edits: { add: ['2::gentle smile::'], remove: ['old_tag'] },
  negative_edits: { add: ['bad hands'], remove: [] },
  segments: {
    subject: ['1girl', 'solo'],
    'hair-color': ['3::black hair::'],
    framing: ['full body'],
    outfit: ['white blouse'],
    bottom: ['blue skirt'],
    expression: ['smile'],
    pose: ['standing'],
    scene: ['park', 'sunset'],
  },
}

test('ComfyUI weight conversion matches backend policy and protects parentheses', () => {
  assert.equal(defaultComfyWeightPolicy(ANIMA_CHECKPOINT), 'strip')
  assert.equal(defaultComfyWeightPolicy('noobai_vpred.safetensors'), 'soft_sd')

  assert.equal(convertTagForComfy('6::blunt bangs::', 'strip'), 'blunt bangs')
  assert.equal(convertTagForComfy('-2::hat::', 'strip'), '')
  assert.equal(convertTagForComfy('6::blunt bangs::', 'soft_sd'), '(blunt bangs:1.3)')
  assert.equal(convertTagForComfy('2::watercolor (medium)::', 'soft_sd'), '(watercolor \\(medium\\):1.2)')
  assert.equal(convertTagForComfy('0.5::shadow::', 'soft_sd'), '(shadow:0.88)')
  assert.equal(convertTagForComfy('watercolor (medium)', 'soft_sd'), 'watercolor (medium)')
  assert.equal(convertPromptForComfy('1girl, 3::face focus::, -1::hat::, smile', 'soft_sd'), '1girl, (face focus:1.28), smile')
})

test('shapeCanvasForTier switches orientation within current resolution tier', () => {
  assert.deepEqual(shapeCanvasForTier(1024, 1024, 'portrait'), [832, 1216])
  assert.deepEqual(shapeCanvasForTier(1024, 1024, 'landscape'), [1216, 832])
  assert.deepEqual(shapeCanvasForTier(512, 768, 'square'), [640, 640])
  assert.deepEqual(shapeCanvasForTier(1536, 1024, 'portrait'), [1024, 1536])
})

test('Studio adapter keeps fixed character identity and maps segments into structured sections', () => {
  const charSections = emptyCharacterSections()
  charSections.character.text = 'silver hair, red eyes, elf ears'
  const draft = {
    shared_sections: emptySharedSections(),
    character_prompts: [{ id: 'c1', sections: charSections, x: 0.5, y: 0.5, enabled: true }],
    style_prompt: 'watercolor, old_tag',
    negative_prompt: 'lowres',
    width: '1024',
    height: '1024',
  }
  const patched = applySampleToStudioDraft(SAMPLE, RECIPE, draft, {
    keepIdentity: true,
    structuredSections: true,
    applyStyleEdits: true,
    applyNegativeEdits: true,
    autoShape: true,
    targetCharacterIndex: 0,
  })
  assert.equal(patched.character_prompts[0].sections.character.text, 'silver hair, red eyes, elf ears')
  assert.equal(patched.character_prompts[0].sections.upper_clothing.text, 'white blouse')
  assert.equal(patched.character_prompts[0].sections.lower_clothing.text, 'blue skirt')
  assert.equal(patched.character_prompts[0].sections.action.text, 'standing')
  assert.equal(patched.character_prompts[0].sections.tags.text, 'smile')
  assert.equal(patched.shared_sections.scene.text, 'full body, park, sunset')
  assert.equal(patched.style_prompt, 'watercolor, 2::gentle smile::')
  assert.equal(patched.negative_prompt, 'lowres, bad hands')
  assert.equal(patched.width, '832')
  assert.equal(patched.height, '1216')

  const item = buildStudioRandomItem(SAMPLE, RECIPE, draft, {
    keepIdentity: true,
    structuredSections: true,
    applyStyleEdits: true,
    applyNegativeEdits: true,
    autoShape: true,
    targetCharacterIndex: 0,
  }, { id: 'rec-1', name: '测试' })
  assert.equal(item.prompt, 'full body, park, sunset')
  assert.equal(item.characters?.[0].prompt, 'silver hair, red eyes, elf ears, white blouse, blue skirt, standing, smile')
  assert.equal(item.width, 832)
  assert.equal(item.height, 1216)
})

test('ComfyUI adapter protects character LoRA traits, strips Anima weights and builds variants', () => {
  const draft = defaultDraft()
  draft.sampler.checkpoint = ANIMA_CHECKPOINT
  draft.quality = 'masterpiece, old_tag'
  draft.negative = 'worst quality'
  draft.figures[0].prompt = 'silver hair, red eyes, wings'
  draft.figures[0].action = 'old pose'

  const next = applySampleToComfyDraft(SAMPLE, RECIPE, draft, {
    keepIdentity: true,
    weightPolicy: 'strip',
    includeStyleAdd: true,
    applyNegativeEdits: true,
    autoShape: true,
    targetFigureIndex: 0,
  })
  assert.equal(next.figures[0].prompt, 'silver hair, red eyes, wings')
  assert.equal(next.figures[0].action, 'full body, white blouse, blue skirt, smile, standing, gentle smile')
  assert.equal(next.base_prompt, 'park, sunset')
  assert.equal(next.quality, 'masterpiece')
  assert.equal(next.negative, 'worst quality, bad hands')
  assert.deepEqual([next.canvas.w, next.canvas.h], [832, 1216])

  const variant = buildComfySceneVariant(SAMPLE, RECIPE, draft, {
    keepIdentity: true,
    weightPolicy: 'strip',
    includeStyleAdd: true,
    applyNegativeEdits: true,
    autoShape: true,
    targetFigureIndex: 0,
  }, { id: 'rec-1', name: '测试' })
  assert.equal(variant.base_prompt, 'park, sunset')
  assert.equal(variant.figure_prompts?.[0], 'silver hair, red eyes, wings, full body, white blouse, blue skirt, smile, standing, gentle smile')
  assert.deepEqual(variant.canvas, { w: 832, h: 1216, line_width: null })

  const merged = mergeComfyRunVariantScene(
    { base_prompt: 'old', negative: 'low', figures: [{ prompt: 'old fig' }], canvas: { w: 1024, h: 1024 } },
    variant as unknown as Record<string, unknown>,
  )
  assert.equal(merged.base_prompt, 'park, sunset')
  assert.equal((merged.figures as { prompt: string }[])[0].prompt, variant.figure_prompts?.[0])
  assert.deepEqual(merged.canvas, { w: 832, h: 1216, line_width: null })
})
