import assert from 'node:assert/strict'
import { test } from 'node:test'
import { WorkspaceNavStore, comfyTabForRoute, routeForComfyTab } from './workspace-nav.ts'

test('routeForComfyTab maps scene, gallery, assets and redirects deprecated server/profile tabs to Colab GPU popover', () => {
  assert.deepEqual(routeForComfyTab('scene'), { section: 'scene' })
  assert.deepEqual(routeForComfyTab('gallery'), { section: 'gallery', galleryTab: 'comfy' })
  assert.deepEqual(routeForComfyTab('loras'), { section: 'assets', assetsTab: 'loras' })
  assert.deepEqual(routeForComfyTab('training'), { section: 'assets', assetsTab: 'training-archive' })
  assert.deepEqual(routeForComfyTab('servers'), { section: 'scene', openGpu: true })
  assert.deepEqual(routeForComfyTab('profiles'), { section: 'scene', openGpu: true })
})

test('comfyTabForRoute resolves backing ComfyStore tab only for Comfy-powered routes', () => {
  assert.equal(comfyTabForRoute('studio', 'novelai', 'loras'), null)
  assert.equal(comfyTabForRoute('datasets', 'novelai', 'loras'), null)
  assert.equal(comfyTabForRoute('gallery', 'novelai', 'loras'), null)
  assert.equal(comfyTabForRoute('gallery', 'comfy', 'loras'), 'gallery')
  assert.equal(comfyTabForRoute('scene', 'novelai', 'loras'), 'scene')
  assert.equal(comfyTabForRoute('assets', 'novelai', 'loras'), 'loras')
  assert.equal(comfyTabForRoute('assets', 'novelai', 'characters'), 'loras')
  assert.equal(comfyTabForRoute('assets', 'novelai', 'training-archive'), 'training')
  assert.equal(comfyTabForRoute('assets', 'novelai', 'recipes'), null)
  assert.equal(comfyTabForRoute('assets', 'novelai', 'glossary'), null)
})

test('WorkspaceNavStore coordinates mutually exclusive header popovers and resets cleanly', () => {
  const nav = new WorkspaceNavStore()
  assert.equal(nav.section, 'studio')

  nav.toggleTasks()
  assert.equal(nav.tasksOpen, true)
  assert.equal(nav.gpuOpen, false)

  nav.toggleGpu()
  assert.equal(nav.tasksOpen, false)
  assert.equal(nav.gpuOpen, true)

  nav.go({ section: 'datasets', datasetTab: 'style-batch' })
  assert.equal(nav.section, 'datasets')
  assert.equal(nav.datasetTab, 'style-batch')
  assert.equal(nav.gpuOpen, false)

  nav.go(routeForComfyTab('servers'))
  assert.equal(nav.section, 'scene')
  assert.equal(nav.gpuOpen, true)

  nav.reset()
  assert.equal(nav.section, 'studio')
  assert.equal(nav.datasetTab, 'workflow')
  assert.equal(nav.galleryTab, 'novelai')
  assert.equal(nav.assetsTab, 'loras')
  assert.equal(nav.gpuOpen, false)
  assert.equal(nav.tasksOpen, false)
})
