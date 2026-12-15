# Offline verification, 2026-12-13

Reused the unpublished main-worktree controller. No service, GPU, real CLI,
Drive account, private dataset or live database was used for validation. The
handoff's active training remains outside all migration and cleanup paths.

- Backend: 1,939 tests passed in the first full run. After review fixes, 381
  focused API, host, drawing, training, retention and contract tests passed.
  The final 32-test retention/API run also covers two unowned library object
  cases. These counts overlap. Two Starlette dependency deprecations remain.
- Web: 139 tests passed, ESLint, TypeScript and Vite production build passed
  in an isolated copy. Vite warns about the size of the main bundle.
- Ruff, offline lock check, shell syntax and `git diff --check` passed. The
  OpenAPI comparison to HEAD adds seven paths and four schemas with no
  changes to any pre-existing operation or schema. Four of those paths and
  two new schemas extend the previously unpublished acquisition snapshot.
- Review fixes include preserving a live trainer's busy state on journal
  failures, rejecting moved targets, reserving local port 2302 even with
  owner controls off, guarding native cache operations after lock waits and
  distinguishing interrupted publication from interrupted training.

## Separate operational acceptance

Do not deploy from the dirty worktree or change a running bridge. A separately
authorized idle rollout must verify the Google consent contract and staged
host checksums, explicit owner consent in a real browser, the native mount,
hardware, ComfyUI health, native cache hit/miss and backend publication with
synthetic weights. Keep both controls off until their prerequisites are met.
The external adapter requires explicit future controller integration. A
digest file with no matching library metadata is deliberately left alone for
operator review; neither it nor the recovery copy is removed on retry.
