import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { cleanPatterns, compileTagFilter, normalizeTag, splitPatternText, TagPatternError } from './tag-filter.ts'

// Shared with apps/api/tests/test_dataset_review_requests.py: both matchers must agree.
interface Cases {
  matches: { pattern: string; tag: string; match: boolean }[]
  valid: { input: string[]; patterns: string[] }[]
  invalid: { input: string[]; pattern_no: number }[]
}
const cases = JSON.parse(readFileSync(new URL('./test-fixtures/tag-filter-cases.json', import.meta.url), 'utf8')) as Cases

test('shared match cases agree with the server matcher', () => {
  for (const { pattern, tag, match } of cases.matches) {
    assert.equal(compileTagFilter([pattern])(tag), match, `${pattern} vs ${tag}`)
  }
})

test('shared validation cases: cleaned lists and rejected pattern numbers', () => {
  for (const { input, patterns } of cases.valid) assert.deepEqual(cleanPatterns(input), patterns)
  for (const { input, pattern_no: patternNo } of cases.invalid) {
    assert.throws(() => cleanPatterns(input), (error: unknown) => error instanceof TagPatternError && error.patternNo === patternNo, JSON.stringify(input))
  }
  assert.throws(() => cleanPatterns(['x'.repeat(101)]), TagPatternError)
  assert.equal(cleanPatterns(['x'.repeat(100)]).length, 1)
  assert.throws(() => cleanPatterns(Array.from({ length: 501 }, (_, index) => `tag ${index}`)), TagPatternError)
  assert.equal(cleanPatterns([...Array.from({ length: 500 }, (_, index) => `tag ${index}`), 'TAG_0']).length, 500)
})

test('a union of patterns matches any of them; an empty filter matches nothing', () => {
  const matches = compileTagFilter(['thigh strap', '* hair', '*horn*'])
  assert.deepEqual(['thigh strap', 'white hair', 'hair flower', 'blue horns', 'smile'].filter(matches),
    ['thigh strap', 'white hair', 'blue horns'])
  assert.equal(compileTagFilter([])('anything'), false)
  assert.equal(normalizeTag('  Long__Hair '), 'long hair')
})

test('editor text splits on lines and commas and drops blanks', () => {
  assert.deepEqual(splitPatternText(' * hair \n\nthigh strap, smile，hat\n'), ['* hair', 'thigh strap', 'smile', 'hat'])
})
