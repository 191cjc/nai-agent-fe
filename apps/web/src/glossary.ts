/** Pure normalization, lookup, preview-splitting, and import/export helpers for the tag glossary. */
import { parsePromptTags, type PromptTag } from './prompt-weights.ts'

export const MAX_GLOSSARY_TAG_LENGTH = 300
export const MAX_GLOSSARY_ZH_LENGTH = 100
export const MAX_GLOSSARY_IMPORT = 5000

export interface GlossaryEntry {
  tag: string
  zh: string
  updated_at: number
}

export interface GlossarySnapshot {
  entries: GlossaryEntry[]
  count: number
  limit: number
}

export type GlossaryImportMode = 'merge' | 'skip_existing'

export interface GlossaryImportItem {
  tag: string
  zh: string
}

export interface GlossaryImportResult {
  added: number
  updated: number
  skipped: number
  count: number
  entries: GlossaryEntry[]
}

export type GlossaryMap = Readonly<Record<string, string>>

export interface GlossaryLookup {
  key: string
  zh: string | null
  source: 'custom' | 'builtin' | null
  customZh: string | null
  builtinZh: string | null
}

export interface PromptPreviewItem {
  display: string
  lookupRaw: string
  key: string
  hidden: boolean
  weight: string | null
}

export interface ParsedGlossaryImport {
  items: GlossaryImportItem[]
  errors: Array<{ line: number; text: string; reason: string }>
}

// eslint-disable-next-line no-control-regex
const CONTROL_CHARS = /[\u0000-\u001f\u007f]/
const ESCAPED_BRACKET = /\\([()[\]{}])/g
const WHITESPACE = /\s+/g
const BRACKET_PAIRS: Record<string, string> = { '(': ')', '[': ']', '{': '}' }
const NUMERIC_PREFIX = /^[+-]?(?:\d+(?:\.\d+)?|\.\d+)::/
const COMFY_SUFFIX = /:([+-]?(?:\d+(?:\.\d+)?|\.\d+))$/

export function hasOwn(record: GlossaryMap | null | undefined, key: string): boolean {
  return record != null && Object.prototype.hasOwnProperty.call(record, key)
}

export function ownGet(record: GlossaryMap | null | undefined, key: string): string | null {
  if (!key || !hasOwn(record, key)) return null
  const value = record![key]
  return typeof value === 'string' && value ? value : null
}

/** Normalize a tag to match the backend tag_glossary and built-in prompt-zh key format. */
export function normalizeGlossaryTag(raw: string): string {
  return raw
    .trim()
    .replace(ESCAPED_BRACKET, '$1')
    .replace(/_/g, ' ')
    .replace(WHITESPACE, ' ')
    .trim()
    .toLowerCase()
}

export function validateGlossaryTag(raw: string): { ok: true; tag: string } | { ok: false; error: string } {
  if (CONTROL_CHARS.test(raw)) return { ok: false, error: '标签不能包含换行或控制字符。' }
  const tag = normalizeGlossaryTag(raw)
  if (!tag || tag.length > MAX_GLOSSARY_TAG_LENGTH) {
    return { ok: false, error: `标签长度需在 1–${MAX_GLOSSARY_TAG_LENGTH} 个字符之间。` }
  }
  return { ok: true, tag }
}

export function validateGlossaryZh(raw: string): { ok: true; zh: string } | { ok: false; error: string } {
  if (CONTROL_CHARS.test(raw)) return { ok: false, error: '中文释义不能包含换行或控制字符。' }
  const zh = raw.trim()
  if (!zh || zh.length > MAX_GLOSSARY_ZH_LENGTH) {
    return { ok: false, error: `中文释义长度需在 1–${MAX_GLOSSARY_ZH_LENGTH} 个字符之间。` }
  }
  return { ok: true, zh }
}

function isEscaped(text: string, index: number): boolean {
  let slashes = 0
  for (let i = index - 1; i >= 0 && text[i] === '\\'; i -= 1) slashes += 1
  return slashes % 2 === 1
}

function wrapsWhole(text: string): boolean {
  if (text.length < 2) return false
  const close = BRACKET_PAIRS[text[0]]
  if (!close || text[text.length - 1] !== close || isEscaped(text, text.length - 1)) return false
  const stack: string[] = []
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (ch === '\\') { i += 1; continue }
    if (BRACKET_PAIRS[ch]) {
      stack.push(BRACKET_PAIRS[ch])
    } else if (')]}'.includes(ch)) {
      if (stack.pop() !== ch) return false
      if (stack.length === 0) return i === text.length - 1
    }
  }
  return false
}

function splitTopLevelCommas(text: string): string[] {
  const parts: string[] = []
  const stack: string[] = []
  let start = 0
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (ch === '\\') { i += 1; continue }
    if (text.startsWith('::', i)) {
      if (stack.at(-1) === '::') stack.pop()
      else stack.push('::')
      i += 1
      continue
    }
    if (BRACKET_PAIRS[ch]) {
      stack.push(BRACKET_PAIRS[ch])
    } else if (')]}'.includes(ch)) {
      if (stack.at(-1) === ch) stack.pop()
    } else if (ch === ',' && stack.length === 0) {
      parts.push(text.slice(start, i))
      start = i + 1
    }
  }
  parts.push(text.slice(start))
  return parts
}

