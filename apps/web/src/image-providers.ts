/**
 * External (non-NovelAI) image services for character training sets and workflow views.
 * GPT and Gemini share one shape: natural-language instructions, all references per call,
 * no seed, no NovelAI tuning. Pure module: only type imports, so node tests can load it.
 */
import type { GenerationRequest } from './api'

export type ImageShape = 'portrait' | 'square' | 'landscape'
export interface ImageSize { label: string; width: number; height: number }
export type ExternalImageMode = 'gpt' | 'gemini'

export const GPT_SIZES: Record<ImageShape, ImageSize> = {
  portrait: { label: '竖版 1024×1536', width: 1024, height: 1536 },
  square: { label: '方形 1024×1024', width: 1024, height: 1024 },
  landscape: { label: '横版 1536×1024', width: 1536, height: 1024 },
}

/**
 * Gemini canvases select its aspect ratio (2:3, 1:1, 3:2); canvases stay multiples of 64 like
 * every group, and Gemini renders them at its 1K size (e.g. 848×1264 for 2:3).
 */
export const GEMINI_SIZES: Record<ImageShape, ImageSize> = {
  portrait: { label: '竖图 2:3', width: 1024, height: 1536 },
  square: { label: '方形 1:1', width: 1024, height: 1024 },
  landscape: { label: '横图 3:2', width: 1536, height: 1024 },
}

/** Every Gemini aspect ratio as an exact 64-multiple canvas (keys are the ratios). */
export const GEMINI_RATIO_SIZES: Record<string, ImageSize> = Object.fromEntries(([
  ['1:1', 1024, 1024, '方形'], ['2:3', 1024, 1536, '竖图'], ['3:2', 1536, 1024, '横图'],
  ['3:4', 1152, 1536, '竖图'], ['4:3', 1536, 1152, '横图'], ['4:5', 1024, 1280, '竖图'],
  ['5:4', 1280, 1024, '横图'], ['9:16', 1152, 2048, '竖长图'], ['16:9', 2048, 1152, '宽屏'],
  ['21:9', 1344, 576, '超宽屏'], ['1:4', 512, 2048, '竖条'], ['4:1', 2048, 512, '横条'],
  ['1:8', 256, 2048, '细竖条'], ['8:1', 2048, 256, '细横条'],
] as const).map(([ratio, width, height, name]) => [ratio, { label: `${name} ${ratio}`, width, height }]))

export interface ExternalImageProvider {
  label: string
  sampler: string
  /** Used only when the server did not report its configured model. */
  defaultModel: string
  /** Orientation canvases used for automatic framing and cross-provider mapping. */
  sizes: Record<ImageShape, ImageSize>
  /** Every selectable canvas, keyed by the settings value stored for it. */
  choices: Record<string, ImageSize>
  maxSamples: number
}

export const EXTERNAL_IMAGE: Record<ExternalImageMode, ExternalImageProvider> = {
  gpt: { label: 'GPT', sampler: 'gpt-image', defaultModel: 'gpt-image-2.6-sunburst', sizes: GPT_SIZES, choices: GPT_SIZES, maxSamples: 4 },
  gemini: { label: 'Gemini', sampler: 'gemini-image', defaultModel: 'gemini-3.1-flash-image', sizes: GEMINI_SIZES, choices: GEMINI_RATIO_SIZES, maxSamples: 4 },
}

export function isExternalImageMode(mode: unknown): mode is ExternalImageMode {
  return mode === 'gpt' || mode === 'gemini'
}

export function imageShape(width: number, height: number): ImageShape {
  return width > height ? 'landscape' : width < height ? 'portrait' : 'square'
}

/** The provider's canvas with the same orientation as the given size. */
export function sizeForShape(mode: ExternalImageMode, width: number, height: number): ImageSize {
  return EXTERNAL_IMAGE[mode].sizes[imageShape(width, height)]
}

export function supportedSize(mode: ExternalImageMode, width: number, height: number): boolean {
  return Object.values(EXTERNAL_IMAGE[mode].choices).some(size => size.width === width && size.height === height)
}

/** Neutral group parameters: the external service ignores NovelAI model, sampler, steps, CFG and negatives. */
export function externalImageParameters(mode: ExternalImageMode, options: {
  model?: string | null; style: string; width: number; height: number; samples: number
}): GenerationRequest {
  const provider = EXTERNAL_IMAGE[mode]
  return {
    prompt_comments: true, positive_prompt: '', style_prompt: options.style, character_prompts: [],
    auto_character_position: false, negative_prompt: '', model: options.model ?? provider.defaultModel,
    width: options.width, height: options.height, steps: 1, cfg_scale: 0, sampler: provider.sampler,
    seed: null, sample_count: options.samples, quality: false,
  }
}
