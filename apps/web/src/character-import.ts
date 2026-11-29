/**
 * ComfyUI character preset -> NovelAI character prompt: feature tags only. The LoRA
 * trigger means nothing to NovelAI and is dropped; SD weights "(tag:1.4)" become NovelAI
 * weights "1.4::tag::".
 */
export function novelaiFeatures(positive: string, trigger: string): string {
  const drop = trigger.trim().toLowerCase()
  return positive.split(',').map(tag => tag.trim()).filter(Boolean)
    .filter(tag => !drop || tag.toLowerCase() !== drop)
    .map(tag => {
      const weighted = /^\((.+):(\d+(?:\.\d+)?)\)$/.exec(tag)
      return weighted ? `${weighted[2]}::${weighted[1].trim()}::` : tag
    })
    .join(', ')
}
