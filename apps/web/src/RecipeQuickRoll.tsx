import { useEffect, useRef, useState } from 'react'
import { Dices, Shuffle, Undo2 } from 'lucide-react'
import { errorText, type WorkspaceApi } from './api'
import type { DatasetDraw, PartitionGroup, Recipe, RecipeSummary, SampleItem } from './recipe'
import { compactDrawLabels } from './recipe-adapter'

export const BUILTIN_CHARACTER_ID = '__builtin_character__'
export const BUILTIN_BASIC_ID = '__builtin_basic__'

export interface QuickRollOptions {
  keepIdentity: boolean
  autoShape: boolean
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
  onOpenEditor: (selectedRecipeId: string) => void
  refreshToken?: number
}) {
  const [list, setList] = useState<RecipeSummary[]>([])
  const [selectedId, setSelectedId] = useState<string>(() => (
    defaultKeepIdentity || target === 'comfy' ? BUILTIN_CHARACTER_ID : BUILTIN_BASIC_ID
  ))
  const [keepIdentity, setKeepIdentity] = useState(defaultKeepIdentity)
  const keepTouched = useRef(false)
  const [autoShape, setAutoShape] = useState(!canvasLocked)
  const [rolling, setRolling] = useState(false)
  const [error, setError] = useState('')
  const [lastDraws, setLastDraws] = useState<DatasetDraw[]>([])
  const [lastRecipeName, setLastRecipeName] = useState('')
  const cache = useRef(new Map<string, Recipe>())
  const initialized = useRef(false)
  const controllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    cache.current.clear()
    let active = true
    void api.listRecipes().then(recipes => {
      if (!active) return
      setList(recipes)
      if (!initialized.current) {
        initialized.current = true
        if (recipes.length > 0 && target === 'novelai' && !defaultKeepIdentity) {
          setSelectedId(recipes[0].id)
        }
      } else if (
        selectedId !== BUILTIN_CHARACTER_ID
        && selectedId !== BUILTIN_BASIC_ID
        && !recipes.some(r => r.id === selectedId)
      ) {
        setSelectedId(recipes[0]?.id ?? (target === 'comfy' ? BUILTIN_CHARACTER_ID : BUILTIN_BASIC_ID))
      }
    }).catch(() => undefined)
    return () => { active = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, refreshToken])

  useEffect(() => {
    if (!keepTouched.current) setKeepIdentity(defaultKeepIdentity)
  }, [defaultKeepIdentity])

  useEffect(() => () => { controllerRef.current?.abort() }, [])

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
    return { recipe: loaded, name }
  }

  async function roll() {
    if (rolling || disabled) return
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    setRolling(true)
    setError('')
    try {
      const { recipe, name } = await resolveRecipe(selectedId, controller.signal)
      const seed = Math.floor(Math.random() * 4294967295)
      const omit: PartitionGroup[] | undefined = keepIdentity ? ['identity'] : undefined
      const result = await api.sampleRecipe(recipe, 1, seed, {
        include_segments: true,
        omit_groups: omit,
        signal: controller.signal,
      })
      const item = result.items[0]
      if (!item) {
        setError('本次未抽到可用提示词，请打开配方检查或放宽条件。')
        return
      }
      onRollResult(item, recipe, { keepIdentity, autoShape: autoShape && !canvasLocked })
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
        disabled={rolling || disabled} onChange={event => setSelectedId(event.target.value)}>
        <optgroup label="内置模板">
          <option value={BUILTIN_CHARACTER_ID}>角色作图模板（跳过外貌）</option>
          <option value={BUILTIN_BASIC_ID}>画风全随机模板</option>
        </optgroup>
        {list.length > 0 && <optgroup label="我的配方">
          {list.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </optgroup>}
      </select>
      <label className="quick-roll-check" title="勾选后保留当前已填角色外观/LoRA特征，只随机服装、动作、表情和场景">
        <input type="checkbox" checked={keepIdentity} disabled={rolling || disabled}
          onChange={event => { keepTouched.current = true; setKeepIdentity(event.target.checked) }} />
        <span>保留外貌</span>
      </label>
      <label className="quick-roll-check" title={canvasLocked ? '底图或骨架模式已锁定画布尺寸' : '按配方抽到的景别自动切换横/竖/方比例'}>
        <input type="checkbox" checked={autoShape && !canvasLocked} disabled={rolling || disabled || canvasLocked}
          onChange={event => setAutoShape(event.target.checked)} />
        <span>自动比例</span>
      </label>
      <button className="secondary quick-roll-btn" type="button" disabled={rolling || disabled} onClick={() => void roll()}>
        <Dices size={14} aria-hidden="true" /> {rolling ? '抽卡中…' : '随一下'}
      </button>
      <button className="text-action" type="button" disabled={disabled} onClick={() => onOpenEditor(selectedId)}>
        <Shuffle size={13} aria-hidden="true" /> 配方 / 批量…
      </button>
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
