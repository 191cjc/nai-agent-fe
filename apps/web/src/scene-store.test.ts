/// <reference types="node" />
import { test } from 'node:test'
import assert from 'node:assert/strict'
import type { ComfyCharacterPreset, ComfyPosePreset, ComfyPosePresetInput, ComfyRunDetail, ComfySceneDraft, ComfySceneDraftSave } from './comfy-api'
import { JOINTS, defaultNovelAi, standingJoints, toScene, type Scene } from './scene-geometry.ts'
import { DRAFT_KEY, SceneStore, type SceneClient } from './scene-store.ts'

const character = (id: string, name: string, lora: string | null, positive: string, animaLora: string | null = null): ComfyCharacterPreset => ({
  id, name, lora_name: lora, anima_lora_name: animaLora, anima_negative_lora: null, trigger: name.toLowerCase(), strength: 0.7, anima_strength: 1, anima_negative_strength: -1, positive, negative: '', created_at: 0, updated_at: 0,
})
const CHARACTERS = [
  character('c1', 'Heilong', 'aoqiheilong_v2.safetensors', 'white hair, yellow eyes', 'heilong_anima.safetensors'),
  character('c2', 'Bailong', 'aoqibailong_v2.safetensors', 'brown hair, purple eyes', 'bailong_anima.safetensors'),
  character('c3', 'Miya', 'aoqimiya_v2.safetensors', 'blonde hair', null),
  character('c4', 'Plain', null, 'red hair', null),
]
const POSE: ComfyPosePreset = {
  id: 'p1', key: 'close-duo-stand', builtin: true, name: '近距双人站立', aspect_w: 1216, aspect_h: 832, line_width: 0.015625,
  base_prompt: '2girls, simple background', created_at: 0, updated_at: 0,
  figures: [{ joints: standingJoints(1216 / 832, 0.35), region: null, action: 'standing' },
    { joints: standingJoints(1216 / 832, 0.65), region: null, action: 'waving' }],
}

class MemoryStorage {
  data = new Map<string, string>()
  getItem(key: string) { return this.data.get(key) ?? null }
  setItem(key: string, value: string) { this.data.set(key, value) }
  removeItem(key: string) { this.data.delete(key) }
}

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T

/** In-memory `/api/comfy/scene-draft` with the server's revision check. */
class DraftServer {
  draft: ComfySceneDraft = { scene: null, actions: [], revision: 0, updated_at: null }
  saves: { body: ComfySceneDraftSave; keepalive: boolean }[] = []
  loads = 0
  fail: Error | null = null
  sceneDraft = () => { this.loads += 1; return Promise.resolve(clone(this.draft)) }
  saveSceneDraft = (body: ComfySceneDraftSave, keepalive = false) => {
    this.saves.push({ body: clone(body), keepalive })
    if (this.fail) return Promise.reject(this.fail)
    if (body.base_revision !== this.draft.revision) return Promise.resolve({ conflict: true, draft: clone(this.draft) })
    this.draft = { scene: clone(body.scene), actions: [...body.actions], revision: this.draft.revision + 1, updated_at: 100 + this.draft.revision }
    return Promise.resolve({ conflict: false, draft: clone(this.draft) })
  }
  /** Another device saves. */
  external(mutate: (scene: Scene) => void): void {
    const scene = clone(this.draft.scene!)
    mutate(scene)
    this.draft = { ...this.draft, scene, revision: this.draft.revision + 1, updated_at: 500 }
  }
}

