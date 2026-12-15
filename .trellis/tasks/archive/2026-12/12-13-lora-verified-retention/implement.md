# Implementation and checks

- [x] Define new-run enrollment, validated output identities and durable progress. Use synthetic weight bytes and fake backend Drive and controller interfaces. Do not read or update historical or active jobs.
- [x] Exercise rotation with delayed writes, size and digest mismatch, crash windows, a stale writer and interruption. Verify pointer replacement before predecessor retirement. Protect live trainer files and explicit imports.
- [x] Integrate the website monitor and final import, and add the separately invoked external completion adapter for future runs. Verify character and style cases, matching shared finals, filename conflicts, interrupted finalization and idempotent preset behavior.
- [x] Add backend-only mirror publication and destination verification. Prove cloud copy is preferred, that MD5 alone never passes and that incomplete publication can retry without training.
- [x] Implement candidate preview and gated cleanup. Inject active controller, incomplete final verification, stale metadata, wrong run, links, protected and shared objects, partial failure and repeated retry. Validate results with the synthetic native reader.
- [x] Update training, library and deployment contracts; document opt-in for future external controllers and the separate authorization required for legacy reconciliation. Run parent quality checks.

Focused checks from `apps/api` using the private parent verification setup:

```sh
uv run --frozen --extra test --extra lint python -m pytest -q tests/test_comfy_training.py tests/test_comfy_provision.py tests/test_api_contract.py
uv run --frozen --extra test --extra lint python -m pytest -q -k 'retention or recovery or rotation'
```

Review `training.py`, `loras.py`, the new retention boundary and all deletion paths. A test must fail if the last good recovery can be lost after a failed replacement, or if the controller still needs an artifact. Keep all live cleanup, import and training outside this task.
