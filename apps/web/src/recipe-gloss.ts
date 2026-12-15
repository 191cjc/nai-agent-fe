// Chinese glossary lookups for recipe options and tags.
// Kept separate from recipe.ts so the entry bundle never statically imports the
// 3,000+ line prompt-zh dictionary; import only from lazy-loaded views.
import { normalizeGlossaryTag, ownGet } from './glossary.ts'
import { getActiveCustomGlossary } from './glossary-store.ts'
import { TAG_ZH } from './prompt-zh'
import {
  ORIGINAL_PROMPT_PLACEHOLDER,
  SLOT_PLACEHOLDER,
  displayOptionTags,
  plainStyleTag,
  plainTag,
  styleTagKey,
  tagKey,
  type Recipe,
  type RecipeOption,
} from './recipe'

/** Gloss of one plain tag: recipe glossary, then shared custom glossary, then built-in dictionary. */
export function glossTag(recipe: Recipe, tag: string): string | null {
  const plain = plainTag(tag)
  const key = tagKey(plain)
  const normalized = normalizeGlossaryTag(plain)
  if (!key && !normalized) return null
  return ownGet(recipe.glossary, key)
    ?? ownGet(recipe.glossary, normalized)
    ?? ownGet(recipe.glossary, plain)
    ?? ownGet(getActiveCustomGlossary(), normalized || key)
    ?? ownGet(TAG_ZH, normalized || key)
}

/** Tags of a text with `{slot}` placeholders substituted by a representative word. */
function glossTemplate(recipe: Recipe, text: string): Array<{ tag: string; zh: string | null }> {
  return displayOptionTags(text).map(tag => {
    const plain = plainStyleTag(tag.replace(SLOT_PLACEHOLDER, '').trim())
    const placeholder = /\{([a-z0-9-]+)\}/.exec(tag)
    const slot = placeholder ? recipe.slots?.find(item => item.id === placeholder[1]) : undefined
    const base = glossTag(recipe, plain)
    return { tag, zh: base === null ? null : `${slot ? `[${slot.label || slot.id}]` : ''}${base}` }
  })
}

export function glossOption(recipe: Recipe, option: RecipeOption): Array<{ tag: string; zh: string | null }> {
  return glossTemplate(recipe, option.tags ?? '').map(item => {
    const binding = option.attributes?.find(attribute => styleTagKey(attribute.target) === styleTagKey(item.tag))
    const slot = binding ? recipe.slots?.find(value => value.id === binding.slot) : undefined
    return slot && item.zh !== null ? { ...item, zh: `[${slot.label || slot.id}]${item.zh}` } : item
  })
}

/** Every English tag in the recipe that has no gloss (deduplicated, placeholders removed). */
export function missingGlosses(recipe: Recipe): string[] {
  const missing = new Set<string>()
  const check = (tag: string) => {
    const plain = plainStyleTag(tag.replace(SLOT_PLACEHOLDER, '').replaceAll(ORIGINAL_PROMPT_PLACEHOLDER, '').trim())
    if (plain && glossTag(recipe, plain) === null) missing.add(plain)
  }
  for (const part of recipe.partitions) {
    for (const option of part.options) {
      displayOptionTags(option.tags ?? '').forEach(check)
      for (const key of ['content_add', 'remove_tags', 'style_add', 'style_remove', 'negative_add', 'negative_remove'] as const) option.effects?.[key]?.flatMap(displayOptionTags).forEach(check)
      option.style_add_templates?.forEach(template => displayOptionTags(template.replaceAll(ORIGINAL_PROMPT_PLACEHOLDER, '')).forEach(check))
    }
  }
  for (const rule of recipe.rules ?? []) {
    for (const key of ['content_add', 'remove_tags', 'style_add', 'style_remove', 'negative_add', 'negative_remove'] as const) rule.effects[key]?.flatMap(displayOptionTags).forEach(check)
  }
  for (const slot of recipe.slots ?? []) for (const value of slot.values) check(value.tag)
  for (const binding of recipe.style_tags ?? []) check(binding.tag)
  return [...missing]
}
