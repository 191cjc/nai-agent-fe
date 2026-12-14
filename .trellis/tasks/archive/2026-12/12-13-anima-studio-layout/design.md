# Design

Anima direct drawing does not consume poses. Auto-base composition uses only the centers of multiple regions, while image repaint consumes regions and masks. Separate the canvas modes and keep the existing scene schema. Render positions from explicit regions, legacy auto regions or evenly spaced fallback centers. Write bounded normalized regions on deliberate motion only. Preserve legacy joints and masks where required by the scene contract.

Use a read-only legacy state and the recorded architecture conversion before new submissions. Expose only Anima presets and explicitly send Anima on creation; do not remove old data or change backend defaults.

Reuse the workspace tag search endpoint and decimal weighting logic. Use Comfy syntax for shared fields (auto_base translates these for NovelAI) and NovelAI syntax only for its own style and negative fields. Never send prompt text to search automatically. Keep edits field-local, bounded and undoable.
