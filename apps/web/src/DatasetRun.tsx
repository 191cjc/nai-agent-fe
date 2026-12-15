import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { observer } from 'mobx-react-lite'
import { Download, FileUp, Layers, Plus, RotateCcw, Shuffle, Trash2, Upload, X } from 'lucide-react'
import { ApiFailure, errorText, MAX_EXPERIMENT_NAME, type GenerationView, type WorkspaceApi } from './api'
import { CUSTOM_CATEGORY, MAX_DATASET_ITEMS, MAX_DATASET_PROMPT_LENGTH, RECIPE_CATEGORY, SHAPE_LABELS, datasetItemEditSummary, datasetItemText, datasetItems, itemShape, markEdited, nextCustomId, type DatasetCategory, type DatasetEntry, type ItemShape } from './dataset-run'
import { previewStyle } from './recipe'
import { RecipeEditor, type RecipeDraftResult } from './RecipeEditor'
import { useGlossary } from './GlossaryQuickEdit'
import { translatePrompt } from './prompt-zh'
import { supportsNativeCharacters, type GenerationStore } from './store'
import { defaultDatasetEntries } from './dataset-defaults'
import { ANIMAGINE_QUALITY_PREFIX, buildDatasetZip, downloadZip, experimentJobs, selectedJobs, type DatasetExportProgress } from './dataset-export'
import { characterSnapshotSummary } from './character-summary'
import { downloadText, formatPrompts, parsePrompts } from './prompt-io'
import { PromptEditor } from './PromptEditor'

const CUSTOM: DatasetCategory = { id: CUSTOM_CATEGORY, label: '自定义', description: '手动添加的提示词' }
const RECIPE: DatasetCategory = { id: RECIPE_CATEGORY, label: '随机配方', description: '由随机配方生成；下方灰字为抽到的分区与规则，可按它们在缩略图中筛选' }

// Body-shape and suggestive tags must never be applied to child subjects.
const CHILD_UNSAFE_STYLE = /\b(soft body|supple skin|soft curves|curvy|curvaceous|cleavage|breasts?|skin folds|skin compression|thick thighs|wide hips|sexy|seductive|sensual|erotic|nsfw|lewd|plump|voluptuous|navel|midriff|bare shoulders|thighs)\b/i

const CHILD_CATEGORIES: Record<string, string> = { boy: '男孩（年幼）', girl: '女孩（年幼）' }

const isChild = (entry: DatasetEntry) => entry.draws?.some(draw => draw.partition === '-meta' && draw.option === 'child') ?? false

function childSafetyError(entries: readonly DatasetEntry[], style: string): string {
  const chosen = Object.keys(CHILD_CATEGORIES).filter(category => entries.some(entry => entry.selected && entry.category === category))
  const match = chosen.length ? style.match(CHILD_UNSAFE_STYLE) : null
  if (match) {
    const names = chosen.map(category => `「${CHILD_CATEGORIES[category]}」`).join('、')
    return `已选${names}条目，但画风中含有身体描写类标签「${match[0]}」。这类标签绝不能用于年幼角色：请取消这些条目，或改用去掉身体描写的画风单独批跑。`
  }
  for (const entry of entries) {
    if (!entry.selected || !isChild(entry)) continue
    const unsafe = previewStyle(style, entry.styleEdits).match(CHILD_UNSAFE_STYLE)
    if (unsafe) return `条目 ${entry.id} 是儿童条目，但它的画风中含有身体描写类标签「${unsafe[0]}」。这类标签绝不能用于年幼角色：请删除这些条目或修改画风。`
  }
  return ''
}

function validationError(entries: readonly DatasetEntry[], styles: readonly string[], nativeCharacters?: boolean, negative = ''): string {
  try {
    datasetItems(entries, styles, '', nativeCharacters, undefined, negative)
    return ''
  } catch (error) {
    return error instanceof Error ? error.message : '训练集提示词无效。'
  }
}

/** Category/item picker shared by the style batch page and character LoRA workflow. */
const CATEGORY_PAGE = 200