function stripOuterWrappers(raw: string): string {
  let text = raw.trim().replace(/^\/\/ ?/, '').trim()
  for (let step = 0; step < 16; step += 1) {
    const before = text
    const numeric = NUMERIC_PREFIX.exec(text)
    if (numeric && text.endsWith('::') && !isEscaped(text, text.length - 2)) {
      const inner = text.slice(numeric[0].length, -2)
      if (inner.trim() && !inner.includes('::')) {
        text = inner.trim()
        continue
      }
    }
    if (wrapsWhole(text)) {
      const open = text[0]
      let inner = text.slice(1, -1).trim()
      if (open === '(') {
        const suffix = COMFY_SUFFIX.exec(inner)
        if (suffix) {
          const head = inner.slice(0, suffix.index).trim()
          if (head && splitTopLevelCommas(head).length === 1) inner = head
        }
      }
      text = inner
      continue
    }
    if (text === before) break
  }
  return text
}

/**
 * Extract the bare tag text for display-only dictionary lookup/editing.
 * Returns empty string for compound (multi-tag) or multi-line expressions.
 */
export function extractLookupTag(raw: string): string {
  if (/[\r\n]/.test(raw)) return ''
  const stripped = stripOuterWrappers(raw)
  if (!stripped || CONTROL_CHARS.test(stripped)) return ''
  if (splitTopLevelCommas(stripped).length > 1) return ''
  const normalized = normalizeGlossaryTag(stripped)
  if (!normalized || normalized.length > MAX_GLOSSARY_TAG_LENGTH) return ''
  return stripped
}

/** Look up one tag against shared custom glossary (higher priority) and built-in dictionary. */
export function lookupTag(raw: string, custom: GlossaryMap, builtin: GlossaryMap | null): GlossaryLookup {
  const key = normalizeGlossaryTag(raw)
  if (!key) return { key: '', zh: null, source: null, customZh: null, builtinZh: null }
  const customZh = ownGet(custom, key)
  const builtinZh = ownGet(builtin, key)
  if (customZh !== null) return { key, zh: customZh, source: 'custom', customZh, builtinZh }
  if (builtinZh !== null) return { key, zh: builtinZh, source: 'builtin', customZh: null, builtinZh }
  return { key, zh: null, source: null, customZh: null, builtinZh: null }
}

/** Expand parsed prompt tags into clickable single-tag preview items (including compound weight groups). */
export function splitPreviewItems(tags: readonly PromptTag[]): PromptPreviewItem[] {
  const items: PromptPreviewItem[] = []
  for (const tag of tags) {
    const hidden = Boolean(tag.hidden)
    const direct = extractLookupTag(tag.text)
    if (direct) {
      items.push({
        display: direct,
        lookupRaw: direct,
        key: normalizeGlossaryTag(direct),
        hidden,
        weight: tag.weight,
      })
      continue
    }
    const stripped = /[\r\n]/.test(tag.text) ? tag.text : stripOuterWrappers(tag.text)
    const segments = stripped.split(/[\r\n]+/).flatMap(line => splitTopLevelCommas(line.replace(/^\/\/ ?/, '')))
      .map(part => part.trim())
      .filter(Boolean)
    if (segments.length <= 1) {
      items.push({ display: tag.text, lookupRaw: '', key: '', hidden, weight: tag.weight })
      continue
    }
    for (const segment of segments) {
      const bare = extractLookupTag(segment)
      items.push({
        display: bare || segment,
        lookupRaw: bare,
        key: bare ? normalizeGlossaryTag(bare) : '',
        hidden,
        weight: null,
      })
    }
  }
  return items
}

/** Translate a comma/newline prompt using custom glossary first, then built-in dictionary. */
export function translatePromptWith(prompt: string, custom: GlossaryMap, builtin: GlossaryMap | null): string {
  const trimmed = prompt.trim()
  if (!trimmed) return ''
  const parsed = parsePromptTags(prompt)
  return splitPreviewItems(parsed).map(item => {
    if (!item.key) return item.display
    return lookupTag(item.key, custom, builtin).zh ?? item.display
  }).join('，')
}

function unquoteCsvCell(cell: string): string {
  const trimmed = cell.trim()
  if (trimmed.length >= 2 && trimmed.startsWith('"') && trimmed.endsWith('"')) {
    return trimmed.slice(1, -1).replace(/""/g, '"')
  }
  return trimmed
}

