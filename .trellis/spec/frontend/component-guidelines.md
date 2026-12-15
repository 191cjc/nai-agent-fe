# Frontend Component Guidelines

## Reactivity & Composition

- Wrap components reading MobX observables in `observer(...)` from
  `mobx-react-lite`. Keep heavy business logic, API calls, polling, and
  undo/redo stacks inside MobX stores or pure helper modules rather than inside
  `.tsx` render bodies.
- Use `React.lazy` + `<Suspense>` (via `dataset-lazy.ts`) for non-initial
  workspaces, large modals, and WebGL/VRM editors (`Pose3DEditor.tsx`).
- Do not introduce new `<dialog>` shells for top-level workspace sections
  (`场景重绘`, `训练集与角色`, `图库`, `资产库`); render them as full-height
  pages inside the unified header/mobile-nav shell.

## UI Consistency & Design Tokens

- Reuse the CSS custom properties in `src/styles/tokens.css` (warm-gold and
  obsidian-slate palette). Avoid ad-hoc hex colors or legacy `#b6a2db` accents.
- Follow the four button tiers (`primary`, `secondary`, `text-action`/`ghost`,
  `danger`) and two switch primitives (`nav-tabs`, `segmented`).
- In `PageHeader`, place title/tabs on the left and status/refresh/primary CTA
  on the right. In `ActionFooter`, pin the primary CTA right, secondary actions
  left, and isolate destructive actions.
- Keep user-facing copy concise and truthful (never imply an unverified or
  in-flight paid request succeeded, and never silently replay a paid action).
