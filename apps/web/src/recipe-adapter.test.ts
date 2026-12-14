import assert from 'node:assert/strict'
import test from 'node:test'
import { emptyCharacterSections, emptySharedSections } from './prompt-sections.ts'
import {
  applySampleToComfyDraft,
  applySampleToStudioDraft,
  buildComfySceneVariant,
  convertPromptForComfy,
  convertTagForComfy,
  defaultComfyWeightPolicy,
  mergeComfyRunVariantScene,
  shapeCanvasForTier,
} from './recipe-adapter.ts'
import type { Recipe, SampleItem } from './recipe.ts'
import { defaultDraft } from './scene-geometry.ts'

const SAMPLE_RECIPE: Recipe = {
  version: 1,
  draw_order: ['subject', 'framing', 'outfit', 'pose', 'expression', 'scene'],
  partitions: [
    { id: 'subject', label: '主体', options: [{ id: 'g', tags: '1girl, silver hair', weight: 1 }] },
    { id: 'framing', label: '景别', options: [{ id: 'f', tags: 'cowboy shot, from below', weight: 1, size: 'portrait' }] },
    { id: 'outfit', label: '服装', options: [{ id: 'o', tags: '1.2::school uniform::, white shirt', weight: 1 }] },
    { id: 'pose', label: '动作', options: [{ id: 'p', tags: 'standing, hands on hips', weight: 1 }] },
    { id: 'expression', label: '表情', options: [{ id: 'e', tags: 'smile, looking at viewer', weight: 1 }] },
    { id: 'scene', label: '场景', options: [{ id: 's', tags: 'classroom, sunset', weight: 1 }] },
  ],
  rules: [],
}

const SAMPLE_ITEM: SampleItem = {
  id: 'r1-0001',
  prompt: '1girl, silver hair, cowboy shot, from below, 1.2::school uniform::, white shirt, standing, hands on hips, smile, looking at viewer, classroom, sunset',
  shape: 'portrait',
  draws: [],
  style_edits: { add: ['1.15::cinematic lighting::'], remove: [] },
  negative_edits: { add: ['blurry'], remove: [] },
  segments: {
    subject: ['1girl', 'silver hair'],
    framing: ['cowboy shot', 'from below'],
    outfit: ['1.2::school uniform::', 'white shirt'],
    pose: ['standing', 'hands on hips'],
    expression: ['smile', 'looking at viewer'],
    scene: ['classroom', 'sunset'],
  },
}

test('convertTagForComfy handles strip, soft_sd, preserve and checkpoint defaults', () => {
  assert.equal(defaultComfyWeightPolicy('anima_v1.safetensors'), 'strip')
  assert.equal(defaultComfyWeightPolicy('illustriousXL_v2.safetensors'), 'soft_sd')

  assert.equal(convertTagForComfy('1.4::red dress::', 'strip'), 'red dress')
  assert.equal(convertTagForComfy('-0.8::watermark::', 'strip'), '')
  assert.equal(convertTagForComfy('{{blue eyes}}', 'strip'), 'blue eyes')

  assert.equal(convertTagForComfy('1.4::red (dress)::', 'soft_sd'), '(red \\(dress\\):1.13)')
  assert.equal(convertTagForComfy('2.5::dramatic::', 'soft_sd'), '(dramatic:1.25)')
  assert.equal(convertTagForComfy('4.0::dramatic::', 'soft_sd'), '(dramatic:1.3)')
  assert.equal(convertTagForComfy('1.4::red dress::', 'preserve'), '1.4::red dress::')
  assert.equal(convertPromptForComfy('1.2::smile::, -1::bad::, classroom', 'strip'), 'smile, classroom')
})

test('shapeCanvasForTier keeps the current resolution tier', () => {
  assert.deepEqual(shapeCanvasForTier(1024, 1024, 'portrait'), [832, 1216])
  assert.deepEqual(shapeCanvasForTier(1024, 1024, 'landscape'), [1216, 832])
  assert.deepEqual(shapeCanvasForTier(1536, 1024, 'portrait'), [1024, 1536])
})

test('applySampleToStudioDraft selectively updates only checked semantic groups', () => {
  const charSections = emptyCharacterSections()
  charSections.character = { text: '1girl, pink hair, golden eyes', enabled: true }
  charSections.upper_clothing = { text: 'existing armor', enabled: true }
  charSections.action = { text: 'existing sword stance', enabled: true }
  charSections.tags = { text: 'serious', enabled: true }
  const shared = emptySharedSections()
  shared.scene = { text: 'ancient temple', enabled: true }
  shared.other = { text: 'dutch angle', enabled: true }

  // Select ONLY outfit + expression: identity, camera, pose, scene and canvas size stay untouched!
  const patch = applySampleToStudioDraft(
    SAMPLE_ITEM,
    SAMPLE_RECIPE,
    {
      shared_sections: shared,
      character_prompts: [{ id: 'c1', sections: charSections, x: 0.5, y: 0.5, enabled: true }],
      style_prompt: 'masterpiece',
      negative_prompt: 'lowres',
      width: '1024',
      height: '1024',
    },
    {
      includeGroups: ['outfit', 'expression'],
      structuredSections: true,
      applyStyleEdits: true,
      applyNegativeEdits: true,
      autoShape: true,
      targetCharacterIndex: 0,
    },
  )

  assert.equal(patch.character_prompts[0].sections.character.text, '1girl, pink hair, golden eyes')
  assert.equal(patch.character_prompts[0].sections.upper_clothing.text, '1.2::school uniform::, white shirt')
  assert.equal(patch.character_prompts[0].sections.action.text, 'existing sword stance')
  assert.equal(patch.character_prompts[0].sections.tags.text, 'smile, looking at viewer')
  assert.equal(patch.shared_sections.scene.text, 'ancient temple')
  assert.equal(patch.shared_sections.other.text, 'dutch angle')
  assert.equal(patch.width, '1024')
  assert.equal(patch.height, '1024')
})

