# Style presets per model + character preset import into NovelAI

Operator request (2026-11-29): character feature prompts editable and quickly importable
into the NovelAI page's characters; style presets saved separately per model because the
same style differs by model. Answers: NovelAI preset = style + negative + sampling params;
import feature tags only (no LoRA trigger); full-auto NovelAI-base scene mode comes next.

- Schema 25 `style_presets` (target novelai|comfy, model, name, settings_json) + CRUD routes.
- NovelAI page: preset bar under the style prompt (filtered by model id).
- Scene page: preset bar in 画风与提示词 (filtered by checkpoint).
- NovelAI characters: 「从角色预设导入」 / 「填入角色预设」 dialog, editable, save back to preset.
