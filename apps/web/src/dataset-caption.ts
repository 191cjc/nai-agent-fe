// Training-caption builders shared by the zip export, server training and review UI.
// Pure logic only: loaded directly by `node --test` (no runtime-effect imports).
import type { CaptionTagEdit, GenerationRequest } from './api'
import { applyCaptionTagEdit } from './caption-tag-edits.ts'
import { compilePromptComments, plainPromptTags as captionTags } from './prompt-weights.ts'

/**
 * Style tags that describe how a character image was drawn. Comment lines, negative-weighted
 * groups (things the image avoids), artist tags and NovelAI weight syntax are dropped.
 */
export function styleCaptionTags(style: string): string[] {
  return captionTags(compilePromptComments(style)).filter(tag => !/^artist:/i.test(tag))
}

/** Animagine XL 4.0 quality tags; captioned so the base model's quality prompt recalls the style. */
export const ANIMAGINE_QUALITY_PREFIX = 'masterpiece, high score, great score, absurdres'

/**
 * NoobAI-XL quality tags (also what the ComfyUI workflows prompt with). Year, rating and
 * aesthetic tags are left out on purpose: they would bind to the style.
 */
export const NOOBAI_QUALITY_PREFIX = 'masterpiece, best quality, newest, absurdres, highres'

/** Content tags of a group's training caption, derived from its frozen item (no trigger, prefix or style). */
function derivedContentTags(parameters: GenerationRequest): { tags: string[]; traits: Set<string> } {
  const item = parameters.experiment?.kind === 'dataset' ? parameters.experiment.item : undefined
  const compile = parameters.prompt_comments === true && !parameters.prompt_sections
  // Multi-person items caption the scene plus every person; the bare per-person gender
  // word NovelAI expects at the start of a character prompt is not a Danbooru tag.
  const people = (item?.characters ?? []).map(character => captionTags(character.prompt)
    .filter(tag => !/^(girl|boy|other)$/i.test(tag)).join(', '))
  const sources = item ? [item.prompt, ...people] : [
    compile ? compilePromptComments(parameters.positive_prompt) : parameters.positive_prompt,
    ...parameters.character_prompts.map(character => compile ? compilePromptComments(character.prompt) : character.prompt),
  ]
  // Character groups prefix fixed traits before the item; those must bind to the trigger
  // word, so they never appear in captions even if an item repeats one of them.
  const traits = item && parameters.reference
    ? new Set(captionTags(parameters.positive_prompt.trim().slice(0, -item.prompt.trim().length || undefined)))
    : new Set<string>()
  return { tags: [...new Set(sources.flatMap(captionTags).filter(tag => !traits.has(tag)))], traits }
}

/**
 * The editable 「训练词」 of a group: its owner override, else the content tags derived from
 * the frozen item. Trigger, shared prefix and (character sets) style are added on export.
 */
export function contentCaption(parameters: GenerationRequest, override?: string | null): string {
  return override ?? derivedContentTags(parameters).tags.join(', ')
}

/**
 * Caption order: trigger, optional shared prefix (quality tags), then content tags.
 * The prefix is user text for every image; style and trait tags are never added.
 * An owner override replaces the derived content tags verbatim (traits are not filtered).
 * An accepted per-image edit then removes exact content tags and appends new ones.
 */
export function datasetCaption(
  parameters: GenerationRequest, trigger: string, prefix = '', includeCharacterStyle = true,
  override?: string | null, edit?: CaptionTagEdit | null,
): string {
  const item = parameters.experiment?.kind === 'dataset' ? parameters.experiment.item : undefined
  const { tags: derived, traits } = derivedContentTags(parameters)
  const tags = override ? captionTags(override) : derived
  const lead = [trigger.trim(), ...captionTags(prefix)].filter(Boolean)
  // Character groups vary the drawing style on purpose (style pool); naming it keeps
  // those looks off the character. Style-LoRA groups never caption their style.
  const style = item && parameters.reference && includeCharacterStyle
    ? styleCaptionTags(parameters.style_prompt).filter(tag => !traits.has(tag))
    : []
  // Per-image edits apply after the group caption; the lead and style cannot be removed.
  return applyCaptionTagEdit([...lead, ...style], tags, edit).join(', ')
}
