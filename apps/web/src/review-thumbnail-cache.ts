/** A grid selection owns these compressed WebP URLs; HTTP/storage caching stays off. */
const MAX_ENTRIES = 240
const MAX_BYTES = 16 * 1024 * 1024

interface PreviewEntry { url: string; bytes: number; expiresAt: number }

export class ReviewThumbnailCache {
  private readonly entries = new Map<string, PreviewEntry>()
  private pinned = new Set<string>()
  private bytes = 0

  pin(paths: readonly string[]): void {
    this.pinned = new Set(paths)
  }

  get(path: string, expiresAt: number): string | null {
    const entry = this.entries.get(path)
    if (!entry) return null
    entry.expiresAt = Math.min(entry.expiresAt, expiresAt)
    if (entry.expiresAt <= Date.now() / 1000) {
      this.discard(path)
      return null
    }
    this.entries.delete(path)
    this.entries.set(path, entry)
    return entry.url
  }

  /** A non-cached result belongs to the current page and must be revoked there. */
  retain(path: string, blob: Blob, expiresAt: number): { url: string; cached: boolean } {
    const existing = this.get(path, expiresAt)
    if (existing) return { url: existing, cached: true }
    if (expiresAt <= Date.now() / 1000) throw new Error('预览已过期。')
    for (const [key, entry] of this.entries) {
      if (!this.pinned.has(key) && entry.expiresAt <= Date.now() / 1000) this.discard(key)
    }
    if (blob.size <= MAX_BYTES) {
      while (this.entries.size >= MAX_ENTRIES || this.bytes + blob.size > MAX_BYTES) {
        const evictable = [...this.entries.keys()].find(key => !this.pinned.has(key))
        if (evictable === undefined) break
        this.discard(evictable)
      }
    }
    const url = URL.createObjectURL(blob)
    if (blob.size > MAX_BYTES
      || this.entries.size >= MAX_ENTRIES || this.bytes + blob.size > MAX_BYTES) return { url, cached: false }
    this.entries.set(path, { url, bytes: blob.size, expiresAt })
    this.bytes += blob.size
    return { url, cached: true }
  }

  discard(path: string): void {
    const entry = this.entries.get(path)
    if (!entry) return
    this.entries.delete(path)
    this.bytes -= entry.bytes
    URL.revokeObjectURL(entry.url)
  }

  clear(): void {
    this.entries.forEach(entry => URL.revokeObjectURL(entry.url))
    this.entries.clear()
    this.pinned.clear()
    this.bytes = 0
  }
}
