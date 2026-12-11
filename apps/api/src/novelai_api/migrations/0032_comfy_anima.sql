-- Schema 32: Anima v1.0 dual-LoRA character presets + training architecture tag.
-- Keeps a single shared appearance prompt per character preset while adding an
-- Anima LoRA slot (plus optional per-character negative style-strip LoRA) alongside
-- the legacy SDXL/NoobAI slot, and records whether a LoRA training run targets SDXL or Anima.

ALTER TABLE comfy_character_presets ADD COLUMN anima_lora_name TEXT;
ALTER TABLE comfy_character_presets ADD COLUMN anima_strength REAL NOT NULL DEFAULT 1.0;
ALTER TABLE comfy_character_presets ADD COLUMN anima_negative_lora TEXT;
ALTER TABLE comfy_character_presets ADD COLUMN anima_negative_strength REAL NOT NULL DEFAULT -1.0;
ALTER TABLE comfy_trainings ADD COLUMN arch TEXT NOT NULL DEFAULT 'sdxl';

PRAGMA user_version = 32;
