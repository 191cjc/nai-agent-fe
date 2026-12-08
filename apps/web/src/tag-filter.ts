// Tag filter patterns for accepting training-word change requests. Pure logic only: no
// imports with runtime effects, so `node --test` loads this module directly.
//
// Same rules as the server (`apps/api/src/novelai_api/tag_filter.py`); both are tested
// against `test-fixtures/tag-filter-cases.json`. A pattern names one whole tag; matching
// is case-insensitive, treats `_` as a space and collapses whitespace on both sides; `*`
// matches any run of characters (including none). `?`, `[` and the rest are literal.

export const MAX_PATTERN_LENGTH = 100
export const MAX_PATTERNS = 500

const CONTROL = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}]/u

function collapse(text: string): string {
  return text.split(/\s+/).filter(Boolean).join(' ')
}

/** Comparison form: lower case, `_` as space, whitespace collapsed and trimmed. */
export function normalizeTag(text: string): string {
  return collapse(text.replace(/_/g, ' ').toLowerCase())
}

export class TagPatternError extends Error {
  readonly patternNo: number
  constructor(patternNo: number, message: string) {
    super(message)
    this.patternNo = patternNo
  }
}

/** The problem of one pattern (Chinese), or null when it is valid. */
export function patternProblem(value: string): string | null {
  const text = collapse(value)
  if (CONTROL.test(text)) return '含有控制字符'
  if ([...text].length > MAX_PATTERN_LENGTH) return `超过 ${MAX_PATTERN_LENGTH} 个字符`
  if (text.includes(',') || text.includes('，')) return '不能包含逗号'
  if (!normalizeTag(text).replace(/\*/g, '').trim()) return '除了 * 还需要文字（只有 * 会过滤掉全部训练词）'
  return null
}

/**
 * Validate a list like the server: trimmed, whitespace-collapsed, duplicates (same
 * comparison form) keep the first spelling. Throws TagPatternError (1-based number).
 */
export function cleanPatterns(values: readonly string[]): string[] {
  const seen = new Set<string>()
  const result: string[] = []
  values.forEach((value, index) => {
    const problem = patternProblem(value)
    if (problem) throw new TagPatternError(index + 1, problem)
    const text = collapse(value)
    const key = normalizeTag(text)
    if (!seen.has(key)) { seen.add(key); result.push(text) }
  })
  if (result.length > MAX_PATTERNS) throw new TagPatternError(values.length, `最多 ${MAX_PATTERNS} 条规则`)
  return result
}

/** Editor text → raw patterns: one per line (commas also separate), blank lines ignored. */
export function splitPatternText(text: string): string[] {
  return text.split(/[\n,，]/).map(line => line.trim()).filter(Boolean)
}

function wildcardMatch(parts: readonly string[], tag: string): boolean {
  const first = parts[0], last = parts[parts.length - 1]
  if (tag.length < first.length + last.length || !tag.startsWith(first) || !tag.endsWith(last)) return false
  let position = first.length
  const end = tag.length - last.length
  for (const part of parts.slice(1, -1)) {
    const found = tag.indexOf(part, position)
    if (found < 0 || found + part.length > end) return false
    position = found + part.length
  }
  return true
}

/** `matches(tag)` for the union of `patterns`. */
export function compileTagFilter(patterns: Iterable<string>): (tag: string) => boolean {
  const exact = new Set<string>()
  const wildcard: string[][] = []
  for (const pattern of patterns) {
    const text = normalizeTag(pattern)
    if (text.includes('*')) wildcard.push(text.split('*'))
    else if (text) exact.add(text)
  }
  return tag => {
    const text = normalizeTag(tag)
    return exact.has(text) || wildcard.some(parts => wildcardMatch(parts, text))
  }
}
