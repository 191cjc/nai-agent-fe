# Implementation & Verification Notes

## Summary

- Replaced `<dialog>`-based ComfyUI, Character Workflow, and Review Request overlays with a top-level 5-section workspace (`出图`, `场景重绘`, `训练集与角色`, `图库`, `资产库`) backed by `WorkspaceNavStore` (`workspace-nav.ts`) and synchronized with `AppStore`.
- Replaced multi-server SSH connect, `ServersTab`, `ProfilesTab`, and `TrainingLauncher` with a global `ColabGpuPill` / `ColabGpuPopover` (`ColabGpuControl.tsx`) and read-only `ComfyTrainingArchiveView`.
- Removed character-dataset creation from `DatasetRun.tsx` (`画风批跑` only), extracted `ReferencePicker.tsx`, deleted `CharacterDataset.tsx`, `TrainingLauncher.tsx`, and `ResultsPage.tsx`, and added unified `NovelAiGallery.tsx` + desktop/mobile `TasksPage.tsx`.
- Modularized `styles.css` into `styles/{tokens,studio,datasets,comfy,shell,mobile}.css`, eliminated legacy purple accents (`#b6a2db`), unified buttons, tabs, segmented controls, headers, and action footers.

## Verification

- `npm test`: 165 / 165 passed (including 3 new `workspace-nav.test.ts` tests and 1 new Colab prioritization/hook test in `comfy-store.test.ts`).
- `npm run lint`: ESLint + `tsc --noEmit` passed with 0 errors and 0 warnings.
- `npm run build`: Vite production build passed (`dist/` cleanly emitted).
- Mock-only headless Chromium visual check at 1440×900 and 390×844 confirmed 0 console/page errors, 0 horizontal overflow, all deprecated UI surfaces removed, and pixel-aligned header/footer/mobile layouts. No live services, real DB, or GPUs were accessed.
