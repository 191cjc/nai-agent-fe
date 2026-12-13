import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { Plus, Search, X } from 'lucide-react'
import { ApiFailure, errorText, type TagCandidate } from './api'
import type { ComfyApi } from './comfy-api'
import { PromptEditor } from './PromptEditor'
import { appendSceneTag, type ScenePromptDialect } from './scene-prompt'
import './scene-prompt.css'

interface ScenePromptFieldProps {
  client: Pick<ComfyApi, 'search'>
  label: string
  value: string
  onChange: (value: string) => void
  maxLength: number
  rows: number
  placeholder?: string
  dialect?: ScenePromptDialect
}

export function ScenePromptField({ client, label, value, onChange, maxLength, rows, placeholder = '', dialect = 'comfy' }: ScenePromptFieldProps) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  const field = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function outside(event: MouseEvent) {
      if (event.target instanceof Node && !field.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('click', outside)
    return () => document.removeEventListener('click', outside)
  }, [open])

  const lookup = <button ref={opener} className="text-action" type="button" aria-label={`${open ? '关闭' : ''}搜索${label}标签`}
    aria-expanded={open} aria-controls={open ? `${id}-lookup` : undefined} onClick={() => setOpen(!open)}>
    {open ? <X size={14} aria-hidden="true" /> : <Search size={14} aria-hidden="true" />}{open ? '收起' : '查词'}
  </button>
  return <div className="field comfy-text-field scene-prompt" ref={field} onKeyDown={event => {
    if (!open || event.key !== 'Escape' || event.nativeEvent.isComposing) return
    event.preventDefault()
    event.stopPropagation()
    setOpen(false)
    opener.current?.focus()
  }}>
    <PromptEditor id={id} label={label} value={value} onChange={onChange} maxLength={maxLength} rows={rows}
      placeholder={placeholder} scene={{ dialect, lookup }} />
    {open && <SceneTagSearch key={`${dialect}-${label}`} id={`${id}-lookup`} client={client} label={label}
      value={value} onChange={onChange} maxLength={maxLength} />}
  </div>
}

function SceneTagSearch({ id, client, label, value, onChange, maxLength }: Omit<ScenePromptFieldProps, 'rows'> & { id: string }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<TagCandidate[] | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [retryUntil, setRetryUntil] = useState(0)
  const pending = useRef<AbortController | null>(null)
  const disabled = loading || !!retryUntil || !query.trim() || query.trim().length > 100

  useLayoutEffect(() => () => pending.current?.abort(), [])
  useEffect(() => {
    if (!retryUntil) return
    const timer = setTimeout(() => { setRetryUntil(0); setError('') }, retryUntil - Date.now())
    return () => clearTimeout(timer)
  }, [retryUntil])

  async function search() {
    if (disabled || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setError('')
    setResults(null)
    setLoading(true)
    try {
      const response = await client.search(query.trim(), controller.signal)
      if (!controller.signal.aborted) setResults(response.results)
    } catch (failure) {
      if (controller.signal.aborted) return
      setError(errorText(failure))
      if (failure instanceof ApiFailure && failure.retryAfterSeconds) setRetryUntil(Date.now() + failure.retryAfterSeconds * 1000)
    } finally {
      if (pending.current === controller) {
        pending.current = null
        if (!controller.signal.aborted) setLoading(false)
      }
    }
  }

  function append(tag: string) {
    const next = appendSceneTag(value, tag, maxLength)
    if (next === null) { setError(`追加后将超过 ${maxLength} 字符。`); return }
    setError('')
    onChange(next)
  }

  return <div className="scene-tag-search" id={id}>
    <div className="search-form">
      <input autoFocus type="search" aria-label={`${label}中英文查词`} placeholder="搜索中文或英文标签" value={query} maxLength={100}
        onChange={event => {
          pending.current?.abort()
          pending.current = null
          setLoading(false)
          setQuery(event.target.value)
          setResults(null)
          if (!retryUntil) setError('')
        }} onKeyDown={event => {
          if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
          event.preventDefault()
          event.stopPropagation()
          void search()
        }} />
      <button type="button" className="primary icon-button" aria-label={`搜索${label}`} title="搜索" disabled={disabled}
        onClick={() => void search()}><Search size={16} aria-hidden="true" /></button>
    </div>
    {error && <p className="prompt-weight-error" role="alert">{error}</p>}
    {loading && <span className="subtle" role="status">正在搜索…</span>}
    {results?.length === 0 && <span className="subtle" role="status">没有匹配的提示词</span>}
    {results && results.length > 0 && <div className="scene-tag-results">
      {results.map((candidate, index) => <button key={`${candidate.tag}-${index}`} type="button"
        aria-label={`将 ${candidate.tag} 追加到${label}`} title={`追加到${label}`} onClick={() => append(candidate.tag)}>
        <span>{candidate.tag}{candidate.cn_name && <span className="tag-cn">{candidate.cn_name}</span>}</span>
        {candidate.is_nsfw && <span className="nsfw">NSFW</span>}
        <Plus size={15} aria-hidden="true" />
      </button>)}
    </div>}
  </div>
}