export const PromptLibrary = observer(({ entries, setEntries, categories, defaults, placeholder, name, allowCharacters, showShape = false }: {
  entries: DatasetEntry[]
  setEntries: Dispatch<SetStateAction<DatasetEntry[]>>
  categories: readonly DatasetCategory[]
  defaults: () => DatasetEntry[]
  placeholder: string
  name: string
  allowCharacters: boolean
  showShape?: boolean
}) => {
  const glossary = useGlossary()
  useEffect(() => { void glossary?.store.ensureLoaded() }, [glossary])
  const [custom, setCustom] = useState('')
  const [shown, setShown] = useState<Record<string, number>>({})
  const [importing, setImporting] = useState(false)
  const [importText, setImportText] = useState('')
  const [importMessage, setImportMessage] = useState('')
  const [importError, setImportError] = useState('')
  const fileInput = useRef<HTMLInputElement>(null)
  const selectedEntries = entries.filter(entry => entry.selected)

  function update(id: string, change: Partial<DatasetEntry>) {
    setEntries(current => current.map(entry => entry.id === id ? { ...entry, ...change } : entry))
  }

  function selectCategory(category: string, value: boolean) {
    setEntries(current => current.map(entry => entry.category === category ? { ...entry, selected: value } : entry))
  }

  function addCustom() {
    const prompt = custom.trim()
    if (!prompt) return
    setEntries(current => [...current, { id: nextCustomId(current), category: CUSTOM_CATEGORY, prompt, selected: true }])
    setCustom('')
  }

  function importPrompts(replace: boolean) {
    setImportMessage('')
    try {
      const { entries: parsed, multi } = parsePrompts(importText, replace ? [] : entries, categories.map(category => category.id), allowCharacters)
      if (replace && !window.confirm(`用导入的 ${parsed.length} 条替换整个列表？当前列表（含内置条目和编辑内容）将被清空，可用「恢复默认」找回内置库。`)) return
      setEntries(current => replace ? parsed : [...current, ...parsePrompts(importText, current, categories.map(category => category.id), allowCharacters).entries])
      setImportError('')
      setImportText('')
      setImporting(false)
      setImportMessage(`已${replace ? '替换为' : '追加'} ${parsed.length} 条提示词${multi ? `（其中多人条目 ${multi} 条）` : ''}，均已勾选。`)
    } catch (error) {
      setImportError(error instanceof Error ? error.message : '导入失败。')
    }
  }

  async function readFile(files: FileList | null) {
    const file = files?.[0]
    if (fileInput.current) fileInput.current.value = ''
    if (!file) return
    if (file.size > 2 * 1024 * 1024) { setImportError('文件超过 2 MB，请拆分后再导入。'); return }
    setImportText(await file.text())
    setImportError('')
  }

  function exportPrompts() {
    const date = new Date().toISOString().slice(0, 10).replaceAll('-', '')
    downloadText(formatPrompts(selectedEntries, `${name}提示词（${selectedEntries.length} 条已选）`), `${name}提示词-${date}.txt`)
    setImportMessage(`已导出 ${selectedEntries.length} 条已选提示词。`)
  }

  return <>
    <fieldset className="dataset-categories">
      <legend>内容提示词列表（已选 {selectedEntries.length} 条）</legend>
      {[...categories, RECIPE, CUSTOM].map(category => {
        const members = entries.filter(entry => entry.category === category.id)
        if (!members.length) return null
        const count = members.filter(entry => entry.selected).length
        const limit = shown[category.id] ?? 0
        return <details className="dataset-category" key={category.id} open={limit > 0}
          onToggle={event => { const open = event.currentTarget.open; setShown(current => ({ ...current, [category.id]: open ? Math.max(current[category.id] ?? 0, CATEGORY_PAGE) : 0 })) }}>
          <summary>
            <input type="checkbox" checked={count === members.length} aria-label={`选择全部「${category.label}」`}
              ref={input => { if (input) input.indeterminate = count > 0 && count < members.length }}
              onClick={event => event.stopPropagation()} onChange={event => selectCategory(category.id, event.target.checked)} />
            <strong>{category.label}</strong><span>{count} / {members.length}</span>
            <span className="prompt-hint">{category.description}</span>
          </summary>
          {limit > 0 && <ul className="dataset-items">{members.slice(0, limit).map(entry => <li key={entry.id} className={entry.selected ? '' : 'muted'}>
            <input type="checkbox" checked={entry.selected} aria-label={`选择提示词 ${entry.id}`}
              onChange={event => update(entry.id, { selected: event.target.checked })} />
            <div className="dataset-item-fields">
              <input type="text" value={entry.prompt} maxLength={MAX_DATASET_PROMPT_LENGTH} spellCheck={false} aria-label={`编辑提示词 ${entry.id}`}
                title={entry.characters?.length ? '共享场景：人数、构图、动作与背景' : undefined}
                onChange={event => setEntries(current => current.map(item => item.id === entry.id ? markEdited(item, event.target.value) : item))} />
              <span className="dataset-item-zh">{showShape && <b>{SHAPE_LABELS[entry.shape ?? itemShape(entry.prompt, entry.characters)]}</b>}{translatePrompt(entry.prompt)}</span>
              {(entry.draws || entry.styleEdits || entry.negativeEdits) && <DrawSummary entry={entry} />}
              {entry.characters?.map((character, person) => <label key={person} className="dataset-item-person"><span>人物 {person + 1}</span>
                <input type="text" value={character} maxLength={MAX_DATASET_PROMPT_LENGTH} spellCheck={false} aria-label={`编辑提示词 ${entry.id} 的人物 ${person + 1}`}
                  onChange={event => update(entry.id, { characters: entry.characters?.map((value, index) => index === person ? event.target.value : value) })} />
                <span className="dataset-item-zh">{translatePrompt(character)}</span></label>)}
            </div>
            <button className="icon-button" type="button" title="移除这条提示词" aria-label={`移除提示词 ${entry.id}`}
              onClick={() => setEntries(current => current.filter(item => item.id !== entry.id))}><Trash2 size={14} /></button>
          </li>)}</ul>}
          {limit > 0 && members.length > limit && <button type="button" className="secondary"
            onClick={() => setShown(current => ({ ...current, [category.id]: limit + CATEGORY_PAGE }))}>
            再显示 {Math.min(CATEGORY_PAGE, members.length - limit)} 条（已显示 {limit} / {members.length}）</button>}
        </details>
      })}
    </fieldset>
    <div className="dataset-custom">
      <input type="text" value={custom} maxLength={MAX_DATASET_PROMPT_LENGTH} spellCheck={false} placeholder={placeholder}
        aria-label="自定义提示词" onChange={event => setCustom(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); addCustom() } }} />
      <button className="secondary" type="button" disabled={!custom.trim()} onClick={addCustom}><Plus size={14} aria-hidden="true" /> 添加</button>
      <button className="text-action" type="button" aria-expanded={importing} onClick={() => { setImporting(value => !value); setImportError('') }}>
        <Upload size={14} aria-hidden="true" /> 批量导入</button>
      <button className="text-action" type="button" disabled={!selectedEntries.length} onClick={exportPrompts}
        title="把已勾选的提示词导出为文本文件，可编辑后再导入"><Download size={14} aria-hidden="true" /> 导出已选</button>
      <button className="text-action" type="button" onClick={() => { if (window.confirm('恢复为内置提示词库？自定义和编辑内容将丢失。')) setEntries(defaults()) }}>
        <RotateCcw size={14} aria-hidden="true" /> 恢复默认</button>
    </div>
    {importing && <div className="dataset-import">
      <label className="field"><span>每行一条提示词{allowCharacters ? '；多人条目在场景行下面逐行写「人物：…」' : ''}；# 开头的行忽略，「# 分类：id」可指定分类</span>
        <textarea value={importText} rows={8} spellCheck={false} aria-label="批量导入的提示词"
          placeholder={allowCharacters
            ? '1girl, solo, portrait, smile, long hair, black hair, brown eyes, white shirt\n2girls, upper body, friends, classroom\n人物：girl, long hair, black hair, brown eyes, navy blue blazer\n人物：girl, short hair, blonde hair, blue eyes, white cardigan'
            : 'portrait, smile, looking at viewer\nfull body, running, park'}
          onChange={event => { setImportText(event.target.value); setImportError('') }} /></label>
      <div className="action-footer">
        <input ref={fileInput} type="file" accept=".txt,text/plain" hidden onChange={event => void readFile(event.target.files)} />
        <button className="secondary" type="button" onClick={() => fileInput.current?.click()}><FileUp size={14} aria-hidden="true" /> 从文件读取</button>
        <span className="action-spacer" />
        <button className="text-action" type="button" onClick={() => { setImporting(false); setImportError('') }}>取消</button>
        <button className="secondary" type="button" disabled={!importText.trim()} onClick={() => importPrompts(true)}>替换列表</button>
        <button className="primary" type="button" disabled={!importText.trim()} onClick={() => importPrompts(false)}><Plus size={14} aria-hidden="true" /> 追加到列表</button>
      </div>
      {importError && <p className="alert" role="alert">{importError}</p>}
    </div>}
    {importMessage && <p className="subtle" role="status">{importMessage}</p>}
  </>
})

