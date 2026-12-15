import { useEffect, useRef, useState } from 'react'
import { Dices, SlidersHorizontal, Undo2 } from 'lucide-react'
import { errorText, type WorkspaceApi } from './api'
import {
  CORE_PARTITION_GROUPS,
  PARTITION_GROUP_LABELS,
  defaultIncludeGroups,
  omittedGroupsFromIncluded,
  recipePresentGroups,
  type DatasetDraw,
  type PartitionGroup,
  type Recipe,
  type RecipeSummary,
  type SampleItem,
} from './recipe'
import { compactDrawLabels } from './recipe-adapter'

export const BUILTIN_CHARACTER_ID = '__builtin_character__'
export const BUILTIN_BASIC_ID = '__builtin_basic__'

export interface QuickRollOptions {
  includeGroups: PartitionGroup[]
  autoShape: boolean
}

function readStoredRecipe(target: 'novelai' | 'comfy'): string | null {
  try {
    return window.localStorage.getItem(`nai.recipe.last.${target}`)
  } catch {
    return null
  }
}

function writeStoredRecipe(target: 'novelai' | 'comfy', id: string) {
  try {
    window.localStorage.setItem(`nai.recipe.last.${target}`, id)
  } catch {
    // Ignore restricted storage.
  }
}

export function RecipeQuickRoll({
  api,
  target,
  defaultKeepIdentity,
  canvasLocked = false,
  canUndo,
  disabled = false,
  onRollResult,
  onUndo,
  onOpenEditor,
  refreshToken = 0,
}: {
  api: WorkspaceApi
  target: 'novelai' | 'comfy'
  defaultKeepIdentity: boolean
  canvasLocked?: boolean
  canUndo: boolean
  disabled?: boolean
  onRollResult: (item: SampleItem, recipe: Recipe, options: QuickRollOptions) => void
  onUndo: () => void
  onOpenEditor: (selectedRecipeId: string, includeGroups: PartitionGroup[]) => void
  refreshToken?: number
}) {
  const [list, setList] = useState<RecipeSummary[]>([])
  const [selectedId, setSelectedId] = useState<string>(() => (
    readStoredRecipe(target)
      ?? (defaultKeepIdentity || target === 'comfy' ? BUILTIN_CHARACTER_ID : BUILTIN_BASIC_ID)
  ))
  const [includeGroups, setIncludeGroups] = useState<PartitionGroup[]>(() => defaultIncludeGroups(defaultKeepIdentity))
  const groupsTouched = useRef(false)
  const [autoShape, setAutoShape] = useState(!canvasLocked)
  const [rolling, setRolling] = useState(false)
  const [error, setError] = useState('')
  const [lastDraws, setLastDraws] = useState<DatasetDraw[]>([])
  const [lastRecipeName, setLastRecipeName] = useState('')
  const [presentGroups, setPresentGroups] = useState<Set<PartitionGroup> | null>(null)
  const cache = useRef(new Map<string, Recipe>())
  const initialized = useRef(false)
  const userSelected = useRef(false)
  const controllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    initialized.current = false
    userSelected.current = false
  }, [target])

  useEffect(() => {
    if (!groupsTouched.current) setIncludeGroups(defaultIncludeGroups(defaultKeepIdentity))
  }, [defaultKeepIdentity])

  useEffect(() => {
    cache.current.clear()
    let active = true
    void Promise.all([
      api.listRecipes(),
      initialized.current ? Promise.resolve(null) : api.preferences().catch(() => null),
    ]).then(([recipes, prefs]) => {
      if (!active) return
      setList(recipes)
      const validId = (id: string | null) => (
        id === BUILTIN_CHARACTER_ID
        || id === BUILTIN_BASIC_ID
        || Boolean(id && recipes.some(r => r.id === id))
      )
      const remote = prefs ? (target === 'novelai' ? prefs.last_recipe_novelai : prefs.last_recipe_comfy) : null
      if (remote && validId(remote)) writeStoredRecipe(target, remote)
      const stored = (remote && validId(remote)) ? remote : readStoredRecipe(target)
      if (!initialized.current) {
        initialized.current = true
        if (!userSelected.current) {
          if (stored && validId(stored)) {
            setSelectedId(stored)
          } else if (recipes.length > 0 && target === 'novelai' && !defaultKeepIdentity) {
            setSelectedId(recipes[0].id)
          }
        }
      } else if (!validId(selectedId)) {
        setSelectedId(recipes[0]?.id ?? (target === 'comfy' ? BUILTIN_CHARACTER_ID : BUILTIN_BASIC_ID))
      }
    }).catch(() => undefined)
    return () => { active = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, refreshToken, target])

  useEffect(() => () => { controllerRef.current?.abort() }, [])

  // Preload active recipe partition groups so the chip bar shows which categories exist in this recipe.
  useEffect(() => {
    const controller = new AbortController()
    let active = true
    const cached = cache.current.get(selectedId)
    if (cached) {
      setPresentGroups(recipePresentGroups(cached))
      return () => { active = false; controller.abort() }
    }
    const loader = selectedId === BUILTIN_CHARACTER_ID
      ? api.characterDrawingRecipeTemplate(controller.signal)
      : selectedId === BUILTIN_BASIC_ID
        ? api.basicRecipeTemplate(controller.signal)
        : api.getRecipe(selectedId, controller.signal).then(stored => stored.recipe)
    void loader.then(loaded => {
      if (!active) return
      cache.current.set(selectedId, loaded)
      setPresentGroups(recipePresentGroups(loaded))
    }).catch(() => {
      if (active) setPresentGroups(null)
    })
    return () => { active = false; controller.abort() }
  }, [api, selectedId, refreshToken])

  function selectRecipe(id: string) {
    userSelected.current = true
    setSelectedId(id)
    writeStoredRecipe(target, id)
    void api.updatePreferences(
      target === 'novelai' ? { last_recipe_novelai: id } : { last_recipe_comfy: id },
    ).catch(() => undefined)
  }

  function toggleGroup(group: PartitionGroup) {
    groupsTouched.current = true
    setIncludeGroups(current => (
      current.includes(group)
        ? current.filter(item => item !== group)
        : [...current, group]
    ))
  }

  async function resolveRecipe(id: string, signal: AbortSignal): Promise<{ recipe: Recipe; name: string }> {
    const cached = cache.current.get(id)
    const name = id === BUILTIN_CHARACTER_ID
      ? '内置：角色作图模板'
      : id === BUILTIN_BASIC_ID
        ? '内置：画风全随机模板'
        : list.find(item => item.id === id)?.name || '随机配方'
    if (cached) return { recipe: cached, name }
    let loaded: Recipe
    if (id === BUILTIN_CHARACTER_ID) loaded = await api.characterDrawingRecipeTemplate(signal)
    else if (id === BUILTIN_BASIC_ID) loaded = await api.basicRecipeTemplate(signal)
    else loaded = (await api.getRecipe(id, signal)).recipe
    cache.current.set(id, loaded)
    setPresentGroups(recipePresentGroups(loaded))
    return { recipe: loaded, name }
  }

  const visibleGroups: PartitionGroup[] = presentGroups?.has('other')
    ? [...CORE_PARTITION_GROUPS, 'other']
    : [...CORE_PARTITION_GROUPS]
  const activeCount = visibleGroups.filter(g => includeGroups.includes(g) && (!presentGroups || presentGroups.has(g))).length
  const cameraEnabled = includeGroups.includes('camera')
  const shapeDisabled = rolling || disabled || canvasLocked || !cameraEnabled

  async function roll() {
    if (rolling || disabled || includeGroups.length === 0) return
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    setRolling(true)
    setError('')
    try {
      const { recipe, name } = await resolveRecipe(selectedId, controller.signal)
      const seed = Math.floor(Math.random() * 4294967295)
      const omit = omittedGroupsFromIncluded(includeGroups)
      const result = await api.sampleRecipe(recipe, 1, seed, {
        include_segments: true,
        omit_groups: omit.length ? omit : undefined,
        signal: controller.signal,
      })
      const item = result.items[0]
      if (!item) {
        setError('本次所选分类未抽到可用提示词，请多勾选几个分类或打开模板检查。')
        return
      }
      onRollResult(item, recipe, {
        includeGroups,
        autoShape: autoShape && !canvasLocked && cameraEnabled,
      })
      setLastDraws(item.draws)
      setLastRecipeName(name)
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorText(failure))
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null
        setRolling(false)
      }
    }
  }

  const chips = compactDrawLabels(lastDraws, 7)

  return <div className="quick-roll-bar" role="region" aria-label="随机配方抽卡">
    <div className="quick-roll-controls">
      <select className="quick-roll-select" aria-label="选择随机配方" value={selectedId}
        disabled={rolling || disabled} onChange={event => selectRecipe(event.target.value)}>
        <optgroup label="内置模板">
          <option value={BUILTIN_CHARACTER_ID}>角色作图模板（不含角色特征）</option>
          <option value={BUILTIN_BASIC_ID}>画风全随机模板</option>
        </optgroup>
        {list.length > 0 && <optgroup label="我的配方">
          {list.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </optgroup>}
      </select>
      <label className="quick-roll-check" title={
        canvasLocked ? '底图或骨架模式已锁定画布尺寸'
          : !cameraEnabled ? '勾选「视角」后可按景别自动切换横/竖/方比例'
            : '按配方抽到的景别自动切换横/竖/方比例'
      }>
        <input type="checkbox" checked={autoShape && !canvasLocked && cameraEnabled} disabled={shapeDisabled}
          onChange={event => setAutoShape(event.target.checked)} />
        <span>自动比例</span>
      </label>
      <button className="secondary quick-roll-btn" type="button"
        disabled={rolling || disabled || activeCount === 0}
        title={activeCount === 0 ? '请至少选择一个当前模板包含的随机分类' : undefined}
        onClick={() => void roll()}>
        <Dices size={14} aria-hidden="true" /> {rolling ? '抽卡中…' : '随一下'}
      </button>
      <button className="text-action" type="button" disabled={disabled}
        onClick={() => onOpenEditor(selectedId, includeGroups)}>
        <SlidersHorizontal size={13} aria-hidden="true" /> 编辑模板 / 批量…
      </button>
    </div>
    <div className="recipe-group-chips" role="group" aria-label="选择要随机的内容分类">
      <span className="recipe-group-chips-label">随机：</span>
      {visibleGroups.map(group => {
        const absent = Boolean(presentGroups && !presentGroups.has(group))
        const checked = includeGroups.includes(group) && !absent
        return <button key={group} type="button"
          className={`recipe-group-chip${checked ? ' active' : ''}${absent ? ' absent' : ''}`}
          aria-pressed={checked}
          disabled={rolling || disabled || absent}
          title={
            absent
              ? `当前模板没有「${PARTITION_GROUP_LABELS[group]}」分类的分区`
              : group === 'identity'
                ? '取消勾选可保留当前角色特征/LoRA，避免重复'
                : `点击${checked ? '取消' : '勾选'}随机「${PARTITION_GROUP_LABELS[group]}」（未勾选的部分保持当前内容不变）`
          }
          onClick={() => toggleGroup(group)}>
          {PARTITION_GROUP_LABELS[group]}
        </button>
      })}
    </div>
    {chips.length > 0 && <div className="quick-roll-result" aria-live="polite">
      <span className="quick-roll-source">{lastRecipeName}：</span>
      <span className="quick-roll-chips">{chips.map((label, i) => <span key={i} className="quick-roll-chip">{label}</span>)}</span>
      {canUndo && <button className="text-action" type="button" onClick={() => { onUndo(); setLastDraws([]) }}>
        <Undo2 size={12} aria-hidden="true" /> 撤销
      </button>}
    </div>}
    {error && <p className="alert quick-roll-error" role="alert">{error}</p>}
  </div>
}
