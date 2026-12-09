/**
 * Content-only character libraries, independently edited for GPT and Precise.
 * Gemini reads the same natural-language instructions as GPT and uses the GPT library.
 * Every item owns its framing and pose; categories are not combined at runtime.
 * Identity, clothing and accessories come from traits, and style comes from the pool.
 */
import type { DatasetCategory, DatasetPrompt } from './dataset-run'

export type CharacterMode = 'gpt' | 'gemini' | 'precise'

export interface CharacterCategory extends DatasetCategory {
  defaultSelected: boolean
}

interface LibraryCategory {
  id: string
  label: string
  description: string
  prompts: readonly string[]
}

function library(mode: CharacterMode, source: readonly LibraryCategory[]) {
  const categories: readonly CharacterCategory[] = source.map(category => ({
    id: `char-${mode}-${category.id}`, label: category.label,
    description: category.description, defaultSelected: true,
  }))
  const prompts: readonly DatasetPrompt[] = source.flatMap(category => category.prompts.map((prompt, index) => ({
    id: `char-${mode}-${category.id}-${index + 1}`,
    category: `char-${mode}-${category.id}`,
    // Explicit whole-body framing matters for folded or heavily foreshortened poses.
    prompt: prompt.split(', ').includes('full body') ? `${prompt}, hands and feet in frame` : prompt,
  })))
  return { categories, prompts }
}

