# Anima-only drawing UI and direct layout controls

## Goal

Remove legacy creation options and replace ineffective skeleton controls with draggable multi-character layout boxes while preserving historical data and base repaint.

## Requirements

- Offer only Anima for new drawing, initialization, training and character binding. Keep legacy history, profiles, library objects, server APIs and hidden preset fields intact.
- Remove pose editing. Single-character drawing has no draggable controls. Multi-character NovelAI auto bases use draggable position boxes. Existing image repaint keeps regions, brushes, zoom and local inpainting.
- Do not rewrite a legacy draft just by viewing it. Convert explicitly, with undo. Preserve existing base switching and upload safeguards.
- Local frontend only. No deployment, GPU actions, production access, real data, weight deletion or training.
- Operator follow-up: add NovelAI-like per-tag weight adjustment and quick Chinese/English tag lookup to the scene editor.

## Acceptance Criteria

- [x] Anima-only creation and legacy compatibility are verified with synthetic data.
- [x] Positions reflect the backend centers, persist and undo; base masks and direct-switch confirmation still work.
- [x] Anima weights use `(tag:1.1)` and NovelAI-only fields use `1.1::tag::`. Lookup appends only to the originating field.
- [x] Frontend tests, lint, type check and isolated build pass. Check desktop and mobile with mocks.

## Notes

- 161 web tests passed. ESLint, TypeScript and Vite production build passed; Vite reports bundle-size warnings. Mock Chromium at 1440 and 390 px verified both dialects, explicit tag lookup and target switching, drag and undo, brush and erase, and conversion. No live services or GPU used.
