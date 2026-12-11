/// <reference types="node" />
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { EXTERNAL_IMAGE, GEMINI_SIZES, GPT_SIZES, externalImageParameters, isExternalImageMode, laneConcurrencyMax, parallelismLabel, parseParallelismInput, sizeForShape, supportedSize, workflowErrorText } from './image-providers.ts'
import { characterCategories, characterPrompts } from './character-prompts.ts'
import { characterStylePresets, defaultCharacterStyles } from './style-presets.ts'

test('only GPT and Gemini are external image modes', () => {
  assert.equal(isExternalImageMode('gpt'), true)
  assert.equal(isExternalImageMode('gemini'), true)
  for (const mode of ['precise', 'vibe', 'img2img', 'novelai', undefined, null]) assert.equal(isExternalImageMode(mode), false)
})

test('Gemini canvases are the 64-multiple aspect triple and map sizes by orientation', () => {
  assert.deepEqual(Object.values(GEMINI_SIZES).map(size => [size.width, size.height]), [[1024, 1536], [1024, 1024], [1536, 1024]])
  assert.deepEqual(Object.values(GPT_SIZES).map(size => [size.width, size.height]), [[1024, 1536], [1024, 1024], [1536, 1024]])
  assert.equal(sizeForShape('gemini', 1024, 1536), GEMINI_SIZES.portrait)
  assert.equal(sizeForShape('gemini', 1536, 1024), GEMINI_SIZES.landscape)
  assert.equal(sizeForShape('gpt', 848, 1264), GPT_SIZES.portrait)
  assert.equal(sizeForShape('gpt', 1024, 1024), GPT_SIZES.square)
  assert.equal(supportedSize('gemini', 1024, 1536), true)
  assert.equal(supportedSize('gemini', 848, 1264), false)
  assert.equal(supportedSize('gpt', 1264, 848), false)
})

test('Gemini offers all 14 aspect ratios as exact 64-multiple canvases', () => {
  const choices = Object.entries(EXTERNAL_IMAGE.gemini.choices)
  assert.equal(choices.length, 14)
  for (const [ratio, size] of choices) {
    const [a, b] = ratio.split(':').map(Number)
    assert.equal(size.width % 64, 0)
    assert.equal(size.height % 64, 0)
    assert.ok(size.width <= 2048 && size.height <= 2048)
    assert.equal(size.width * b, size.height * a, ratio)
    assert.equal(supportedSize('gemini', size.width, size.height), true)
  }
  assert.equal(supportedSize('gpt', 1152, 1536), false)
  assert.deepEqual(Object.keys(EXTERNAL_IMAGE.gpt.choices), ['portrait', 'square', 'landscape'])
})

test('GPT neutral parameters keep their established payload', () => {
  const parameters = externalImageParameters('gpt', { model: undefined, style: 'flat color', width: 1024, height: 1536, samples: 2 })
  assert.equal(JSON.stringify(parameters), JSON.stringify({
    prompt_comments: true, positive_prompt: '', style_prompt: 'flat color', character_prompts: [],
    auto_character_position: false, negative_prompt: '', model: 'gpt-image-2.6-sunburst',
    width: 1024, height: 1536, steps: 1, cfg_scale: 0, sampler: 'gpt-image',
    seed: null, sample_count: 2, quality: false,
  }))
})

test('Gemini neutral parameters use the Gemini sampler and server model', () => {
  const parameters = externalImageParameters('gemini', { model: 'gemini-x', style: 's', width: 1024, height: 1536, samples: 4 })
  assert.equal(parameters.sampler, 'gemini-image')
  assert.equal(parameters.model, 'gemini-x')
  assert.equal(parameters.steps, 1)
  assert.equal(parameters.cfg_scale, 0)
  assert.equal(parameters.quality, false)
  assert.equal(parameters.negative_prompt, '')
  assert.equal(externalImageParameters('gemini', { model: null, style: 's', width: 1024, height: 1536, samples: 1 }).model, EXTERNAL_IMAGE.gemini.defaultModel)
  assert.equal(EXTERNAL_IMAGE.gemini.defaultModel, 'gemini-3.1-flash-image')
  assert.equal(EXTERNAL_IMAGE.gemini.maxSamples, 4)
})

test('Gemini reuses the GPT content library and style presets', () => {
  assert.equal(characterCategories('gemini'), characterCategories('gpt'))
  assert.equal(characterPrompts('gemini'), characterPrompts('gpt'))
  assert.notEqual(characterPrompts('precise'), characterPrompts('gpt'))
  assert.equal(characterStylePresets('gemini'), characterStylePresets('gpt'))
  assert.deepEqual(defaultCharacterStyles('gemini'), defaultCharacterStyles('gpt'))
  assert.notDeepEqual(defaultCharacterStyles('precise'), defaultCharacterStyles('gpt'))
})

