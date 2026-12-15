# Implementation and checks

- [x] Confirm `12-13-colab-drive-readiness` supplies a verified target and stale-session rejection before integration. Trace scene preflight, queued render, one-click connect and direct provision.
- [x] Add a synthetic mount and fake SSH harness with transfer counters and failure injection. Keep the mount root fixed in production; use a disposable test harness, never the actual mount.
- [x] Route the guarded Colab target through native copy under the existing cache lock. Preserve non-Colab behavior, including SFTP partial isolation and old timeout semantics.
- [x] Surface sanitized failures through service, worker and browser. Exercise cold/warm setup, concurrent fetch, missing object, timeout, corrupt bytes, mount loss and no fallback. Verify no render on failure.
- [x] Check the mirror path against the retention writer and update the drawing contract. Run parent quality checks. No real GPU or Drive tests.

Focused checks in the parent offline environment, from `apps/api` and `apps/web`:

```sh
uv run --frozen --extra test --extra lint python -m pytest -q tests/test_comfy_connect.py tests/test_comfy_provision.py tests/test_comfy_runs.py tests/test_comfy_scene_runs.py tests/test_api_contract.py
npm run typecheck
npm test
```

Review `connect.py`, `provision.py`, `scripts.py`, `runs.py` and the web error map as a unit. If a native case falls through to the old transfer code or discards a specific reason, block rollout.