function splitImportLine(line: string): [string, string] | null {
  // Handle quoted CSV first: "tag","zh"
  if (line.startsWith('"')) {
    let i = 1
    while (i < line.length) {
      if (line[i] === '"') {
        if (line[i + 1] === '"') { i += 2; continue }
        const rest = line.slice(i + 1).trimStart()
        if (rest.length > 0 && (rest[0] === ',' || rest[0] === '，' || rest[0] === '\t')) {
          return [unquoteCsvCell(line.slice(0, i + 1)), unquoteCsvCell(rest.slice(1))]
        }
        break
      }
      i += 1
    }
  }
  const tab = line.indexOf('\t')
  if (tab > 0) return [unquoteCsvCell(line.slice(0, tab)), unquoteCsvCell(line.slice(tab + 1))]
  const eq = line.indexOf('=')
  if (eq > 0) return [unquoteCsvCell(line.slice(0, eq)), unquoteCsvCell(line.slice(eq + 1))]
  const comma = line.search(/[,，]/)
  if (comma > 0) return [unquoteCsvCell(line.slice(0, comma)), unquoteCsvCell(line.slice(comma + 1))]
  const colonSpace = /[:：]\s+/.exec(line)
  if (colonSpace && colonSpace.index > 0) {
    return [unquoteCsvCell(line.slice(0, colonSpace.index)), unquoteCsvCell(line.slice(colonSpace.index + colonSpace[0].length))]
  }
  const colon = line.search(/[:：]/)
  if (colon > 0) return [unquoteCsvCell(line.slice(0, colon)), unquoteCsvCell(line.slice(colon + 1))]
  return null
}

function pushValidated(
  items: GlossaryImportItem[],
  errors: ParsedGlossaryImport['errors'],
  line: number,
  rawTag: unknown,
  rawZh: unknown,
  sample: string,
): void {
  if (typeof rawTag !== 'string' || typeof rawZh !== 'string') {
    errors.push({ line, text: sample, reason: '标签和中文释义都必须是文本。' })
    return
  }
  const tagCheck = validateGlossaryTag(rawTag)
  if (!tagCheck.ok) { errors.push({ line, text: sample, reason: tagCheck.error }); return }
  const zhCheck = validateGlossaryZh(rawZh)
  if (!zhCheck.ok) { errors.push({ line, text: sample, reason: zhCheck.error }); return }
  items.push({ tag: tagCheck.tag, zh: zhCheck.zh })
}

/** Parse pasted or uploaded glossary text (JSON export/object/array or line-based TSV/CSV/key=val). */
export function parseGlossaryImport(raw: string): ParsedGlossaryImport {
  const items: GlossaryImportItem[] = []
  const errors: ParsedGlossaryImport['errors'] = []
  const trimmed = raw.trim()
  if (!trimmed) return { items, errors }

  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    let parsed: unknown
    try {
      parsed = JSON.parse(trimmed)
    } catch {
      errors.push({ line: 1, text: trimmed.slice(0, 60), reason: 'JSON 格式无效，请检查括号与引号。' })
      return { items, errors }
    }
    if (Array.isArray(parsed)) {
      parsed.forEach((entry, index) => {
        if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
          errors.push({ line: index + 1, text: String(entry).slice(0, 60), reason: '数组元素应为 {"tag","zh"} 对象。' })
          return
        }
        const record = entry as Record<string, unknown>
        pushValidated(items, errors, index + 1, record.tag, record.zh, `${String(record.tag ?? '')}`)
      })
      return { items, errors }
    }
    if (parsed && typeof parsed === 'object') {
      const record = parsed as Record<string, unknown>
      if (Array.isArray(record.entries) && (record.version === undefined || record.version === 1)) {
        record.entries.forEach((entry, index) => {
          if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
            errors.push({ line: index + 1, text: String(entry).slice(0, 60), reason: 'entries 元素应为 {"tag","zh"} 对象。' })
            return
          }
          const row = entry as Record<string, unknown>
          pushValidated(items, errors, index + 1, row.tag, row.zh, `${String(row.tag ?? '')}`)
        })
        return { items, errors }
      }
      Object.entries(record).forEach(([key, value], index) => {
        pushValidated(items, errors, index + 1, key, value, key)
      })
      return { items, errors }
    }
  }

  const lines = raw.split(/\r?\n/)
  lines.forEach((line, index) => {
    const content = line.trim()
    if (!content || content.startsWith('#') || content.startsWith('//')) return
    const split = splitImportLine(content)
    if (!split) {
      errors.push({ line: index + 1, text: content.slice(0, 60), reason: '缺少分隔符（支持 Tab、=、逗号或冒号）。' })
      return
    }
    pushValidated(items, errors, index + 1, split[0], split[1], content.slice(0, 60))
  })
  return { items, errors }
}

export function formatGlossaryExportJson(entries: readonly GlossaryEntry[]): string {
  return JSON.stringify({
    version: 1,
    entries: entries.map(({ tag, zh }) => ({ tag, zh })),
  }, null, 2) + '\n'
}

export function formatGlossaryExportTsv(entries: readonly GlossaryEntry[]): string {
  return entries.map(({ tag, zh }) => `${tag}\t${zh}`).join('\n') + (entries.length ? '\n' : '')
}
