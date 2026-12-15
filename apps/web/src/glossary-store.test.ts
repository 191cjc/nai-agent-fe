import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { GlossaryEntry, GlossaryImportItem, GlossaryImportMode } from './glossary.ts'
import { GlossaryStore, getActiveCustomGlossary, setActiveGlossaryStore, type GlossaryApi, type PreferenceStorage } from './glossary-store.ts'

function memoryStorage(initial: Record<string, string> = {}): PreferenceStorage {
  const data = new Map(Object.entries(initial))
  return {
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => { data.set(key, value) },
  }
}

function fakeApi() {
  let entries: GlossaryEntry[] = [{ tag: 'halo', zh: '光环', updated_at: 100 }]
  let loadCalls = 0
  let resolveDeferred: ((value: { entries: GlossaryEntry[]; count: number; limit: number }) => void) | null = null
  const api: GlossaryApi = {
    async glossary() {
      loadCalls += 1
      if (loadCalls === 2) {
        return await new Promise(resolve => { resolveDeferred = resolve })
      }
      return { entries: [...entries], count: entries.length, limit: 10_000 }
    },
    async saveGlossaryEntry(tag: string, zh: string) {
      const entry = { tag: tag.trim().toLowerCase(), zh: zh.trim(), updated_at: 200 }
      entries = [entry, ...entries.filter(e => e.tag !== entry.tag)]
      return entry
    },
    async deleteGlossaryEntry(tag: string) {
      entries = entries.filter(e => e.tag !== tag)
    },
    async importGlossary(items: readonly GlossaryImportItem[], mode: GlossaryImportMode) {
      let added = 0
      let updated = 0
      let skipped = 0
      for (const item of items) {
        const existing = entries.find(e => e.tag === item.tag)
        if (!existing) {
          entries = [{ tag: item.tag, zh: item.zh, updated_at: 300 }, ...entries]
          added += 1
        } else if (mode === 'skip_existing' || existing.zh === item.zh) {
          skipped += 1
        } else {
          entries = entries.map(e => e.tag === item.tag ? { ...e, zh: item.zh, updated_at: 300 } : e)
          updated += 1
        }
      }
      return { added, updated, skipped, count: entries.length, entries: [...entries] }
    },
  }
  return {
    api,
    getLoadCalls: () => loadCalls,
    finishDeferred: (next: GlossaryEntry[]) => { resolveDeferred?.({ entries: next, count: next.length, limit: 10_000 }) },
  }
}

test('GlossaryStore loads, saves, overrides built-in, deletes, and persists inline preference', async () => {
  const storage = memoryStorage()
  const { api, getLoadCalls } = fakeApi()
  let builtinCalls = 0
  const store = new GlossaryStore(api, async () => {
    builtinCalls += 1
    return { 'white hair': '白发', smile: '微笑' }
  }, storage)

  setActiveGlossaryStore(store)
  try {
    assert.equal(store.showInline, true)
    await Promise.all([store.ensureReady(), store.ensureReady()])
    assert.equal(getLoadCalls(), 1)
    assert.equal(builtinCalls, 1)
    assert.equal(store.lookup('halo').zh, '光环')
    assert.equal(store.lookup('white_hair').zh, '白发')
    assert.equal(store.lookup('white_hair').source, 'builtin')

    const v1 = store.version
    await store.save('white hair', '雪白发')
    assert.equal(store.version > v1, true)
    assert.deepEqual(store.lookup('white hair'), {
      key: 'white hair', zh: '雪白发', source: 'custom', customZh: '雪白发', builtinZh: '白发',
    })
    assert.equal(getActiveCustomGlossary()['white hair'], '雪白发')

    await store.remove('white hair')
    assert.equal(store.lookup('white hair').zh, '白发')
    assert.equal(store.lookup('white hair').source, 'builtin')

    const imported = await store.importEntries([
      { tag: 'halo', zh: '圣光环' },
      { tag: 'wings', zh: '翅膀' },
    ], 'merge')
    assert.deepEqual([imported.added, imported.updated, imported.skipped], [1, 1, 0])
    assert.equal(store.lookup('wings').zh, '翅膀')

    store.toggleShowInline()
    assert.equal(store.showInline, false)
    assert.equal(storage.getItem('nai.glossary.inline'), '0')
    assert.equal(new GlossaryStore(api, async () => ({}), storage).showInline, false)
  } finally {
    setActiveGlossaryStore(null)
  }
})

test('GlossaryStore.reset drops stale in-flight loads and clears custom entries while keeping built-in', async () => {
  const { api, finishDeferred } = fakeApi()
  const store = new GlossaryStore(api, async () => ({ smile: '微笑' }), memoryStorage({ 'nai.glossary.inline': '0' }))
  await store.ensureReady()
  assert.equal(store.entries.length, 1)
  assert.equal(store.builtinCount, 1)

  const stale = store.ensureLoaded(true)
  store.reset()
  assert.equal(store.entries.length, 0)
  assert.equal(store.loaded, false)
  assert.equal(store.lookup('halo').zh, null)
  assert.equal(store.lookup('smile').zh, '微笑')

  finishDeferred([{ tag: 'stale', zh: '过期数据', updated_at: 999 }])
  await stale
  assert.equal(store.entries.length, 0)
  assert.equal(store.lookup('stale').zh, null)
})
