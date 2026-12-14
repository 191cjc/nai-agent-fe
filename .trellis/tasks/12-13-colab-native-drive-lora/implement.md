# Integration plan

- [x] Record the static baseline, task map and operator constraints. Preserve all pre-existing changes.
- [x] After planning review, start `12-13-colab-drive-readiness` first. Verify owner, runtime, mount, bridge and provisioning gates with fakes.
- [x] Implement `12-13-colab-native-lora` against that target guard. Reject silent fallback on the fixed bridge.
- [x] Implement `12-13-lora-verified-retention` for new runs only. Confirm both lifecycle adapters and failure paths independently.
- [x] Feed a synthetic final through publication and the native reader. Confirm a second read is cached, no temporary object is selectable and no drawing action reaches a training or allocation API unexpectedly.
- [x] Review the effective OpenAPI diff, frontend consumers, deployment notes, and affected Trellis contracts. Report offline results separately from untested production behavior.

## Verification shared by all children

Use a private `mktemp -d /var/tmp/colab-check.XXXXXXXX` scratch root, `umask 077`, `TMPDIR` set to that root and a cleanup trap. Keep new test environments, caches, build output and validation exports inside it. Preserve disk reserves. Run in a clean environment without production paths, provider tokens, service credentials or real host tools. Use only fake host operations, synthetic files and disposable SQLite databases.

From `apps/api`, use Python 3.14 and the frozen project environment:

```sh
uv run --frozen --extra test --extra lint python -m pytest -q
uv run --frozen --extra lint ruff check src tests
uv lock --check --offline
```

From an isolated `apps/web` verification copy with the locked dependencies:

```sh
npm test
npm run lint
npm run build
```

Run `git diff --check` and review the changed file list, including untracked files. No commit, release, service operation, remote smoke test, cleanup of actual outputs or GPU access is part of this plan. If the host dependency cannot be verified offline, keep the affected feature blocked and document the remaining authorized check.
