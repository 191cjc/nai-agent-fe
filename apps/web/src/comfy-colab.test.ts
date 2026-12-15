/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { checkedColabStatus, ColabStore, type ColabGpu, type ColabStatus } from './comfy-colab.ts'

const requestId = '0123456789abcdef0123456789abcdef'
const replacementId = 'fedcba9876543210fedcba9876543210'
const consent = { url: 'https://accounts.google.com/o/oauth2/v2/auth?state=synthetic' }
const status = (state: ColabStatus['state']): ColabStatus => ({
  state, gpu: null, attempt: 0, retry_at: null, reason: null,
  request_id: state === 'authorizing' || state === 'reuse_available' ? requestId : null,
  billing: ['reuse_available', 'allocated', 'bridging', 'checking_drive', 'drive_required', 'mounting', 'authorizing', 'verifying_drive',
    'mounted', 'provisioning', 'ready'].includes(state),
})
const waiting: ColabStatus = {
  ...status('waiting'), gpu: 'A100', attempt: 2, retry_at: '2026-12-12T18:15:00+08:00', reason: 'capacity',
}

function deferred<Value = ColabStatus>() {
  let resolve!: (value: Value) => void
  const promise = new Promise<Value>(done => { resolve = done })
  return { promise, resolve }
}

function blankTab(opened: string[]) {
  return {
    opener: {}, closed: false,
    close() { this.closed = true },
    document: {
      body: { textContent: '' },
      createElement(tag: 'a') {
        assert.equal(tag, 'a')
        return {
          target: '', referrerPolicy: '', rel: '', href: '',
          click() {
            assert.equal(this.target, '_self')
            assert.equal(this.referrerPolicy, 'no-referrer')
            assert.equal(this.rel, 'noopener noreferrer')
            opened.push(this.href)
          },
        }
      },
    },
  }
}

function fixture(initial: ColabStatus) {
  const starts: ColabGpu[] = []
  const reads: AbortSignal[] = []
  const cancels: AbortSignal[] = []
  const reuses: string[] = []
  const drive: string[] = []
  const opened: string[] = []
  const tabs: ReturnType<typeof blankTab>[] = []
  function openWindow(url: string, target: string) {
    assert.equal(url, 'about:blank')
    assert.equal(target, '_blank')
    const tab = blankTab(opened)
    tabs.push(tab)
    return tab
  }
  const client = {
    colab(signal?: AbortSignal) { reads.push(signal!); return Promise.resolve(initial) },
    startColab(gpu: ColabGpu) { starts.push(gpu); return Promise.resolve(waiting) },
    cancelColab(signal?: AbortSignal) { cancels.push(signal!); return Promise.resolve(status('stopping')) },
    reuseColab(id: string, signal?: AbortSignal) { signal?.throwIfAborted(); reuses.push(id); return Promise.resolve(status('mounted')) },
    mountColabDrive() { drive.push('mount'); return Promise.resolve(status('mounting')) },
    colabDriveConsent(id: string, signal?: AbortSignal): Promise<unknown> {
      signal?.throwIfAborted()
      drive.push(`consent:${id}`)
      return Promise.resolve(consent)
    },
    confirmColabDrive(id: string) { drive.push(`confirm:${id}`); return Promise.resolve(status('verifying_drive')) },
  }
  return { store: new ColabStore(client), client, reads, starts, cancels, reuses, drive, tabs, opened, openWindow }
}

test('only recognized Colab status fields cross the API boundary', () => {
  assert.deepEqual(checkedColabStatus({ ...waiting, detail: 'not for display', ...consent }), waiting)
  assert.deepEqual(checkedColabStatus(status('authorizing')), status('authorizing'))
  for (const reason of [null, 'gpu_busy', 'website_login_failed', 'drive_unavailable']) {
    const offer = { ...status('reuse_available'), reason }
    assert.deepEqual(checkedColabStatus({ ...offer, detail: 'private' }), offer)
  }
  for (const invalid of [{ state: 'constructor' }, { gpu: 'T4' }, { reason: 'unexpected' }, { attempt: 13 },
    { billing: undefined }, { billing: 'true' }, { request_id: undefined }, { request_id: requestId }, { state: 'authorizing' },
    { attempt: -1 }, { attempt: 1.5 }, { retry_at: '2026-12-12T18:15:00' }, { retry_at: 'invalid' }]) {
    assert.throws(() => checkedColabStatus({ ...waiting, ...invalid }))
  }
  for (const invalid of [null, undefined, '', requestId.toUpperCase(), requestId.slice(1), `${requestId}a`, 'g'.repeat(32), 1]) {
    assert.throws(() => checkedColabStatus({ ...status('authorizing'), request_id: invalid }))
    assert.throws(() => checkedColabStatus({ ...status('reuse_available'), request_id: invalid }))
  }
})

