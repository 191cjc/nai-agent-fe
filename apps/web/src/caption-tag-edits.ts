// Per-image training-word edits from accepted review requests. Pure logic only:
// no imports with runtime effects, so `node --test` loads this module directly.
import type { CaptionTagEdit, GenerationView } from './api'

/** The accepted edits of one original image index, if any. */
export function imageTagEdit(job: Pick<GenerationView, 'caption_tag_edits'>, index: number): CaptionTagEdit | null {
  const edit = job.caption_tag_edits?.[String(index)]
  return edit && (edit.add?.length || edit.remove?.length) ? edit : null
}

/**
 * Final caption tags: the protected lead (trigger, shared prefix, character style) always
 * stays first; content tags exactly matching a removed tag are dropped; added tags not
 * already present are appended in order. Duplicates collapse to their first position.
 */
export function applyCaptionTagEdit(
  protectedTags: readonly string[], content: readonly string[], edit?: CaptionTagEdit | null,
): string[] {
  const lead = protectedTags.map(tag => tag.trim()).filter(Boolean)
  const kept = new Set(lead)
  const removed = new Set((edit?.remove ?? []).map(tag => tag.trim()).filter(tag => tag && !kept.has(tag)))
  const result = new Set(lead)
  for (const tag of content) {
    const text = tag.trim()
    if (text && !removed.has(text)) result.add(text)
  }
  for (const tag of edit?.add ?? []) {
    const text = tag.trim()
    if (text) result.add(text)
  }
  return [...result]
}
