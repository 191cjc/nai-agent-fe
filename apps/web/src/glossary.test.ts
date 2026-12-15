import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import {
  extractLookupTag,
  formatGlossaryExportJson,
  formatGlossaryExportTsv,
  lookupTag,
  ownGet,
  normalizeGlossaryTag,
  parseGlossaryImport,
  splitPreviewItems,
  translatePromptWith,
  validateGlossaryTag,
  validateGlossaryZh,
} from './glossary.ts'
import { parsePromptTags } from './prompt-weights.ts'

const fixture = JSON.parse(
  readFileSync(fileURLToPath(new URL('./test-fixtures/glossary-cases.json', import.meta.url)), 'utf8'),
) as {
  normalize: Array<{ raw: string; expected: string }>
  invalid_tags: string[]
  invalid_zh: string[]
}

test('normalizeGlossaryTag and validators match shared cross-layer fixture', () => {
  for (const item of fixture.normalize) {
    assert.equal(normalizeGlossaryTag(item.raw), item.expected, JSON.stringify(item))
  }
  for (const bad of fixture.invalid_tags) {
    assert.equal(validateGlossaryTag(bad).ok, false, JSON.stringify(bad))
  }
  for (const bad of fixture.invalid_zh) {
    assert.equal(validateGlossaryZh(bad).ok, false, JSON.stringify(bad))
  }
})

test('extractLookupTag strips NovelAI/Comfy weights and outer brackets without breaking qualifiers', () => {
  assert.equal(extractLookupTag('white hair'), 'white hair')
  assert.equal(extractLookupTag('1.2::white hair::'), 'white hair')
  assert.equal(extractLookupTag('(white hair:1.3)'), 'white hair')
  assert.equal(extractLookupTag('{{smile}}'), 'smile')
  assert.equal(extractLookupTag('[blurry]'), 'blurry')
  assert.equal(extractLookupTag('((1990s \\(style\\):1.1))'), '1990s \\(style\\)')
  assert.equal(normalizeGlossaryTag(extractLookupTag('((1990s \\(style\\):1.1))')), '1990s (style)')
  assert.equal(extractLookupTag('1990s (style)'), '1990s (style)')
  assert.equal(extractLookupTag('// white hair'), 'white hair')
  assert.equal(extractLookupTag('1.2::white hair, blue eyes::'), '')
  assert.equal(extractLookupTag('(a, b)'), '')
  assert.equal(extractLookupTag('line1\nline2'), '')
  assert.equal(extractLookupTag('(a) (b)'), '(a) (b)')
})

test('lookupTag prefers custom over built-in and ignores Object.prototype keys', () => {
  const custom = { 'white hair': '雪白发' }
  const builtin = { 'white hair': '白发', '1girl': '1名女性' }

  assert.deepEqual(lookupTag('White_Hair', custom, builtin), {
    key: 'white hair', zh: '雪白发', source: 'custom', customZh: '雪白发', builtinZh: '白发',
  })
  assert.deepEqual(lookupTag('1girl', custom, builtin), {
    key: '1girl', zh: '1名女性', source: 'builtin', customZh: null, builtinZh: '1名女性',
  })
  assert.deepEqual(lookupTag('constructor', custom, builtin), {
    key: 'constructor', zh: null, source: null, customZh: null, builtinZh: null,
  })
  assert.deepEqual(lookupTag('__proto__', custom, builtin), {
    key: 'proto', zh: null, source: null, customZh: null, builtinZh: null,
  })
  assert.equal(ownGet(custom, '__proto__'), null)
  assert.equal(ownGet(builtin, 'toString'), null)
})

test('splitPreviewItems expands compound numeric groups and translatePromptWith applies custom overrides', () => {
  const tags = parsePromptTags('1.2::white_hair, blue eyes::,\n// smile,\nunknown_tag', true)
  const items = splitPreviewItems(tags)
  assert.deepEqual(items.map(i => [i.key, i.hidden]), [
    ['white hair', false],
    ['blue eyes', false],
    ['smile', true],
    ['unknown tag', false],
  ])

  const custom = { 'white hair': '雪白发' }
  const builtin = { 'white hair': '白发', 'blue eyes': '蓝眼' }
  assert.equal(translatePromptWith('white_hair, blue eyes, halo', custom, builtin), '雪白发，蓝眼，halo')
  assert.equal(translatePromptWith('   ', custom, builtin), '')
})

test('parseGlossaryImport handles JSON variants, line formats, comments, and reports errors', () => {
  const fromExport = parseGlossaryImport(formatGlossaryExportJson([
    { tag: 'white hair', zh: '白发', updated_at: 10 },
  ]))
  assert.deepEqual(fromExport, { items: [{ tag: 'white hair', zh: '白发' }], errors: [] })

  const fromObj = parseGlossaryImport('{"1GIRL": "一名女性", "blue_eyes": "蓝眼"}')
  assert.deepEqual(fromObj, {
    items: [{ tag: '1girl', zh: '一名女性' }, { tag: 'blue eyes', zh: '蓝眼' }],
    errors: [],
  })

  const fromLines = parseGlossaryImport([
    '# comment',
    '// another comment',
    '',
    'white_hair, 白发，长发',
    'smile\t微笑',
    'blush = 脸红',
    'halo: 光环',
    '"quoted, tag","含逗号，中文"',
    'broken line without separator',
  ].join('\n'))
  assert.equal(fromLines.errors.length, 1)
  assert.equal(fromLines.errors[0].line, 9)
  assert.deepEqual(fromLines.items, [
    { tag: 'white hair', zh: '白发，长发' },
    { tag: 'smile', zh: '微笑' },
    { tag: 'blush', zh: '脸红' },
    { tag: 'halo', zh: '光环' },
    { tag: 'quoted, tag', zh: '含逗号，中文' },
  ])

  const tsv = formatGlossaryExportTsv([
    { tag: '3:', zh: '3嘴', updated_at: 1 },
    { tag: 'smile', zh: '微笑', updated_at: 2 },
  ])
  assert.deepEqual(parseGlossaryImport(tsv), {
    items: [{ tag: '3:', zh: '3嘴' }, { tag: 'smile', zh: '微笑' }],
    errors: [],
  })
})