test('only an explicitly confirmed current offer reuses once and waits for Anima connection', async context => {
  const { store, client, reuses, starts, cancels, drive, openWindow } = fixture(status('reuse_available'))
  context.after(store.reset)
  await store.open()
  assert.equal(store.reuseRequestId, requestId)
  assert.equal(store.mounted, false)
  await store.reuse(requestId, message => {
    assert.match(message, /外部训练.*最终核验.*排队/)
    return false
  })
  client.colab = async () => ({ ...status('reuse_available'), request_id: replacementId })
  await store.refresh()
  await store.reuse(requestId, () => assert.fail('old offer must not prompt'))
  await Promise.all([store.start('A100'), store.cancel(), store.mount(), store.consent(replacementId, openWindow), store.confirm(replacementId)])
  assert.deepEqual(reuses, [])
  const reuse = store.reuse(replacementId, () => true)
  assert.equal(store.pending, 'reuse')
  await Promise.all([reuse, store.refresh(), store.reuse(replacementId, () => assert.fail('duplicate prompt'))])
  assert.deepEqual(reuses, [replacementId])
  assert.equal(store.reuseRequestId, null)
  assert.equal(store.mounted, true)
  assert.equal(store.ready, false)
  assert.deepEqual([starts, cancels, drive], [[], [], []])
})

test('a reuse offer cannot open or confirm Drive consent even with an identical id', async context => {
  const { store, client, drive, opened, tabs, openWindow } = fixture(status('authorizing'))
  context.after(store.reset)
  await store.open()
  await store.consent(requestId, openWindow)
  assert.equal(store.canConfirm, true)
  client.colab = async () => status('reuse_available')
  await store.consent(requestId, openWindow)
  assert.equal(tabs[1].closed, true)
  assert.equal(store.canConfirm, false)
  await store.consent(requestId, openWindow)
  await store.confirm(requestId)
  client.colab = async () => status('authorizing')
  await store.refresh()
  await store.confirm(requestId)
  assert.equal(store.canConfirm, false)
  assert.equal(opened.length, 1)
  assert.deepEqual(drive, [`consent:${requestId}`, `consent:${requestId}`])
})

test('unavailable, busy and unverified connections have safe Chinese reasons', async context => {
  const { store, client, reuses, drive } = fixture(status('disabled'))
  context.after(store.reset)
  await store.open()
  assert.match(store.connectionHint, /未启用/)
  for (const [state, reason, text] of [
    ['external', null, /只读/], ['blocked', 'training_active', /训练/], ['drive_required', null, /挂载/],
    ['reuse_available', 'gpu_busy', /正忙/], ['reuse_available', 'website_login_failed', /SSH 密钥.*指纹/],
    ['reuse_available', 'drive_unavailable', /验证.*原生挂载/],
  ] as const) {
    client.colab = async () => ({ ...status(state), reason })
    await store.refresh()
    assert.match(store.connectionHint, text)
    assert.equal(store.mounted, false)
  }
  assert.deepEqual([reuses, drive], [[], []])
})

test('stale and lost reuse responses require a fresh status without replay or raw details', async context => {
  const { store, client, reuses } = fixture(status('reuse_available'))
  context.after(store.reset)
  for (const code of [409, 500]) {
    await store.open()
    client.reuseColab = async id => { reuses.push(id); throw Object.assign(new Error('synthetic private detail'), { status: code }) }
    await store.reuse(requestId, () => true)
    assert.equal(store.status, null)
    assert.equal(store.billing, true)
    assert.match(store.error, code === 409 ? /失效.*刷新/ : /结果未知/)
    assert.doesNotMatch(store.error, /synthetic/)
    await store.reuse(requestId, () => assert.fail('no current offer'))
    await store.refresh()
    assert.equal(store.mounted, false)
  }
  assert.deepEqual(reuses, [requestId, requestId])
})

test('reopening or logging out during reuse rejects a late mounted response', async context => {
  for (const logout of [false, true]) {
    const { store, client, reuses } = fixture(status('reuse_available'))
    context.after(store.reset)
    const response = deferred()
    client.reuseColab = async id => { reuses.push(id); return response.promise }
    await store.open()
    const reusing = store.reuse(requestId, () => true)
    if (logout) store.reset()
    else store.close()
    client.colab = async () => status('disabled')
    await store.open()
    response.resolve(status('mounted'))
    await reusing
    assert.equal(store.status?.state, 'disabled')
    assert.deepEqual(reuses, [requestId])
  }
})

