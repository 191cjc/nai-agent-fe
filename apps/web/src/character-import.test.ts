import { test } from 'node:test'
import assert from 'node:assert/strict'
import { novelaiFeatures } from './character-import.ts'

test('novelaiFeatures drops the trigger and converts SD weights', () => {
  assert.equal(novelaiFeatures('aoqinuoya, blonde hair, (parted bangs:1.4), (center part:1.25) , blue eyes', 'aoqinuoya'),
    'blonde hair, 1.4::parted bangs::, 1.25::center part::, blue eyes')
  assert.equal(novelaiFeatures(' white hair,,red eyes ', ''), 'white hair, red eyes')
  assert.equal(novelaiFeatures('AoqiSiling, elf', 'aoqisiling'), 'elf')
})
