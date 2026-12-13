import assert from 'node:assert/strict'
import { test } from 'node:test'
import { adjustScenePromptWeight, appendSceneTag, parseScenePromptTags, type ScenePromptDialect } from './scene-prompt.ts'
import { adjustPromptTagWeight, formatPromptTags, parsePromptTags } from './prompt-weights.ts'

function step(source: string, index: number, direction: -1 | 1, dialect: ScenePromptDialect = 'comfy') {
  return adjustScenePromptWeight(source, parseScenePromptTags(source, dialect)[index], direction, dialect)
}

test('scene controls change a single duplicate span and remove neutral wrappers without reflow', () => {
  const source = '  sky ,\r\n sky  , (red:1.255), {positions}, sky '
  const raised = '  sky ,\r\n (sky:1.1)  , (red:1.255), {positions}, sky '
  assert.equal(step(source, 1, 1), raised)
  assert.equal(step(raised, 1, -1), source)
  assert.equal(step(' ( sky :0.900) , sky ', 0, 1), '  sky  , sky ')
  assert.equal(step('artist:sample', 0, -1), '(artist:sample:0.9)')
  assert.equal(step('(blue:-0.0500)', 0, 1), '(blue:0.05)')
  assert.equal(step('(blue:1.00000000000000001)', 0, 1), '(blue:1.10000000000000001)')
  const stale = parseScenePromptTags(source, 'comfy')[1]
  assert.equal(adjustScenePromptWeight(source.replace('sky  ,', 'sun  ,'), stale, 1, 'comfy'), null)
})

test('NovelAI-only scene fields use exact decimal emphasis, without interpreting hidden lines', () => {
  const source = 'sky,  sky ,\n// original'
  const lowered = 'sky,  0.9::sky:: ,\n// original'
  assert.equal(step(source, 1, -1, 'novelai'), lowered)
  assert.equal(step(lowered, 1, 1, 'novelai'), source)
  assert.equal(step('1.100:: artist:sample ::', 0, -1, 'novelai'), ' artist:sample ')
  assert.equal(step('0.255::sky::', 0, 1, 'novelai'), '0.355::sky::')
  assert.equal(parseScenePromptTags(source, 'novelai')[2].hidden, undefined)
})

test('ambiguous, mismatched, nested and incomplete spans remain original text', () => {
  for (const dialect of ['comfy', 'novelai'] as const) {
    for (const raw of ['(bad:abc)', '((sky:1.1):1.2)', '(red, blue:1.1)', '(sky)', 'cloud\\, rain',
      '[red]', '{positions}', '// original', 'sky:', '(sky:1.2', '1.2::blue, sky', '1.2::(sky:1.3)::',
      dialect === 'comfy' ? '1.2::sky::' : '(sky:1.2)']) {
      const tags = parseScenePromptTags(raw, dialect)
      assert.equal(tags.length, 1, raw)
      assert.equal(tags[0].text, raw)
      assert.equal(tags[0].weight, null)
      assert.equal(step(raw, 0, 1, dialect), null)
    }
  }
  assert.equal(step('((sky)), blue, (cloud:1.2', 1, 1), '((sky)), (blue:1.1), (cloud:1.2')
})

test('appending a lookup tag keeps the current source, duplicates and exact character budget', () => {
  assert.equal(appendSceneTag('', 'blue_sky', 8), 'blue_sky')
  assert.equal(appendSceneTag('blue_sky', 'blue_sky', 18), 'blue_sky, blue_sky')
  assert.equal(appendSceneTag('blue_sky', 'blue_sky', 17), null)
  assert.equal(appendSceneTag('sky, \n', 'cloud', 11), 'sky, \ncloud')
  assert.equal(appendSceneTag(' (sky:1.2) ', 'cloud', 30), ' (sky:1.2) , cloud')
})

test('the workspace still formats comments and adjusts nested NovelAI emphasis as before', () => {
  const source = 'sky, 1.1::{sun}::\n// cloud'
  const tags = parsePromptTags(source, true)
  assert.equal(formatPromptTags(source), 'sky,\n1.1::{sun}::,\n// cloud')
  assert.equal(adjustPromptTagWeight(source, tags[1], -1), 'sky, {sun}\n// cloud')
  assert.equal(adjustPromptTagWeight(source, tags[2], 1), null)
})
