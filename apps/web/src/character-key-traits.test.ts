/// <reference types="node" />
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { appendTag, identityTags, presetPrompts } from './character-key-traits.ts'
import { plainPromptTags } from './prompt-weights.ts'

test('identity tags drop NovelAI and ComfyUI weights and normalize case', () => {
  assert.deepEqual(identityTags('Blonde_Hair, 1.2::center part, parted bangs::, (forehead:1.4), -1::braid::'),
    ['blonde hair', 'center part', 'parted bangs', 'forehead'])
})

test('a weighted key-trait group in the traits prefix stays out of captions as plain tags', () => {
  assert.deepEqual(plainPromptTags('blue hair, amber eyes, 1.2::center part, parted bangs::'),
    ['blue hair', 'amber eyes', 'center part', 'parted bangs'])
})

test('append tag skips duplicates and trims trailing commas', () => {
  assert.equal(appendTag('', 'side braids'), 'side braids')
  assert.equal(appendTag('hair between eyes, ', 'side braids'), 'hair between eyes, side braids')
  assert.equal(appendTag('Side_Braids', 'side braids'), 'Side_Braids')
})

test('preset prompts weight key traits in place and append missing ones', () => {
  assert.deepEqual(presetPrompts('blonde hair, 1.1::center part::, golden eyes', 'center part, forehead', 'hair between eyes, side braids'), {
    positive: 'blonde hair, (center part:1.3), golden eyes, (forehead:1.3)',
    negative: 'hair between eyes, side braids',
  })
})
