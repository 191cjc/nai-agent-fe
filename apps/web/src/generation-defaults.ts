/** Initial NovelAI draft value; saved or explicitly cleared prompts stay authoritative. */
export const DEFAULT_NOVELAI_NEGATIVE_PROMPT = [
  'lowres, worst quality, bad quality, jpeg artifacts, blurry, unfinished',
  'bad anatomy, bad hands, extra digits, missing fingers, fused fingers, extra limbs, malformed limbs',
  'text, watermark, signature, logo',
].join(', ')