function fakeClient(overrides: Partial<SceneClient> = {}) {
  const calls: { method: string; args: unknown[] }[] = []
  const record = <T>(method: string, value: (...args: never[]) => T) => (...args: unknown[]) => {
    calls.push({ method, args })
    return Promise.resolve((value as (...a: unknown[]) => T)(...args))
  }
  const client: SceneClient = {
    characterPresets: record('characterPresets', () => CHARACTERS),
    createCharacterPreset: record('createCharacterPreset', input => ({ ...(input as object), id: 'new', created_at: 1, updated_at: 1 }) as unknown as ComfyCharacterPreset),
    updateCharacterPreset: record('updateCharacterPreset', (id, input) => ({ ...(input as object), id, created_at: 1, updated_at: 2 }) as unknown as ComfyCharacterPreset),
    deleteCharacterPreset: record('deleteCharacterPreset', () => undefined),
    posePresets: record('posePresets', () => [POSE]),
    createPosePreset: record('createPosePreset', input => ({ ...(input as ComfyPosePresetInput), id: 'own', key: null, builtin: false, created_at: 1, updated_at: 1 })),
    updatePosePreset: record('updatePosePreset', (id, input) => ({ ...(input as ComfyPosePresetInput), id: id as string, key: null, builtin: false, created_at: 1, updated_at: 2 })),
    deletePosePreset: record('deletePosePreset', () => undefined),
    compileScene: record('compileScene', () => ({ graph: { 3: {} }, pose_png_sha256: 'x', outputs: { 9: 'final' as const }, loras: [], warnings: ['w'] })),
    poseImage: record('poseImage', () => new Blob()),
    createSceneRun: record('createSceneRun', body => ({ id: (body as { id: string }).id, source_kind: 'scene' }) as unknown as ComfyRunDetail),
    sceneDraft: record('sceneDraft', () => ({ scene: null, actions: [], revision: 0, updated_at: null })),
    saveSceneDraft: record('saveSceneDraft', () => ({ conflict: false, draft: { scene: null, actions: [], revision: 1, updated_at: 1 } })),
    ...overrides,
  }
  return { client, calls }
}

function makeStore(options: { storage?: MemoryStorage; client?: SceneClient; server?: DraftServer; now?: () => number } = {}) {
  const fake = fakeClient(options.server ? { sceneDraft: options.server.sceneDraft, saveSceneDraft: options.server.saveSceneDraft } : {})
  const runs: ComfyRunDetail[] = []
  let id = 0
  const store = new SceneStore({ client: options.client ?? fake.client, errorText: error => `ERR:${(error as Error).message}`, legacyStorage: options.storage ?? null,
    onRun: run => runs.push(run), now: options.now, newId: () => `id-${++id}` })
  return { store, calls: fake.calls, runs }
}

test('starts with one standing figure and ComfyScene defaults', () => {
  const { store } = makeStore()
  assert.equal(store.draft.figures.length, 1)
  assert.equal(store.draft.canvas.w, 1216)
  assert.deepEqual(store.draft.repaint.passes, [0.4, 0.35, 0.3])
  assert.equal(store.selectedId, store.draft.figures[0].id)
})

test('undo and redo restore figures and selection', () => {
  const { store } = makeStore()
  store.addFigure()
  assert.equal(store.draft.figures.length, 2)
  const added = store.selectedId
  store.undo()
  assert.equal(store.draft.figures.length, 1)
  assert.equal(store.selectedId, store.draft.figures[0].id)
  assert.ok(store.canRedo)
  store.redo()
  assert.equal(store.draft.figures.length, 2)
  assert.equal(store.draft.figures[1].id, added)
  store.removeFigure(store.draft.figures[0].id)
  assert.equal(store.draft.figures.length, 1)
  assert.equal(store.canRedo, false)
})

test('typing coalesces into one undo step; separate fields do not', () => {
  let now = 1000
  const { store } = makeStore({ now: () => now })
  store.update(draft => { draft.base_prompt = 'a' }, 'base')
  now += 200; store.update(draft => { draft.base_prompt = 'ab' }, 'base')
  now += 200; store.update(draft => { draft.base_prompt = 'abc' }, 'base')
  now += 200; store.update(draft => { draft.count = 4 }, 'count')
  now += 5000; store.update(draft => { draft.base_prompt = 'abcd' }, 'base')
  assert.equal(store.past.length, 3)
  store.undo(); assert.equal(store.draft.base_prompt, 'abc')
  store.undo(); assert.equal(store.draft.count, 1)
  store.undo(); assert.equal(store.draft.base_prompt, '')
})

test('a drag is one undo step and a click without movement leaves none', () => {
  const { store } = makeStore()
  const figure = store.draft.figures[0]
  const before = figure.joints[4]
  store.beginGesture(figure.id)
  store.dragJoint(figure.id, 4, [0.1, 0.2])
  store.dragJoint(figure.id, 4, [0.15, 0.25])
  store.endGesture()
  assert.deepEqual(store.draft.figures[0].joints[4], [0.15, 0.25])
  assert.equal(store.past.length, 1)
  store.beginGesture(figure.id); store.endGesture()
  assert.equal(store.past.length, 1)
  store.undo()
  assert.deepEqual(store.draft.figures[0].joints[4], before)
})

