import type { DatasetRecipeSnapshot } from './recipe'

// Match the bounded create/detail contract; the server also checks normalized recipes.
export const MAX_RECIPE_SNAPSHOTS = 16
const MAX_RECIPE_CHARS = 1048576
const MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

const optionalText = (value: unknown) => value === undefined || typeof value === 'string'
const id = (value: unknown) => typeof value === 'string' && /^[a-z0-9][a-z0-9-]{0,63}$/.test(value)

/** Validate fields used by the catalog before treating the first page as usable. */
export function isRecipeSnapshotList(value: unknown): value is DatasetRecipeSnapshot[] {
  if (!Array.isArray(value) || value.length > MAX_RECIPE_SNAPSHOTS) return false
  const seen = new Set<string>()
  for (const snapshot of value) {
    if (!object(snapshot) || typeof snapshot.id !== 'string' || !UUID.test(snapshot.id) || seen.has(snapshot.id)
      || typeof snapshot.recipe_id !== 'string' || !UUID.test(snapshot.recipe_id)
      || typeof snapshot.name !== 'string' || !snapshot.name.trim() || snapshot.name.length > 100) return false
    seen.add(snapshot.id)
    const recipe = snapshot.recipe
    if (!object(recipe) || recipe.version !== 1 || !Array.isArray(recipe.partitions) || !recipe.partitions.length
      || recipe.partitions.length > 40 || !Array.isArray(recipe.draw_order) || !recipe.draw_order.every(id)
      || (recipe.glossary !== undefined && (!object(recipe.glossary) || !Object.values(recipe.glossary).every(item => typeof item === 'string')))) return false
    let options = 0
    for (const part of recipe.partitions) {
      if (!object(part) || !id(part.id) || !optionalText(part.label) || !Array.isArray(part.options)
        || !part.options.length || part.options.length > 200) return false
      options += part.options.length
      for (const option of part.options) {
        if (!object(option) || !id(option.id) || !optionalText(option.label) || !optionalText(option.tags)
          || (option.slots !== undefined && !object(option.slots))
          || (option.attributes !== undefined && (!Array.isArray(option.attributes) || !option.attributes.every(attribute =>
            object(attribute) && id(attribute.slot) && typeof attribute.target === 'string')))) return false
      }
    }
    if (options > 4000) return false
    if (recipe.slots !== undefined && (!Array.isArray(recipe.slots) || recipe.slots.length > 20 || !recipe.slots.every(slot =>
      object(slot) && id(slot.id) && optionalText(slot.label) && Array.isArray(slot.values) && slot.values.length <= 100
      && slot.values.every(item => object(item) && id(item.id) && optionalText(item.label) && typeof item.tag === 'string')))) return false
    if (recipe.rules !== undefined && (!Array.isArray(recipe.rules) || recipe.rules.length > 100 || !recipe.rules.every(rule =>
      object(rule) && id(rule.id) && optionalText(rule.label)))) return false
  }
  try { validateRecipeSnapshotBudget(value as DatasetRecipeSnapshot[]) } catch { return false }
  return true
}

export function validateRecipeSnapshotBudget(snapshots: readonly DatasetRecipeSnapshot[]): void {
  if (snapshots.length > MAX_RECIPE_SNAPSHOTS) throw new Error(`一个训练集最多使用 ${MAX_RECIPE_SNAPSHOTS} 个模板版本，请减少已选版本或分批运行。`)
  if (snapshots.some(snapshot => JSON.stringify(snapshot.recipe).length > MAX_RECIPE_CHARS)) {
    throw new Error('单个模板快照过大，请精简模板或分批运行。')
  }
  if (new TextEncoder().encode(JSON.stringify(snapshots)).byteLength > MAX_SNAPSHOT_BYTES) {
    throw new Error('训练集的模板快照合计超过 4 MiB，请减少已选模板版本或分批运行。')
  }
}
