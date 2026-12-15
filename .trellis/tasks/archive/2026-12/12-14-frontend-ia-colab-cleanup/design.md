# Frontend Redesign & Deprecation Design

## 1. Navigation & Workspace Architecture (`workspace-nav.ts`, `App.tsx`, `store.ts`)

- Replaced single-page NovelAI + nested `<dialog>` overlays (`ComfyWorkspace`, `CharacterWorkflow`, `DatasetReviewRequests`) with a unified top-level horizontal navigation bar on desktop and aligned 5-tab bottom navigation on mobile:
  1. `出图` (`studio`): NovelAI canvas + collapsible bottom prompt dock + 3-tool left rail (`生成设置`, `提示词查询`, `AI 建议`). Style field header keeps only `AI 助手` and `画风实验`.
  2. `场景重绘` (`scene`): full-height Anima `ComfyScenePage` without modal chrome.
  3. `训练集与角色` (`datasets`): unified `PageHeader` sub-tabs (`角色工作流`, `画风批跑`, `修改请求`, `已保存与合集`).
  4. `图库` (`gallery`): unified `PageHeader` sub-tabs (`NovelAI 记录`, `ComfyUI 图库`).
  5. `资产库` (`assets`): unified `PageHeader` sub-tabs (`LoRA 库`, `角色预设`, `训练归档`).
- Global top-right bar consistent across every section: unified **任务中心** (`TasksPage` popover on desktop, bottom tab on mobile), **Colab GPU 状态胶囊 & 面板** (`ColabGpuControl.tsx`), **Anlas 余额**, and **账号/退出**.
- Non-Studio saved results / review grid open in a full-stage `.saved-viewer-overlay` so closing preserves the active tab and scroll position while Studio retains `canvas-layout-contract.md` verbatim.
- `AppStore` synchronizes `WorkspaceNavStore` bidirectionally with `ComfyStore`, `CharacterWorkflowStore`, and `DatasetReviewStore` callbacks (`repaintFrom`, `openSceneRun`, `refineImage`, preparation-history workflow links).

## 2. UI Deprecations (Backend & Historical Data Preserved)

- **Legacy GPU Server Connection**: Removed SSH paste box, overseas/mirror profile picker, multi-server dropdown, `ServersTab`, `ProfilesTab`, and `gpushare_ed25519` CLI prompt from UI. Replaced with pure Colab GPU control (`ColabGpuControl.tsx`); `ComfyStore.refreshAll()` auto-prioritizes a ready Colab bridge (`127.0.0.1:2302`).
- **Legacy Web Training Launcher**: Deleted `TrainingLauncher.tsx`, removed zip-upload training and `DatasetExportPanel`'s "Send to GPU server to train" button. Preserved read-only `ComfyTrainingArchiveView` (historical records, retention retry, artifact import, combobody slice).
- **Batch Character Dataset Creation**: Deleted `CharacterDataset.tsx` after extracting `ReferencePicker.tsx` for `CharacterWorkflow.tsx`. `DatasetRun.tsx` is now style-only (`画风批跑`). Historical character datasets remain fully readable, reviewable, and exportable in `已保存与合集`, `修改请求`, and `DatasetExportPanel`.

## 3. Button Standardization & Modular Visual System (`apps/web/src/styles/`)

- Split monolithic `styles.css` into 6 ordered modules: `tokens.css`, `studio.css`, `datasets.css`, `comfy.css`, `shell.css`, `mobile.css`.
- Replaced ad-hoc `#b6a2db` / `#b9a8d0` / `#c6b5dc` purple accents with unified warm-gold (`--gold`) + 4-tier obsidian-slate surface tokens (`--bg-canvas`, `--bg-surface`, `--bg-elevated`, `--bg-field`).
- Standardized `PageHeader` + `.nav-tabs`, `.segmented`, `.action-footer` (primary right, secondary left, danger isolated), `.hint-details`, and 4-tier button hierarchy.
