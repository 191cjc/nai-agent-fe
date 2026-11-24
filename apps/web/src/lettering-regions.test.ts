/// <reference types="node" />
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  MAX_REGIONS, MAX_STRENGTH, MIN_REGION, clipBounds, cornerAt, createRegion, insideRegion, mosaicGrid, normalizeRegions,
  regionBounds, resizeFromCorner, type BlurRegion,
} from './lettering-regions.ts'
import { createItem, hitTest, loadLettering, normalizeLettering, saveLettering, type KeyValueStorage, type Measure } from './lettering.ts'

const measure: Measure = (text, font) => Array.from(text).length * Number(/(\d+)px/.exec(font)?.[1] ?? 0)
const region = (patch: Partial<BlurRegion> = {}): BlurRegion => ({ ...createRegion('blur', { x: 200, y: 100 }, 800, 'r'), w: 100, h: 60, ...patch })
let counter = 0
const nextId = () => `n${counter++}`

test('ellipse and rect containment', () => {
  const ellipse = region()
  assert.ok(insideRegion(ellipse, { x: 200, y: 100 }))
  assert.ok(insideRegion(ellipse, { x: 249, y: 100 }))
  assert.ok(!insideRegion(ellipse, { x: 248, y: 128 }), 'ellipse excludes the bounding box corner')
  assert.ok(insideRegion({ ...ellipse, shape: 'rect' }, { x: 248, y: 128 }))
})

test('corner resize keeps the opposite corner fixed and allows crossing over', () => {
  const box = region()
  assert.equal(cornerAt(box, { x: 252, y: 131 }, 5), 2)
  assert.equal(cornerAt(box, { x: 200, y: 100 }, 5), null)
  assert.deepEqual(resizeFromCorner(box, 2, { x: 300, y: 200 }), { x: 225, y: 135, w: 150, h: 130 })
  // Dragging the bottom-right corner past the fixed top-left flips the box.
  assert.deepEqual(resizeFromCorner(box, 2, { x: 100, y: 20 }), { x: 125, y: 45, w: 50, h: 50 })
  const tiny = resizeFromCorner(box, 0, { x: 249, y: 129 })
  assert.equal(tiny.w, MIN_REGION); assert.equal(tiny.h, MIN_REGION)
})

test('bounds clip to the image and mosaic cells align to a global grid', () => {
  assert.equal(clipBounds(regionBounds(region({ x: -500 })), 800, 600), null)
  assert.deepEqual(clipBounds({ left: -3.5, top: 10.2, right: 90.1, bottom: 700 }, 800, 600), { left: 0, top: 10, right: 91, bottom: 600 })
  const grid = mosaicGrid({ left: 13, top: 7, right: 61, bottom: 595 }, 16, 800, 600)
  assert.deepEqual(grid, { left: 0, top: 0, w: 64, h: 600, cols: 4, rows: 38 })
})

test('normalizeRegions validates, clamps and de-duplicates ids', () => {
  const taken = new Set(['dup'])
  const result = normalizeRegions([
    { effect: 'sharpen' }, null,
    { id: 'dup', effect: 'mosaic', shape: 'rect', x: 'a', w: 1, h: 2, strength: 9999, feather: -5 },
    ...Array.from({ length: 40 }, () => ({ effect: 'blur' })),
  ], nextId, taken)
  assert.equal(result.length, MAX_REGIONS)
  const [first] = result
  assert.notEqual(first.id, 'dup')
  assert.equal(first.shape, 'rect'); assert.equal(first.x, 0)
  assert.equal(first.w, MIN_REGION); assert.equal(first.strength, MAX_STRENGTH); assert.equal(first.feather, 0)
  assert.equal(result[1].shape, 'ellipse')
})

test('lettering is hit before regions; selected region corners win', () => {
  const balloon = createItem('speech', { x: 200, y: 100 }, 800, 'b')
  const blur = region({ w: 600, h: 400 })
  assert.deepEqual(hitTest([balloon], measure, { x: 200, y: 100 }, 6, null, [blur]), { id: 'b', part: 'body' })
  assert.deepEqual(hitTest([balloon], measure, { x: 200, y: 280 }, 6, null, [blur]), { id: 'r', part: 'region' })
  assert.deepEqual(hitTest([balloon], measure, { x: -100, y: -100 }, 6, 'r', [blur]), { id: 'r', part: 'corner', corner: 0 })
})

test('layouts round-trip regions and old layouts without regions still load', () => {
  const data = new Map<string, string>()
  const storage: KeyValueStorage = { getItem: key => data.get(key) ?? null, setItem: (key, value) => { data.set(key, value) }, removeItem: key => { data.delete(key) } }
  saveLettering(storage, 'only-regions', { items: [], regions: [region()] }, 1)
  assert.deepEqual(loadLettering(storage, 'only-regions').regions, [region()])
  const old = normalizeLettering({ version: 1, items: [createItem('caption', { x: 1, y: 1 }, 800, 'c')] })
  assert.equal(old.items.length, 1)
  assert.deepEqual(old.regions, [])
  // An item and a region sharing an id get distinct ids.
  const clash = normalizeLettering({ items: [createItem('sfx', { x: 1, y: 1 }, 800, 'same')], regions: [{ ...region(), id: 'same' }] })
  assert.notEqual(clash.regions[0].id, 'same')
})
