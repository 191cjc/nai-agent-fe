import { adjustPromptTagWeight, normalizedWeight, parsePromptTags, stepPromptWeight, type PromptTag } from './prompt-weights.ts'

export type ScenePromptDialect = 'comfy' | 'novelai'

const COMFY_WEIGHT = /^\((.+):(-?\d+(?:\.\d+)?)\)$/

function sceneTag(tag: PromptTag, dialect: ScenePromptDialect): PromptTag {
  const match = dialect === 'comfy' && COMFY_WEIGHT.exec(tag.source)
  const text = match ? match[1] : tag.text
  if (tag.weight === null || (dialect === 'comfy' && tag.weightRange) || !text.trim()
    || /[\\()[\]{}<>|,\r\n]|::|\/\/|:\s*$|:\s*[+-]?[\d.]+\s*$/.test(text)) {
    return { ...tag, text: tag.source, weight: null, weightRange: null }
  }
  if (!match) return tag
  const end = tag.end - 1
  return { ...tag, text, weight: normalizedWeight(match[2]), weightRange: { start: end - match[2].length, end } }
}

export function parseScenePromptTags(source: string, dialect: ScenePromptDialect): PromptTag[] {
  return parsePromptTags(source).map(tag => sceneTag(tag, dialect))
}

export function adjustScenePromptWeight(source: string, tag: PromptTag, direction: -1 | 1, dialect: ScenePromptDialect): string | null {
  const current = parseScenePromptTags(source, dialect).find(item => item.start === tag.start && item.source === tag.source)
  if (!current || current.weight === null) return null
  if (dialect === 'novelai') return adjustPromptTagWeight(source, current, direction)
  const weight = stepPromptWeight(current.weight, direction)
  const replacement = weight === '1.0' ? current.text : `(${current.text}:${weight})`
  return source.slice(0, current.start) + replacement + source.slice(current.end)
}

export function appendSceneTag(source: string, tag: string, maxLength: number): string | null {
  const separator = !source.trim() || /,\s*$/.test(source) ? '' : ', '
  const next = source + separator + tag
  return next.length <= maxLength ? next : null
}
