/**
 * Temporary per-partition focus for random recipes: hide some options, or draw only some.
 *
 * Focus is editor state, never part of the saved recipe or undo history. Sampling and
 * generation use `applyFocus`, which marks the affected options `disabled` on a copy, so
 * the server needs no new fields and the stored template snapshot shows what was drawn.
 */
import { clone, optionRef, type BulkTarget, type Recipe } from './recipe'

export type FocusMode = 'hide' | 'only'
export interface PartitionFocus { mode: FocusMode; options: string[] }
/** Keyed by partition id. */
export type RecipeFocus = Record<string, PartitionFocus>

/** Drop partitions and options that no longer exist, and entries that do nothing. */
export function pruneFocus(recipe: Recipe, focus: RecipeFocus): RecipeFocus {
  const next: RecipeFocus = {}
  for (const [id, entry] of Object.entries(focus)) {
    const part = recipe.partitions.find(item => item.id === id)
    if (!part) continue
    const known = new Set(part.options.map(option => option.id))
    const options = entry.options.filter(option => known.has(option))
    if (!options.length) continue
    next[id] = { mode: entry.mode, options }
  }
  return next
}

/** Option refs (`partition.option`) the focus keeps out of the draw. */
export function hiddenRefs(recipe: Recipe, focus: RecipeFocus): Set<string> {
  const hidden = new Set<string>()
  for (const [id, entry] of Object.entries(focus)) {
    const part = recipe.partitions.find(item => item.id === id)
    if (!part) continue
    const listed = new Set(entry.options)
    for (const option of part.options) {
      if (entry.mode === 'hide' ? listed.has(option.id) : !listed.has(option.id)) hidden.add(optionRef(id, option.id))
    }
  }
  return hidden
}

/** The recipe actually sampled: a copy with temporarily hidden options disabled. */
export function applyFocus(recipe: Recipe, focus: RecipeFocus): Recipe {
  const hidden = hiddenRefs(recipe, focus)
  if (!hidden.size) return recipe
  const next = clone(recipe)
  for (const part of next.partitions) for (const option of part.options) {
    if (hidden.has(optionRef(part.id, option.id))) option.disabled = true
  }
  return next
}

function byPartition(targets: readonly BulkTarget[]): Map<string, string[]> {
  const groups = new Map<string, string[]>()
  for (const target of targets) {
    const list = groups.get(target.partition) ?? []
    if (!list.includes(target.option)) list.push(target.option)
    groups.set(target.partition, list)
  }
  return groups
}

/**
 * Change the focus for the targets, partition by partition:
 * - `hide`: also hide them (in an "only" partition: take them out of the allowed list);
 * - `only`: in their partitions, draw only these (adds to an existing "only" list);
 * - `show`: undo either for them.
 */
export function changeFocus(recipe: Recipe, focus: RecipeFocus, targets: readonly BulkTarget[], action: FocusMode | 'show'): RecipeFocus {
  const next: RecipeFocus = { ...focus }
  for (const [id, options] of byPartition(targets)) {
    const part = recipe.partitions.find(item => item.id === id)
    if (!part) continue
    const current = next[id]
    if (action === 'only') {
      next[id] = { mode: 'only', options: current?.mode === 'only' ? [...new Set([...current.options, ...options])] : options }
    } else if (action === 'hide') {
      if (current?.mode === 'only') {
        const kept = current.options.filter(option => !options.includes(option))
        next[id] = kept.length ? { mode: 'only', options: kept } : { mode: 'hide', options: part.options.map(option => option.id) }
      } else next[id] = { mode: 'hide', options: [...new Set([...(current?.options ?? []), ...options])] }
    } else if (current) {
      next[id] = current.mode === 'only'
        ? { mode: 'only', options: [...new Set([...current.options, ...options])] }
        : { mode: 'hide', options: current.options.filter(option => !options.includes(option)) }
    }
  }
  return pruneFocus(recipe, next)
}

export function clearFocus(focus: RecipeFocus, partition?: string): RecipeFocus {
  if (partition === undefined) return {}
  const next = { ...focus }
  delete next[partition]
  return next
}

/** Short Chinese description of one partition's focus, e.g. "只抽 2 项" / "隐藏 3 项". */
export function describeFocus(recipe: Recipe, partition: string, entry: PartitionFocus): string {
  const part = recipe.partitions.find(item => item.id === partition)
  const names = entry.options.map(id => {
    const option = part?.options.find(item => item.id === id)
    return option?.none ? '无' : option?.label || option?.tags || id
  })
  const shown = names.slice(0, 4).join('、') + (names.length > 4 ? ` 等 ${names.length} 项` : '')
  if (entry.mode === 'only') return `只抽 ${shown}`
  return `隐藏 ${shown}`
}
