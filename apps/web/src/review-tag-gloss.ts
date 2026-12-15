/** Chinese gloss lookup for review-request tags (the shared prompt dictionary, loaded lazily). */
export type TagGlossary = Readonly<Record<string, string>>

/** The dictionary's gloss for one tag, tolerating case, `_`/space and extra whitespace; null if unknown. */
export function glossTag(glossary: TagGlossary | null, tag: string): string | null {
  if (!glossary) return null
  const plain = tag.trim().toLowerCase().split(/\s+/).join(' ')
  if (!plain) return null
  const get = (k: string) => Object.prototype.hasOwnProperty.call(glossary, k) ? glossary[k] : undefined
  return get(plain) ?? get(plain.replace(/_/g, ' ')) ?? get(plain.replace(/ /g, '_')) ?? null
}

/** Load the shared dictionary once; later callers reuse the same promise. */
let loading: Promise<TagGlossary> | null = null
export function loadTagGlossary(): Promise<TagGlossary> {
  loading ??= import('./prompt-zh').then(module => module.TAG_ZH).catch(error => {
    loading = null
    throw error
  })
  return loading
}
