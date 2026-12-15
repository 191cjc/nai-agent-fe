import type { GenerationView } from './api'
import { optionSlotIds, type DatasetRecipeSnapshot } from './recipe'
import { glossOption } from './recipe-gloss'
import { retainedImageIndexes } from './result-images'

export const ALL_DRAW_SCOPES = 'all'
const LEGACY_SCOPE = 'legacy'
const GROUP_LABELS: Record<string, string> = { '-rule': '规则', '-style': '画风增删', '-meta': '标记' }

export interface DrawChip { scope: string; group: string; groupLabel: string; key: string; label: string; diagnostic: boolean }
export interface DrawChoice { key: string; label: string; tags: string; search: string; disabled?: boolean }
export interface DrawGroup {
  id: string
  scope: string
  scopeLabel: string
  group: string
  label: string
  diagnostic: boolean
  search: string
  /** Slot maps are shared across partitions; never expand their Cartesian product. */
  choices: ReadonlyMap<string, DrawChoice>
}
export interface DrawScope { id: string; label: string; complete: boolean }
export interface DrawCatalog { scopes: DrawScope[]; groups: DrawGroup[]; counts: ReadonlyMap<string, number> }
export interface DrawGroupMatch { group: DrawGroup; keys: readonly string[] | null; count: number }

export const drawIdentity = (scope: string, group: string, key: string) => JSON.stringify([scope, group, key])
const groupIdentity = (scope: string, group: string, diagnostic: boolean) => JSON.stringify([scope, group, diagnostic])
export const drawScope = (job: GenerationView) => (job.parameters.experiment?.item ?? job.parameters.experiment?.studio_item)?.recipe?.snapshot_id ?? LEGACY_SCOPE

/** One option/value/outcome key per job, even when fill draws repeat a value. */
export function drawChips(job: GenerationView): DrawChip[] {
  const chips = new Map<string, DrawChip>()
  const scope = drawScope(job)
  const add = (chip: DrawChip) => chips.set(drawIdentity(scope, chip.group, chip.key), chip)
  for (const draw of (job.parameters.experiment?.item ?? job.parameters.experiment?.studio_item)?.draws ?? []) {
    const groupLabel = GROUP_LABELS[draw.partition] ?? draw.label.split('：')[0]
    const optionText = draw.label.includes('：') ? draw.label.slice(draw.label.indexOf('：') + 1) : draw.label
    const key = draw.option === '-skip' || draw.option === '-removed' ? `${draw.option}:${draw.reason ?? ''}` : draw.option
    add({ scope, group: draw.partition, groupLabel, key,
      label: draw.partition === '-style' && draw.option === 'region-removed' ? '按可见部位移除画风标签' : draw.option === '-removed' ? '被移除' : optionText,
      diagnostic: draw.partition.startsWith('-') || draw.option.startsWith('-') })
    for (const [slot, value] of Object.entries(draw.values ?? {})) {
      add({ scope, group: `${draw.partition}#${slot}`, groupLabel: `${groupLabel} · ${slot}`, key: value, label: value, diagnostic: false })
    }
  }
  return [...chips.values()]
}

/** AND across groups, OR within a group; template scope is checked by the caller. */
export function matchesDraws(chips: readonly DrawChip[], filter: ReadonlyMap<string, ReadonlySet<string>>): boolean {
  for (const [group, keys] of filter) {
    if (keys.size && !chips.some(chip => chip.group === group && keys.has(chip.key))) return false
  }
  return true
}

function choice(key: string, label: string, tags = '', disabled = false, gloss = ''): DrawChoice {
  return { key, label, tags, disabled, search: `${key} ${label} ${tags} ${gloss}`.toLowerCase() }
}