/** Style-only dataset batch generator page (character datasets are now created exclusively via Character LoRA Workflow). */
export const DatasetRunConfig = observer(({ generation, api, onOpenSettings }: {
  generation: GenerationStore; api: WorkspaceApi; onOpenSettings?: () => void
}) => {
  const [runName, setRunName] = useState('')
  const [entries, setEntries] = useState<DatasetEntry[]>(defaultDatasetEntries)
  const [autoShape, setAutoShape] = useState(true)
  const [recipeOpen, setRecipeOpen] = useState(false)
  const [recipeMessage, setRecipeMessage] = useState('')
  const runs = generation.runs
  const snapshot = runs.kind === 'dataset' ? runs.snapshot : null
  const draft = generation.draft
  const style = draft.style_prompt
  const negative = draft.negative_prompt
  const selected = entries.filter(entry => entry.selected)
  const shapeCounts = autoShape ? selected.reduce<Record<ItemShape, number>>((counts, entry) => {
    counts[entry.shape ?? itemShape(entry.prompt, entry.characters)] += 1
    return counts
  }, { portrait: 0, square: 0, landscape: 0 }) : null
  const samples = /^\d+$/.test(draft.sample_count) ? Number(draft.sample_count) : null
  const error = !selected.length ? ''
    : childSafetyError(entries, style) || validationError(entries, [style], supportsNativeCharacters(draft.model), negative)
  const locked = generation.operationLocked || generation.activeId !== null || generation.busy || generation.submitUncertain
  const frozenCharacter = snapshot?.character && 'references' in snapshot.character ? snapshot.character : null

  function start() {
    if (locked || error || !selected.length) return
    const started = generation.startDatasetRun(entries, { name: runName, autoShape })
    void started.then(() => { if (!runs.createError && !runs.pendingId && !generation.error) setRunName('') })
  }

  function acceptRecipe(result: RecipeDraftResult) {
    setEntries(current => {
      const base = result.replace ? [] : current
      const taken = new Set(base.map(entry => entry.id))
      const added: DatasetEntry[] = result.items.map(item => {
        let id = item.id
        for (let suffix = 2; taken.has(id); suffix += 1) id = `${item.id}-${suffix}`
        taken.add(id)
        return {
          id, category: RECIPE_CATEGORY, prompt: item.prompt, selected: true, draws: item.draws,
          styleEdits: item.style_edits, negativeEdits: item.negative_edits, recipe: result.recipe, recipeSnapshot: result.snapshot, shape: item.shape ?? null,
        }
      })
      return [...base, ...added]
    })
    setRecipeMessage(`已从配方「${result.recipe.name}」${result.replace ? '替换为' : '追加'} ${result.items.length} 条。`)
  }

  return <div className="page-scroll"><div className="page-container">
    <section id="dataset-run-config" className="comfy-card dataset-run-page" aria-labelledby="dataset-run-config-title"
      onKeyDown={event => { if (event.key === 'Enter' && event.target instanceof HTMLInputElement) event.preventDefault() }}>
      <div className="comfy-card-head">
        <div className="card-head-title">
          <strong id="dataset-run-config-title"><Layers size={15} aria-hidden="true" /> 画风训练集批跑</strong>
          <span className="subtle">固定当前画风，逐条生成画风 LoRA 训练集（角色 LoRA 请使用「角色工作流」）。</span>
        </div>
        {!snapshot && <div className="card-head-actions">
          {onOpenSettings && <button className="secondary" type="button" onClick={onOpenSettings}>
            {draft.model || '未选模型'} · {draft.steps} 步 · 每条 {draft.sample_count} 张
          </button>}
          <button className="primary" type="button" onClick={() => setRecipeOpen(true)}><Shuffle size={14} aria-hidden="true" /> 随机配方…</button>
        </div>}
      </div>

      {snapshot ? <div className="experiment-note" role="status">
        <p>当前服务器正在运行训练集批跑（固定 {snapshot.items?.length ?? 0} 条提示词）。编辑下方草稿不会影响正在运行的任务。</p>
        <p>画风：{snapshot.styles?.length ? snapshot.styles.join(' ｜ ') : snapshot.parameters.style_prompt}</p>
        {frozenCharacter && <p>{characterSnapshotSummary(frozenCharacter)}</p>}
      </div> : <>
        <div className="field">
          <label htmlFor="dataset-style-prompt">本次使用的画风（与出图页同步）</label>
          <PromptEditor id="dataset-style-prompt" label="画风" value={style} rows={2} placeholder="画风、媒介与画质标签"
            onChange={value => generation.setField('style_prompt', value)} />
        </div>
        {recipeMessage && <p className="comfy-notice" role="status">{recipeMessage}</p>}
        <RecipeEditor api={api} open={recipeOpen} onClose={() => setRecipeOpen(false)} style={style} negative={negative} onGenerate={acceptRecipe} />
        <PromptLibrary entries={entries} setEntries={setEntries} categories={[]} defaults={defaultDatasetEntries}
          placeholder="添加自定义内容提示词，例如 1girl, solo, sitting, library" name="画风训练集" allowCharacters showShape={autoShape} />

        <div className="dataset-options-box">
          <label className="check-field">
            <input type="checkbox" checked={autoShape} onChange={event => setAutoShape(event.target.checked)} />
            <span>按构图自动选比例（竖图 832×1216 / 方图 1024×1024 / 横图 1216×832；关闭后使用生成设置中的尺寸）</span>
          </label>
          <details className="hint-details">
            <summary>批跑与比例规则说明</summary>
            <p className="prompt-hint">内容提示词只写画面内容，不含画风和质量词，导出时作为 caption。公共分区和人物卡片不参与批跑；负面提示词、模型、步数、CFG、采样器和每条张数取自当前生成设置。</p>
            <p className="prompt-hint">每条由服务器各自随机种子（续跑保持不变）；服务器按队列顺序执行，关闭页面不会中断，最多 10 个未完成任务。完成后可在「已保存与合集」查看与导出。</p>
          </details>
        </div>

        <div className="experiment-preview" aria-live="polite" aria-atomic="true">
          <p><strong>{selected.length} 条</strong>{samples !== null && samples >= 1 && samples <= 8 && <> × 每条 {samples} 张 = <strong>{selected.length * samples} 张图像</strong></>}
            {selected.length > MAX_DATASET_ITEMS && `（上限 ${MAX_DATASET_ITEMS} 条）`}
            {shapeCounts && <> · 竖图 {shapeCounts.portrait} / 方图 {shapeCounts.square} / 横图 {shapeCounts.landscape}</>}</p>
        </div>

        {error && <p className="alert" role="alert">{error}</p>}
        {generation.error && !generation.submitUncertain && <p className="alert" role="alert">{generation.error}</p>}

        <div className="action-footer dataset-launch-footer">
          <label className="field dataset-name-inline">
            <span>训练集名称（可选）</span>
            <input value={runName} maxLength={MAX_EXPERIMENT_NAME} placeholder="例如：水彩画风 第 1 版"
              onChange={event => setRunName(event.target.value)} />
          </label>
          <button className="primary" type="button" disabled={locked || Boolean(error) || !selected.length || selected.length > MAX_DATASET_ITEMS} onClick={start}>
            <Layers size={15} aria-hidden="true" /> {runs.running ? '加入批跑队列' : '开始画风批跑'}
          </button>
        </div>
      </>}
    </section>
  </div></div>
})