test('body drag moves relative to the gesture start', () => {
  const { store } = makeStore()
  const id = store.draft.figures[0].id
  const neck = store.draft.figures[0].joints[1]!
  store.beginGesture(id)
  store.dragFigure(id, 0.05, 0)
  store.dragFigure(id, 0.1, 0.02)
  store.endGesture()
  const moved = store.draft.figures[0].joints[1]!
  assert.ok(Math.abs(moved[0] - (neck[0] + 0.1)) < 1e-12 && Math.abs(moved[1] - (neck[1] + 0.02)) < 1e-12)
})

test('hide/show joints, manual region and transforms are undoable', () => {
  const { store } = makeStore()
  const id = store.draft.figures[0].id
  store.toggleJoint(id, 3)
  assert.equal(store.draft.figures[0].joints[3], null)
  store.toggleJoint(id, 3)
  assert.ok(store.draft.figures[0].joints[3])
  store.setRegionManual(id, true)
  assert.ok(store.draft.figures[0].region)
  store.beginGesture(id)
  store.dragRegion(id, 'se', 0.05, 0.05)
  store.endGesture()
  store.mirrorSelected(); store.scaleSelected(1.1); store.rotateSelected(15)
  assert.equal(store.past.length, 7)
  for (let index = 0; index < 7; index += 1) store.undo()
  assert.deepEqual(store.draft.figures[0].joints, standingJoints(1216 / 832))
  assert.equal(store.draft.figures[0].region, null)
})

test('changing the canvas size refits skeletons', () => {
  const { store } = makeStore()
  store.setCanvas(832, 1216)
  assert.deepEqual(store.draft.figures[0].joints.map(j => j!.map(c => +c.toFixed(9))), standingJoints(832 / 1216).map(j => j.map(c => +c.toFixed(9))))
})

test('the draft loads from the server with action texts; no server draft keeps the defaults', async () => {
  const server = new DraftServer()
  const empty = makeStore({ server }).store
  assert.equal(empty.syncStatus, 'loading')
  await empty.loadDraft()
  assert.equal(empty.syncStatus, 'saved')
  assert.equal(empty.draft.figures.length, 1)
  assert.equal(server.saves.length, 0)
  empty.dispose()

  const scene = makeStore().store.scene
  server.draft = { scene: { ...scene, base_prompt: 'from server' }, actions: ['waving'], revision: 4, updated_at: 9 }
  const { store } = makeStore({ server })
  store.update(draft => { draft.base_prompt = 'x' })
  store.undo()
  await store.loadDraft()
  assert.equal(store.draft.base_prompt, 'from server')
  assert.equal(store.draft.figures[0].action, 'waving')
  assert.equal(store.revision, 4)
  assert.equal(store.canUndo, false)
  await store.save()
  assert.equal(server.saves.length, 0, 'an unchanged draft is not saved again')
  store.dispose()
})

test('edits save the API scene plus actions with the last revision; flush uses keepalive', async () => {
  const server = new DraftServer()
  const { store } = makeStore({ server })
  await store.loadDraft()
  store.update(draft => { draft.base_prompt = 'one'; draft.figures[0].action = 'sitting' })
  assert.equal(store.syncStatus, 'unsaved')
  const saving = store.save()
  assert.equal(store.syncStatus, 'saving')
  await saving
  assert.equal(store.syncStatus, 'saved')
  const first = server.saves[0]
  assert.equal(first.body.base_revision, 0)
  assert.equal(first.body.scene.base_prompt, 'one')
  assert.deepEqual(first.body.actions, ['sitting'])
  assert.ok(!('id' in first.body.scene.figures[0]) && !('action' in first.body.scene.figures[0]))
  store.update(draft => { draft.base_prompt = 'two' })
  store.flush()
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.deepEqual(server.saves.map(save => [save.body.base_revision, save.keepalive]), [[0, false], [1, true]])
  assert.equal(store.revision, 2)
  store.dispose()
})

