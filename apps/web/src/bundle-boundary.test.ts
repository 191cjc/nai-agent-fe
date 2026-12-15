/// <reference types="node" />
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const SRC_ROOT = dirname(fileURLToPath(import.meta.url))
const FORBIDDEN_LOCAL = new Set(['prompt-zh.ts', 'recipe-gloss.ts', 'Pose3DEditor.tsx'])
const FORBIDDEN_PACKAGES = new Set(['three', '@pixiv/three-vrm'])

function resolveLocal(fromFile: string, specifier: string): string | null {
  const base = resolve(dirname(fromFile), specifier)
  for (const candidate of [base, `${base}.ts`, `${base}.tsx`, resolve(base, 'index.ts'), resolve(base, 'index.tsx')]) {
    if (existsSync(candidate)) return candidate
  }
  return null
}

function staticValueSpecifiers(filePath: string): string[] {
  const source = readFileSync(filePath, 'utf8')
  const specifiers: string[] = []
  const re = /^\s*import\s+(.+?)\s+from\s+['"]([^'"]+)['"]/gms
  for (const match of source.matchAll(re)) {
    const clause = match[1].trim()
    const specifier = match[2]
    if (clause.startsWith('type ') || clause.startsWith('type{')) continue
    if (clause.startsWith('{') && clause.endsWith('}')) {
      const items = clause.slice(1, -1).split(',').map(item => item.trim()).filter(Boolean)
      if (items.length > 0 && items.every(item => item.startsWith('type '))) continue
    }
    specifiers.push(specifier)
  }
  return specifiers
}

test('entry bundle does not statically import prompt-zh dictionary or 3D/VRM editor', () => {
  const entry = resolve(SRC_ROOT, 'main.tsx')
  const seen = new Set<string>([entry])
  const queue: Array<{ file: string; trail: string[] }> = [{ file: entry, trail: ['main.tsx'] }]
  const violations: string[] = []

  while (queue.length > 0) {
    const current = queue.shift()!
    for (const specifier of staticValueSpecifiers(current.file)) {
      if (!specifier.startsWith('.')) {
        if (FORBIDDEN_PACKAGES.has(specifier) || specifier.startsWith('three/')) {
          violations.push(`${[...current.trail, specifier].join(' -> ')}`)
        }
        continue
      }
      const next = resolveLocal(current.file, specifier)
      if (!next) continue
      const label = next.slice(SRC_ROOT.length + 1)
      if (FORBIDDEN_LOCAL.has(label)) {
        violations.push(`${[...current.trail, label].join(' -> ')}`)
        continue
      }
      if (!seen.has(next)) {
        seen.add(next)
        queue.push({ file: next, trail: [...current.trail, label] })
      }
    }
  }
  assert.deepEqual(violations, [], `Heavy lazy modules reached from main.tsx:\n${violations.join('\n')}`)
})

test('index.html keeps the discreet workspace title and iOS web-app title', () => {
  const html = readFileSync(resolve(SRC_ROOT, '..', 'index.html'), 'utf8')
  assert.match(html, /<title>workspace<\/title>/)
  assert.match(html, /<meta\s+name="apple-mobile-web-app-title"\s+content="workspace"\s*\/?>/)
})
