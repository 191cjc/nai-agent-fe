# 设计

## 数据

`CharacterWorkflowDraft`（`character_workflows.py`）：
- `key_traits: str = ""`（≤300），`avoid_traits: str = ""`（≤500）；逗号分隔 Danbooru 标签，
  不允许注释行；规范序列化在为空时省略（与 `dataset_mode` 默认值省略同一机制）。

`CharacterRequest` / `CharacterPlan`（`dataset_plan.py`）：
- 新增可选 `key_traits`、`avoid_traits`（仅 `mode == "gpt"` 允许；None 时不序列化）。
- `CharacterPlan.use()` 在 GPT 模式把两者放进 `ReferenceUse`（同样 `exclude_if None`）。

`gpt_images.gpt_prompt`：存在时在 `Character:` 后追加
- `Key identity features (must be clearly visible and exact): …`
- `Do not draw: …`
（同样剥掉权重语法。）

## 启动投影（`character_workflows.launch`）

- GPT 执行分支：`character.traits = draft.traits`，并带 `key_traits` / `avoid_traits`。
- NovelAI 执行分支：`character.traits = draft.traits + ", 1.2::<key>::"`（有关键特征时）；
  排除项追加到 `parameters["negative_prompt"]`（逗号连接、去重）。长度超限 → 422
  `workflow_traits_too_long`。
- 训练描述：导出时把「正向提示中条目之前的前缀」整体视为特征删除（`dataset-export.ts`
  `derivedContentTags`，`captionTags` 去权重），加权组自然被删除。GPT 分支关键特征不在
  正向提示里，本就不进描述。需加测试锁定。

## 相似角色

`GET /api/character-workflows/{id}/similar` → `{items: [{id, name, shared, suggestions}]}`：
- 比对当前用户其他工作流 `traits + key_traits` 的标签集合（小写、去权重）。
- 仅返回共有标签中含发色/瞳色/发型类关键词（`hair`、`eyes`、`bangs`、`part`、`braid`、
  `bun`、`ponytail`、`twintails`）或共有 ≥3 个的工作流；最多 5 个。
- `suggestions` = 对方关键特征（无则对方发型类标签）中，自己特征里没有的。
- 只读、无付费调用、所有者隔离。数据只在服务内比较，不对外暴露其他用户内容。

## 生成预设（前端）

工作流第二阶段加按钮「生成角色预设」→ 小对话框：名称（默认工作流名）、LoRA（`/api/comfy/loras`）、
触发词、强度（默认 1.0）。正向 = 去权重的特征标签，关键特征改写为 `(tag:1.3)`；
负向 = 排除项。调用现有 `createCharacterPreset`；同名存在时提示改名。ComfyUI 未配置时按钮禁用。

## 回滚

字段全为可选且空值省略；回滚代码后旧数据仍可读（未知字段需确认 `extra` 策略——草稿模型若
`extra="forbid"`，回滚前需清空新字段；记录在 implement.md）。
