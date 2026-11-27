import type { GenerationView } from './api'

/** NovelAI characters left to right (manual x; auto placement keeps prompt order). */
export function characterXs(job: GenerationView): number[] {
  const parameters = job.parameters
  const characters = parameters.character_prompts ?? []
  if (!characters.length) return [0.5]
  return characters.map((character, index) => parameters.auto_character_position ? (index + 0.5) / characters.length : character.x ?? (index + 0.5) / characters.length)
    .sort((a, b) => a - b)
}
