import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { observer } from 'mobx-react-lite'
import { ChevronDown, ChevronUp, Eye, EyeOff, Languages, Pencil } from 'lucide-react'
import { extractLookupTag, splitPreviewItems } from './glossary'
import { useGlossary } from './GlossaryQuickEdit'
import { adjustPromptTagWeight, formatPromptTags, parsePromptTags, togglePromptTagHidden, type PromptTag } from './prompt-weights'
import { adjustScenePromptWeight, parseScenePromptTags, type ScenePromptDialect } from './scene-prompt'

interface PromptEditorProps {
  id: string
  label: string
  value: string
  placeholder: string
  rows?: number
  maxLength?: number
  onChange: (value: string) => void
  onFocus?: () => void
  scene?: { dialect: ScenePromptDialect; lookup: ReactNode }
}

export const PromptEditor = observer(({ id, label, value, placeholder, rows = 2, maxLength = 3000, onChange, onFocus, scene }: PromptEditorProps) => {
  const glossary = useGlossary()
  const glossaryStore = glossary?.store ?? null
  const showInline = glossaryStore?.showInline ?? false
  const [editing, setEditing] = useState(() => !scene && value.length === 0)
  const [previewOpen, setPreviewOpen] = useState(false)
  const showTextarea = editing || Boolean(scene && !value)
  const [fieldHeight, setFieldHeight] = useState<number | null>(null)
  const [weightError, setWeightError] = useState<{ value: string; text: string } | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const focusOnEdit = useRef(false)
  const dialect = scene?.dialect
  const hasText = value.trim().length > 0
  const needTags = !showTextarea || (previewOpen && hasText)
  const tags = useMemo(
    () => !needTags ? [] : dialect ? parseScenePromptTags(value, dialect) : parsePromptTags(value, true),
    [dialect, needTags, value],
  )
  const previewItems = useMemo(
    () => previewOpen && hasText ? splitPreviewItems(tags) : [],
    [hasText, previewOpen, tags],
  )
  const error = weightError?.value === value ? weightError.text : ''
  const hasOriginalSyntax = tags.some(tag => tag.weight === null)
  const manualOnly = tags.some(tag => tag.manualOnly)

  useEffect(() => {
    if (glossaryStore && (showInline || previewOpen)) {
      void glossaryStore.ensureReady()
    }
  }, [glossaryStore, showInline, previewOpen])

  useLayoutEffect(() => {
    if (editing && focusOnEdit.current) {
      focusOnEdit.current = false
      textareaRef.current?.focus()
    }
  }, [editing])

  function adjust(tag: PromptTag, direction: -1 | 1) {
    const next = dialect ? adjustScenePromptWeight(value, tag, direction, dialect) : adjustPromptTagWeight(value, tag, direction)
    if (next === null) return
    if (next.length > maxLength) {
      setWeightError({ value, text: `调整后将超过 ${maxLength} 字符，请先手动精简提示词。` })
      return
    }
    setWeightError(null)
    onChange(next)
  }

  function toggleHidden(tag: PromptTag) {
    const next = togglePromptTagHidden(value, tag)
    if (next === null) return
    if (next.length > maxLength) {
      setWeightError({ value, text: `隐藏或恢复后将超过 ${maxLength} 字符，请先手动精简提示词。` })
      return
    }
    setWeightError(null)
    onChange(next)
  }

  const editButton = <button className="prompt-manual-edit" type="button" aria-label={`手动编辑${label}`} disabled={showTextarea}
    style={{ visibility: showTextarea ? 'hidden' : undefined }}
    onClick={() => { setWeightError(null); focusOnEdit.current = true; setEditing(true) }}>
    <Pencil size={12} aria-hidden="true" /> 手动编辑
  </button>

  const previewButton = glossaryStore ? <button
    className={previewOpen && hasText ? 'prompt-gloss-toggle active' : 'prompt-gloss-toggle'}
    type="button"
    disabled={!hasText}
    aria-expanded={previewOpen && hasText}
    aria-controls={previewOpen && hasText ? `${id}-gloss-preview` : undefined}
    aria-label={`${previewOpen && hasText ? '收起' : '查看'}${label}中文译文`}
    title={previewOpen && hasText ? '收起中文译文速览' : '展开中文译文速览（可点击词条补录）'}
    onMouseDown={event => { if (showTextarea) event.preventDefault() }}
    onClick={() => {
      const next = !previewOpen
      setPreviewOpen(next)
      if (next) void glossaryStore.ensureReady()
    }}>
    <Languages size={12} aria-hidden="true" /> {previewOpen && hasText ? '收起译文' : '译文'}
  </button> : null

  let translatedCount = 0
  let totalLookupCount = 0
  if (previewOpen && hasText && glossaryStore) {
    for (const item of previewItems) {
      if (!item.key) continue
      totalLookupCount += 1
      if (glossaryStore.lookup(item.key).zh !== null) translatedCount += 1
    }
  }

  const editor = <div className="prompt-editor" role="group" aria-label={label} onFocus={onFocus}>
    {showTextarea ? <textarea ref={textareaRef} id={id} aria-label={label} value={value} maxLength={maxLength} rows={rows}
      onFocus={() => setEditing(true)}
      style={fieldHeight === null ? undefined : { height: fieldHeight }}
      placeholder={placeholder} onBlur={event => {
        // Keep the pending pointer click at the same position when tags replace
        // a short textarea, including after the textarea was manually resized.
        setFieldHeight(event.currentTarget.getBoundingClientRect().height)
        if (scene) { setEditing(false); return }
        const next = formatPromptTags(value)
        if (next.length > maxLength) {
          setWeightError({ value, text: `每行一个标签将超过 ${maxLength} 字符，已保留原文，请手动精简后再编辑。` })
        } else if (next !== value) {
          setWeightError(null)
          onChange(next)
        }
        setEditing(false)
      }}
      onChange={event => { setWeightError(null); onChange(event.target.value) }} />
      : <div className="prompt-tag-view" style={{ height: fieldHeight ?? Math.max(68, rows * 20 + 18) }}>
        {tags.length ? <ul className="prompt-tag-list" aria-label={`${label}标签`}>
          {tags.map((tag, index) => {
            const lookupRaw = glossary ? extractLookupTag(tag.text) : ''
            const hit = lookupRaw && glossaryStore ? glossaryStore.lookup(lookupRaw) : null
            const inlineZh = showInline && hit?.zh ? hit.zh : null
            const tip = hit
              ? (hit.zh
                ? `${hit.zh}（${hit.source === 'custom' ? '共享词条' : '内置词条'}，点击编辑）`
                : '未收录，点击添加到共享词典')
              : undefined
            return <li className={`prompt-tag${tag.weight === null ? ' original' : ''}${tag.hidden ? ' muted' : ''}`} key={index}>
              {lookupRaw && glossary ? <button type="button" className="prompt-tag-body" title={tip}
                aria-label={hit?.zh ? `${tag.text}：${hit.zh}，点击编辑词典` : `${tag.text}，未收录，点击添加翻译`}
                onClick={event => { event.stopPropagation(); glossary.openQuickEdit(lookupRaw, event.currentTarget, tag.text) }}>
                <span className="prompt-tag-text">{tag.text}</span>
                {inlineZh && <span className={hit?.source === 'custom' ? 'prompt-tag-zh custom' : 'prompt-tag-zh'}>{inlineZh}</span>}
              </button> : <span className="prompt-tag-text">{tag.text}</span>}
              {tag.hidden && <span className="prompt-tag-hidden-label">已隐藏</span>}
              <span className="prompt-tag-weight" aria-live="polite" aria-atomic="true"
                title={tag.weight === null ? '保留原文，请手动编辑此表达式' : `权重 ${tag.weight}`}>
                {tag.weight ?? '原文'}
              </span>
              <span className="prompt-weight-controls">
                <button className="prompt-weight-button" type="button" disabled={tag.hidden || tag.weight === null}
                  aria-label={`${label}：${tag.text}，增加权重 0.1`} title="增加权重 0.1" onClick={() => adjust(tag, 1)}>
                  <ChevronUp size={12} aria-hidden="true" />
                </button>
                <button className="prompt-weight-button" type="button" disabled={tag.hidden || tag.weight === null}
                  aria-label={`${label}：${tag.text}，减少权重 0.1`} title="减少权重 0.1" onClick={() => adjust(tag, -1)}>
                  <ChevronDown size={12} aria-hidden="true" />
                </button>
              </span>
              {!scene && <button className="prompt-tag-visibility" type="button" disabled={manualOnly}
                aria-label={`${label}：${tag.hidden ? '恢复' : '隐藏'}${tag.text}`} aria-pressed={Boolean(tag.hidden)}
                title={manualOnly ? '复杂多行或行首标记请手动编辑，保留原文' : tag.hidden ? '恢复此标签' : '暂时隐藏此标签'}
                onClick={() => toggleHidden(tag)}>
                {tag.hidden ? <Eye size={13} aria-hidden="true" /> : <EyeOff size={13} aria-hidden="true" />}
              </button>}
            </li>
          })}
        </ul> : <p className="prompt-tag-placeholder">{placeholder}</p>}
      </div>}
    {previewOpen && hasText && glossaryStore && glossary && <div id={`${id}-gloss-preview`} className="prompt-gloss-preview" aria-label={`${label}中文译文速览`}>
      <div className="prompt-gloss-preview-head">
        <span>
          已译 {translatedCount} / {totalLookupCount}
          {totalLookupCount > translatedCount ? ` · 未收录 ${totalLookupCount - translatedCount}` : ''}
          {(glossaryStore.loading || glossaryStore.builtinLoading) ? '（词典加载中…）' : ''}
        </span>
        {glossaryStore.loadError && <button type="button" className="text-action" onClick={() => void glossaryStore.ensureLoaded(true)}>
          共享词典重试
        </button>}
        <button type="button" className={showInline ? 'text-action active prompt-gloss-inline-switch' : 'text-action prompt-gloss-inline-switch'}
          aria-pressed={showInline} onMouseDown={event => { if (showTextarea) event.preventDefault() }}
          onClick={glossaryStore.toggleShowInline}>
          卡片显译：{showInline ? '开' : '关'}
        </button>
      </div>
      <div className="prompt-gloss-preview-list">
        {previewItems.map((item, index) => {
          const hit = item.key ? glossaryStore.lookup(item.key) : null
          const cls = [
            'prompt-gloss-token',
            item.key ? 'clickable' : '',
            hit?.source === 'custom' ? 'custom' : '',
            item.key && !hit?.zh ? 'missing' : '',
            item.hidden ? 'hidden-tag' : '',
          ].filter(Boolean).join(' ')
          const text = hit?.zh ?? item.display
          const tokenTitle = item.key
            ? (hit?.zh ? `${item.display}（${hit.source === 'custom' ? '共享词条' : '内置词条'}，点击编辑）` : `${item.display}（未收录，点击添加翻译）`)
            : item.display
          return <Fragment key={index}>
            {index > 0 && <span className="prompt-gloss-sep" aria-hidden="true">，</span>}
            {item.key ? <button type="button" className={cls} title={tokenTitle}
              onClick={event => { event.stopPropagation(); glossary.openQuickEdit(item.lookupRaw, event.currentTarget, item.display) }}>
              {text}
            </button> : <span className={cls} title={tokenTitle}>{text}</span>}
          </Fragment>
        })}
      </div>
    </div>}
    {(!scene || error) && <div className="prompt-editor-footer">
      {error ? <p className="prompt-weight-error" role="alert">{error}</p>
        : <span className="prompt-edit-hint" title={manualOnly ? '复杂多行表达式或行首 // 原文保持不变，请手动编辑隐藏标记。' : undefined}>
          {editing ? '失焦后每行一个标签；// 隐藏整行' : manualOnly ? '复杂多行或行首标记保留原文，请手动编辑。' : hasOriginalSyntax ? '复杂语法保留原文，可手动编辑。' : '点击标签可编辑译文；权重每次 0.1'}</span>}
      {!scene && <span className="prompt-footer-actions">{previewButton}{editButton}</span>}
    </div>}
  </div>
  return scene ? <>
    <div className="scene-prompt-heading"><span>{label}</span>{previewButton}{editButton}{scene.lookup}</div>
    {editor}
  </> : editor
})
