# Unified Workspace IA, Feature Deprecations & Visual System

## Goal

Reorganize the NovelAI / ComfyUI web frontend into a coherent top-level multi-workspace studio with consistent button placement and styling, while retiring obsolete UI surfaces (non-Colab SSH servers, manual profiles, legacy web training launcher, and character mode inside batch dataset runs) without breaking historical records or backend APIs.

## Requirements

1. **Feature Deprecations (UI-first, backend & historical data preserved)**:
   - Replace multi-server SSH connect / Servers tab / Profiles tab with a global Colab-only GPU pill and popover (status, billing warnings, A100/H100 request, reuse existing GPU, Google Drive mount & consent, Connect Anima, host-key confirm, provision job log, probe & stop ComfyUI).
   - Remove legacy website GPU training launch (`TrainingLauncher`, zip upload-to-train, and "Send to GPU server to train" button in dataset export); keep historical training records, retention retry, artifact import, and combobody slice as a read-only archive under Assets.
   - Remove the character-dataset creation branch from `DatasetRunConfig`; `DatasetRunConfig` becomes style-only batch dataset creation (`画风批跑`). Extract `ReferencePicker` for `CharacterWorkflow` reuse. Keep full read/review/export/rename/delete compatibility for historical character datasets.
2. **Unified Information Architecture & Navigation**:
   - Promote top-level sections to a clean horizontal desktop header bar (and aligned 5-tab mobile bottom nav):
     1. `出图` (NovelAI Studio: canvas, collapsible prompt dock, left drawers for Settings / Tag Search / AI Advice; style heading keeps only AI Assistant & Style Experiment)
     2. `场景重绘` (ComfyUI Anima scene builder as a full-height page, no `<dialog>` shell)
     3. `训练集与角色` (sub-tabs: `角色工作流` | `画风批跑` | `修改请求` | `已保存与合集`)
     4. `图库` (sub-tabs: `NovelAI 记录` | `ComfyUI 图库`)
     5. `资产库` (sub-tabs: `LoRA 库` | `角色预设` | `训练归档`)
   - Global top-right bar consistent across every section: Unified Task Center button + popover, Colab GPU status pill + popover, Anlas balance, user & logout.
   - Preserve `canvas-layout-contract.md` in Studio; show `SavedResultViewer` in a full-stage overlay when opened from non-Studio sections so closing preserves tab/scroll state.
3. **Consistent Button Placement & Visual System**:
   - Standardize `PageHeader` (left title/tabs, right status/refresh/primary CTA), `ActionFooter` (primary CTA pinned right, secondary left, danger isolated), 4 button tiers (`primary`, `secondary`, `text-action`/`ghost`, `danger`), and 2 switch primitives (`nav-tabs`, `segmented`).
   - Replace legacy `#b6a2db` purple accents and ad-hoc hex colors with unified warm-gold + obsidian-slate CSS design tokens.
   - Reduce visual noise (collapsible hints, flatter nested surfaces, consistent radii/heights).
   - Split monolithic `styles.css` into modular stylesheets under `apps/web/src/styles/`.
4. **Safety & Verification**:
   - Frontend only; no production API/DB reads, no GPU/Colab actions, no unsolicited deployment.
   - Pass all unit tests (plus new tests for navigation & Colab-only server selection), ESLint, TypeScript, Vite production build, and mock-only Chromium visual verification at 1440px and 390px.
