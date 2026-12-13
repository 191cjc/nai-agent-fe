/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { ComfyServer } from './comfy-api'
import {
  SERVER_STORAGE_KEY, isColabCommand, isColabServer, isSavedCommand, rememberedServerId, saveServerId, sshCommand, type ServerStorage,
} from './comfy-server-memory.ts'

const server = (id: string, port: number, updated: number, status: ComfyServer['status'] = 'ready') =>
  ({ id, host: `${id}.example.test`, port, username: 'root', status, updated_at: updated })

const memory = (): ServerStorage & { data: Map<string, string> } => {
  const data = new Map<string, string>()
  return { data, getItem: key => data.get(key) ?? null, setItem: (key, value) => { data.set(key, value) }, removeItem: key => { data.delete(key) } }
}

test('ssh command omits the default port', () => {
  assert.equal(sshCommand(server('a', 30587, 1)), 'ssh -p 30587 root@a.example.test')
  assert.equal(sshCommand(server('b', 22, 1)), 'ssh root@b.example.test')
})

test('the fixed drawing bridge is not a generic training server', () => {
  const drawing = { host: '127.0.0.1', port: 2302, username: 'root' }
  assert.equal(isColabServer(drawing), true)
  assert.equal(isColabServer({ ...drawing, host: 'gpu.example.test' }), false)
  assert.equal(isColabServer({ ...drawing, port: 2301 }), false)
})

test('only the exact pinned SSH command selects the Colab form', () => {
  assert.equal(isColabCommand(' ssh -p 2302 root@127.0.0.1 '), true)
  for (const command of ['ssh -p 2302 root@gpu.example.test', 'ssh -p 2301 root@127.0.0.1',
    'ssh -p 2302 user@127.0.0.1', 'ssh -p 2302 root@localhost', 'ssh -p 2302 root@127.0.0.1 other']) {
    assert.equal(isColabCommand(command), false)
  }
})

test('the remembered ready server wins, else the newest ready one', () => {
  const servers = [server('a', 30587, 5), server('b', 22, 1), server('p', 22, 9, 'host_key_pending')]
  const storage = memory()
  assert.equal(rememberedServerId(servers, storage), 'a')
  saveServerId(storage, 'b')
  assert.equal(storage.data.get(SERVER_STORAGE_KEY), 'b')
  assert.equal(rememberedServerId(servers, storage), 'b')
  saveServerId(storage, 'p') // not ready -> fall back
  assert.equal(rememberedServerId(servers, storage), 'a')
  saveServerId(storage, '')
  assert.equal(storage.data.has(SERVER_STORAGE_KEY), false)
  assert.equal(rememberedServerId([], null), '')
})

test('blocked storage never throws', () => {
  const blocked: ServerStorage = { getItem: () => { throw new Error('x') }, setItem: () => { throw new Error('x') }, removeItem: () => { throw new Error('x') } }
  saveServerId(blocked, 'a')
  assert.equal(rememberedServerId([server('a', 22, 1)], blocked), 'a')
})

test('only a saved server command may be replaced in the connect box', () => {
  const servers = [server('a', 30587, 5)]
  assert.equal(isSavedCommand(' ssh -p 30587 root@a.example.test ', servers), true)
  assert.equal(isSavedCommand('ssh -p 1 root@new.example.test', servers), false)
})