const GPT_LIBRARY = library('gpt', [
  {
    id: 'face', label: '肖像与五官', description: '正面、侧面、回头与俯仰视角，清楚展示五官和头部朝向',
    prompts: [
      'portrait, front view, head upright, expressionless, looking at viewer, simple background',
      'close-up, face focus, three-quarter view, light smile, looking at viewer',
      'portrait, from side, profile, head upright, closed mouth, looking ahead',
      'close-up, face focus, from above, looking up, curious',
      'portrait, from behind, looking back, head turned, calm, simple background',
      'close-up, face focus, front view, head tilt, gentle smile',
      'portrait, from below, head upright, looking down, serious',
      'close-up, face focus, from side, profile, half-closed eyes',
      'portrait, three-quarter view, head turned, looking away, expressionless',
      'close-up, face focus, from below, looking down, light smile',
      'portrait, from above, head tilt, looking at viewer, laughing, closed eyes',
      'close-up, face focus, three-quarter view, head upright, serious',
    ],
  },
  {
    id: 'standing', label: '站姿与正侧背', description: '自然站姿、重心变化与手臂位置，混合正侧背和俯仰视角',
    prompts: [
      'full body, front view, standing, arms at sides, feet together, simple background',
      'full body, from side, profile, standing, hands behind back, looking ahead',
      'full body, from behind, standing, arms at sides, feet apart, simple background',
      'full body, three-quarter view, standing, hand on own hip, weight on one leg',
      'full body, from above, standing, hands together, looking up',
      'full body, from below, three-quarter view, standing, arms crossed, looking ahead',
      'full body, from side, standing, looking back, one hand raised, light smile',
      'full body, front view, standing, one knee bent, arms at sides, relaxed',
      'full body, from behind, three-quarter view, standing, hands on own hips',
      'full body, from below, front view, standing, waving, light smile',
      'full body, three-quarter view, standing, one foot forward, hands behind back',
      'full body, from above, from side, standing, arms crossed, looking down',
      'full body, front view, standing, palms open, elbows bent, smile',
      'full body, from behind, standing, looking back, hand on own chest',
    ],
  },
  {
    id: 'upper', label: '半身与手部动作', description: '半身构图下的自然手势和上身转向，避免每张都正面垂手',
    prompts: [
      'upper body, three-quarter view, standing, hand on own chest, gentle smile',
      'upper body, front view, standing, waving, looking at viewer',
      'upper body, from side, profile, standing, arms crossed, serious',
      'upper body, from above, sitting, hand on own chin, looking up',
      'cowboy shot, from behind, standing, looking back, hands behind back',
      'upper body, from below, three-quarter view, standing, hands together, calm',
      'upper body, front view, sitting, hand on own cheek, head tilt, light smile',
      'cowboy shot, from side, standing, one hand raised, looking ahead',
      'upper body, three-quarter view, sitting, resting elbows on table, hands together',
      'upper body, from behind, sitting, looking to the side, arms at sides',
      'upper body, from above, standing, peace sign, smile, looking at viewer',
      'cowboy shot, from below, front view, standing, hands on own hips, confident',
    ],
  },
  {
    id: 'sitting', label: '坐姿与休息', description: '椅上、地面和跪坐，变化腿部位置、躯干朝向和观察角度',
    prompts: [
      'full body, from side, sitting, on chair, feet on floor, hands on own knees',
      'full body, front view, sitting, on chair, crossed legs, hands together',
      'full body, three-quarter view, sitting, on floor, legs to one side, relaxed',
      'full body, from behind, sitting, on bench, hands beside hips, looking ahead',
      'full body, from above, sitting, on floor, crossed legs, hands on own knees',
      'full body, from below, from side, sitting, on chair, arms crossed, looking ahead',
      'full body, front view, seiza, hands on own thighs, calm, simple background',
      'full body, from side, sitting, on floor, knees together, hugging own knees',
      'full body, from behind, three-quarter view, sitting, on chair, looking back',
      'full body, three-quarter view, sitting, on ground, legs extended, hands beside hips',
      'full body, from above, sitting, on chair, ankles crossed, hands on own lap',
      'full body, from side, seiza, back straight, hands on own knees',
      'full body, front view, sitting, on bench, feet apart, leaning forward, elbows on knees',
      'full body, from below, three-quarter view, sitting, on floor, knees bent, leaning back',
    ],
  },
  {
    id: 'daily', label: '普通动作与日常场景', description: '迈步、转身、轻蹲与伸手；每个场景都明确安排动作和视角',
    prompts: [
      'full body, three-quarter view, walking, one foot forward, arms swinging, park',
      'full body, from behind, walking away, arms at sides, path',
      'full body, from side, walking, looking ahead, arms swinging, street',
      'cowboy shot, front view, turning around, looking to the side, one hand raised',
      'full body, from above, kneeling, hands on own knees, looking up',
      'full body, from below, three-quarter view, standing, stretching, arms up',
      'full body, from side, squatting, heels on ground, hands on own knees',
      'upper body, three-quarter view, sitting, leaning forward, hand on own chin, library',
      'full body, from behind, three-quarter view, standing, leaning against wall, arms crossed',
      'upper body, from above, standing, reaching, outstretched hand, looking at hand',
      'full body, front view, walking, looking to the side, hand on own chest, courtyard',
      'full body, from below, from side, standing, looking ahead, hands behind back, window light',
    ],
  },
  {
    id: 'ground', label: '地面与背面回头', description: '四肢着地、趴卧、侧卧与跪姿，以及从背后、俯视背面并回头看向观者',
    prompts: [
      'full body, from side, all fours, hands and knees on floor, back straight, looking ahead',
      'full body, from above, all fours, hands and knees on floor, looking up at viewer',
      'full body, from behind, all fours, hands and knees on floor, looking back, looking at viewer',
      'full body, from above, from behind, all fours, hands and knees on floor, looking back, looking at viewer',
      'full body, three-quarter view, crawling, one hand forward, looking ahead',
      'full body, from above, lying, on stomach, head raised, elbows on floor, looking at viewer',
      'full body, from above, from behind, lying, on stomach, looking back, looking at viewer',
      'full body, three-quarter view, lying, on side, head resting on hand, relaxed',
      'full body, from above, lying, on back, arms spread on floor, looking at viewer',
      'full body, from behind, kneeling, hands on own thighs, looking back, looking at viewer',
      'full body, from above, from behind, sitting, on floor, legs to one side, looking back, looking up',
      'cowboy shot, from behind, standing, looking back, looking at viewer, hand on own hip',
    ],
  },
])

