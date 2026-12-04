/** Raw-body POST with upload progress (fetch has none). Kept free of other app modules for tests. */
export interface UploadOptions {
  onProgress?: (loaded: number, total: number) => void
  signal?: AbortSignal
  onUnauthorized?: () => void
  /** Builds the rejection for an HTTP error (status 0 = network failure). */
  failure: (status: number, body: unknown, retryAfter: string | null) => Error
}

export function xhrUpload<T>(xhr: XMLHttpRequest, url: string, body: Blob, contentType: string, options: UploadOptions): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    if (options.signal?.aborted) { reject(new DOMException('Aborted', 'AbortError')); return }
    const abort = () => xhr.abort()
    options.signal?.addEventListener('abort', abort, { once: true })
    const done = () => options.signal?.removeEventListener('abort', abort)
    xhr.open('POST', url)
    xhr.withCredentials = true
    xhr.setRequestHeader('Content-Type', contentType)
    xhr.upload.onprogress = event => options.onProgress?.(event.loaded, event.lengthComputable ? event.total : body.size)
    xhr.onabort = () => { done(); reject(new DOMException('Aborted', 'AbortError')) }
    xhr.onerror = () => { done(); reject(options.failure(0, null, null)) }
    xhr.onload = () => {
      done()
      let parsed: unknown = null
      try { parsed = xhr.responseText ? JSON.parse(xhr.responseText) as unknown : null } catch { parsed = null }
      if (xhr.status >= 200 && xhr.status < 300) { resolve((xhr.status === 204 ? undefined : parsed) as T); return }
      if (xhr.status === 401) options.onUnauthorized?.()
      reject(options.failure(xhr.status, parsed, xhr.getResponseHeader('Retry-After')))
    }
    xhr.send(body)
  })
}