test('edits during a save are saved afterwards; failures show an error and can be retried', async () => {
  const server = new DraftServer()
  const { store } = makeStore({ server })
  await store.loadDraft()
  store.update(draft => { draft.base_prompt = 'a' })
  const saving = store.save()
  store.update(draft => { draft.base_prompt = 'b' })
  void store.save()
  await saving
  assert.deepEqual(server.saves.map(save => save.body.scene.base_prompt), ['a', 'b'])
  assert.equal(store.syncStatus, 'saved')

  server.fail = new Error('offline')
  store.update(draft => { draft.base_prompt = 'c' })
  await store.save()
  assert.equal(store.syncStatus, 'error')
  assert.equal(store.syncError, 'ERR:offline')
  server.fail = null
  await store.save()
  assert.equal(store.syncStatus, 'saved')
  assert.equal(server.draft.scene?.base_prompt, 'c')
  store.dispose()
})

test('a stale revision is a conflict: load the server draft (undoable) or overwrite it', async () => {
  const server = new DraftServer()
  const { store } = makeStore({ server })
  await store.loadDraft()
  store.update(draft => { draft.base_prompt = 'mine' })
  await store.save()
  server.external(scene => { scene.base_prompt = 'theirs' })
  store.update(draft => { draft.base_prompt = 'mine again' })
  await store.save()
  assert.equal(store.syncStatus, 'conflict')
  assert.equal(store.conflict?.revision, 2)
  await store.save()
  assert.equal(server.saves.length, 2, 'no saves while the conflict is open')

  store.useServerDraft()
  assert.equal(store.draft.base_prompt, 'theirs')
  assert.equal(store.syncStatus, 'saved')
  store.undo()
  assert.equal(store.draft.base_prompt, 'mine again')
  await store.save()
  assert.equal(server.draft.scene?.base_prompt, 'mine again')
  assert.equal(server.draft.revision, 3)

  server.external(scene => { scene.base_prompt = 'theirs 2' })
  store.update(draft => { draft.base_prompt = 'keep mine' })
  await store.save()
  assert.equal(store.syncStatus, 'conflict')
  await store.overwriteServerDraft()
  assert.equal(server.draft.scene?.base_prompt, 'keep mine')
  assert.equal(store.syncStatus, 'saved')
  store.dispose()
})

test('reopening the tab picks up a newer server draft unless there are unsaved edits', async () => {
  const server = new DraftServer()
  const { store } = makeStore({ server })
  await store.loadDraft()
  store.update(draft => { draft.base_prompt = 'here' })
  await store.save()
  server.external(scene => { scene.base_prompt = 'elsewhere' })
  await store.loadDraft()
  assert.equal(store.draft.base_prompt, 'elsewhere')
  store.undo()
  assert.equal(store.draft.base_prompt, 'here')
  const loads = server.loads
  await store.loadDraft()
  assert.equal(server.loads, loads, 'unsaved edits skip the reload; the save checks the revision')
  store.dispose()
})

test('a local-storage draft migrates once to an empty server and is then removed', async () => {
  const storage = new MemoryStorage()
  const legacy = makeStore().store
  legacy.update(draft => { draft.base_prompt = 'old local'; draft.figures[0].action = 'waving' })
  storage.setItem(DRAFT_KEY, JSON.stringify(legacy.draft))
  const server = new DraftServer()
  const { store } = makeStore({ storage, server })
  await store.loadDraft()
  assert.equal(store.draft.base_prompt, 'old local')
  assert.equal(store.draft.figures[0].action, 'waving')
  assert.equal(store.draft.figures[0].id, legacy.draft.figures[0].id)
  assert.deepEqual(server.saves.map(save => save.body.base_revision), [0])
  assert.deepEqual(server.draft.actions, ['waving'])
  assert.equal(storage.getItem(DRAFT_KEY), null)
  assert.equal(store.syncStatus, 'saved')
  store.dispose()

  // The server already has a draft: it wins and the local copy is dropped without upload.
  storage.setItem(DRAFT_KEY, JSON.stringify(legacy.draft))
  server.external(scene => { scene.base_prompt = 'server' })
  const second = makeStore({ storage, server }).store
  await second.loadDraft()
  assert.equal(second.draft.base_prompt, 'server')
  assert.equal(server.saves.length, 1)
  assert.equal(storage.getItem(DRAFT_KEY), null)
  second.dispose()

  // A legacy draft the server rejects stays open locally (unsaved) instead of being lost.
  const rejecting = new DraftServer()
  rejecting.fail = Object.assign(new Error('invalid'), { status: 422 })
  storage.setItem(DRAFT_KEY, JSON.stringify(legacy.draft))
  const third = makeStore({ storage, server: rejecting }).store
  await third.loadDraft()
  assert.equal(third.draft.base_prompt, 'old local')
  assert.equal(storage.getItem(DRAFT_KEY), null)
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(third.syncStatus, 'error')
  third.dispose()

  // A corrupt local draft is ignored.
  storage.setItem(DRAFT_KEY, '{not json')
  const fourth = makeStore({ storage, server: new DraftServer() }).store
  await fourth.loadDraft()
  assert.equal(fourth.draft.base_prompt, '')
  fourth.dispose()
})

