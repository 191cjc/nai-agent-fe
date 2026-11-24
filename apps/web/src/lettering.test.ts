/// <reference types="node" />
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  MAX_ITEMS, MAX_SIZE, MAX_STORED, bodyPath, createItem, hitTest, insideBody, layoutText, loadLettering, normalizeLettering,
  saveLettering, shapeOf, tailPoints, thoughtBubbles, wrapLines, type KeyValueStorage, type LetterItem, type Measure,
} from './lettering.ts'

/** Every code point is `size` wide, so layout is predictable. */
const measure: Measure = (text, font) => Array.from(text).length * Number(/(\d+)px/.exec(font)?.[1] ?? 0)

const item = (patch: Partial<LetterItem> = {}): LetterItem => ({ ...createItem('speech', { x: 500, y: 400 }, 960, 'a'), ...patch })

class MemoryStorage implements KeyValueStorage {
  data = new Map<string, string>()
  getItem(key: string) { return this.data.get(key) ?? null }
  setItem(key: string, value: string) { this.data.set(key, value) }
  removeItem(key: string) { this.data.delete(key) }
}

test('wrapLines keeps hard breaks and wraps by code point', () => {
  assert.deepEqual(wrapLines('一二三四五\n六', 2), ['一二', '三四', '五', '六'])
  assert.deepEqual(wrapLines('a\r\n\nb', 0), ['a', '', 'b'])
  assert.deepEqual(wrapLines('😀😀😀', 2), ['😀😀', '😀'])
})

test('horizontal layout centres lines and measures the widest', () => {
  const block = layoutText(item({ text: '一二三\n四', vertical: false, size: 20, wrap: 0 }), measure)
  assert.equal(block.w, 60)
  assert.equal(block.h, 50)
  assert.deepEqual(block.runs.map(run => [run.text, run.x, run.y]), [['一二三', 0, -12.5], ['四', 0, 12.5]])
})

test('vertical layout runs columns right to left and rotates long marks', () => {
  const block = layoutText(item({ text: '啊ー\n好', vertical: true, size: 20, wrap: 0 }), measure)
  assert.equal(block.w, 50)
  assert.equal(block.h, 42)
  const [first, second, third] = block.runs
  assert.ok(first.x > third.x, 'first column is on the right')
  assert.equal(first.x, second.x)
  assert.ok(second.y > first.y)
  assert.equal(second.rotate, true)
  assert.equal(first.rotate, false)
})

test('vertical punctuation shifts to the upper right of its cell', () => {
  const block = layoutText(item({ text: '好。', vertical: true, size: 20, wrap: 0 }), measure)
  const [char, stop] = block.runs
  assert.ok(stop.x > char.x)
  assert.ok(stop.y - char.y < 21)
})

test('balloon grows with text; caption is a rectangle', () => {
  const short = shapeOf(item({ text: '嗯' }), measure)
  const long = shapeOf(item({ text: '一二三四五六七八九十', wrap: 0 }), measure)
  assert.ok(long.ry > short.ry)
  assert.equal(bodyPath(item({ kind: 'caption' }), short).commands[0][0], 'R')
  assert.equal(bodyPath(item(), short).commands[0][0], 'E')
})

test('shout spikes are deterministic per id', () => {
  const shout = item({ kind: 'shout' })
  const shape = shapeOf(shout, measure)
  assert.deepEqual(bodyPath(shout, shape), bodyPath(shout, shape))
  assert.notDeepEqual(bodyPath({ ...shout, id: 'b' }, shape), bodyPath(shout, shape))
})

