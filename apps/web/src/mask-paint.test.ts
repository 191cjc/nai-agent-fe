import { test } from 'node:test'
import assert from 'node:assert/strict'
import { decodeMask, encodeMask, maskGrid, strokeCells } from './mask-paint.ts'

test('brush masks round-trip as run lengths and strokes paint/erase cells', () => {
  const { cols, rows } = maskGrid(1216, 832)
  assert.deepEqual([cols, rows], [152, 104])
  const cells = new Uint8Array(cols * rows)
  assert.equal(encodeMask(cells), null)
  strokeCells(cells, cols, rows, [0.1, 0.5], [0.3, 0.5], 3, 1)
  const text = encodeMask(cells)!
  assert.match(text, /^\d+(,\d+)*$/)
  assert.deepEqual(decodeMask(text, cols, rows), cells)
  assert.equal(text.split(',').map(Number).reduce((a, b) => a + b, 0), cols * rows)
  const middle = Math.round(0.5 * rows) * cols + Math.round(0.2 * cols)
  assert.equal(cells[middle], 1)
  strokeCells(cells, cols, rows, [0.2, 0.5], [0.2, 0.5], 4, 0)
  assert.equal(cells[middle], 0)
  assert.equal(decodeMask('1,2', cols, rows).some(value => value), false)  // wrong size -> empty
})
