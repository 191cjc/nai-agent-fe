/**
 * Target adapters bridging unified prompt recipes to NovelAI Studio and ComfyUI SceneBuilder.
 * Pure functions only — loaded directly by `node --test` as well as Vite.
 */
import type { CharacterPrompt, StudioRandomItem } from './api.ts'
import {
  copyCharacterSections,
  copySharedSections,
  effectiveCharacterPrompt,
  emptyCharacterSections,
  emptySharedSections,
  sharedPrompt,
  type CharacterSectionKey,
  type CharacterSections,
  type PromptSections,
  type SectionCharacterDraft,
  type SharedSections,
} from './prompt-sections.ts'
import type {
  DatasetDraw,
  Partition,
  PartitionGroup,
  Recipe,
  RecipeReference,
  SampleItem,
  StyleEdits,
} from './recipe.ts'
import { isAnimaCheckpoint, joinPrompt, type SceneDraft } from './scene-geometry.ts'

export type WeightPolicy = 'preserve' | 'strip' | 'soft_sd'
export type ShapeKind = 'portrait' | 'square' | 'landscape'

export const WEIGHT_POLICY_LABELS: Record<WeightPolicy, string> = {
  strip: '剥离权重（Anima 推荐）',
  soft_sd: '柔和 SD 权重（SDXL 推荐）',
  preserve: '原样保留',
}

export const ALL_ADAPTER_GROUPS: readonly PartitionGroup[] = [
  'identity', 'camera', 'outfit', 'pose', 'expression', 'scene', 'other',
]

export const BUILTIN_PARTITION_GROUPS: Record<string, PartitionGroup> = {
  subject: 'identity',
  fantasy: 'identity',
  hairstyle: 'identity',
  bangs: 'identity',
  'hair-color': 'identity',
  skin: 'identity',
  'body-type': 'identity',
  'eye-color': 'identity',
  'forehead-mark': 'identity',
  framing: 'camera',
  direction: 'camera',
  elevation: 'camera',
  roll: 'camera',
  'outfit-family': 'outfit',
  outfit: 'outfit',
  'costume-headwear': 'outfit',
  'costume-details': 'outfit',
  'bunny-accessories': 'outfit',
  bottom: 'outfit',
  'footwear-status': 'outfit',
  shoes: 'outfit',
  legwear: 'outfit',
  accessory: 'outfit',
  'pose-group': 'pose',
  pose: 'pose',
  hands: 'pose',
  expression: 'expression',
  gaze: 'expression',
  scene: 'scene',
  time: 'scene',
  weather: 'scene',
}

export function resolvePartitionGroup(part: Pick<Partition, 'id' | 'group'> | undefined, partId: string): PartitionGroup {
  return part?.group ?? BUILTIN_PARTITION_GROUPS[partId] ?? 'other'
}

export function defaultComfyWeightPolicy(checkpoint: string): WeightPolicy {
  return isAnimaCheckpoint(checkpoint) ? 'strip' : 'soft_sd'
}

// --- Weight dialect conversion (mirrors apps/api/src/novelai_api/recipe_adapter.py) ---