const PRECISE_LIBRARY = library('precise', [
  {
    id: 'identity', label: '基础身份与普通动作', description: '特写、普通站坐和正侧背，衔接复杂动作，保持角色辨识度',
    prompts: [
      'portrait, front view, head upright, light smile, looking at viewer, simple background',
      'full body, from side, profile, standing, arms at sides, feet together',
      'close-up, face focus, three-quarter view, looking at viewer, expressionless',
      'full body, from behind, standing, hands behind back, looking ahead',
      'portrait, from above, head tilt, looking up, curious',
      'full body, three-quarter view, sitting, on chair, feet on floor, hands on own knees',
      'full body, front view, standing, arms crossed, weight on one leg',
      'close-up, face focus, from below, looking down, serious',
      'full body, from behind, three-quarter view, sitting, on floor, legs to one side',
      'upper body, from side, standing, hand on own chest, looking ahead',
      'full body, from above, standing, hands on own hips, looking up',
      'full body, from below, three-quarter view, walking, one foot forward, arms swinging',
      'cowboy shot, from behind, standing, 1.2::looking back, looking at viewer::, hands behind back',
      'full body, from behind, sitting, on floor, legs to one side, 1.2::looking back, looking at viewer::',
      'full body, from above, from behind, standing, 1.2::looking back, looking up at viewer::',
    ],
  },
  {
    id: 'balance', label: '重心与平衡', description: '单腿、弓步、侧倾和深蹲，明确承重腿、离地肢体与平衡位置',
    prompts: [
      'full body, from side, 1.3::standing on one leg::, supporting leg straight, other knee raised, arms spread for balance',
      'full body, front view, 1.3::standing on one leg::, 1.2::other leg extended to side::, raised foot off floor, arms spread for balance',
      'full body, from behind, 1.3::standing on one leg, leaning forward::, other leg extended backward, arms spread for balance',
      'full body, from side, 1.3::lunging::, front knee over ankle, back leg straight, back heel raised, hands on own hips',
      'full body, three-quarter view, 1.3::squatting::, feet apart, both knees bent, heels on floor, arms extended forward, back straight',
      'full body, from side, 1.3::standing on one leg::, other leg extended forward, raised foot off floor, hands together at chest',
      'full body, front view, 1.3::side lunge::, feet wide apart, one knee bent, other leg straight, hands on bent knee',
      'full body, from behind, 1.3::standing on one leg::, other knee bent, free foot lifted behind, arms up, torso upright',
      'full body, from side, 1.3::standing on tiptoes::, both heels raised, feet together, arms spread for balance, back straight',
      'full body, three-quarter view, 1.3::kneeling on one knee::, other foot flat on floor, torso turned, arms spread for balance',
      'full body, from above, 1.3::deep squat::, feet apart, both knees bent, heels on floor, hands together at chest',
      'full body, front view, feet apart, both feet on floor, 1.3::torso bent sideways::, one arm overhead, other hand on hip',
      'full body, from behind, 1.3::side lunge::, one knee bent, other leg straight, both feet on floor, arms spread for balance',
      'full body, three-quarter view, 1.3::standing on one leg::, other knee raised, supporting foot on floor, elbows bent, palms open',
    ],
  },
  {
    id: 'yoga', label: '瑜伽与拉伸', description: '树式、战士式、下犬式、眼镜蛇式、桥式等，明确体式、支点与四肢关系',
    prompts: [
      'full body, front view, yoga, 1.3::tree pose, standing on one leg::, supporting leg straight, other knee turned outward, sole against inner calf, hands together at chest',
      'full body, from side, yoga, 1.3::warrior I pose, lunging::, front knee over ankle, back leg straight, both feet on floor, torso upright, arms straight overhead',
      'full body, three-quarter view, yoga, 1.3::warrior II pose::, wide stance, front knee bent, back leg straight, 1.2::arms extended horizontally in opposite directions::, looking along front arm',
      'full body, from behind, yoga, 1.3::tree pose, standing on one leg::, supporting leg straight, other knee turned outward, sole against inner calf, arms straight overhead',
      'full body, front view, yoga, 1.3::triangle pose::, feet wide apart, both legs straight, 1.2::torso bent sideways::, one hand at ankle, other arm straight up',
      'full body, from side, yoga, downward dog, 1.3::hips high, inverted V pose::, palms on floor, feet on floor, arms straight, legs straight, head between arms',
      'full body, from side, yoga, 1.3::low lunge::, front knee over ankle, front foot flat on floor, back knee on floor, torso upright, arms straight overhead',
      'full body, front view, yoga, 1.25::sitting cross-legged::, on floor, back straight, shoulders relaxed, hands on own knees',
      'full body, three-quarter view, yoga, sitting, 1.3::seated twist::, one leg extended, other knee bent, bent-leg foot on floor across extended leg, torso turned toward bent knee, one hand on floor behind hip',
      'full body, from side, yoga, lying, on stomach, 1.3::cobra pose, chest raised::, palms beneath shoulders, arms straight, pelvis on floor, legs extended together',
      'full body, from side, yoga, lying, on back, 1.3::bridge pose, hips raised::, knees bent, feet flat on floor, shoulders on floor, arms alongside body',
      'full body, three-quarter view, yoga, kneeling, sitting on heels, 1.25::arms straight overhead::, hands together, back straight',
      'full body, from behind, yoga, downward dog, 1.3::hips high, inverted V pose::, palms on floor, feet on floor, arms straight, legs straight, head between arms',
      'full body, from side, yoga, side plank, 1.3::hips lifted, body in a straight line::, one palm on floor, legs straight, feet stacked, other arm straight up',
      'full body, from side, yoga, 1.3::child pose::, kneeling, hips on heels, 1.2::torso folded over thighs::, forehead on floor, arms extended forward, palms on floor',
      'full body, front view, yoga, 1.3::gate pose::, kneeling on one knee, other leg straight to side, sole on floor, torso bent toward extended leg, lower hand on shin, upper arm overhead',
    ],
  },
  {
    id: 'fold', label: '前屈与碰脚尖', description: '坐位体前屈、站立前屈和单腿伸展，明确屈髋方向、腿部位置与手部目标',
    prompts: [
      'full body, from side, sitting, seated forward fold, legs straight, feet together, 1.3::torso folded over thighs::, hands reaching for toes',
      'full body, three-quarter view, sitting, on floor, legs straight, feet together, 1.3::bending forward at hips::, chest toward knees, fingertips touching toes',
      'full body, from side, sitting, seated forward fold, legs straight, feet together, 1.3::torso folded over thighs::, hands holding ankles',
      'full body, from behind, sitting, on floor, legs straight, feet together, 1.3::torso folded forward::, arms extended toward feet',
      'full body, front view, sitting, on floor, legs apart, knees straight, 1.3::torso folded forward::, palms on floor between legs',
      'full body, from side, standing, bent over, 1.3::forward bend at hips::, legs straight, feet on floor, head toward knees, hands reaching for toes',
      'full body, three-quarter view, standing, bent over, feet together, knees straight, 1.3::torso folded over legs::, fingertips touching toes',
      'full body, from behind, standing, bent over, feet apart, legs straight, 1.3::torso folded forward::, hands near ankles',
      'full body, from side, standing, one knee bent, other leg extended forward, heel on floor, toes up, 1.3::torso folded over extended leg::, hands reaching for toes',
      'full body, three-quarter view, sitting, on floor, one leg straight, other knee bent outward, sole against inner thigh, 1.3::chest over straight leg::, hands reaching for toes',
      'full body, three-quarter view, sitting, on floor, one leg straight, other knee bent, 1.3::torso turned toward extended leg::, one hand holding ankle, other palm on floor beside hip',
      'full body, from side, kneeling on one knee, other leg straight forward, heel on floor, toes up, 1.3::torso folded over extended leg::, fingertips near toes',
      'full body, front view, standing, feet apart, both legs straight, bent over, 1.3::one hand reaching opposite foot::, torso twisted, other arm straight up',
      'full body, from behind, sitting, on floor, legs apart, knees straight, 1.3::torso folded forward::, hands reaching forward on floor between legs',
    ],
  },
  {
    id: 'ground', label: '四肢支撑与地面动作', description: '四肢着地、爬行、平板与反向桌式支撑及卧姿，区分支撑肢体和抬起肢体',
    prompts: [
      'full body, from side, all fours, 1.3::hands and knees on floor::, palms under shoulders, knees under hips, back straight',
      'full body, three-quarter view, all fours, 1.3::one arm reaching forward at shoulder height::, other palm and both knees on floor, back level',
      'full body, from above, all fours, 1.3::hands and knees on floor::, palms under shoulders, knees under hips, head aligned with spine',
      'full body, from behind, all fours, 1.3::hands and knees on floor::, head turned to side, back straight',
      'full body, front view, all fours, 1.3::one hand raised beside face::, other palm and both knees on floor, back level',
      'full body, from side, crawling, 1.3::opposite hand and knee forward::, other palm and knee supporting body, back level',
      'full body, from side, plank, palms under shoulders, arms straight, legs extended, toes on floor, 1.3::body in a straight line::',
      'full body, from side, kneeling, 1.3::one leg extended backward at hip height::, both palms and supporting knee on floor, back level',
      'full body, three-quarter view, 1.3::reverse tabletop pose::, knees bent, feet flat on floor, palms behind hips, arms straight, hips raised, torso horizontal',
      'full body, from behind, crawling, 1.3::opposite hand and knee forward::, other palm and knee supporting body, head aligned with spine',
      'full body, from side, lying, on back, 1.25::one knee bent upward::, bent-leg foot on floor, other leg straight, arms spread on floor',
      'full body, three-quarter view, lying, on side, 1.25::supported on lower elbow::, hip on floor, knees bent, legs stacked',
      'full body, from above, lying, on stomach, 1.25::head and chest raised::, elbows on floor, forearms forward, legs straight',
      'full body, three-quarter view, kneeling, back knee on floor, front foot planted, hand opposite front leg on floor, 1.3::torso twisted, other arm straight up::',
      'full body, from behind, all fours, 1.3::hands and knees on floor::, 1.2::looking back, looking at viewer::',
      'full body, from above, from behind, all fours, 1.3::hands and knees on floor::, 1.2::looking back, looking up at viewer::',
      'full body, from above, from behind, lying, on stomach, elbows on floor, 1.2::looking back, looking at viewer::',
      'full body, from behind, kneeling, sitting on heels, hands on own thighs, 1.2::looking back, looking at viewer::',
    ],
  },
  {
    id: 'combat', label: '战斗与运动动作', description: '徒手格斗、闪避、踢腿、起跑、腾空与落地，每项聚焦单一动作和落脚位置',
    prompts: [
      'full body, three-quarter view, 1.3::fighting stance::, feet apart, knees bent, fists raised in front of face',
      'full body, from side, 1.3::punching::, one fist extended forward, other fist near chest, one foot forward, torso rotated',
      'full body, front view, 1.3::front kick::, one leg extended forward at waist height, other foot on floor, arms guarding face',
      'full body, from behind, 1.3::fighting stance::, one foot forward, knees bent, fists raised',
      'full body, three-quarter view, 1.3::dodging sideways::, side lunge, one knee bent, other leg extended, torso lowered, arms bent',
      'full body, from side, 1.3::high kick::, one leg straight at head height, supporting foot on floor, arms spread for balance',
      'full body, three-quarter view, 1.3::crouching::, one knee near ground, other foot planted, hands raised in front of face, looking ahead',
      'full body, from behind, 1.3::punching::, one fist extended forward, other fist near chest, torso rotated, front knee bent',
      'full body, front view, 1.3::blocking::, forearms crossed in front of face, feet apart, knees bent',
      'full body, from side, 1.3::running::, leaning forward, arms pumping, one knee raised, other leg extended back',
      'full body, from side, 1.3::sprint start::, crouching, one hand on ground, front foot planted, front knee bent, back leg extended, other arm back',
      'full body, from below, 1.3::jumping::, both feet off ground, knees bent, arms spread',
      'full body, from behind, 1.3::running::, one knee raised, other leg extended back, arms pumping, looking ahead',
      'full body, from side, 1.3::landing::, front foot on ground, front knee deeply bent, other leg behind, one hand reaching toward ground',
      'full body, three-quarter view, 1.3::pivoting in fighting stance::, feet apart, one heel raised, torso turned, fists raised',
      'full body, three-quarter view, 1.3::spinning kick::, one leg extended to side, supporting foot pivoting on floor, torso rotated, arms guarding face',
    ],
  },
])

