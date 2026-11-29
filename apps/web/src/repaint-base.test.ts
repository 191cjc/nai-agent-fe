import { test } from 'node:test'
import assert from 'node:assert/strict'
import { matchPresets, novelaiToSd, repaintSource, tagNames } from './repaint-base.ts'
import { midpointRegions, defaultDraft, withBase } from './scene-geometry.ts'
import type { GenerationView } from './api'

const SILING = { id: 'sl', trigger: 'aoqisiling', positive: 'white hair, red hair, streaked hair, red eyes, gold circlet, white armor' }
const MIRIKE = { id: 'mrk', trigger: 'aoqimiruike', positive: 'elf, long pointy ears, silver hair, blue eyes, blue rose, white dress' }

test('novelaiToSd converts NovelAI weights and drops negative ones', () => {
  assert.equal(novelaiToSd('1girl, 1.4::parted bangs::, {blue eyes}, [smile], 2::red hair, long hair::, -1::hat::'),
    '1girl, (parted bangs:1.4), (blue eyes:1.05), (smile:0.95), (red hair:2), (long hair:2)')
  assert.deepEqual(tagNames('(Parted_Bangs:1.4), 1.2::blue eyes::, {x}'), ['parted bangs', 'blue eyes', 'x'])
})

test('matchPresets picks each preset once by feature overlap', () => {
  const prompts = ['1girl, elf, long pointy ears, silver hair, blue eyes, all fours',
    '1girl, white hair, red eyes, white armor, gold circlet', '1girl, black hair']
  assert.deepEqual(matchPresets(prompts, [SILING, MIRIKE]), ['mrk', 'sl', null])
  assert.deepEqual(matchPresets(['aoqisiling, smile'], [SILING]), ['sl'])
})

test('repaintSource sorts characters by x and keeps the scene prompt', () => {
  const job = { id: 'g', parameters: {
    positive_prompt: '2girls, all fours, 1.2::from above::', style_prompt: 'painterly', negative_prompt: '', model: 'nai-diffusion-5-full',
    width: 1216, height: 832, steps: 28, cfg_scale: 5, sampler: 'k_euler', seed: 1, sample_count: 1, quality: true,
    character_prompts: [{ prompt: '1girl, elf, long pointy ears, silver hair, blue eyes', x: 0.7, y: 0.5 },
      { prompt: '1girl, white hair, red eyes, white armor, gold circlet', x: 0.3, y: 0.5 }],
  } } as unknown as GenerationView
  const source = repaintSource(job, [SILING, MIRIKE])
  assert.equal(source.basePrompt, '2girls, all fours, (from above:1.2)')
  assert.deepEqual(source.characters.map(item => [item.x, item.preset]), [[0.3, 'sl'], [0.7, 'mrk']])
  const draft = withBase(defaultDraft(), { generation_id: '00000000-0000-4000-8000-0000000000aa', image_index: 0 }, 1216, 832,
    source.characters, source.basePrompt)
  assert.equal(draft.base_prompt, '2girls, all fours, (from above:1.2)')
  assert.deepEqual(draft.figures.map(figure => [figure.character_preset, figure.region]),
    [['sl', { x: 0, y: 0, w: 0.5, h: 1 }], ['mrk', { x: 0.5, y: 0, w: 0.5, h: 1 }]])
  assert.match(draft.figures[1].prompt, /long pointy ears/)
})

test('midpointRegions splits between neighbouring centres without overlap', () => {
  assert.deepEqual(midpointRegions([0.2, 0.4, 0.8]), [{ x: 0, y: 0, w: 0.3, h: 1 }, { x: 0.3, y: 0, w: 0.3, h: 1 }, { x: 0.6, y: 0, w: 0.4, h: 1 }])
})