test('edits made while the first load runs conflict with an existing server draft', async () => {
  const server = new DraftServer()
  server.draft = { scene: { ...makeStore().store.scene, base_prompt: 'server' }, actions: [], revision: 1, updated_at: 1 }
  const { store } = makeStore({ server })
  const loading = store.loadDraft()
  store.update(draft => { draft.base_prompt = 'typed early' })
  await loading
  assert.equal(store.syncStatus, 'conflict')
  assert.equal(store.draft.base_prompt, 'typed early')
  store.dispose()
})

test('reset (logout) clears the in-memory draft and ignores late save results', async () => {
  const server = new DraftServer()
  const { store } = makeStore({ server })
  await store.loadDraft()
  store.update(draft => { draft.base_prompt = 'private' })
  const saving = store.save()
  store.reset()
  await saving
  assert.equal(store.draft.base_prompt, '')
  assert.equal(store.revision, 0)
  assert.equal(store.canUndo, false)
  assert.equal(store.syncStatus, 'loading')
  await store.save()
  assert.equal(server.saves.length, 1, 'nothing is saved before the next load')
  store.dispose()
})

test('assigning a character fills untouched prompts and asks before overwriting edits', async () => {
  const { store } = makeStore()
  await store.loadPresets()
  const id = store.draft.figures[0].id
  store.assignCharacter(id, 'c1', false)
  assert.equal(store.draft.figures[0].prompt, '1girl, white hair, yellow eyes')
  store.assignCharacter(id, 'c2', false) // untouched: follows the character
  assert.equal(store.draft.figures[0].prompt, '1girl, brown hair, purple eyes')
  store.updateFigure(id, figure => { figure.prompt = 'my own prompt' })
  assert.equal(store.isPromptAuto(store.draft.figures[0]), false)
  store.assignCharacter(id, 'c1', false)
  assert.equal(store.draft.figures[0].prompt, 'my own prompt')
  assert.equal(store.draft.figures[0].character_preset, 'c1')
  store.assignCharacter(id, null, true)
  assert.equal(store.draft.figures[0].prompt, '1girl')
})

test('more than two character LoRAs is a warning, not a block (SDXL); Anima checks dual LoRAs & base requirement', async () => {
  const { store, calls } = makeStore()
  await store.loadPresets()
  store.setArchitecture('sdxl')
  store.addFigure(); store.addFigure(); store.addFigure()
  const ids = store.draft.figures.map(figure => figure.id)
  ;['c1', 'c2', 'c3', 'c4'].forEach((preset, index) => store.assignCharacter(ids[index], preset, true))
  assert.equal(store.characterLoraCount, 3)
  assert.equal(store.warnings.length, 1)
  assert.equal(store.problems.length, 0)
  await store.run('server-1')
  assert.ok(calls.some(call => call.method === 'createSceneRun'))

  // Switch back to Anima: counts anima_lora_name (c1 & c2 = 2), warns on c3 (SDXL only), blocks multi-figure without base.
  store.setArchitecture('anima')
  assert.equal(store.isAnima, true)
  assert.equal(store.characterLoraCount, 2)
  assert.ok(store.warnings.some(text => text.includes('Miya')))
  assert.ok(store.problems.some(text => text.includes('底图')))
  store.undo()
  assert.equal(store.isAnima, false)
})