test('tail starts on the body edge facing the tip and hides when the tip is inside', () => {
  const speech = item({ tail: { x: 500, y: 900 } })
  const shape = shapeOf(speech, measure)
  const points = tailPoints(speech, shape)
  assert.ok(points)
  assert.deepEqual(points[1], { x: 500, y: 900 })
  for (const base of [points[0], points[2]]) {
    assert.ok(base.y > speech.y, 'base is on the lower half')
    const r = ((base.x - speech.x) / shape.rx) ** 2 + ((base.y - speech.y) / shape.ry) ** 2
    assert.ok(r < 1 && r > 0.9)
  }
  assert.equal(tailPoints({ ...speech, tail: { x: 501, y: 401 } }, shape), null)
  assert.equal(thoughtBubbles({ ...speech, kind: 'thought' }, shape).length, 3)
  assert.deepEqual(thoughtBubbles(speech, shape), [], 'speech tails are triangles only')
})

test('hit test prefers the selected tail handle, then the topmost body', () => {
  const lower = item({ id: 'low' })
  const upper = item({ id: 'up', x: 520 })
  const items = [lower, upper]
  assert.deepEqual(hitTest(items, measure, { x: 510, y: 400 }, 10, null), { id: 'up', part: 'body' })
  assert.deepEqual(hitTest(items, measure, { x: lower.tail!.x + 3, y: lower.tail!.y }, 10, 'low'), { id: 'low', part: 'tail' })
  assert.equal(hitTest(items, measure, { x: 0, y: 0 }, 10, null), null)
})

test('rotated sound effects hit-test in their own frame', () => {
  const sfx = { ...createItem('sfx', { x: 100, y: 100 }, 960, 's'), text: '咚咚咚咚', vertical: false, rotation: 90 }
  const shape = shapeOf(sfx, measure)
  assert.ok(shape.rx > shape.ry)
  assert.ok(insideBody(sfx, shape, { x: 100, y: 100 + shape.rx * 0.9 }))
  assert.ok(!insideBody(sfx, shape, { x: 100 + shape.rx * 0.9, y: 100 }))
})

test('normalizeLettering drops junk and clamps values', () => {
  const result = normalizeLettering({ items: [
    { kind: 'bogus' }, null, 'x',
    { id: 'a', kind: 'caption', x: 'no', text: 3, size: 99999, wrap: -4, tail: { x: 1, y: 2 }, fill: 'red' },
    { id: 'a', kind: 'shout', tail: { x: 5, y: 6 }, rotation: 45 },
  ] })
  assert.equal(result.items.length, 2)
  const [caption, shout] = result.items
  assert.equal(caption.x, 0); assert.equal(caption.text, ''); assert.equal(caption.size, MAX_SIZE)
  assert.equal(caption.wrap, 0); assert.equal(caption.tail, null); assert.equal(caption.fill, '#000000')
  assert.notEqual(shout.id, 'a')
  assert.deepEqual(shout.tail, { x: 5, y: 6 })
  assert.equal(shout.rotation, 0)
  assert.equal(normalizeLettering({ items: Array.from({ length: 150 }, () => ({ kind: 'sfx' })) }).items.length, MAX_ITEMS)
  assert.deepEqual(normalizeLettering('garbage'), { version: 1, items: [], regions: [] })
})

test('storage round-trips, removes empty layouts and keeps the newest', () => {
  const storage = new MemoryStorage()
  saveLettering(storage, 'img', { items: [item()], regions: [] }, 1)
  assert.equal(loadLettering(storage, 'img').items[0].text, '对白')
  saveLettering(storage, 'img', { items: [], regions: [] }, 2)
  assert.equal(storage.getItem('comic-lettering:img'), null)
  for (let index = 0; index < MAX_STORED + 5; index += 1) saveLettering(storage, `i${index}`, { items: [item()], regions: [] }, 10 + index)
  assert.equal(storage.getItem('comic-lettering:i0'), null)
  assert.ok(storage.getItem(`comic-lettering:i${MAX_STORED + 4}`))
  assert.equal([...storage.data.keys()].filter(key => key.startsWith('comic-lettering:')).length, MAX_STORED)
  storage.setItem('comic-lettering:bad', '{not json')
  assert.deepEqual(loadLettering(storage, 'bad').items, [])
})
