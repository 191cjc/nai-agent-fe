/**
 * External (non-NovelAI) image services for character training sets and workflow views.
 * GPT and Gemini share one shape: natural-language instructions, all references per call,
 * no seed, no NovelAI tuning. Pure module: only type imports, so node tests can load it.
 */
import type { Capabilities, GenerationRequest } from './api'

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
/** Hard upper bound enforced by the API for external image concurrency. */
export const MAX_EXTERNAL_CONCURRENCY = 16

/** Reported server concurrency cap for an external image lane, or null when unknown/disabled. */
export function laneConcurrencyMax(capabilities: Capabilities | null | undefined, lane: ExternalImageMode): number | null {
  const value = lane === 'gemini' ? capabilities?.gemini_concurrency_max : capabilities?.gpt_concurrency_max
  return typeof value === 'number' && Number.isInteger(value) && value >= 1 && value <= MAX_EXTERNAL_CONCURRENCY ? value : null
}

/** Format the run queue's active concurrency label, including the live server cap when known. */
export function parallelismLabel(current: number | null, max: number | null): string {
  if (current === null) return max !== null ? `同时生成：服务器上限（${max} 条）` : '同时生成：服务器上限 条'
  return max !== null ? `同时生成：${current} 条（上限 ${max}）` : `同时生成：${current} 条`
}

/** Validate a queued run's parallelism input against the lane's live server cap. */
export function parseParallelismInput(text: string, max: number | null): { value: number | null; error: string } {
  const limit = max ?? MAX_EXTERNAL_CONCURRENCY
  const trimmed = text.trim()
  const value = /^\d+$/.test(trimmed) ? Number(trimmed) : NaN
  if (!Number.isInteger(value) || value < 1 || value > limit) {
    return {
      value: null,
      error: limit === 1 ? '当前服务器上限为 1 条。' : `请输入 1–${limit} 的整数。`,
    }
  }
  return { value, error: '' }
}

/** Human-readable workflow failure reason including the exact backend error code. */
export function workflowErrorText(code: string, kind: 'preparation' | 'advice'): string {
  const shared: Record<string, string> = {
    content_policy: '被图像服务内容审核拒绝（content_policy）。可调整参考图或说明，或切换另一生图服务后重试。',
    provider_unavailable: '连接图像服务失败或建连超时（provider_unavailable），本次未扣费，请稍后重新生成。',
    provider_rate_limited: '图像服务触发限流（provider_rate_limited），请稍等片刻后重新生成。',
    insufficient_balance: '图像服务余额或配额不足（insufficient_balance），请检查账户额度或联系管理员。',
    provider_auth_error: '图像服务认证失败（provider_auth_error），请联系管理员。',
    invalid_request: '图像服务拒绝了本次请求参数（invalid_request），请检查尺寸、参考图或说明后重试。',
    invalid_result: '图像服务未返回有效图片（invalid_result），可能是模型未出图或响应异常，可重新生成。',
    gpt_image_unavailable: 'GPT 生图服务未配置（gpt_image_unavailable）。',
    gemini_image_unavailable: 'Gemini 生图服务未配置或不可用（gemini_image_unavailable）。',
    reference_unavailable: '所依赖的参考图或正面视图不可用（reference_unavailable），请检查参考图后重试。',
    advice_timeout: '特征建议请求超时（advice_timeout），请手动重试。',
    advice_busy: '建议服务繁忙（advice_busy），请稍后重试。',
    advice_unavailable: '建议服务暂不可用（advice_unavailable），请检查服务后重试。',
    advice_image_unsupported: '当前 AI 模型不支持读取图片（advice_image_unsupported），请更换支持图片的模型。',
    advice_failed: '特征建议生成失败（advice_failed），请手动重试。',
  }
  if (code === 'outcome_unknown') {
    return kind === 'advice'
      ? '上次建议结果未知（outcome_unknown），可能响应超时或上游异常；可手动发起新的建议。'
      : '上次执行结果未知（outcome_unknown），可能响应超时或上游异常；需要手动重新生成才会重试。'
  }
  if (shared[code]) return shared[code]
  return kind === 'advice'
    ? `建议未成功（${code}），请检查服务后手动重试。`
    : `本次未生成成功（${code}），可重新生成。`
}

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
