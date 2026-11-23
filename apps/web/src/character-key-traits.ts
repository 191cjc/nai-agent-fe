/**
 * Key identity traits and exclusions of a character workflow, and the ComfyUI character
 * preset prompts derived from them. Pure helpers; the workflow stores plain tag text.
 */
import { plainPromptTags } from './prompt-weights.ts'

export const MAX_KEY_TRAITS_LENGTH = 300
export const MAX_AVOID_TRAITS_LENGTH = 500
/** Preset emphasis for key traits (ComfyUI syntax); datasets use NovelAI 1.2 server-side. */
export const PRESET_KEY_WEIGHT = 1.3

/** Lower-cased, weight-free tags, also undoing ComfyUI `(tag:1.3)` weights. */
export function identityTags(text: string): string[] {
  const plain = text.replace(/\(([^():]+):\s*[\d.]+\)/g, '$1')
  return [...new Set(plainPromptTags(plain).map(tag => tag.replace(/_/g, ' ').replace(/\s+/g, ' ').toLowerCase()))]
}

/** Append one tag unless already present (case-insensitive), keeping the user's text. */
export function appendTag(text: string, tag: string): string {
  if (identityTags(text).includes(identityTags(tag)[0] ?? '')) return text
  const current = text.trim().replace(/,+$/, '').trim()
  return current ? `${current}, ${tag.trim()}` : tag.trim()
}

/** ComfyUI preset prompts: traits without NovelAI weights, key traits emphasised in place. */
export function presetPrompts(traits: string, keyTraits: string, avoidTraits: string): { positive: string; negative: string } {
  const key = identityTags(keyTraits)
  const weighted = (tag: string) => `(${tag}:${PRESET_KEY_WEIGHT})`
  const tags = identityTags(traits).map(tag => key.includes(tag) ? weighted(tag) : tag)
  const missing = key.filter(tag => !identityTags(traits).includes(tag)).map(weighted)
  return { positive: [...tags, ...missing].join(', '), negative: identityTags(avoidTraits).join(', ') }
}
