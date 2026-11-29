import type { GenerationView } from './api'
import { parsePromptTags, compilePromptComments } from './prompt-weights.ts'

/** One NovelAI character as the repaint sees it (sorted left to right). */
export interface BaseCharacter { x: number; prompt: string; preset: string | null }
export interface RepaintSource { characters: BaseCharacter[]; basePrompt: string }
export interface PresetLike { id: string; positive: string; trigger: string }

const round = (value: number) => Math.round(value * 100) / 100

/**
 * NovelAI prompt -> ComfyUI (SD) prompt: ``1.4::tag::`` and ``{tag}`` / ``[tag]`` become
 * ``(tag:w)``; negative-weight tags are dropped (SD cannot express them).
 */
export function novelaiToSd(source: string): string {
  const out: string[] = []
  for (const tag of parsePromptTags(source)) {
    let text = tag.text.trim()
    let weight = tag.weight === null ? 1 : Number(tag.weight)
    if (tag.weight === null) {
      while (/^\{.*\}$/s.test(text)) { text = text.slice(1, -1).trim(); weight *= 1.05 }
      while (/^\[.*\]$/s.test(text)) { text = text.slice(1, -1).trim(); weight /= 1.05 }
    }
    if (!Number.isFinite(weight) || weight <= 0) continue
    for (const part of text.split(',').map(item => item.trim().replace(/[{}[\]]|::/g, '').trim()).filter(Boolean)) {
      out.push(Math.abs(weight - 1) < 0.005 ? part : `(${part}:${round(weight)})`)
    }
  }
  return out.join(', ')
}

/** Plain lower-case tag names without weights (for matching). */
export function tagNames(text: string): string[] {
  return text.split(',').map(tag => tag.trim().replace(/^\((.+):[\d.]+\)$/, '$1').replace(/^[\d.]+::(.+?)::$/, '$1')
    .replace(/[{}[\]()]/g, '').replace(/_/g, ' ').trim().toLowerCase()).filter(Boolean)
}

/**
 * Pick a character preset for each character: share of the preset's feature tags found in
 * the character prompt (or its trigger / LoRA tag present). Each preset is used at most
 * once, best scores first; below half of the features there is no match.
 */
export function matchPresets(prompts: string[], presets: PresetLike[]): (string | null)[] {
  const scored: { character: number; preset: string; score: number }[] = []
  prompts.forEach((prompt, character) => {
    const tags = new Set(tagNames(prompt))
    for (const preset of presets) {
      const features = tagNames(preset.positive)
      const trigger = preset.trigger.trim().toLowerCase()
      const shared = features.filter(tag => tags.has(tag)).length
      const score = trigger && tags.has(trigger) ? 2 : features.length ? shared / features.length : 0
      if (score >= 0.5) scored.push({ character, preset: preset.id, score })
    }
  })
  scored.sort((a, b) => b.score - a.score)
  const result: (string | null)[] = prompts.map(() => null)
  const used = new Set<string>()
  for (const item of scored) {
    if (result[item.character] !== null || used.has(item.preset)) continue
    result[item.character] = item.preset
    used.add(item.preset)
  }
  return result
}

/** NovelAI characters (prompts converted, left to right) and the scene prompt of a job. */
export function repaintSource(job: GenerationView, presets: PresetLike[]): RepaintSource {
  const parameters = job.parameters
  const comments = parameters.prompt_comments === true
  const clean = (text: string) => novelaiToSd(comments ? compilePromptComments(text) : text)
  const raw = (parameters.character_prompts ?? []).filter(character => character.prompt.trim())
  const prompts = raw.map(character => clean(character.prompt))
  const matched = matchPresets(prompts, presets)
  const characters = raw.map((character, index) => ({
    x: parameters.auto_character_position || typeof character.x !== 'number' ? (index + 0.5) / raw.length : character.x,
    prompt: prompts[index], preset: matched[index],
  })).sort((a, b) => a.x - b.x)
  return { characters: characters.length ? characters : [{ x: 0.5, prompt: '', preset: null }], basePrompt: clean(parameters.positive_prompt) }
}