test('loading a pose preset keeps characters by index and is undoable', async () => {
  const { store } = makeStore()
  await store.loadPresets()
  const id = store.draft.figures[0].id
  store.assignCharacter(id, 'c1', false)
  store.loadPose(POSE)
  assert.equal(store.draft.figures.length, 2)
  assert.equal(store.draft.figures[0].character_preset, 'c1')
  assert.equal(store.draft.figures[0].prompt, '1girl, white hair, yellow eyes')
  assert.equal(store.draft.figures[0].action, 'standing')
  assert.equal(store.draft.figures[1].prompt, '1girl')
  assert.equal(store.draft.figures[1].action, 'waving')
  assert.equal(store.draft.base_prompt, '2girls, simple background')
  assert.equal(store.draft.canvas.line_width, 0.015625)
  store.undo()
  assert.equal(store.draft.figures.length, 1)
})

test('pose presets save the current skeleton; rename keeps the stored skeleton', async () => {
  const { store, calls } = makeStore()
  await store.loadPresets()
  store.update(draft => { draft.figures[0].action = 'waving' })
  const saved = await store.savePose('mine')
  assert.ok(saved)
  const body = calls.find(call => call.method === 'createPosePreset')!.args[0] as ComfyPosePresetInput
  assert.equal(body.aspect_w, 1216); assert.equal(body.figures.length, 1)
  assert.equal(body.figures[0].joints.length, JOINTS); assert.equal(body.figures[0].action, 'waving')
  store.addFigure()
  await store.renamePose('own', 'renamed')
  const update = calls.find(call => call.method === 'updatePosePreset')!.args[1] as ComfyPosePresetInput
  assert.equal(update.name, 'renamed'); assert.equal(update.figures.length, 1)
  await store.overwritePose('own')
  const overwrite = calls.filter(call => call.method === 'updatePosePreset')[1].args[1] as ComfyPosePresetInput
  assert.equal(overwrite.name, 'renamed'); assert.equal(overwrite.figures.length, 2)
  await store.deletePose('own')
  assert.deepEqual(store.poses.map(pose => pose.id), ['p1'])
})

test('deleting a character preset unassigns its figures', async () => {
  const { store } = makeStore()
  await store.loadPresets()
  store.assignCharacter(store.draft.figures[0].id, 'c2', false)
  await store.deleteCharacter('c2')
  assert.equal(store.draft.figures[0].character_preset, null)
  assert.equal(store.characters.some(item => item.id === 'c2'), false)
})

test('run posts the API scene with a fresh id and name, and reports the run', async () => {
  const { store, calls, runs } = makeStore()
  await store.loadPresets()
  store.assignCharacter(store.draft.figures[0].id, 'c1', false)
  store.update(draft => { draft.seeds = { mode: 'fixed', value: 7 } })
  const run = await store.run('server-1')
  assert.ok(run)
  const body = calls.find(call => call.method === 'createSceneRun')!.args[0] as { id: string; server_id: string; name: string; scene: Scene }
  assert.equal(body.id, 'id-1'); assert.equal(body.server_id, 'server-1'); assert.equal(body.name, 'Heilong')
  assert.equal('action' in body.scene.figures[0], false); assert.equal('id' in body.scene.figures[0], false)
  assert.deepEqual(body.scene.seeds, { mode: 'fixed', value: 7 })
  assert.equal(runs.length, 1)
})

test('run is blocked by Anima multi-figure without base or missing regions; server errors are shown', async () => {
  const failing = fakeClient({ createSceneRun: () => Promise.reject(new Error('boom')) })
  const { store } = makeStore({ client: failing.client })
  store.addFigure()
  assert.equal(await store.run('server-1'), undefined)
  assert.match(store.error, /底图/)
  store.setArchitecture('sdxl')
  const id = store.draft.figures[1].id
  for (let joint = 0; joint < JOINTS; joint += 1) store.toggleJoint(id, joint)
  assert.equal(await store.run('server-1'), undefined)
  assert.match(store.error, /区域框/)
  store.removeFigure(id)
  assert.equal(await store.run('server-1'), undefined)
  assert.equal(store.error, 'ERR:boom')
})

