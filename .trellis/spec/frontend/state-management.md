# Frontend State Management

## MobX Store Architecture

Application state lives in MobX 6 stores (`makeAutoObservable`), split by domain:

- `store.ts` (`AppStore`) — Session/auth state, NovelAI Studio draft, active
  generation, history, style presets, and root coordination.
- `workspace-nav.ts` (`WorkspaceNavStore`) — Active top-level section, sub-tabs,
  and mutually exclusive header popovers (task center, Colab GPU control).
- `comfy-store.ts` & `scene-store.ts` — ComfyUI servers/Colab bridge status,
  Anima scene drafts, undo/redo history, 3D pose state, and run tracking.
- `character-workflow-store.ts` — Saved four-view character LoRA workflows.
- `style-run-store.ts` — Durable style experiments and dataset run observation.
- `dataset-review-store.ts` — Imported review requests and batch decisions.
- `saved-results.ts` — Retained result viewing, pagination, and viewer overlay.
- `balance-store.ts` — Coalesced, session-scoped Anlas balance refresh.

## Invariants

- **Session reset**: On logout or `401`, clear all in-memory user drafts, cached
  object URLs, pending popovers, and balances; late responses from a prior
  session must be ignored.
- **No silent paid retries**: Paid submissions and Colab/Drive actions must be
  explicit, single-flight, and lock controls on uncertain outcomes until a
  fresh read confirms server state.
- **Bounded browser caches**: Revoke object URLs on eviction and logout per
  `viewer-cache-contract.md`.
- **Keep stores testable under Node**: Pure `.ts` stores and helpers should
  avoid importing DOM-only or Vite-asset-only modules unless behind injectable
  interfaces so `node --test` can exercise them directly.
