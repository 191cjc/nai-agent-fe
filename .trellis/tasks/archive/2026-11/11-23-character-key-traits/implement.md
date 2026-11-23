# 执行计划

1. 后端模型：草稿字段 + 规范序列化省略；`CharacterRequest/Plan/ReferenceUse` 可选字段。
2. `gpt_prompt` 追加两行；NovelAI 启动投影拼接正负向。
3. 相似角色接口（`workflow_routes.py`）。
4. 测试：`apps/api/tests/test_character_runs.py`、工作流测试（序列化字节不变、冻结、提示、
   负向、长度、隔离）。
5. 前端：类型、store 字段、特征区编辑框、相似角色提示与「加入排除项」、生成预设对话框。
6. 导出测试：加权关键特征不进描述。
7. 更新 spec：character-workflow-contract、character-dataset-contract。
8. 验证：`cd apps/api && uv run pytest`（TMPDIR=/var/tmp/<dir>），`cd apps/web && npm run
   typecheck && npm run lint && npm test`。
9. 回滚点：每步单独可回退；部署前确认草稿模型 extra 策略。