/** New pickers use only their mode's library; existing runs keep frozen item text. */
export function characterCategories(mode: CharacterMode): readonly CharacterCategory[] {
  return (mode === 'precise' ? PRECISE_LIBRARY : GPT_LIBRARY).categories
}

export function characterPrompts(mode: CharacterMode): readonly DatasetPrompt[] {
  return (mode === 'precise' ? PRECISE_LIBRARY : GPT_LIBRARY).prompts
}

/** Saved review category labels include older shared-library item IDs. */
export const CHARACTER_CATEGORIES: readonly CharacterCategory[] = [
  { id: 'char-framing', label: '景别与角度', description: '', defaultSelected: false },
  { id: 'char-face', label: '脸部特写', description: '', defaultSelected: false },
  { id: 'char-angle', label: '侧面与背面', description: '', defaultSelected: false },
  { id: 'char-expression', label: '表情', description: '', defaultSelected: false },
  { id: 'char-pose', label: '姿势动作', description: '', defaultSelected: false },
  { id: 'char-setting', label: '场景', description: '', defaultSelected: false },
  { id: 'char-splash', label: '立绘与动态', description: '', defaultSelected: false },
  { id: 'char-light', label: '光照', description: '', defaultSelected: false },
  { id: 'char-outfit', label: '服装变化', description: '', defaultSelected: false },
  ...GPT_LIBRARY.categories,
  ...PRECISE_LIBRARY.categories,
]