function DrawSummary({ entry }: { entry: DatasetEntry }) {
  const edits = entry.styleEdits
  const negativeEdits = entry.negativeEdits
  const flags = entry.draws?.filter(draw => draw.partition.startsWith('-') || draw.option.startsWith('-')) ?? []
  const edited = entry.draws?.some(draw => draw.partition === '-meta' && draw.option === 'edited')
  return <><span className="dataset-item-draws">
    {flags.map((draw, index) => <i key={index}>{draw.label}</i>)}
    {edits && edits.add.map(tag => <b key={`a${tag}`} className="add">画风+{tag}</b>)}
    {edits && edits.remove.map(tag => <b key={`r${tag}`} className="remove">画风−{tag}</b>)}
    {edited && edits && (edits.add.length > 0 || edits.remove.length > 0) && <em>提示词已修改，画风增删可能已不适用</em>}
  </span>{negativeEdits && (negativeEdits.add.length > 0 || negativeEdits.remove.length > 0) && <span className="dataset-item-draws" aria-label="条目负面提示词增删">
    {negativeEdits.add.map((tag, index) => <b key={`a${index}`} className="add">负面+{tag}</b>)}
    {negativeEdits.remove.map((tag, index) => <b key={`r${index}`} className="remove">负面−{tag}</b>)}
    {edited && <em>提示词已修改，负面增删可能已不适用</em>}
  </span>}</>
}

