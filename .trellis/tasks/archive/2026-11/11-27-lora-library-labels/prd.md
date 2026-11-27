# LoRA library labels and character prompt editing

## Goal

Trained LoRAs land in the local LoRA library with only a file name. The operator
wants to label them (Chinese name, notes) and edit each character LoRA's basic
character prompt directly from the library.

## Decision (operator, 2026-11-27)

Edit in the LoRA library. A character LoRA's trigger / feature tags / negative tags
are stored once, in the bound character preset (the existing scene preset). The
library edit form saves to that preset, creating it when none exists. No second
copy of the prompt.

## Requirements

- Library entries gain `display_name` (≤80 chars, e.g. Chinese name), `kind`
  (`character` | `style` | `other`, default `other`) and `note` (≤500 chars).
  Old sidecars without these fields read as empty / `other`.
- `PATCH /api/comfy/loras/{sha256}` with `{display_name, kind, note}` updates the
  sidecar atomically (same file mode/owner), returns the updated view; 404 for an
  unknown LoRA; validation errors are 422.
- Library table shows display name (fallback file name), kind and note, and an
  Edit action. The edit form edits label fields and, for character LoRAs, the
  bound character preset (name, trigger, default strength, feature tags, negative
  tags). Bound preset = presets whose `lora_name` equals the file name; when there
  are several, the form edits the first and lists the others; when none, saving
  creates one named after the display name.
- Character preset pickers and the scene LoRA datalist show the display name next
  to the file name.
- Deleting a LoRA is unchanged; the sidecar labels go with it.

## Constraints

- No reading of real preset/DB content by assistants; tests use synthetic data.
- Existing endpoints, sidecar layout and provisioning (upload by SHA) unchanged.

## Acceptance Criteria

- [ ] Backend: label model + PATCH route + sidecar compatibility tests.
- [ ] OpenAPI snapshot reviewed (new fields + route only).
- [ ] Web: library edit form saves labels and character preset; display names shown
      in preset LoRA picker; typecheck, tests and build pass.
- [ ] Spec `remote-comfyui-contract.md` updated.
