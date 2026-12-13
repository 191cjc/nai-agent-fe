import type { ComfyServer } from './comfy-api'

/** Last scene-builder server, remembered in the browser (id only; host/port/user come
 * from the saved server row) so reopening the page needs no re-connecting. */
export const SERVER_STORAGE_KEY = 'comfy-scene-server'
export type ServerStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
type ServerFields = Pick<ComfyServer, 'id' | 'host' | 'port' | 'username' | 'status' | 'updated_at'>

export const localServerStorage = (): ServerStorage | null => {
  try { return globalThis.localStorage ?? null } catch { return null }
}

export const sshCommand = (server: Pick<ComfyServer, 'host' | 'port' | 'username'>): string =>
  `ssh ${server.port === 22 ? '' : `-p ${server.port} `}${server.username}@${server.host}`

export const COLAB_COMMAND = 'ssh -p 2302 root@127.0.0.1'
export const isColabCommand = (command: string): boolean => command.trim() === COLAB_COMMAND
export const isColabServer = (server: Pick<ComfyServer, 'host' | 'port' | 'username'>): boolean =>
  sshCommand(server) === COLAB_COMMAND

export function saveServerId(storage: ServerStorage | null, id: string): void {
  try {
    if (id) storage?.setItem(SERVER_STORAGE_KEY, id)
    else storage?.removeItem(SERVER_STORAGE_KEY)
  } catch {
    // Storage full or blocked: the choice still applies to this page.
  }
}

/** The remembered ready server, else the most recently updated ready one. */
export function rememberedServerId(servers: ServerFields[], storage: ServerStorage | null): string {
  const ready = servers.filter(server => server.status === 'ready')
  let saved: string | null = null
  try { saved = storage?.getItem(SERVER_STORAGE_KEY) ?? null } catch { saved = null }
  if (saved && ready.some(server => server.id === saved)) return saved
  return [...ready].sort((a, b) => b.updated_at - a.updated_at)[0]?.id ?? ''
}

/** Whether the connect box holds a saved server's own command (safe to replace). */
export const isSavedCommand = (command: string, servers: ServerFields[]): boolean =>
  servers.some(server => sshCommand(server) === command.trim())