test('a stopped initialization supersedes an old provisioning poll and permits explicit reconnect', async context => {
  const { store, client, reads } = fixture(status('provisioning'))
  context.after(store.reset)
  await store.open()
  const stale = deferred()
  client.colab = signal => { reads.push(signal!); return stale.promise }
  const pending = store.refresh()
  client.colab = async () => ({ ...status('mounted'), reason: 'provision_failed' })
  store.refreshAfterProvision()
  assert.ok(reads[1].aborted)
  stale.resolve(status('provisioning'))
  await pending
  assert.equal(store.mounted, true)
  assert.equal(store.ready, false)
  assert.equal(store.connectionHint, '')
})

test('only mounted allows initialization; only healthy ComfyUI is ready to draw', async context => {
  for (const state of ['disabled', 'external', 'blocked', 'stopping', 'allocated', 'bridging', 'checking_drive',
    'mounting', 'verifying_drive', 'mounted', 'provisioning', 'ready'] as const) {
    const { store, starts, cancels, reuses, drive, openWindow } = fixture(checkedColabStatus(status(state)))
    context.after(store.reset)
    const opening = store.open()
    assert.equal(store.ready, false)
    await Promise.all([opening, store.start('H100'), store.cancel()])
    await Promise.all([store.start('A100'), store.cancel(), store.mount(), store.consent(requestId, openWindow), store.confirm(requestId)])
    await store.reuse(requestId, () => assert.fail('no reuse outside an offer'))
    assert.equal(store.reuseRequestId, null)
    assert.deepEqual(reuses, [])
    assert.equal(store.mounted, state === 'mounted')
    assert.equal(store.ready, state === 'ready')
    assert.deepEqual(drive, [])
    assert.deepEqual(starts, [])
    assert.deepEqual(cancels, [])
  }
})

test('Drive retries and consent are explicit, single-flight and never allocate or auto-confirm', async context => {
  const { store, client, drive, starts, tabs, opened, openWindow } = fixture(status('drive_required'))
  context.after(store.reset)
  await store.open()
  assert.equal(store.billing, true)
  await Promise.all([store.mount(), store.mount(), store.start('A100')])
  assert.equal(store.status?.state, 'mounting')
  client.colab = async () => status('authorizing')
  store.close()
  await store.open()
  await store.confirm(requestId)
  await store.consent(replacementId, openWindow)
  assert.deepEqual(drive, ['mount'])
  const opening = store.consent(requestId, openWindow)
  assert.equal(tabs.length, 1)
  assert.equal(tabs[0].opener, null)
  assert.deepEqual(opened, [])
  await Promise.all([opening, store.consent(requestId, openWindow), store.confirm(requestId)])
  assert.equal(tabs.length, 1)
  assert.equal(tabs[0].closed, false)
  assert.deepEqual(opened, [consent.url])
  assert.doesNotMatch(JSON.stringify({ status: store.status, error: store.error }), /synthetic/)
  assert.ok(!Object.values(store).includes(consent.url))
  await store.refresh()
  assert.equal(store.canConfirm, true)
  await store.confirm(replacementId)
  assert.deepEqual(drive, ['mount', `consent:${requestId}`])
  await Promise.all([store.confirm(requestId), store.confirm(requestId)])
  assert.equal(store.canConfirm, false)
  assert.equal(store.status?.state, 'verifying_drive')
  client.colab = async () => ({ ...status('drive_required'), reason: 'consent_expired' })
  await store.refresh()
  await store.start('H100')
  await store.mount()
  assert.deepEqual(drive, ['mount', `consent:${requestId}`, `confirm:${requestId}`, 'mount'])
  assert.deepEqual(starts, [])
})

test('blocked popups keep the request available without fetching a link or enabling confirmation', async context => {
  const { store, drive } = fixture(status('authorizing'))
  context.after(store.reset)
  await store.open()
  await store.consent(requestId, () => null)
  assert.match(store.error, /弹出窗口/)
  assert.equal(store.status?.state, 'authorizing')
  assert.equal(store.canConfirm, false)
  assert.deepEqual(drive, [])
})