/** Compact full inventory: unique option/value maps, plus small partition references. */
export function drawInventory(snapshots: readonly DatasetRecipeSnapshot[]): DrawCatalog {
  const groups: DrawGroup[] = []
  const scopes = snapshots.map((snapshot, index) => ({ id: snapshot.id, label: `${snapshot.name} · 模板 ${index + 1}`, complete: true }))
  snapshots.forEach((snapshot, scopeOrder) => {
    const scope = snapshot.id
    const scopeLabel = scopes[scopeOrder].label
    const recipe = snapshot.recipe
    const slotChoices = new Map((recipe.slots ?? []).map(slot => [slot.id, new Map(slot.values.map(value => [value.id, choice(value.id, value.label || value.tag, value.tag)]))]))
    const add = (group: string, label: string, choices: ReadonlyMap<string, DrawChoice>, diagnostic = false) => {
      groups.push({ id: groupIdentity(scope, group, diagnostic), scope, scopeLabel, group, label, choices, diagnostic,
        search: `${scopeLabel} ${snapshot.recipe_id} ${group} ${label}`.toLowerCase() })
    }
    const parts = [...recipe.partitions].sort((left, right) => recipe.draw_order.indexOf(left.id) - recipe.draw_order.indexOf(right.id))
    for (const part of parts) {
      const label = part.label || part.id
      add(part.id, label, new Map(part.options.map(option => [option.id,
        choice(option.id, option.label || option.tags || '无（不添加提示词）', option.tags ?? '', option.disabled,
          glossOption(recipe, option).map(item => item.zh ?? '').join(' '))])))
      const usedSlots = new Set(part.options.flatMap(optionSlotIds))
      for (const slot of recipe.slots ?? []) {
        if (usedSlots.has(slot.id)) add(`${part.id}#${slot.id}`, `${label} · ${slot.label || slot.id}`, slotChoices.get(slot.id)!)
      }
    }
    if (recipe.rules?.length) add('-rule', '规则', new Map(recipe.rules.map(rule => [rule.id, choice(rule.id, rule.label || rule.id, '', rule.disabled)])), true)
  })
  return { scopes, groups, counts: new Map() }
}

/** Sparse successful-image hits; inventory zeroes are implicit and never cloned. */
export function countDrawImages(inventory: DrawCatalog, jobs: readonly GenerationView[], index: ReadonlyMap<string, readonly DrawChip[]>, hideDiscarded: boolean): DrawCatalog {
  const scopes = new Map(inventory.scopes.map(scope => [scope.id, scope]))
  const groups = new Map(inventory.groups.map(group => [group.id, group]))
  const addedChoices = new Map<string, Map<string, DrawChoice>>()
  const counts = new Map<string, number>()
  for (const job of jobs) {
    const chips = index.get(job.id) ?? []
    if (!chips.length) continue
    const scope = drawScope(job)
    if (!scopes.has(scope)) scopes.set(scope, { id: scope, label: scope === LEGACY_SCOPE ? '历史抽取记录（无完整模板）' : `${job.parameters.experiment?.item?.recipe?.name ?? '模板'} · 仅抽取记录`, complete: false })
    const count = job.status !== 'succeeded' ? 0 : retainedImageIndexes(job)
      .filter(image => !hideDiscarded || !job.discarded_images?.includes(image)).length
    for (const chip of chips) {
      const groupId = groupIdentity(scope, chip.group, chip.diagnostic)
      let group = groups.get(groupId)
      if (!group || !group.choices.has(chip.key)) {
        let choices = addedChoices.get(groupId)
        if (!choices) {
          choices = new Map(group?.choices)
          addedChoices.set(groupId, choices)
          const scopeLabel = scopes.get(scope)!.label
          group = { id: groupId, scope, scopeLabel, group: chip.group, label: chip.groupLabel, choices, diagnostic: chip.diagnostic,
            search: `${scopeLabel} ${chip.group} ${chip.groupLabel}`.toLowerCase() }
          groups.set(groupId, group)
        }
        choices.set(chip.key, choice(chip.key, chip.label))
      }
      if (count) {
        const identity = drawIdentity(scope, chip.group, chip.key)
        counts.set(identity, (counts.get(identity) ?? 0) + count)
      }
    }
  }
  return { scopes: [...scopes.values()], groups: [...groups.values()], counts }
}

/** Search shared value maps once per distinct remaining query, not once per partition. */
export function findDrawGroups(catalog: DrawCatalog, scope: string, query: string): DrawGroupMatch[] {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const cache = new Map<ReadonlyMap<string, DrawChoice>, Map<string, readonly string[]>>()
  const result: DrawGroupMatch[] = []
  for (const group of catalog.groups) {
    if (scope !== ALL_DRAW_SCOPES && scope !== group.scope) continue
    const remaining = terms.filter(term => !group.search.includes(term))
    if (!remaining.length) { result.push({ group, keys: null, count: group.choices.size }); continue }
    let queries = cache.get(group.choices)
    if (!queries) { queries = new Map(); cache.set(group.choices, queries) }
    const key = JSON.stringify(remaining)
    let keys = queries.get(key)
    if (!keys) {
      keys = [...group.choices.values()].filter(item => remaining.every(term => item.search.includes(term))).map(item => item.key)
      queries.set(key, keys)
    }
    if (keys.length) result.push({ group, keys, count: keys.length })
  }
  return result
}