test('default character style pools use Danbooru-compatible style anchors without noise phrases', () => {
  const gptDefaults = defaultCharacterStyles('gpt')
  const preciseDefaults = defaultCharacterStyles('precise')
  assert.equal(gptDefaults.length, 4)
  assert.equal(preciseDefaults.length, 4)
  assert.ok(gptDefaults.some(tags => tags.includes('cel shading')))
  assert.ok(gptDefaults.some(tags => tags.includes('painterly')))
  assert.ok(preciseDefaults.some(tags => tags.includes('painterly')))
  for (const tags of [...gptDefaults, ...preciseDefaults]) {
    assert.ok(!tags.includes('full color'), tags)
    assert.ok(!tags.includes('defined color blocks'), tags)
    assert.ok(!tags.includes('restrained brushwork'), tags)
    assert.ok(!tags.includes('light color washes'), tags)
    assert.ok(!tags.includes('hard edges'), tags)
  }
})

test('triple-mix recommended category ids exist in GPT, Gemini and Precise libraries', () => {
  const gptCats = new Set(characterCategories('gpt').map(category => category.id))
  const geminiCats = new Set(characterCategories('gemini').map(category => category.id))
  const preciseCats = new Set(characterCategories('precise').map(category => category.id))
  for (const id of ['char-gpt-face', 'char-gpt-standing', 'char-gpt-upper']) assert.ok(gptCats.has(id), id)
  for (const id of ['char-gpt-sitting', 'char-gpt-daily', 'char-gpt-ground']) assert.ok(geminiCats.has(id), id)
  for (const id of ['char-precise-balance', 'char-precise-combat']) assert.ok(preciseCats.has(id), id)
  assert.ok(characterPrompts('gemini').some(item => item.category === 'char-gpt-sitting'))
})

test('lane concurrency helpers read per-lane server limits and validate inputs against them', () => {
  const caps = {
    gpt_image: true, gpt_image_model: 'gpt-x', gpt_concurrency_max: 15,
    gemini_image: true, gemini_image_model: 'gemini-x', gemini_concurrency_max: 4,
    novelai_images: true, trait_advice: true,
  }
  assert.equal(laneConcurrencyMax(caps, 'gpt'), 15)
  assert.equal(laneConcurrencyMax(caps, 'gemini'), 4)
  assert.equal(laneConcurrencyMax(null, 'gemini'), null)
  assert.equal(laneConcurrencyMax({ ...caps, gemini_concurrency_max: 0 }, 'gemini'), null)
  assert.equal(laneConcurrencyMax({ ...caps, gemini_concurrency_max: 17 }, 'gemini'), null)

  assert.equal(parallelismLabel(null, 4), '同时生成：服务器上限（4 条）')
  assert.equal(parallelismLabel(2, 4), '同时生成：2 条（上限 4）')
  assert.equal(parallelismLabel(null, null), '同时生成：服务器上限 条')
  assert.equal(parallelismLabel(3, null), '同时生成：3 条')

  assert.deepEqual(parseParallelismInput('4', 4), { value: 4, error: '' })
  assert.deepEqual(parseParallelismInput(' 12 ', 12), { value: 12, error: '' })
  assert.deepEqual(parseParallelismInput('15', 4), { value: null, error: '请输入 1–4 的整数。' })
  assert.deepEqual(parseParallelismInput('15', 15), { value: 15, error: '' })
  assert.deepEqual(parseParallelismInput('16', null), { value: 16, error: '' })
  assert.deepEqual(parseParallelismInput('17', null), { value: null, error: '请输入 1–16 的整数。' })
  assert.deepEqual(parseParallelismInput('2', 1), { value: null, error: '当前服务器上限为 1 条。' })
  assert.deepEqual(parseParallelismInput('1e1', 15), { value: null, error: '请输入 1–15 的整数。' })
})

test('workflowErrorText explains concrete provider failure codes and falls back with raw code', () => {
  assert.match(workflowErrorText('content_policy', 'preparation'), /内容审核.*content_policy/)
  assert.match(workflowErrorText('provider_unavailable', 'preparation'), /provider_unavailable.*未扣费/)
  assert.match(workflowErrorText('provider_rate_limited', 'preparation'), /限流.*provider_rate_limited/)
  assert.match(workflowErrorText('insufficient_balance', 'preparation'), /余额或配额不足.*insufficient_balance/)
  assert.match(workflowErrorText('invalid_result', 'preparation'), /未返回有效图片.*invalid_result/)
  assert.match(workflowErrorText('outcome_unknown', 'preparation'), /结果未知.*outcome_unknown/)
  assert.match(workflowErrorText('outcome_unknown', 'advice'), /建议结果未知.*outcome_unknown/)
  assert.match(workflowErrorText('advice_timeout', 'advice'), /超时.*advice_timeout/)
  assert.equal(workflowErrorText('custom_err', 'preparation'), '本次未生成成功（custom_err），可重新生成。')
  assert.equal(workflowErrorText('custom_err', 'advice'), '建议未成功（custom_err），请检查服务后手动重试。')
})
