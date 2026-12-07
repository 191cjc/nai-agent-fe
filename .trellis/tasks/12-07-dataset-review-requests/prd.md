# 训练集修改请求审核（Dataset review requests）

## 背景

换底模前要用打分/打标程序（WD14 tagger、CCIP、动漫美学打分、头部检测，GPU 侧运行）
重新过滤画风与角色训练集。程序的结论不能直接改训练集：先整理成一份"修改请求"，
导入网站，由操作者在前端逐条或批量确认后才生效。

隐私：程序输出与请求内容属于训练集元数据，助手不得查看真实请求内容；开发与验证
只用合成数据（AGENTS.md）。

## 操作者决定（2026-12-07）

1. 删图沿用现有"丢弃"（`discarded_images`，可撤销；永久清理仍走现有入口）。
2. 阈值用打分程序默认值（阈值属于打分程序，不在本任务内；请求里记录所用阈值供展示）。
3. 范围：画风集与角色集都支持；可附带镜像建议。

## 范围

### 请求格式（导入 JSON，版本 1）

```json
{
  "version": 1,
  "title": "aoqistyle 1119 复筛",
  "source": "scorer vX (wd14-eva02 / ccip / aesthetic)",
  "thresholds": {"aesthetic_min": 5.0, "...": 0},
  "items": [
    {"job_id": "…", "image_index": 0, "action": "discard",
     "reason": "low_aesthetic", "scores": {"aesthetic": 3.1, "heads": 1}},
    {"job_id": "…", "image_index": 2, "action": "add_tags", "tags": ["hat"],
     "scores": {"hat": 0.82}},
    {"job_id": "…", "image_index": 2, "action": "remove_tags", "tags": ["smile"]},
    {"job_id": "…", "image_index": 5, "action": "mirror", "reason": "strap_side"}
  ]
}
```

- `action ∈ discard | add_tags | remove_tags | mirror`；tags 动作必须有 1..64 个非空 tag。
- `scores`：数值字典（键 ≤ 32 个，值为有限浮点）；`reason`：短代码 ≤ 64 字符。
- 每个目标必须是该用户拥有的、成功的训练集（dataset kind）图片；否则整份导入拒绝
  并返回出错条目序号（不泄露他人数据）。单份 ≤ 20000 条。

### 数据（schema 28）

- `dataset_review_requests(user_id, id, title, source, thresholds_json, created_at)`
- `dataset_review_items(request_id → CASCADE, item_no, user_id, job_id → generation_jobs
  CASCADE, image_index 0..7, action, tags_json, scores_json, reason,
  status pending|accepted|rejected, decided_at)`
- `image_caption_tags(user_id, job_id → CASCADE, image_index, add_json, remove_json,
  updated_at, PK(user_id, job_id, image_index))` —— **逐图**训练词增删（现有
  `caption_overrides` 是按组的，不能表达单图改动）。

### 接受 / 拒绝

- 接受 discard → `set_discarded(true)`；mirror → `set_mirrored(true)`（沿用可撤销镜像标记，
  导出时应用）；add/remove_tags → 合并进 `image_caption_tags`（同一 tag 后写覆盖：add 会从
  remove 里删去，反之亦然）。
- 拒绝不改训练集。已接受的条目可"撤销"：恢复为 pending，并撤回其效果
  （取消丢弃/镜像，移除该条加入的 tag 改动）。
- 已永久清理（purged）的图片：接受时该条标记失败（返回 per-item 结果），不影响其它条。
- 批量：`POST /api/dataset-review-requests/{id}/decisions {item_nos | filter, decision}`，
  一个事务里逐条处理，返回 accepted/rejected/failed 计数。

### 训练词生效

- `GenerationView.caption_tag_edits: {index: {add: [], remove: []}}`（批量读取）。
- 浏览器构造训练词（`dataset-export.ts` 的 `datasetCaption` / `trainingItems` /
  `buildDatasetZip`）在组级训练词之后应用该图的增删：删除精确匹配的 tag，追加尚未存在的
  tag；触发词与画风前缀不可被删除。

### 前端

- "更多 → 角色与训练"与桌面入口新增"修改请求"页面：
  - 请求列表（标题、来源、条目数、待处理/已接受/已拒绝计数、导入 JSON 按钮）。
  - 条目网格：缩略图（沿用 thumbnail 路由与缓存）、动作徽标、原因、分数、tag 改动；
    按动作 / 状态筛选，按分数排序。
  - 单条接受/拒绝/撤销；勾选后批量；"接受当前筛选下全部"需二次确认。
  - 点击缩略图打开大图（沿用现有原图路由）。

## 不在本任务内

- 打分/打标程序本身与默认阈值（另一任务，在 GPU/Colab 侧运行，输出本格式 JSON）。
- 上传 zip 训练集（`comfy_training_sets`）的审核。

## 验收

- 后端 pytest：导入校验（他人/非训练集/越界/重复/超量）、接受/拒绝/撤销各动作、
  purged 失败、批量计数、迁移保留旧数据、check_ready 探针。
- 前端 node 测试：tag 增删应用到训练词的纯函数；lint + tsc 通过。
- 全部只用合成数据。