test('check workflow keeps compile warnings; opening a frozen scene is undoable', async () => {
  const { store } = makeStore()
  await store.checkWorkflow()
  assert.deepEqual(store.compiled?.warnings, ['w'])
  const frozen = { ...store.scene, base_prompt: 'frozen', figures: [] }
  store.openScene(frozen)
  assert.equal(store.draft.base_prompt, 'frozen')
  assert.equal(store.draft.figures.length, 0)
  assert.equal(store.selectedId, null)
  store.undo()
  assert.equal(store.draft.figures.length, 1)
})

test('full-auto NovelAI scenes are submitted as a chain, not a scene run', async () => {
  const calls: string[] = []
  const chain = { id: 'id-1', name: 'x', server_id: 'server-1', status: 'generating' as const, generation_id: 'g', image_count: 2,
    run_ids: [], error_code: null, error_message: null, created_at: 1, updated_at: 1 }
  const fake = fakeClient({
    createSceneAuto: body => { calls.push(`auto:${(body.scene.novelai as { sample_count: number }).sample_count}`); return Promise.resolve(chain) },
    sceneAutos: () => Promise.resolve([]),
  })
  const { store } = makeStore({ client: fake.client })
  await store.loadPresets()
  store.update(draft => { draft.novelai = { ...defaultNovelAi(), sample_count: 2 } })
  await store.run('server-1')
  assert.deepEqual(calls, ['auto:2'])
  assert.ok(!fake.calls.some(call => call.method === 'createSceneRun'))
  assert.equal(store.autos[0].id, 'id-1')
  assert.match(store.notice, /NovelAI 正在生成 2 张底图/)
  store.reset()
})

test('brush strokes paint the selected figure and take the cells from others', async () => {
  const { store } = makeStore()
  await store.loadPresets()
  store.addFigure()
  const [a, b] = store.draft.figures.map(figure => figure.id)
  store.beginGesture(a); store.paintStroke(a, [0.3, 0.5], [0.6, 0.5], false); store.endGesture()
  assert.ok(store.draft.figures[0].mask)
  store.beginGesture(b); store.paintStroke(b, [0.3, 0.5], [0.6, 0.5], false); store.endGesture()
  assert.equal(store.draft.figures[0].mask, null)
  assert.ok(store.draft.figures[1].mask)
  store.undo()
  assert.ok(store.draft.figures[0].mask)
  assert.equal(store.draft.figures[1].mask, null)
  store.clearMask(a)
  assert.equal(store.draft.figures[0].mask, null)
})

test('an uploaded picture becomes the base: stored size, figures kept, list and delete', async () => {
  const upload = { id: '00000000-0000-4000-8000-0000000000bb', width: 1256, height: 840, source_width: 3000, source_height: 2000, byte_size: 9, created_at: 1 }
  const old = { ...upload, id: '00000000-0000-4000-8000-0000000000cc', width: 1024, height: 1024, source_width: 1024, source_height: 1024 }
  const fake = fakeClient({
    uploadBase: () => Promise.resolve(upload),
    baseUploads: () => Promise.resolve([old]),
    deleteBaseUpload: () => Promise.resolve(undefined),
  })
  const { store } = makeStore({ client: fake.client })
  store.addFigure()
  store.updateFigure(store.draft.figures[0].id, figure => { figure.prompt = 'white hair' })
  store.update(draft => { draft.novelai = { ...defaultNovelAi() } })
  await store.loadBaseUploads()
  assert.deepEqual(store.baseUploads.map(item => item.id), [old.id])
  await store.uploadBase(new Blob(['x'], { type: 'image/png' }))
  assert.deepEqual(store.baseUploads.map(item => item.id), [upload.id, old.id])
  const base = store.draft.base!
  assert.equal(base.upload_id, upload.id)
  assert.equal(base.generation_id, null)
  assert.equal(store.draft.novelai, null)
  assert.deepEqual([store.draft.canvas.w, store.draft.canvas.h], [1256, 840])
  assert.equal(store.draft.figures.length, 2)
  assert.equal(store.draft.figures[0].prompt, 'white hair')
  assert.deepEqual(store.draft.figures.map(figure => figure.region?.x), [0, 0.5])
  assert.match(store.notice, /3000×2000/)
  store.undo()
  assert.equal(store.draft.base, null)
  store.redo()
  await store.deleteBaseUpload(upload.id)
  assert.deepEqual(store.baseUploads.map(item => item.id), [old.id])
  assert.match(store.notice, /已删除/)
})


