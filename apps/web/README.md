# Web workspace

React 19 + MobX + Vite frontend for the NovelAI and Anima ComfyUI workspace.
Use Node 20+ (Node 24+ is used on the production host for native TypeScript
`node --test`) and run `npm install` in `apps/web`.

## Local development & checks

Start the API on `127.0.0.1:8000` with `NAI_PUBLIC_ORIGIN=https://localhost:5173`,
then run `npm run dev` here and open `https://localhost:5173`. Vite serves HTTPS
with a local development certificate and proxies same-origin `/api/*` to the API.
Plain HTTP cannot carry the API's `__Host-nai_session` Secure cookie, and the
API checks that `Origin` matches `NAI_PUBLIC_ORIGIN` exactly (including port).

Production builds set `NAI_WEB_BASE_PATH=/novelai/`. The browser calls
`/novelai/api/*`; Nginx strips `/novelai` before forwarding to `/api/*`, while
`NAI_PUBLIC_ORIGIN` stays the HTTPS origin only.

```sh
npm test            # Node built-in test runner over src/**/*.test.ts (pure TS/stores)
npm run typecheck   # tsc --noEmit
npm run lint        # eslint . && tsc --noEmit
npm run build       # tsc --noEmit && vite build
```

From the repository root, prefer `./scripts/check.sh fast` for the unified
offline gate.

## Top-level workspace sections

1. **出图**: NovelAI Studio canvas, collapsible prompt dock (style, shared scene,
   and up to six native character prompts with draggable normalized coordinates),
   negative-prompt side tab, per-section AI assistant, tag search, unified random
   recipe quick-roll, and durable style experiments.
2. **场景重绘**: Full-height ComfyUI Anima v1.0 scene builder (uploaded base,
   NovelAI auto-base, single-figure direct mode, and lazy-loaded Three.js/VRM
   3D pose control). Non-Colab manual SSH servers, manual profiles, and legacy
   web training launchers are retired from the UI while preserving historical
   records.
3. **训练集与角色**: Four sub-tabs — saved **角色工作流** (four-view
   front/left/back/right preparation with version history, explicit bilingual
   trait advice, and atomic GPT/Gemini/NovelAI dataset launches), **画风批跑**
   (durable style-only batch runs & random recipes), **修改请求** (imported
   scorer/tagger review requests with tag filters, batch accept/reject/undo, and
   per-image caption edits), and **已保存与合集**.
4. **图库**: NovelAI and ComfyUI retained image galleries (including reversible
   horizontal mirroring and client-side comic lettering/blur/mosaic PNG export).
5. **资产库**: LoRA library, character presets (with optional 3D mannequin body
   bindings), and training archive.

The top-right bar provides the unified task center, Colab GPU control popover
(pinned `nai2` production bridge on `127.0.0.1:2302`), Anlas balance, and logout.

## Storage, durability & LoRA conventions

- Generated images are stored privately on disk and **retained until explicitly
  deleted** (not expired after seven days; legacy seven-day manifests remain
  readable without expiry). Saved workflows protect linked reference and view
  images from generic deletion.
- Durable style experiments, dataset runs, and ComfyUI runs execute on the
  server after one explicit Start. Refreshing, closing the tab, or logging out
  detaches observation without stopping the run. Failed items are recorded and
  skipped; uncertain paid provider calls are never retried automatically.
- Deploy the compatible API (currently SQLite schema v33; run explicit
  `novelai-admin migrate` / `deploy/redeploy.sh`) before publishing a matching
  frontend, and keep the API compatible during any web fallback.
- For new style and character LoRA training, prefix the trigger word with `aoqi`
  by direct concatenation (e.g. `shipo` → `aoqishipo`, no space/underscore/hyphen).
- See `.trellis/spec/frontend/index.md` and `.trellis/spec/backend/index.md` for
  authoritative feature contracts.
