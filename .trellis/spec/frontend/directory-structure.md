# Frontend Directory Structure

## Top-Level Layout (`apps/web`)

- `package.json` / `package-lock.json` — React 19, MobX 6, `lucide-react`,
  `three`, `@pixiv/three-vrm`, Vite 6, TypeScript 5.7, ESLint 9.
- `vite.config.ts` — Supports `NAI_WEB_BASE_PATH` (must be a same-origin path
  ending in `/`), includes `**/*.vrm` assets, local HTTPS dev server on
  `https://localhost:5173` proxying `/api` to `http://127.0.0.1:8000`.
- `tsconfig.json` — Strict ES2022, `noUnusedLocals`, `noUnusedParameters`,
  `noFallthroughCasesInSwitch`, `noEmit: true`.
- `eslint.config.js` — Flat ESLint config with `typescript-eslint` recommended
  and `eslint-plugin-react-hooks` recommended rules.
- `src/` — Application source, currently flat at the top level with three
  subdirectories:
  - `src/assets/` — Bundled static assets (e.g. stripped CC0 `anime-mannequin.vrm`).
  - `src/styles/` — Modular CSS (`tokens.css`, `shell.css`, `studio.css`,
    `datasets.css`, `comfy.css`, `mobile.css`) imported via `src/styles.css`.
  - `src/test-fixtures/` — Shared JSON fixtures (`tag-filter-cases.json`,
    `scene-parity.json`).

## File Conventions

- `PascalCase.tsx` — React components (e.g. `App.tsx`, `SceneBuilder.tsx`,
  `Pose3DEditor.tsx`, `CharacterWorkflow.tsx`).
- `kebab-case.ts` — Pure helpers, API clients (`api.ts`, `comfy-api.ts`), and
  MobX stores (`*-store.ts`, `store.ts`, `saved-results.ts`, `workspace-nav.ts`).
- `*.test.ts` — Co-located Node built-in unit tests for pure `.ts` modules and
  stores (no DOM/React runtime).
- `dataset-lazy.ts` — Central `React.lazy(...)` entry points for heavy views
  (`ComfyWorkspace`, `CharacterWorkflow`, `RecipeEditor`, `DatasetRun`,
  `DatasetReviewRequests`, etc.). Keep WebGL/Three.js (`Pose3DEditor.tsx`) and
  large editors/dictionaries behind lazy imports.