export type DatasetExportSource =
  | { kind: 'experiment'; id: string }
  | { kind: 'experiments'; ids: readonly string[] }
  | { kind: 'selection'; ids: readonly string[] }

async function sourceJobs(api: WorkspaceApi, source: DatasetExportSource, signal: AbortSignal): Promise<GenerationView[]> {
  if (source.kind === 'selection') return selectedJobs(api, source.ids, signal)
  const ids = source.kind === 'experiment' ? [source.id] : source.ids
  const jobs: GenerationView[] = []
  for (const id of ids) jobs.push(...await experimentJobs(api, id, signal))
  return jobs
}

function zipName(name: string | undefined): string {
  const date = new Date().toISOString().slice(0, 10)
  // eslint-disable-next-line no-control-regex
  const safe = (name ?? '').replace(/[\u0000-\u001f\u007f\\/:*?"<>|]+/g, '_').replace(/\s+/g, ' ').trim().replace(/^\.+/, '').slice(0, 80)
  return safe ? `${safe}-${date}.zip` : `lora-dataset-${date}.zip`
}

export function DatasetExportPanel({ api, source, fileName, onClose }: { api: WorkspaceApi; source: DatasetExportSource; fileName?: string; onClose: () => void }) {
  const [trigger, setTrigger] = useState('')
  const [prefix, setPrefix] = useState('')
  const [characterStyle, setCharacterStyle] = useState(true)
  const [jobs, setJobs] = useState<GenerationView[] | null>(null)
  const [excluded, setExcluded] = useState<ReadonlySet<string>>(new Set())
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState<DatasetExportProgress | null>(null)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])

  async function loadGroups() {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    setRunning(true)
    setError('')
    try {
      if (source.kind !== 'experiment') return
      const loaded = await experimentJobs(api, source.id, current.signal)
      if (controller.current === current) setJobs(loaded)
    } catch (exception) {
      if (!current.signal.aborted) setError(exception instanceof ApiFailure ? errorText(exception) : '读取记录失败，请重试。')
    } finally {
      if (controller.current === current) {
        controller.current = null
        setRunning(false)
      }
    }
  }

  async function run() {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    setRunning(true)
    setError('')
    setMessage('')
    setProgress(null)
    try {
      const all = await sourceJobs(api, source, current.signal)
      const chosen = all.filter(job => !excluded.has(job.id))
      const result = await buildDatasetZip(api, chosen, trigger, prefix, current.signal, setProgress, characterStyle)
      if (current.signal.aborted) return
      const discardedText = result.discarded ? `，已弃置 ${result.discarded} 张未导出` : ''
      if (!result.blob) setError(`没有可导出的图片（跳过 ${result.skipped} 张：失败、已过期或不可用${discardedText}）。`)
      else {
        downloadZip(result.blob, zipName(fileName))
        setMessage(`已导出 ${result.written} 张图片和对应 caption${result.skipped ? `，跳过 ${result.skipped} 张（失败、已过期或不可用）` : ''}${discardedText}。`)
      }
    } catch (exception) {
      if (!current.signal.aborted) setError(exception instanceof ApiFailure ? errorText(exception) : exception instanceof Error ? exception.message : '导出失败，请重试。')
      else setMessage('已取消导出。')
    } finally {
      if (controller.current === current) {
        controller.current = null
        setRunning(false)
      }
    }
  }

  return <div className="dataset-export" role="group" aria-label="导出训练集">
    <label className="field"><span>触发词（可选，加在每个 caption 开头）</span>
      <input type="text" value={trigger} maxLength={100} spellCheck={false} disabled={running} placeholder="例如 mystyle"
        onChange={event => setTrigger(event.target.value)} /></label>
    <label className="check-field"><input type="checkbox" checked={characterStyle} disabled={running}
      onChange={event => setCharacterStyle(event.target.checked)} /> <span>角色训练集：caption 写入每张图使用的画风（默认开启；画风训练集不受影响）</span></label>
    <details className="hint-details">
      <summary>高级选项（SDXL 质量词前缀 / 导出格式说明）{prefix ? ' · 已设前缀' : ''}</summary>
      <label className="field"><span>质量词前缀（仅 SDXL；Anima 请留空）</span>
        <input type="text" value={prefix} maxLength={300} spellCheck={false} disabled={running} placeholder="Anima 请留空"
          onChange={event => setPrefix(event.target.value)} /></label>
      <div className="action-row">
        <button className="text-action" type="button" disabled={running} onClick={() => setPrefix(ANIMAGINE_QUALITY_PREFIX)}>填入 Animagine XL 4.0 预设（仅 SDXL）</button>
        {prefix && <button className="text-action" type="button" disabled={running} onClick={() => setPrefix('')}>清空前缀</button>}
      </div>
      <p className="prompt-hint">caption 示例：{[trigger.trim(), prefix.trim(), '1girl, solo, portrait, smile…'].filter(Boolean).join(', ')}。zip 内为去元数据的 0001.png + 0001.txt，已弃置图片不会导出。</p>
    </details>
    {source.kind === 'experiment' && (jobs === null
      ? <button className="text-action" type="button" disabled={running} onClick={() => void loadGroups()}>按条目筛选导出范围…</button>
      : <details className="dataset-category" open><summary><strong>导出条目</strong><span>{jobs.length - excluded.size} / {jobs.length}</span></summary>
        <ul className="dataset-items">{jobs.map(job => {
          const context = job.parameters.experiment
          return <li key={job.id} className={excluded.has(job.id) ? 'muted' : ''}>
            <input type="checkbox" checked={!excluded.has(job.id)} disabled={running} aria-label={`导出第 ${context?.ordinal ?? '?'} 条`}
              onChange={event => setExcluded(current => {
                const next = new Set(current)
                if (event.target.checked) next.delete(job.id)
                else next.add(job.id)
                return next
              })} />
            <span>第 {context?.ordinal ?? '?'} 条 · {job.status === 'succeeded' ? `${job.image_urls.length} 张` : '无可用图片'} · {context?.item ? datasetItemText(context.item) : ''}
              {context?.item && datasetItemEditSummary(context.item).map(text => <small key={text} className="dataset-item-draws">{text}</small>)}
            </span>
            <span />
          </li>
        })}</ul></details>)}
    {source.kind === 'experiments' && <p className="prompt-hint">将把所选 {source.ids.length} 个训练集合并导出到一个 zip，编号连续。</p>}
    {progress && <p role="status" aria-live="polite">已处理 {progress.processedJobs} / {progress.totalJobs} 条 · 已写入 {progress.written} 张 · 跳过 {progress.skipped} 张 · 已弃置 {progress.discarded} 张</p>}
    {message && <p className="experiment-note" role="status">{message}</p>}
    {error && <p className="alert" role="alert">{error}</p>}
    <div className="action-footer">
      <button className="text-action" type="button" disabled={running} onClick={onClose}>关闭</button>
      {running
        ? <button className="secondary" type="button" onClick={() => controller.current?.abort()}><X size={14} aria-hidden="true" /> 取消导出</button>
        : <button className="primary" type="button" onClick={() => void run()}><Download size={14} aria-hidden="true" /> 导出 zip</button>}
    </div>
  </div>
}
