# Frontend Quality Guidelines

## Required Checks (`apps/web`)

```sh
npm test            # node --test 'src/**/*.test.ts' (Node 24+ native TS stripping)
npm run typecheck   # tsc --noEmit
npm run lint        # eslint . && tsc --noEmit
npm run build       # tsc --noEmit && vite build (use NAI_WEB_BASE_PATH=/novelai/ for prod)
```

From the repository root, `./scripts/check.sh fast` runs `npm test` and
`npm run typecheck` alongside backend/deploy checks; `./scripts/check.sh full`
runs `npm run lint`. See [Testing, Privacy & GPU Experiment Guidelines](../guides/testing-and-experiment-guidelines.md)
for the cross-layer L1–L4 testing and privacy rules (offline `npm test` unit tests apply across `apps/web`; browser E2E checks
remain unconfigured).

## Testing Expectations

- Add co-located `*.test.ts` unit tests for pure logic, state transitions,
  normalization, error handling, and store invariants (especially single-flight
  locking, undo/redo, and cross-layer parity).
- Share JSON test vectors under `src/test-fixtures/` when logic mirrors Python
  (for example `tag-filter-cases.json` shared with `apps/api/tests/`).
- No DOM component test runner (Vitest/Testing Library) or browser E2E runner
  (Playwright/Chromium) is installed in `apps/web` or on the 2-vCPU / 3.6 GiB
  production host. Do not claim UI visual verification passed unless actually
  run against mock data.

## Forbidden Patterns

- Never embed API keys, tokens, or hardcoded external provider URLs in frontend
  code; all API calls go through same-origin `/api/*` (prefixed by `basePath`).
- Never trigger paid generation, advice, or Colab GPU allocation automatically on
  page load, tab switch, or error retry.
- Avoid importing large dictionaries (`prompt-zh.ts`, 3,100+ lines) or
  Three.js/VRM (`Pose3DEditor.tsx`) eagerly into the initial entry chunk.
- Avoid `any`, `@ts-ignore`, and broad `eslint-disable` comments (keep them near
  zero and justify any rare exception inline).
- Never persist user prompts, tokens, or private images into unprotected
  cross-session storage beyond the bounded client-side draft/layout caches
  specified in the feature contracts.