test('a changed authorization challenge invalidates the link and the prior confirmation', async context => {
  const { store, client, drive, tabs, opened, openWindow } = fixture(status('authorizing'))
  context.after(store.reset)
  await store.open()
  await store.consent(requestId, openWindow)
  client.colab = async () => ({ ...status('authorizing'), request_id: replacementId })
  await store.consent(requestId, openWindow)
  assert.equal(opened.length, 1)
  assert.equal(tabs[1].closed, true)
  assert.equal(store.canConfirm, false)
  await store.confirm(requestId)
  await store.confirm(replacementId)
  assert.deepEqual(drive, [`consent:${requestId}`, `consent:${requestId}`])
})

test('untrusted destinations never open or surface in errors or status', async context => {
  const { store, client, tabs, opened, openWindow } = fixture(status('authorizing'))
  context.after(store.reset)
  for (const url of ['http://accounts.google.com/', 'https://accounts.google.com.evil.invalid/', 'https://accounts.google.com:9443/',
    'https://user@accounts.google.com/', 'https://accounts.google.com@evil.invalid/', 'javascript:alert(1)', 'https://accounts.google.com/#', null]) {
    client.colabDriveConsent = async () => ({ url: `${url}synthetic` })
    await store.open()
    await store.consent(requestId, openWindow)
    assert.equal(tabs.at(-1)?.closed, true)
    assert.equal(store.billing, true)
    assert.equal(store.canConfirm, false)
    assert.doesNotMatch(store.error, /synthetic/)
  }
  assert.deepEqual(opened, [])
})

test('a pending consent response cannot navigate after close or logout', async context => {
  const { store, client, tabs, opened, openWindow } = fixture(status('authorizing'))
  context.after(store.reset)
  for (const leave of [store.close, store.reset]) {
    const response = deferred<unknown>()
    let signal: AbortSignal | undefined
    client.colabDriveConsent = async (_id, current) => { signal = current; return response.promise }
    await store.open()
    const pending = store.consent(requestId, openWindow)
    leave()
    assert.ok(signal?.aborted)
    assert.equal(tabs.at(-1)?.closed, true)
    assert.equal(store.billing, false)
    await store.open()
    response.resolve(consent)
    await pending
    assert.equal(store.canConfirm, false)
  }
  assert.deepEqual(opened, [])
})

test('status loss revokes drawing and retains billing until a verified uncharged status', async context => {
  const { store, client, starts } = fixture(status('ready'))
  context.after(store.reset)
  await store.open()
  client.colab = async () => { throw new Error('synthetic') }
  await store.refresh()
  assert.equal(store.ready, false)
  assert.equal(store.billing, true)
  client.colab = async () => ({ ...status('failed'), billing: true, reason: 'mount_failed' })
  await store.refresh()
  await store.start('H100')
  assert.deepEqual(starts, [])
  client.colab = async () => status('idle')
  await store.refresh()
  assert.equal(store.billing, false)
  assert.equal(store.startable, true)
})

test('polls and mutations are single-flight and never fall back to another model', async context => {
  const { store, client, starts, cancels, reads } = fixture(status('idle'))
  context.after(store.reset)
  await Promise.all([store.open(), store.refresh()])
  assert.equal(reads.length, 1)
  await Promise.all([store.start('A100'), store.start('H100'), store.refresh()])
  assert.deepEqual(starts, ['A100'])
  assert.deepEqual(store.status, waiting)
  assert.equal(reads.length, 1)
  await Promise.all([store.cancel(), store.cancel(), store.start('A100')])
  assert.equal(cancels.length, 1)
  assert.equal(store.status?.state, 'stopping')
  client.colab = async () => status('cancelled')
  await store.refresh()
  await store.start('H100')
  assert.deepEqual(starts, ['A100', 'H100'])
})

test('closing aborts observation and a late read cannot overwrite a reopened popover', async context => {
  const { store, client } = fixture(waiting)
  context.after(store.reset)
  const stale = deferred()
  const read = client.colab
  let signal: AbortSignal | undefined
  client.colab = current => { signal = current; return stale.promise }
  const first = store.open()
  store.close()
  assert.ok(signal?.aborted)
  client.colab = read
  await store.open()
  stale.resolve(status('ready'))
  await first
  assert.deepEqual(store.status, waiting)
  assert.equal(store.ready, false)
})

