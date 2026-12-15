# Frontend Type Safety

## Compiler & Lint Guarantees

`tsconfig.json` enforces `strict: true`, `noUnusedLocals: true`,
`noUnusedParameters: true`, `noFallthroughCasesInSwitch: true`, and
`isolatedModules: true`. `eslint.config.js` enables `typescript-eslint`
recommended rules.

## Conventions

- Model API DTOs in `api.ts` and `comfy-api.ts` (plus feature type modules like
  `character-workflow-types.ts` and `recipe.ts`) to match
  `apps/api/contracts/openapi.json`. Whenever changing a backend route or model,
  review both `openapi.json` and the corresponding frontend client types.
- Use `import type` for type-only imports so Node 24's native TypeScript
  stripping (`node --test`) succeeds without runtime import errors.
- Represent request/domain states with discriminated unions (e.g. `Result` /
  `Failure` or explicit `status` literals) rather than loosely coupled optional
  booleans.
- Treat `unknown` payloads at trust boundaries (HTTP JSON, `localStorage`,
  imported JSON/VRM pose files) with explicit narrowing/validation helpers
  instead of blind `as` casts.
- Prefer `readonly` / `as const` arrays for fixed enums (models, workspace
  sections, sub-tabs) and derive union types with `typeof LIST[number]`.
