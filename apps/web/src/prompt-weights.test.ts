/// <reference types="node" />
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { plainPromptTags } from './prompt-weights.ts'

interface WeightCase { source: string; expected: string }
const fixture = JSON.parse(
  readFileSync(new URL('./test-fixtures/prompt-weights-cases.json', import.meta.url), 'utf8'),
) as { cases: WeightCase[] }

test('plainPromptTags matches shared Python strip_prompt_weights vectors', () => {
  assert.ok(fixture.cases.length >= 10)
  for (const item of fixture.cases) {
    assert.equal(plainPromptTags(item.source).join(', '), item.expected, JSON.stringify(item.source))
  }
})