test('reopen during a start waits for it, then checks status without replaying the POST', async context => {
  const { store, client, reads, starts } = fixture(status('idle'))
  context.after(store.reset)
  const started = deferred()
  client.startColab = gpu => { starts.push(gpu); return started.promise }
  await store.open()
  const first = store.start('H100')
  store.close()
  await store.open()
  await store.start('A100')
  assert.equal(reads.length, 1)
  started.resolve(status('ready'))
  await first
  assert.deepEqual(starts, ['H100'])
  assert.equal(reads.length, 2)
  assert.equal(store.status?.state, 'idle')
})

test('logout clears state and invalidates a pending cancel even after another account opens', async context => {
  const { store, client } = fixture(waiting)
  context.after(store.reset)
  const stopped = deferred()
  client.cancelColab = () => stopped.promise
  await store.open()
  const cancel = store.cancel()
  store.reset()
  assert.equal(store.status, null)
  assert.equal(store.pending, null)
  client.colab = async () => status('disabled')
  await store.open()
  stopped.resolve(status('cancelled'))
  await cancel
  assert.deepEqual(store.status, status('disabled'))
})

test('a lost POST response locks controls until a read succeeds; no raw error or automatic retry', async context => {
  const { store, client, starts } = fixture(status('exhausted'))
  context.after(store.reset)
  client.startColab = async gpu => { starts.push(gpu); throw new Error('synthetic private detail') }
  await store.open()
  await store.start('A100')
  assert.equal(store.status, null)
  assert.doesNotMatch(store.error, /synthetic/)
  await store.start('H100')
  client.colab = async () => waiting
  await store.refresh()
  assert.deepEqual(starts, ['A100'])
  assert.equal(store.error, '')
  assert.equal(store.cancellable, true)
})


test('copyConsent copies a validated authorization URL and enables confirmation without storing it on the store', async context => {
  const { store, client, drive } = fixture(status('authorizing'))
  context.after(store.reset)
  await store.open()
  const copied: string[] = []
  const outcome = await store.copyConsent(requestId, async url => { copied.push(url); return true })
  assert.deepEqual(outcome, { copied: true, fallbackUrl: null })
  assert.deepEqual(copied, [consent.url])
  assert.equal(store.canConfirm, true)
  assert.ok(!Object.values(store).includes(consent.url))
  await store.confirm(requestId)
  assert.equal(store.canConfirm, false)
  assert.equal(store.status?.state, 'verifying_drive')
  assert.deepEqual(drive, [`consent:${requestId}`, `confirm:${requestId}`])

  client.colab = async () => status('authorizing')
  await store.refresh()
  const fallback = await store.copyConsent(requestId, async () => false)
  assert.deepEqual(fallback, { copied: false, fallbackUrl: consent.url })
  assert.equal(store.canConfirm, true)
  assert.ok(!Object.values(store).includes(consent.url))
})

test('copyConsent rejects untrusted URLs, stale challenges and mid-flight close', async context => {
  const { store, client } = fixture(status('authorizing'))
  context.after(store.reset)
  const copied: string[] = []
  const copy = async (url: string) => { copied.push(url); return true }
  await store.open()
  client.colabDriveConsent = async () => ({ url: 'https://evil.invalid/synthetic' })
  const bad = await store.copyConsent(requestId, copy)
  assert.equal(bad, null)
  assert.equal(store.canConfirm, false)
  assert.doesNotMatch(store.error, /synthetic/)
  assert.equal(copied.length, 0)

  client.colabDriveConsent = async () => consent
  client.colab = async () => status('authorizing')
  await store.refresh()
  client.colab = async () => ({ ...status('authorizing'), request_id: replacementId })
  const stale = await store.copyConsent(requestId, copy)
  assert.equal(stale, null)
  assert.equal(store.canConfirm, false)
  assert.equal(copied.length, 0)

  const pendingResp = deferred<unknown>()
  let signal: AbortSignal | undefined
  client.colab = async () => status('authorizing')
  await store.refresh()
  client.colabDriveConsent = async (_id, current) => { signal = current; return pendingResp.promise }
  const inflight = store.copyConsent(requestId, copy)
  store.close()
  assert.ok(signal?.aborted)
  pendingResp.resolve(consent)
  assert.equal(await inflight, null)
  assert.equal(store.canConfirm, false)
  assert.deepEqual(copied, [])
})

test('L4 is accepted as a valid GPU status and start option', async context => {
  const l4Waiting: ColabStatus = { ...waiting, gpu: 'L4' }
  assert.deepEqual(checkedColabStatus(l4Waiting), l4Waiting)
  const { store, starts } = fixture(status('idle'))
  context.after(store.reset)
  await store.open()
  await store.start('L4')
  assert.deepEqual(starts, ['L4'])
})
