/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { xhrUpload } from './upload-xhr.ts'

class Failure extends Error {
  status: number; code: string
  constructor(status: number, body: unknown) {
    const code = (body as { code?: string } | null)?.code ?? (status ? 'request_error' : 'network_error')
    super(code); this.status = status; this.code = code
  }
}
const failure = (status: number, body: unknown) => new Failure(status, body)

/** Minimal XMLHttpRequest double: records the request; the test drives the events. */
class FakeXhr {
  method = ''; url = ''; withCredentials = false; status = 0; responseText = ''
  headers: Record<string, string> = {}; sent: unknown = null; aborted = false
  upload: { onprogress: ((event: { loaded: number; total: number; lengthComputable: boolean }) => void) | null } = { onprogress: null }
  onload: (() => void) | null = null; onerror: (() => void) | null = null; onabort: (() => void) | null = null
  open(method: string, url: string) { this.method = method; this.url = url }
  setRequestHeader(name: string, value: string) { this.headers[name] = value }
  getResponseHeader() { return null }
  send(body: unknown) { this.sent = body }
  abort() { this.aborted = true; this.onabort?.() }
  respond(status: number, body: unknown) { this.status = status; this.responseText = JSON.stringify(body); this.onload?.() }
}

const make = () => { const xhr = new FakeXhr(); return { xhr, as: xhr as unknown as XMLHttpRequest } }

test('upload posts the raw body with credentials and reports progress', async () => {
  const { xhr, as } = make()
  const blob = new Blob(['zip-bytes'])
  const seen: [number, number][] = []
  const pending = xhrUpload<{ id: string }>(as, '/novelai/api/comfy/training-sets/upload?name=x', blob, 'application/zip',
    { onProgress: (loaded, total) => seen.push([loaded, total]), failure })
  assert.deepEqual([xhr.method, xhr.url, xhr.withCredentials, xhr.headers['Content-Type'], xhr.sent],
    ['POST', '/novelai/api/comfy/training-sets/upload?name=x', true, 'application/zip', blob])
  xhr.upload.onprogress?.({ loaded: 4, total: 9, lengthComputable: true })
  xhr.upload.onprogress?.({ loaded: 9, total: 0, lengthComputable: false })
  xhr.respond(202, { id: 'set-1' })
  assert.deepEqual(await pending, { id: 'set-1' })
  assert.deepEqual(seen, [[4, 9], [9, blob.size]])
})

test('upload errors become Failure; 401 notifies; abort rejects with AbortError', async () => {
  const { xhr, as } = make()
  let unauthorized = 0
  const failed = xhrUpload(as, '/u', new Blob(['x']), 'application/zip', { onUnauthorized: () => { unauthorized += 1 }, failure })
  xhr.respond(413, { code: 'comfy_training_set_too_large', message: 'The zip exceeds 4 GiB' })
  await assert.rejects(failed, (error: unknown) => error instanceof Failure && error.status === 413 && error.code === 'comfy_training_set_too_large')
  assert.equal(unauthorized, 0)
  const second = make()
  const denied = xhrUpload(second.as, '/u', new Blob(['x']), 'application/zip', { onUnauthorized: () => { unauthorized += 1 }, failure })
  second.xhr.respond(401, { code: 'unauthorized', message: 'no' })
  await assert.rejects(denied, Failure)
  assert.equal(unauthorized, 1)
  const third = make()
  const controller = new AbortController()
  const aborted = xhrUpload(third.as, '/u', new Blob(['x']), 'application/zip', { signal: controller.signal, failure })
  controller.abort()
  await assert.rejects(aborted, (error: unknown) => error instanceof DOMException && error.name === 'AbortError')
  assert.equal(third.xhr.aborted, true)
  const network = make()
  const lost = xhrUpload(network.as, '/u', new Blob(['x']), 'application/zip', { failure })
  network.xhr.onerror?.()
  await assert.rejects(lost, (error: unknown) => error instanceof Failure && error.code === 'network_error')
})
