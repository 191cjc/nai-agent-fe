import { test } from 'node:test'
import assert from 'node:assert/strict'
import { applyCaptionTagEdit, imageTagEdit } from './caption-tag-edits.ts'

const LEAD = ['aoqistyle', 'masterpiece', 'best quality']

test('no edit keeps the lead and content order and collapses duplicates', () => {
  assert.deepEqual(applyCaptionTagEdit(LEAD, ['1girl', 'smile', 'masterpiece', 'smile']),
    ['aoqistyle', 'masterpiece', 'best quality', '1girl', 'smile'])
  assert.deepEqual(applyCaptionTagEdit(LEAD, ['1girl'], null), ['aoqistyle', 'masterpiece', 'best quality', '1girl'])
})

test('removes exact matches only and appends new tags once', () => {
  assert.deepEqual(applyCaptionTagEdit(LEAD, ['1girl', 'smile', 'smiling', 'Smile', 'hat'],
    { add: ['hat', 'red ribbon', ' red ribbon ', ''], remove: ['smile', 'sky'] }),
  ['aoqistyle', 'masterpiece', 'best quality', '1girl', 'smiling', 'Smile', 'hat', 'red ribbon'])
})

test('trigger, shared prefix and style lead cannot be removed', () => {
  assert.deepEqual(applyCaptionTagEdit(LEAD, ['1girl', 'masterpiece'],
    { add: [], remove: ['aoqistyle', 'masterpiece', '1girl'] }),
  ['aoqistyle', 'masterpiece', 'best quality'])
})

test('an added tag that is also removed by a group tag edit is still appended', () => {
  // The server keeps add/remove disjoint; a later add wins. Applying both is order-safe.
  assert.deepEqual(applyCaptionTagEdit([], ['a', 'b'], { add: ['c'], remove: ['b'] }), ['a', 'c'])
})

test('imageTagEdit reads the original index and ignores empty edits', () => {
  const job = { caption_tag_edits: { 1: { add: ['hat'], remove: [] }, 2: { add: [], remove: [] } } }
  assert.deepEqual(imageTagEdit(job, 1), { add: ['hat'], remove: [] })
  assert.equal(imageTagEdit(job, 0), null)
  assert.equal(imageTagEdit(job, 2), null)
  assert.equal(imageTagEdit({}, 1), null)
})

test('datasetCaption applies one image edit after the group caption and keeps the lead', async () => {
  const { datasetCaption } = await import('./dataset-caption.ts')
  const parameters = {
    positive_prompt: '', style_prompt: 'watercolor', negative_prompt: '', character_prompts: [],
    model: 'nai-diffusion-4-5-full', width: 832, height: 1216, steps: 28, cfg_scale: 5, sampler: 'k_euler',
    seed: 1, sample_count: 2, quality: true,
    experiment: { kind: 'dataset', id: 'e', ordinal: '1', total: '1', item: { id: 'a-1', prompt: '1girl, smile, hat' } },
  } as unknown as Parameters<typeof datasetCaption>[0]
  assert.equal(datasetCaption(parameters, 'aoqistyle', 'masterpiece'), 'aoqistyle, masterpiece, 1girl, smile, hat')
  assert.equal(datasetCaption(parameters, 'aoqistyle', 'masterpiece', true, null,
    { add: ['red ribbon', 'hat'], remove: ['smile', 'aoqistyle', 'masterpiece'] }),
  'aoqistyle, masterpiece, 1girl, hat, red ribbon')
  // The group override is the base the per-image edit applies to.
  assert.equal(datasetCaption(parameters, 'aoqistyle', '', true, 'solo, smile', { add: [], remove: ['smile'] }),
    'aoqistyle, solo')
})