const NAI_GROUP = /(^|[\s,([{])([+-]?(?:\d+(?:\.\d+)?|\.\d+))::([\s\S]*?)(?:::|$)/g
const STRAY_WEIGHT = /(^|[\s,([{])[+-]?(?:\d+(?:\.\d+)?|\.\d+)::/g
const NAI_SINGLE = /^([+-]?(?:\d+(?:\.\d+)?|\.\d+))::([\s\S]*?)(?:::)?$/
const UNESCAPED_PAREN = /(?<!\\)([()])/g

export function stripNaiWeights(text: string): string {
  const plain = text
    .replace(NAI_GROUP, (_, lead: string, weight: string, body: string) => (Number(weight) > 0 ? lead + body : lead))
    .replace(STRAY_WEIGHT, '$1')
    .replace(/::/g, '')
    .replace(/[{}[\]]/g, '')
  return plain.split(/[,\r\n]+/).map(part => part.trim()).filter(Boolean).join(', ')
}

function softSdWeight(weight: number): number {
  if (weight > 1) return Math.round(Math.min(1.3, 1 + 0.14 * Math.log2(weight) + 0.06) * 100) / 100
  return Math.round(Math.max(0.75, 1 - 0.12 * Math.abs(Math.log2(weight))) * 100) / 100
}

function extractNaiWeight(tag: string): { body: string; weight: number | null } {
  let raw = tag.trim()
  if (!raw) return { body: '', weight: null }
  const match = NAI_SINGLE.exec(raw)
  if (match) return { body: stripNaiWeights(match[2]), weight: Number(match[1]) }
  let braces = 0
  while (raw.length >= 2 && raw.startsWith('{') && raw.endsWith('}')) {
    braces += 1
    raw = raw.slice(1, -1).trim()
  }
  if (braces > 0) return { body: stripNaiWeights(raw), weight: Number((1.05 ** braces).toFixed(4)) }
  let brackets = 0
  while (raw.length >= 2 && raw.startsWith('[') && raw.endsWith(']')) {
    brackets += 1
    raw = raw.slice(1, -1).trim()
  }
  if (brackets > 0) return { body: stripNaiWeights(raw), weight: Number((0.95 ** brackets).toFixed(4)) }
  return { body: raw, weight: null }
}

/** Weight-syntax-aware comma split matching backend recipe_style.split_style_tags. */
function splitWeightedTags(text: string): string[] {
  const scopes: [string, string][] = []
  let inherited: [string, string][] = []
  let piece = ''
  const result: string[] = []
  let parens = 0
  const numberRe = /[+-]?(?:\d+(?:\.\d+)?|\.\d+)::/y

  const emit = () => {
    const raw = piece.trim()
    if (!raw) return
    const tag = inherited.map(([open]) => open).join('') + raw + [...scopes].reverse().map(([, close]) => close).join('')
    if (tag.trim()) result.push(tag)
  }

  for (let i = 0; i < text.length;) {
    const ch = text[i]
    if (ch === '\\' && i + 1 < text.length) {
      piece += text.slice(i, i + 2)
      i += 2
      continue
    }
    const prev = i > 0 ? text[i - 1] : ''
    const canStartNumber = i === 0 || /\s/.test(prev) || ',，([{'.includes(prev) || text.slice(Math.max(0, i - 2), i) === '::'
    if (canStartNumber) {
      numberRe.lastIndex = i
      const numMatch = numberRe.exec(text)
      if (numMatch) {
        piece += numMatch[0]
        scopes.push([numMatch[0], '::'])
        i = numberRe.lastIndex
        continue
      }
    }
    if (text.startsWith('::', i)) {
      if (scopes.length && scopes[scopes.length - 1][1] === '::') scopes.pop()
      piece += '::'
      i += 2
      continue
    }
    if (ch === '{' || ch === '[') scopes.push([ch, ch === '{' ? '}' : ']'])
    else if ((ch === '}' || ch === ']') && scopes.length && scopes[scopes.length - 1][1] === ch) scopes.pop()
    else if (ch === '(') parens += 1
    else if (ch === ')') parens = Math.max(0, parens - 1)

    if ((ch === ',' || ch === '，' || ch === '\n' || ch === '\r') && parens === 0) {
      emit()
      piece = ''
      inherited = [...scopes]
    } else {
      piece += ch
    }
    i += 1
  }
  emit()
  return result
}

export function convertTagForComfy(tag: string, policy: WeightPolicy): string {
  const raw = tag.trim()
  if (!raw) return ''
  if (policy === 'preserve') return raw
  if (policy === 'strip') return stripNaiWeights(raw)
  const { body, weight } = extractNaiWeight(raw)
  if (!body) return ''
  if (weight === null) return body
  if (weight <= 0) return ''
  if (Math.abs(weight - 1) < 0.005) return body
  const scaled = softSdWeight(weight)
  if (Math.abs(scaled - 1) < 0.005) return body
  return `(${body.replace(UNESCAPED_PAREN, '\\$1')}:${scaled})`
}

export function convertPromptForComfy(text: string, policy: WeightPolicy): string {
  if (!text.trim()) return ''
  if (policy === 'preserve') return text.trim()
  if (policy === 'strip') return stripNaiWeights(text)
  return splitWeightedTags(text).map(part => convertTagForComfy(part, policy)).filter(Boolean).join(', ')
}

export function convertEditsForComfy(edits: StyleEdits | undefined, policy: WeightPolicy): StyleEdits | undefined {
  if (!edits || (!edits.add.length && !edits.remove.length)) return undefined
  const add = edits.add.map(tag => convertTagForComfy(tag, policy)).filter(Boolean)
  if (!add.length && !edits.remove.length) return undefined
  return { add, remove: [...edits.remove] }
}

/** Pure tag-level removal + addition (mirrors previewStyle without importing prompt-zh). */
export function applyTagEdits(base: string, edits?: StyleEdits): string {
  if (!edits || (!edits.add.length && !edits.remove.length)) return base
  const normKey = (tag: string) => stripNaiWeights(tag).replace(/_/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase()
  const removeKeys = new Set(edits.remove.map(normKey).filter(Boolean))
  const seen = new Set<string>()
  const lines = base.split('\n').map(line => {
    if (line.trimStart().startsWith('//')) return line
    const kept = splitWeightedTags(line).filter(tag => {
      const key = normKey(tag)
      if (!key) return false
      if (removeKeys.has(key)) return false
      seen.add(key)
      return true
    })
    return kept.join(', ')
  })
  let result = lines.filter((line, idx, arr) => line.trim() !== '' || (idx < arr.length - 1 && line.trimStart().startsWith('//'))).join('\n').trim()
  const adds = edits.add.filter(tag => {
    const key = normKey(tag)
    if (!key || seen.has(key)) return false
    seen.add(key)
    return true
  })
  if (adds.length) result = result ? `${result}, ${adds.join(', ')}` : adds.join(', ')
  return result
}

const SHAPE_TIERS: readonly [number, Record<ShapeKind, [number, number]>][] = [
  [460_000, { portrait: [512, 768], square: [640, 640], landscape: [768, 512] }],
  [1_200_000, { portrait: [832, 1216], square: [1024, 1024], landscape: [1216, 832] }],
  [Number.POSITIVE_INFINITY, { portrait: [1024, 1536], square: [1472, 1472], landscape: [1536, 1024] }],
]

export function shapeCanvasForTier(width: number, height: number, shape?: ShapeKind | null): [number, number] {
  if (!shape) return [width, height]
  const area = Math.max(1, width * height)
  for (const [ceiling, map] of SHAPE_TIERS) {
    if (area <= ceiling) return map[shape]
  }
  return [width, height]
}

// --- Segment bucketing & partial-field merge ---

const LOWER_OUTFIT_PARTITIONS = new Set(['bottom', 'footwear-status', 'shoes', 'legwear'])
const CHARACTER_GROUPS: readonly PartitionGroup[] = ['identity', 'outfit', 'pose', 'expression', 'other']
const COMFY_BASE_GROUPS: readonly PartitionGroup[] = ['camera', 'scene']
const COMFY_ACTION_GROUPS: readonly PartitionGroup[] = ['outfit', 'pose', 'expression', 'other']

export type RolledGroupTags = Partial<Record<PartitionGroup, string[]>>

function itemSegments(item: SampleItem): Record<string, string[]> {
  if (item.segments && Object.keys(item.segments).length > 0) return item.segments
  const tags = item.prompt.split(/[,，\r\n]+/).map(t => t.trim()).filter(Boolean)
  return tags.length ? { _flat: tags } : {}
}

function normalizedTagKey(tag: string): string {
  let clean = stripNaiWeights(tag).trim()
  const sdWrapped = /^\(([\s\S]+):[+-]?(?:\d+(?:\.\d+)?|\.\d+)\)$/.exec(clean)
  if (sdWrapped) clean = sdWrapped[1]
  return clean.replace(/\\([()])/g, '$1').replace(/_/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase()
}

function joinUnique(parts: readonly string[]): string {
  const seen = new Set<string>()
  const out: string[] = []
  for (const raw of parts) {
    for (const tag of splitWeightedTags(raw)) {
      const key = normalizedTagKey(tag)
      if (!key || seen.has(key)) continue
      seen.add(key)
      out.push(tag.trim())
    }
  }
  return out.join(', ')
}

function mergeGroupField(
  currentText: string,
  fieldGroups: readonly PartitionGroup[],
  includeSet: ReadonlySet<PartitionGroup>,
  freshByGroup: RolledGroupTags,
  previousByGroup: RolledGroupTags | undefined,
  extraFresh: readonly string[],
  recipeHasOther: boolean,
): string {
  const activeField = fieldGroups.filter(g => g !== 'other' || recipeHasOther || includeSet.has('other'))
  const selected = activeField.filter(g => includeSet.has(g))
  if (selected.length === 0) return currentText
  const freshTags = [...selected.flatMap(g => freshByGroup[g] ?? []), ...extraFresh]
  if (selected.length === activeField.length) {
    return joinUnique(freshTags)
  }
  const staleKeys = new Set<string>()
  if (previousByGroup) {
    for (const g of selected) {
      for (const tag of previousByGroup[g] ?? []) {
        const key = normalizedTagKey(tag)
        if (key) staleKeys.add(key)
      }
    }
  }
  const kept = splitWeightedTags(currentText).filter(tag => {
    const key = normalizedTagKey(tag)
    return Boolean(key) && !staleKeys.has(key)
  })
  return joinUnique([...kept, ...freshTags])
}

export function compactDrawLabels(draws: readonly DatasetDraw[], limit = 8): string[] {
  const labels: string[] = []
  for (const draw of draws) {
    if (draw.partition.startsWith('-') || draw.option.startsWith('-') || !draw.label) continue
    labels.push(draw.label)
    if (labels.length >= limit) break
  }
  return labels
}

// --- NovelAI Studio adapter ---

export interface StudioDraftInput {
  shared_sections: SharedSections
  character_prompts: SectionCharacterDraft[]
  style_prompt: string
  negative_prompt: string
  width: string
  height: string
}

export interface StudioApplyOptions {
  includeGroups: readonly PartitionGroup[]
  structuredSections: boolean
  applyStyleEdits: boolean
  applyNegativeEdits: boolean
  autoShape: boolean
  targetCharacterIndex: number
  previousRolledByGroup?: RolledGroupTags
}

export interface StudioDraftPatch {
  shared_sections: SharedSections
  character_prompts: SectionCharacterDraft[]
  style_prompt: string
  negative_prompt: string
  width: string
  height: string
  rolledByGroup: RolledGroupTags
}

function sectionForPartition(partId: string, part: Partition | undefined): { scope: 'shared'; key: keyof SharedSections } | { scope: 'character'; key: CharacterSectionKey } {
  const custom = part?.target_section
  if (custom === 'scene' || custom === 'shared_other') {
    return { scope: 'shared', key: custom === 'scene' ? 'scene' : 'other' }
  }
  if (custom && ['character', 'upper_clothing', 'lower_clothing', 'action', 'tags', 'special', 'other'].includes(custom)) {
    return { scope: 'character', key: custom as CharacterSectionKey }
  }
  const group = resolvePartitionGroup(part, partId)
  if (group === 'scene') return { scope: 'shared', key: 'scene' }
  if (group === 'camera') return { scope: 'shared', key: 'other' }
  if (group === 'identity') return { scope: 'character', key: 'character' }
  if (group === 'expression') return { scope: 'character', key: 'tags' }
  if (LOWER_OUTFIT_PARTITIONS.has(partId)) return { scope: 'character', key: 'lower_clothing' }
  if (group === 'outfit') return { scope: 'character', key: 'upper_clothing' }
  if (group === 'pose') return { scope: 'character', key: 'action' }
  return { scope: 'character', key: 'other' }
}

export function applySampleToStudioDraft(
  item: SampleItem,
  recipe: Recipe,
  draft: StudioDraftInput,
  options: StudioApplyOptions,
): StudioDraftPatch {
  const byId = new Map(recipe.partitions.map(part => [part.id, part]))
  const includeSet = new Set<PartitionGroup>(options.includeGroups)
  const recipeHasOther = recipe.partitions.some(part => resolvePartitionGroup(part, part.id) === 'other')
  const segments = itemSegments(item)
  const shared = copySharedSections(draft.shared_sections)
  const characters: SectionCharacterDraft[] = draft.character_prompts.map(person => ({
    ...person,
    sections: copyCharacterSections(person.sections),
  }))

  const rolledByGroup: RolledGroupTags = {}
  const recordGroup = (group: PartitionGroup, list: readonly string[]) => {
    if (!list.length) return
    rolledByGroup[group] = [...(rolledByGroup[group] ?? []), ...list]
  }

  if (!options.structuredSections) {
    for (const [partId, list] of Object.entries(segments)) {
      const group = partId === '-rule' ? 'other' : resolvePartitionGroup(byId.get(partId), partId)
      if (partId !== '-rule' && !includeSet.has(group)) continue
      recordGroup(group, list)
    }
    const merged = mergeGroupField(
      shared.scene.text,
      ALL_ADAPTER_GROUPS,
      includeSet,
      rolledByGroup,
      options.previousRolledByGroup,
      [],
      recipeHasOther,
    )
    shared.scene = { text: merged, enabled: true }
    const allCoreSelected = ALL_ADAPTER_GROUPS.filter(g => g !== 'other').every(g => includeSet.has(g))
    if (allCoreSelected) {
      shared.other = { text: '', enabled: true }
      for (const person of characters) {
        person.sections = emptyCharacterSections()
      }
    }
  } else {
    const sharedBuckets: Record<keyof SharedSections, string[]> = { scene: [], other: [] }
    const charBuckets: Record<CharacterSectionKey, string[]> = {
      character: [], upper_clothing: [], lower_clothing: [], action: [], tags: [], special: [], other: [],
    }
    for (const [partId, list] of Object.entries(segments)) {
      const part = byId.get(partId)
      const group = partId === '-rule' ? 'other' : resolvePartitionGroup(part, partId)
      if (partId !== '-rule' && !includeSet.has(group)) continue
      recordGroup(group, list)
      const dest = sectionForPartition(partId, part)
      if (dest.scope === 'shared') sharedBuckets[dest.key].push(...list)
      else charBuckets[dest.key].push(...list)
    }

    if (includeSet.has('scene')) {
      shared.scene = { text: joinUnique(sharedBuckets.scene), enabled: true }
    }
    if (includeSet.has('camera')) {
      shared.other = { text: joinUnique(sharedBuckets.other), enabled: true }
    } else if (sharedBuckets.other.length) {
      shared.other = { text: joinUnique([shared.other.text, ...sharedBuckets.other]), enabled: true }
    }

    const wantsChar = CHARACTER_GROUPS.some(g => includeSet.has(g))
      || Object.values(charBuckets).some(list => list.length > 0)
    if (wantsChar) {
      if (!characters.length) {
        characters.push({ id: 'character-random-1', sections: emptyCharacterSections(), x: 0.5, y: 0.5, enabled: true })
      }
      const targetIdx = Math.min(Math.max(0, options.targetCharacterIndex), characters.length - 1)
      const targetChar = characters[targetIdx]
      const nextSections: CharacterSections = copyCharacterSections(targetChar.sections)
      if (includeSet.has('identity')) {
        nextSections.character = { text: joinUnique(charBuckets.character), enabled: true }
      }
      if (includeSet.has('outfit')) {
        nextSections.upper_clothing = { text: joinUnique(charBuckets.upper_clothing), enabled: true }
        nextSections.lower_clothing = { text: joinUnique(charBuckets.lower_clothing), enabled: true }
      }
      if (includeSet.has('pose')) {
        nextSections.action = { text: joinUnique(charBuckets.action), enabled: true }
      }
      if (includeSet.has('expression')) {
        nextSections.tags = { text: joinUnique(charBuckets.tags), enabled: true }
      }
      if (charBuckets.special.length) {
        nextSections.special = { text: joinUnique(charBuckets.special), enabled: true }
      }
      if (includeSet.has('other') || charBuckets.other.length) {
        nextSections.other = {
          text: includeSet.has('other')
            ? joinUnique(charBuckets.other)
            : joinUnique([nextSections.other.text, ...charBuckets.other]),
          enabled: true,
        }
      }
      targetChar.sections = nextSections
      targetChar.enabled = true
    }
  }

  let stylePrompt = draft.style_prompt
  if (options.applyStyleEdits && (item.style_edits.add.length || item.style_edits.remove.length)) {
    stylePrompt = applyTagEdits(draft.style_prompt, item.style_edits)
  }
  let negativePrompt = draft.negative_prompt
  if (options.applyNegativeEdits && item.negative_edits && (item.negative_edits.add.length || item.negative_edits.remove.length)) {
    negativePrompt = applyTagEdits(draft.negative_prompt, item.negative_edits)
  }
  let width = draft.width
  let height = draft.height
  if (options.autoShape && includeSet.has('camera') && item.shape) {
    const curW = Number(draft.width) || 1024
    const curH = Number(draft.height) || 1024
    const [w, h] = shapeCanvasForTier(curW, curH, item.shape)
    width = String(w)
    height = String(h)
  }
  const mergedRolled: RolledGroupTags = { ...options.previousRolledByGroup }
  for (const g of options.includeGroups) {
    mergedRolled[g] = rolledByGroup[g] ?? []
  }
  return {
    shared_sections: shared,
    character_prompts: characters,
    style_prompt: stylePrompt,
    negative_prompt: negativePrompt,
    width,
    height,
    rolledByGroup: mergedRolled,
  }
}

export function buildStudioRandomItem(
  item: SampleItem,
  recipe: Recipe,
  draft: StudioDraftInput,
  options: StudioApplyOptions,
  recipeRef: RecipeReference,
  comments = true,
): StudioRandomItem {
  const patched = applySampleToStudioDraft(item, recipe, draft, options)
  const prompt = sharedPrompt(patched.shared_sections, comments).trim()
  const characters: CharacterPrompt[] = patched.character_prompts
    .map(person => ({ prompt: effectiveCharacterPrompt(person, comments).trim(), x: person.x, y: person.y }))
    .filter(person => person.prompt.length > 0)
  const sections: PromptSections = {
    version: 1,
    shared: patched.shared_sections,
    characters: patched.character_prompts.map(({ sections: s, x, y, enabled }) => ({
      sections: s, x, y, ...(enabled ? {} : { enabled: false }),
    })),
  }
  const hasSizeChange = options.autoShape && options.includeGroups.includes('camera') && item.shape != null
  return {
    id: item.id,
    prompt,
    ...(characters.length ? { characters } : {}),
    prompt_sections: sections,
    ...(hasSizeChange ? { width: Number(patched.width), height: Number(patched.height) } : {}),
    ...(item.draws.length ? { draws: item.draws } : {}),
    ...(options.applyStyleEdits && (item.style_edits.add.length || item.style_edits.remove.length)
      ? { style_edits: item.style_edits } : {}),
    ...(options.applyNegativeEdits && item.negative_edits && (item.negative_edits.add.length || item.negative_edits.remove.length)
      ? { negative_edits: item.negative_edits } : {}),
    recipe: recipeRef,
  }
}

// --- ComfyUI Scene adapter ---

export interface ComfyApplyOptions {
  includeGroups: readonly PartitionGroup[]
  weightPolicy: WeightPolicy
  includeStyleAdd: boolean
  applyNegativeEdits: boolean
  autoShape: boolean
  targetFigureIndex: number
  previousRolledByGroup?: RolledGroupTags
}

export interface ComfySceneVariantPayload {
  base_prompt?: string
  negative?: string
  quality?: string
  figure_prompts?: string[]
  canvas?: { w: number; h: number; line_width?: number | null }
  draws?: DatasetDraw[]
  recipe?: RecipeReference
}

export interface ComfyMappedItem {
  basePrompt: string
  identityPrompt: string
  actionPrompt: string
  negative: string
  quality: string
  canvas: { w: number; h: number } | null
  rolledByGroup: RolledGroupTags
}

export function mapSampleForComfy(
  item: SampleItem,
  recipe: Recipe,
  base: {
    basePrompt: string
    negative: string
    quality: string
    width: number
    height: number
    hasFigures: boolean
    figurePrompt?: string
    figureAction?: string
  },
  options: ComfyApplyOptions,
): ComfyMappedItem {
  const byId = new Map(recipe.partitions.map(part => [part.id, part]))
  const includeSet = new Set<PartitionGroup>(options.includeGroups)
  const recipeHasOther = recipe.partitions.some(part => resolvePartitionGroup(part, part.id) === 'other')
  const segments = itemSegments(item)
  const rolledByGroup: RolledGroupTags = {}

  for (const [partId, list] of Object.entries(segments)) {
    const group: PartitionGroup = partId === '-rule'
      ? (includeSet.has('other') ? 'other' : (options.includeGroups[0] ?? 'other'))
      : resolvePartitionGroup(byId.get(partId), partId)
    if (partId !== '-rule' && !includeSet.has(group)) continue
    const converted = list.map(tag => convertTagForComfy(tag, options.weightPolicy)).filter(Boolean)
    if (!converted.length) continue
    rolledByGroup[group] = [...(rolledByGroup[group] ?? []), ...converted]
  }

  const comfyStyleEdits = convertEditsForComfy(item.style_edits, options.weightPolicy)
  const styleAdd = options.includeStyleAdd && comfyStyleEdits?.add.length ? comfyStyleEdits.add : []
  const actionHasSelected = COMFY_ACTION_GROUPS.some(g => includeSet.has(g))
  const baseHasSelected = COMFY_BASE_GROUPS.some(g => includeSet.has(g))

  const removeEdits: StyleEdits | undefined = comfyStyleEdits?.remove.length
    ? { add: [], remove: comfyStyleEdits.remove } : undefined
  const quality = removeEdits ? applyTagEdits(base.quality, removeEdits) : base.quality

  const comfyNegEdits = options.applyNegativeEdits
    ? convertEditsForComfy(item.negative_edits, options.weightPolicy) : undefined
  const negative = comfyNegEdits ? applyTagEdits(base.negative, comfyNegEdits) : base.negative

  let basePrompt: string
  let identityPrompt: string
  let actionPrompt: string

  if (base.hasFigures) {
    const actionExtra = actionHasSelected ? styleAdd : []
    const baseExtra = !actionHasSelected && baseHasSelected ? styleAdd : []
    if (actionExtra.length) {
      const target = COMFY_ACTION_GROUPS.find(g => includeSet.has(g))
      if (target) rolledByGroup[target] = [...(rolledByGroup[target] ?? []), ...actionExtra]
    } else if (baseExtra.length) {
      const target = COMFY_BASE_GROUPS.find(g => includeSet.has(g))
      if (target) rolledByGroup[target] = [...(rolledByGroup[target] ?? []), ...baseExtra]
    }
    basePrompt = mergeGroupField(
      base.basePrompt,
      COMFY_BASE_GROUPS,
      includeSet,
      rolledByGroup,
      options.previousRolledByGroup,
      baseExtra,
      recipeHasOther,
    )
    identityPrompt = mergeGroupField(
      base.figurePrompt ?? '',
      ['identity'],
      includeSet,
      rolledByGroup,
      options.previousRolledByGroup,
      [],
      recipeHasOther,
    )
    actionPrompt = mergeGroupField(
      base.figureAction ?? '',
      COMFY_ACTION_GROUPS,
      includeSet,
      rolledByGroup,
      options.previousRolledByGroup,
      actionExtra,
      recipeHasOther,
    )
  } else {
    if (styleAdd.length) {
      const target = ALL_ADAPTER_GROUPS.find(g => includeSet.has(g))
      if (target) rolledByGroup[target] = [...(rolledByGroup[target] ?? []), ...styleAdd]
    }
    basePrompt = mergeGroupField(
      base.basePrompt,
      ALL_ADAPTER_GROUPS,
      includeSet,
      rolledByGroup,
      options.previousRolledByGroup,
      styleAdd,
      recipeHasOther,
    )
    identityPrompt = ''
    actionPrompt = ''
  }

  let canvas: { w: number; h: number } | null = null
  if (options.autoShape && includeSet.has('camera') && item.shape) {
    const [w, h] = shapeCanvasForTier(base.width, base.height, item.shape)
    canvas = { w, h }
  }
  return { basePrompt, identityPrompt, actionPrompt, negative, quality, canvas, rolledByGroup }
}

export function applySampleToComfyDraft(
  item: SampleItem,
  recipe: Recipe,
  draft: SceneDraft,
  options: ComfyApplyOptions,
): { draft: SceneDraft; rolledByGroup: RolledGroupTags } {
  const next: SceneDraft = structuredClone(draft)
  const lockedCanvas = Boolean(next.base) || (!isAnimaCheckpoint(next.sampler.checkpoint) && next.figures.length > 0)
  const idx = next.figures.length > 0 ? Math.min(Math.max(0, options.targetFigureIndex), next.figures.length - 1) : -1
  const targetFigure = idx >= 0 ? next.figures[idx] : undefined
  const mapped = mapSampleForComfy(
    item,
    recipe,
    {
      basePrompt: next.base_prompt,
      negative: next.negative,
      quality: next.quality,
      width: next.canvas.w,
      height: next.canvas.h,
      hasFigures: next.figures.length > 0,
      figurePrompt: targetFigure?.prompt ?? '',
      figureAction: targetFigure?.action ?? '',
    },
    { ...options, autoShape: options.autoShape && !lockedCanvas },
  )

  next.base_prompt = mapped.basePrompt
  next.negative = mapped.negative
  next.quality = mapped.quality
  if (mapped.canvas) {
    next.canvas.w = mapped.canvas.w
    next.canvas.h = mapped.canvas.h
  }
  if (targetFigure) {
    targetFigure.prompt = mapped.identityPrompt
    targetFigure.action = mapped.actionPrompt
  }
  const mergedRolled: RolledGroupTags = { ...options.previousRolledByGroup }
  for (const g of options.includeGroups) {
    mergedRolled[g] = mapped.rolledByGroup[g] ?? []
  }
  return { draft: next, rolledByGroup: mergedRolled }
}

export function buildComfySceneVariant(
  item: SampleItem,
  recipe: Recipe,
  draft: SceneDraft,
  options: ComfyApplyOptions,
  recipeRef: RecipeReference,
): ComfySceneVariantPayload {
  const lockedCanvas = Boolean(draft.base) || (!isAnimaCheckpoint(draft.sampler.checkpoint) && draft.figures.length > 0)
  const targetIdx = draft.figures.length > 0 ? Math.min(Math.max(0, options.targetFigureIndex), draft.figures.length - 1) : -1
  const targetFigure = targetIdx >= 0 ? draft.figures[targetIdx] : undefined
  const mapped = mapSampleForComfy(
    item,
    recipe,
    {
      basePrompt: draft.base_prompt,
      negative: draft.negative,
      quality: draft.quality,
      width: draft.canvas.w,
      height: draft.canvas.h,
      hasFigures: draft.figures.length > 0,
      figurePrompt: targetFigure?.prompt ?? '',
      figureAction: targetFigure?.action ?? '',
    },
    { ...options, autoShape: options.autoShape && !lockedCanvas },
  )
  const figurePrompts = draft.figures.length > 0
    ? draft.figures.map((figure, idx) => (
        idx !== targetIdx
          ? joinPrompt(figure.prompt, figure.action)
          : joinPrompt(mapped.identityPrompt, mapped.actionPrompt)
      ))
    : undefined

  return {
    base_prompt: mapped.basePrompt,
    negative: mapped.negative,
    quality: mapped.quality,
    ...(figurePrompts ? { figure_prompts: figurePrompts } : {}),
    ...(mapped.canvas ? { canvas: { w: mapped.canvas.w, h: mapped.canvas.h, line_width: draft.canvas.line_width ?? null } } : {}),
    ...(item.draws.length ? { draws: item.draws } : {}),
    recipe: recipeRef,
  }
}

/** Merge a stored ComfyRunItem override back onto the run's frozen base scene for editing. */
export function mergeComfyRunVariantScene(
  baseScene: Record<string, unknown>,
  override?: Record<string, unknown> | null,
): Record<string, unknown> {
  if (!override) return baseScene
  const merged = structuredClone(baseScene)
  for (const key of ['base_prompt', 'negative', 'quality'] as const) {
    if (typeof override[key] === 'string') merged[key] = override[key]
  }
  if (override.canvas && typeof override.canvas === 'object') {
    merged.canvas = structuredClone(override.canvas)
  }
  if (Array.isArray(override.figure_prompts) && Array.isArray(merged.figures)) {
    const prompts = override.figure_prompts
    const figures = merged.figures as Record<string, unknown>[]
    if (prompts.length === figures.length) {
      for (let i = 0; i < figures.length; i += 1) {
        if (typeof prompts[i] === 'string') figures[i].prompt = prompts[i]
      }
    }
  }
  return merged
}

export { emptySharedSections }