test('refining a gallery image is undoable and inpaint boxes every figure', () => {
  const { store } = makeStore()
  store.addFigure()
  const frozen = toScene(store.draft)
  store.refineImage(frozen, { id: '00000000-0000-4000-8000-0000000000cc', width: 1824, height: 1248 }, null)
  assert.equal(store.draft.base?.comfy_image_id, '00000000-0000-4000-8000-0000000000cc')
  assert.equal(store.draft.base?.inpaint, true)
  assert.equal(store.draft.canvas.w, 1824)
  assert.ok(store.draft.figures.every(figure => figure.region !== null))
  store.setInpaint(false)
  store.update(draft => { draft.figures[1].region = null })
  store.setInpaint(true)
  assert.ok(store.draft.figures[1].region !== null)
  for (let step = 0; step < 4; step++) store.undo()
  assert.equal(store.draft.base, null)
})

test('checkWorkflow also runs remote checkScene when serverId is given', async () => {
  const fake = fakeClient({
    compileScene: () => Promise.resolve({ graph: { 3: {} }, pose_png_sha256: null, outputs: { 9: 'final' as const }, loras: ['x.safetensors'], warnings: [] }),
    checkScene: () => Promise.resolve({ ready: false, missing_nodes: ['节点 AnimaLLLiteApply'], missing_models: ['模型 a.safetensors'] }),
  })
  const { store } = makeStore({ client: fake.client })
  await store.checkWorkflow('srv-1')
  assert.equal(store.serverCheck?.ready, false)
  assert.deepEqual(store.serverCheck?.missing_nodes, ['节点 AnimaLLLiteApply'])
  assert.equal(store.notice, '')
  store.update(draft => { draft.count = 2 })
  assert.equal(store.serverCheck, null)
})

test('per-character GPT/Gemini negative LoRA precedence and figure slice override', () => {
  const { store } = makeStore()
  const pGpt: ComfyCharacterPreset = {
    id: 'p-gpt', name: 'GptChar', lora_name: null, anima_lora_name: 'gptchar_anima.safetensors',
    anima_negative_lora: 'gpt_style_anima.safetensors', trigger: 'gptchar',
    strength: 0.7, anima_strength: 1, anima_negative_strength: -1, positive: 'white hair', negative: '',
    created_at: 1, updated_at: 1,
  }
  const pGem: ComfyCharacterPreset = {
    id: 'p-gem', name: 'GemChar', lora_name: null, anima_lora_name: 'gemchar_anima.safetensors',
    anima_negative_lora: 'gemini_style_anima.safetensors', trigger: 'gemchar',
    strength: 0.7, anima_strength: 1, anima_negative_strength: -0.8, positive: 'black hair', negative: '',
    created_at: 2, updated_at: 2,
  }
  store.characters = [pGpt, pGem]
  store.addFigure()
  store.assignCharacter(store.draft.figures[0].id, pGpt.id, true)
  store.assignCharacter(store.draft.figures[1].id, pGem.id, true)
  assert.equal(store.figureNegativeLora(store.draft.figures[0]).lora, 'gpt_style_anima.safetensors')
  assert.equal(store.figureNegativeLora(store.draft.figures[1]).lora, 'gemini_style_anima.safetensors')
  assert.equal(store.figureNegativeLora(store.draft.figures[1]).strength, -0.8)

  // Override figure 0 to sliced LoRA and explicitly disable negative LoRA
  store.updateFigure(store.draft.figures[0].id, fig => {
    fig.lora_name = 'gptchar_anima_combobody.safetensors'
    fig.negative_lora = ''
  })
  assert.equal(store.figureLora(store.draft.figures[0]).name, 'gptchar_anima_combobody.safetensors')
  assert.equal(store.figureNegativeLora(store.draft.figures[0]).lora, null)
  assert.equal(store.figureNegativeLora(store.draft.figures[0]).source, 'off')

  // Re-assigning character clears per-figure overrides cleanly
  store.assignCharacter(store.draft.figures[0].id, pGem.id, true)
  assert.equal(store.draft.figures[0].lora_name, null)
  assert.equal(store.draft.figures[0].negative_lora, null)
  assert.equal(store.figureNegativeLora(store.draft.figures[0]).lora, 'gemini_style_anima.safetensors')
})