test('ComfyUI adapter supports partial consecutive rolls without erasing unselected groups or identity', () => {
  const draft = defaultDraft()
  draft.sampler.checkpoint = 'anima_v1.safetensors'
  draft.base_prompt = 'old forest'
  draft.figures[0].prompt = '1girl, custom lora trigger, twin tails'
  draft.figures[0].action = 'custom kimono'

  // Roll 1: camera + outfit + pose + expression + scene (skip identity)
  const roll1 = applySampleToComfyDraft(SAMPLE_ITEM, SAMPLE_RECIPE, draft, {
    includeGroups: ['camera', 'outfit', 'pose', 'expression', 'scene'],
    weightPolicy: 'strip',
    includeStyleAdd: false,
    applyNegativeEdits: true,
    autoShape: true,
    targetFigureIndex: 0,
  })
  assert.equal(roll1.draft.figures[0].prompt, '1girl, custom lora trigger, twin tails')
  assert.match(roll1.draft.base_prompt, /cowboy shot/)
  assert.match(roll1.draft.base_prompt, /classroom/)
  assert.match(roll1.draft.figures[0].action, /school uniform/)
  assert.match(roll1.draft.figures[0].action, /standing/)
  assert.match(roll1.draft.figures[0].action, /smile/)
  assert.equal(roll1.draft.canvas.w, 832)
  assert.equal(roll1.draft.canvas.h, 1216)

  // Roll 2: keep outfit & scene, reroll ONLY pose + camera!
  const item2: SampleItem = {
    ...SAMPLE_ITEM,
    id: 'r1-0002',
    shape: 'landscape',
    segments: {
      framing: ['full body', 'from above'],
      pose: ['sitting', 'peace sign'],
    },
  }
  const roll2 = applySampleToComfyDraft(item2, SAMPLE_RECIPE, roll1.draft, {
    includeGroups: ['camera', 'pose'],
    weightPolicy: 'strip',
    includeStyleAdd: false,
    applyNegativeEdits: false,
    autoShape: true,
    targetFigureIndex: 0,
    previousRolledByGroup: roll1.rolledByGroup,
  })
  // Identity untouched
  assert.equal(roll2.draft.figures[0].prompt, '1girl, custom lora trigger, twin tails')
  // Scene kept, old camera replaced with new camera
  assert.match(roll2.draft.base_prompt, /classroom/)
  assert.doesNotMatch(roll2.draft.base_prompt, /cowboy shot/)
  assert.match(roll2.draft.base_prompt, /full body/)
  // Outfit & expression kept, old pose replaced with new pose
  assert.match(roll2.draft.figures[0].action, /school uniform/)
  assert.match(roll2.draft.figures[0].action, /smile/)
  assert.doesNotMatch(roll2.draft.figures[0].action, /standing/)
  assert.match(roll2.draft.figures[0].action, /sitting/)
  assert.equal(roll2.draft.canvas.w, 1216)

  // Batch variant with ONLY outfit selected preserves base_prompt, identity, and manual action!
  const batchBase = defaultDraft()
  batchBase.sampler.checkpoint = 'anima_v1.safetensors'
  batchBase.base_prompt = 'fixed rooftop'
  batchBase.figures[0].prompt = '1girl, lora_char'
  batchBase.figures[0].action = 'fixed sitting pose'
  const variant = buildComfySceneVariant(
    SAMPLE_ITEM,
    SAMPLE_RECIPE,
    batchBase,
    {
      includeGroups: ['outfit'],
      weightPolicy: 'strip',
      includeStyleAdd: false,
      applyNegativeEdits: false,
      autoShape: true,
      targetFigureIndex: 0,
    },
    { id: 'rec-1', name: 'Outfit Roll' },
  )
  assert.equal(variant.base_prompt, 'fixed rooftop')
  assert.equal(variant.canvas, undefined)
  assert.equal(variant.figure_prompts?.[0], '1girl, lora_char, fixed sitting pose, school uniform, white shirt')

  const merged = mergeComfyRunVariantScene(
    { base_prompt: 'old', figures: [{ prompt: 'a' }] },
    { base_prompt: 'fixed rooftop', figure_prompts: ['1girl, lora_char, school uniform'] },
  )
  assert.equal(merged.base_prompt, 'fixed rooftop')
  assert.equal((merged.figures as { prompt: string }[])[0].prompt, '1girl, lora_char, school uniform')
})
