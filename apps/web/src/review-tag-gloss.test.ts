import assert from 'node:assert/strict'
import test from 'node:test'
import { glossTag } from './review-tag-gloss.ts'

const glossary = { 'white hair': '白发', '1girl': '1名女性', 'o_o': '圆眼' }

test('gloss matches case, underscores and extra spaces', () => {
  assert.equal(glossTag(glossary, 'white hair'), '白发')
  assert.equal(glossTag(glossary, ' White  Hair '), '白发')
  assert.equal(glossTag(glossary, 'white_hair'), '白发')
  assert.equal(glossTag(glossary, '1GIRL'), '1名女性')
  assert.equal(glossTag(glossary, 'o o'), '圆眼')
})

test('unknown tags, blanks and a missing dictionary give null', () => {
  assert.equal(glossTag(glossary, 'hair flower'), null)
  assert.equal(glossTag(glossary, '   '), null)
  assert.equal(glossTag(null, 'white hair'), null)
})
