import assert from 'node:assert/strict'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { runnerImport } from 'vite'
import { COLAB_COMMAND } from './comfy-server-memory.ts'
import { ANIMA_STYLE_LORA, defaultDraft, toScene } from './scene-geometry.ts'

const source = (name: string) => fileURLToPath(new URL(name, import.meta.url))
const { module: { WorkspaceApi } } = await runnerImport<typeof import('./api.ts')>(source('./api.ts'))
const { module: { ComfyStore } } = await runnerImport<typeof import('./comfy-store.ts')>(source('./comfy-store.ts'))

test('only Anima presets and base models initialize servers, without losing saved profiles', async () => {
  const profiles = [
    { id: 'old', definition: { models: [{ folder: 'checkpoints', file_name: 'NoobAI.safetensors' }] } },
    { id: 'style', definition: { models: [{ folder: 'loras', file_name: 'anima_style.safetensors' }] } },
    { id: 'current', definition: { models: [{ folder: 'diffusion_models', file_name: 'anima-base-v1.0.safetensors' }] } },
  ]
  const presets = ['noobai-eps-1.1', 'anima-colab', 'anima-mirror', 'anima-unknown'].map(key => ({ key }))
  const writes: unknown[] = []
  const store = new ComfyStore(new WorkspaceApi(async (path, init) => {
    if (init?.body) writes.push(JSON.parse(String(init.body)))
    if (path === '/api/comfy/profiles') return Response.json({ items: profiles })
    if (path === '/api/comfy/profile-presets') return Response.json({ items: presets })
    return Response.json({ items: [], next_offset: null })
  }), null)
  await store.refreshAll()
  assert.equal(store.error, '')
  assert.deepEqual(store.presets.map(preset => preset.key), ['anima-colab', 'anima-mirror'])
  assert.deepEqual(store.profiles.map(profile => profile.id), ['old', 'style', 'current'])
  assert.deepEqual(store.initializationProfiles.map(profile => profile.id), ['current'])
  await store.provision('mock', 'full', 'old')
  await store.provision('mock', 'full', 'current')
  assert.deepEqual(writes, [{ mode: 'full', profile_id: 'current' }])
  store.scene.dispose()
})

test('one-click connect pins Colab to Anima and never sends legacy draft LoRAs', async () => {
  const legacy = defaultDraft('sdxl')
  legacy.style.negative_lora = 'legacy-negative.safetensors'
  legacy.figures[0].lora_name = 'legacy-character.safetensors'
  const requests: unknown[] = []
  const store = new ComfyStore(new WorkspaceApi(async (path, init) => {
    if (path === '/api/comfy/scene-draft' && !init?.body) return Response.json({ scene: toScene(legacy), actions: [], revision: 1, updated_at: 1 })
    requests.push(JSON.parse(String(init?.body)))
    return Response.json({ status: 'needs_confirmation', fingerprint: 'test', server: { id: 'mock' } })
  }), null)
  store.open = true
  store.setConnectProfile('sdxl')
  assert.equal(store.connectProfile, 'anima')
  store.setConnectProfile('anima-mirror')
  store.setConnectCommand(COLAB_COMMAND)
  assert.equal(store.connectProfile, 'anima')
  store.setConnectCommand('mock')
  try {
    await store.scene.loadDraft()
    assert.equal(store.scene.draft.figures[0].lora_name, legacy.figures[0].lora_name)
    await store.connect()
    assert.deepEqual(requests, [{
      command: 'mock', confirm_fingerprint: null, profile: 'anima-mirror',
      style_lora: ANIMA_STYLE_LORA, negative_lora: null,
    }])
    assert.equal(store.scene.draft.sampler.checkpoint, legacy.sampler.checkpoint)
  } finally {
    store.close()
    store.scene.dispose()
  }
})

test('one-click connect keeps the selected Anima style and figure overrides', async () => {
  const requests: unknown[] = []
  const store = new ComfyStore(new WorkspaceApi(async (_path, init) => {
    requests.push(JSON.parse(String(init?.body)))
    return Response.json({ status: 'needs_confirmation', fingerprint: 'test', server: { id: 'mock' } })
  }), null)
  store.open = true
  store.setConnectCommand('mock')
  store.scene.update(draft => {
    draft.style.lora = 'style.safetensors'
    draft.style.negative_lora = 'negative.safetensors'
    draft.figures[0].lora_name = 'character.safetensors'
  })
  try {
    await store.connect()
    assert.deepEqual(requests, [{
      command: 'mock', confirm_fingerprint: null, profile: 'anima',
      style_lora: 'style.safetensors', negative_lora: 'negative.safetensors', extra_loras: ['character.safetensors'],
    }])
  } finally {
    store.close()
    store.scene.dispose()
  }
})

test('refreshAll prioritizes a ready Colab bridge over legacy servers and emits tab navigation hooks', async () => {
  const legacyServer = {
    id: 'srv-old', name: 'old-5090', host: 'i-2.gpushare.com', port: 26130, username: 'root',
    key_id: 'k1', key_name: 'k1', install_dir: null, comfy_port: 8188, status: 'ready',
    host_key_fingerprint: 'SHA256:old', pending_host_key_fingerprint: null, probe: null, probed_at: 10, updated_at: 200,
  }
  const colabServer = {
    id: 'srv-colab', name: 'colab-nai2', host: '127.0.0.1', port: 2302, username: 'root',
    key_id: 'k2', key_name: 'colab', install_dir: null, comfy_port: 8188, status: 'ready',
    host_key_fingerprint: 'SHA256:colab', pending_host_key_fingerprint: null, probe: null, probed_at: 5, updated_at: 100,
  }
  const seenTabs: string[] = []
  const store = new ComfyStore(new WorkspaceApi(async path => {
    if (path === '/api/comfy/servers') return Response.json({ items: [legacyServer, colabServer] })
    return Response.json({ items: [], next_offset: null })
  }), null, tab => { seenTabs.push(tab) })
  await store.show('gallery')
  assert.equal(store.colabServer?.id, 'srv-colab')
  assert.equal(store.activeServer?.id, 'srv-colab')
  store.setTab('loras')
  assert.deepEqual(seenTabs, ['gallery', 'loras'])
  store.close()
  store.scene.dispose()
})

test('setServer persists preferred server and refreshAll restores it from server preferences', async () => {
  const servers = [
    { id: 's1', name: 'One', host: '10.0.0.1', port: 22, username: 'u', status: 'ready', updated_at: 10 },
    { id: 's2', name: 'Two', host: '10.0.0.2', port: 22, username: 'u', status: 'ready', updated_at: 20 },
  ]
  const patches: unknown[] = []
  const store = new ComfyStore(new WorkspaceApi(async (path, init) => {
    if (path === '/api/comfy/servers') return Response.json({ items: servers })
    if (path === '/api/account/preferences' && init?.method === 'PATCH') {
      patches.push(JSON.parse(String(init.body)))
      return Response.json({ last_recipe_novelai: null, last_recipe_comfy: null, last_comfy_server_id: 's2' })
    }
    if (path === '/api/account/preferences') {
      return Response.json({ last_recipe_novelai: null, last_recipe_comfy: null, last_comfy_server_id: 's1' })
    }
    return Response.json({ items: [], next_offset: null })
  }), null)
  await store.refreshAll()
  assert.equal(store.activeServer?.id, 's1')
  assert.deepEqual(patches, [])
  store.setServer('s2')
  assert.equal(store.activeServer?.id, 's2')
  assert.deepEqual(patches, [{ last_comfy_server_id: 's2' }])
  store.scene.dispose()
})
