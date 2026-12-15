# Implementation and checks

## Disappearing server after rendering

- [x] Reproduce the `ready` to `colab_forbidden` transition with a single inconclusive synthetic poll.
- [x] Gate same-runtime recovery and prevent duplicate or cross-runtime claims.
- [x] Verify a resident, idle website process on an explicit handoff. Reject unrelated compute and active queues.
- [x] Check the recovery, replacement and explicit verification paths offline. The first focused run passed 488 tests including the API snapshot, native provisioning and drawing worker. Ruff and the offline lock check passed.
- [x] Recheck with the production backoff and a fresh idle replacement during a batch. Cap waits for transient guard errors at five seconds and reject handoff when website work remains. The final 94-test rerun passed, including recovery at second 50 and no second prompt on a replacement.

The 18:11 batch stopped with `colab_forbidden` after one successful item. Independent assignment and HTTP health samples around the failure remained positive. The exact failed website probe was not recorded; an inconclusive assignment read reproduces the loss of the binding in the previous build. This is not evidence of a release or of a specific Drive, SSH or CLI outage. No real GPU test, job replay or deployment was performed for this follow-up.

## External handoff follow-up

- [x] Separate verified prior bridge ownership from authority to acquire. Add explicit expiring confirmation and guard provisioning and drawing against replacement, activity and stale authorization.
- [x] Handle 2302 in the GPU panel, including blocked reasons, confirmation, stopped initialization and retry. Synchronize the API contract.
- [x] Check with synthetic sessions and private disposable databases only. Keep the production bridge untouched.
- [x] Reject stale login probes and check for resumed compute at job entry and before launch. Verified 389 focused backend checks, 139 isolated web tests, lint, type checking, build and desktop/mobile Chromium cancel, reuse, stop and retry against an offline mock. Real bridge login and Drive access remain untested.

- [x] Locate the existing unpublished controller, API, GPU panel and tests in the current working tree and verify the offline baseline. No branch switch or merge is needed.
- [x] Preserve the external-controller short circuit. Add fake identity, replacement and conflict tests before changing the host/session interface.
- [x] Stage SSH-only bridge support and a bounded, no-history mount adapter in source control. Exercise with synthetic CLI events, refused redirects, sentinels in history/log sinks, pending stdin and process cancellation. Never invoke the installed CLI or host services in tests.
- [x] Extend the state machine and owner-only routes. Check mount reuse, zero-exit false success, one same-session retry, expiration, stale confirmation, external takeover and retry isolation. Confirm no new allocation or release on any post-allocation failure.
- [x] Connect server-side guards, provisioning health, OpenAPI and the GPU panel. Verify tab refresh, logout, stale polls, owner visibility, billing warnings and no premature rendering. Preserve the manual non-Colab path.
- [x] Document host compatibility, rollback and remaining live validation. Keep all production actions disabled.

Use the parent private scratch and offline environment. Focused checks from `apps/api` and `apps/web` respectively:

```sh
uv run --frozen --extra test --extra lint python -m pytest -q tests/test_comfy_colab*.py tests/test_comfy_connect.py tests/test_comfy_provision.py tests/test_api_contract.py
node --test src/comfy-colab.test.ts
npm run typecheck
```

Run the parent quality checks after integration. Check staged scripts for syntax and simulate their inputs offline. If the CLI or bridge contract is not verifiable, do not relax validation to make the UI appear available.
