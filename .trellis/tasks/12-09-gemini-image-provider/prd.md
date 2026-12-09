# Gemini image provider everywhere GPT is offered

## Goal

Add Google Gemini image generation (through the operator's Tokyo relay) as a
provider alongside GPT image in every place GPT is offered today.

## Confirmed Decisions (operator, 2026-12-09)

- Scope: **everywhere GPT is offered** (answer "凡是有 GPT 的地方都加").
- Default model: `gemini-3.1-flash-image`.
- Relay: Tokyo host nginx `/gemini/` (key stays on Tokyo; project holds only the
  relay token in `/etc/novelai/gemini-relay.env`). See
  `research/gemini-api-probes.md`.

## Confirmed Facts (repo, 2026-12-09)

- Ordinary single generation does **not** offer GPT (`app.py` rejects
  `reference`/`preparation` on `POST /api/generations`). GPT exists only in:
  1. character dataset runs (character `mode: "gpt"`), incl. re-runs, re-run
     batches and continuations;
  2. character LoRA workflow view preparation (front/side/back/left/right;
     currently always GPT);
  3. character LoRA workflow launch `dataset_mode` both / gpt / novelai.
- Lanes are hard-coded to `novelai` | `gpt` (SQL CHECK in migration 0009);
  workflow launches have two content slots (`gpt_run_id`, `novelai_run_id`).
- Gemini: one image per call, JPEG output only, fixed aspect-ratio list,
  `imageSize` 1K/2K/4K; ~10 s per image.

## Requirements (draft)

- R1 Configuration: `NAI_GEMINI_RELAY_URL`, `NAI_GEMINI_RELAY_TOKEN`
  (required to enable), optional `NAI_GEMINI_IMAGE_MODEL`
  (default `gemini-3.1-flash-image`), `NAI_GEMINI_IMAGE_CONCURRENCY`.
  Secrets never in browser, logs, snapshots or tracked files. Gemini options are
  disabled with a notice when not configured.
- R2 Character dataset runs: Gemini as a third character mode next to GPT and
  Precise, with the same reference/trait/style semantics as GPT; own size and
  resolution choices; images per item = separate calls; own concurrency lane.
- R3 Workflow view preparation: operator can choose GPT or Gemini.
- R4 Workflow launch: add one option 「全用 Gemini」 (both content pools on
  Gemini); existing three options unchanged (operator 2026-12-09).
- R5 Durability identical to GPT: one paid call per image, no automatic retry,
  uncertain outcomes never retried, safety blocks → `content_policy`, run
  continues; request snapshots carry no image bytes or secrets.
- R6 Results are stored as PNG like other groups (Gemini JPEG converted
  server-side).

## Follow-up (operator 2026-12-09 evening)

- Support all 14 Gemini aspect ratios ("兼容一下"); workflow views selectable
  GPT/Gemini (already R3).

## Approval

- Operator 2026-12-09 ~18:00: implement without further questions; do not
  deploy yet.

## Acceptance Criteria

- [ ] Without relay config Gemini options are unavailable; with it, each path
      sends Gemini requests only for Gemini groups.
- [ ] Existing NovelAI / GPT runs, workflows and stored data unchanged
      (migration preserves history).
- [ ] Fake-transport backend tests; web lint/tsc/build; at most a few
      synthetic paid probes.

## Out of Scope

- Gemini for ordinary single generation (GPT is not offered there).
- Style (non-character) runs.
