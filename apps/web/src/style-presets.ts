/** Independent character style pools: Danbooru-compatible medium/technique tags, no identity or framing. */
import type { CharacterMode } from './character-prompts'

export interface StylePreset {
  id: string
  label: string
  tags: string
  defaultOn: boolean
  note?: string
}

const GPT_PRESETS: readonly StylePreset[] = [
  { id: 'gpt-design', label: '日系平涂设定稿', tags: 'flat color, anime coloring, clean lineart, simple shading', defaultOn: true },
  { id: 'gpt-commercial', label: '动画截图／赛璐璐', tags: 'anime screencap, cel shading, lineart', defaultOn: true },
  { id: 'gpt-painting', label: '游戏 CG／清晰半厚涂', tags: 'game cg, painterly, detailed shading', defaultOn: true },
  { id: 'gpt-colored-lines', label: '彩线柔和插画', tags: 'colored lineart, soft shading, anime coloring', defaultOn: true },
  { id: 'gpt-2000s', label: '2000 年代动画', tags: '2000s (style), retro artstyle, anime coloring, cel shading', defaultOn: false },
  { id: 'gpt-warm-light', label: '暖光动画插画', tags: 'anime coloring, cel shading, warm lighting, sunlight', defaultOn: false },
  { id: 'gpt-rim-light', label: '轮廓光插画', tags: 'anime coloring, soft shading, rim lighting, backlit', defaultOn: false },
  { id: 'gpt-watercolor', label: '水彩', tags: 'watercolor (medium), traditional media', defaultOn: false, note: '人工筛选细节' },
  { id: 'gpt-pencil', label: '彩铅', tags: 'colored pencil (medium), traditional media', defaultOn: false, note: '人工筛选细节' },
]

const PRECISE_PRESETS: readonly StylePreset[] = [
  { id: 'precise-screencap', label: '动画截图／赛璐璐', tags: 'anime screencap, cel shading, lineart', defaultOn: true },
  { id: 'precise-2000s', label: '2000 年代彩色动画', tags: '2000s (style), retro artstyle, anime coloring', defaultOn: true },
  { id: 'precise-game-cg', label: '二次元游戏 CG', tags: 'game cg, detailed lineart, anime coloring', defaultOn: true },
  { id: 'precise-fantasy-painting', label: '清晰幻想厚涂', tags: 'fantasy illustration, painterly, detailed shading', defaultOn: true },
  { id: 'precise-1990s', label: '90 年代彩色动画', tags: '1990s (style), retro artstyle, anime coloring', defaultOn: false, note: '留意五官复古漂移' },
  { id: 'precise-flat', label: '平涂设定稿', tags: 'flat color, anime coloring, clean lineart, simple shading', defaultOn: false },
  { id: 'precise-rim-light', label: '轮廓光游戏 CG', tags: 'game cg, anime coloring, rim lighting', defaultOn: false },
  { id: 'precise-watercolor', label: '水彩', tags: 'watercolor (medium), traditional media', defaultOn: false, note: '人工筛选细节' },
  { id: 'precise-gouache', label: '水粉', tags: 'gouache (medium), traditional media', defaultOn: false, note: '人工筛选细节' },
]

export function characterStylePresets(mode: CharacterMode): readonly StylePreset[] {
  // Gemini follows natural-language style instructions like GPT.
  return mode === 'precise' ? PRECISE_PRESETS : GPT_PRESETS
}

export function defaultCharacterStyles(mode: CharacterMode): string[] {
  return characterStylePresets(mode).filter(preset => preset.defaultOn).map(preset => preset.tags)
}

/** Chosen presets in library order, optionally prefixed with non-style quality tags. */
export function presetStyles(prefix: string, ids: readonly string[], mode: CharacterMode): string[] {
  const shared = prefix.trim()
  return characterStylePresets(mode).filter(preset => ids.includes(preset.id))
    .map(preset => shared ? `${shared}, ${preset.tags}` : preset.tags)
}
