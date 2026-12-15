# Release and verification design

## Observed baseline (2026-12-12, planning only)

- API release `20261211T152633Z-6893969fd6e0` is active. Web release `20261211T154656Z-b5f47d3732ff` already includes the tablet CSS change at HEAD. That is the only committed app delta since the API release.
- The root-owned regular `0600` environment file has zero mirror assignments. Schema 32 returned zero for all nine `deploy/redeploy.py` active-count predicates, including `comfy_provision_jobs`. This is a point-in-time observation, not release clearance.
- Grab and bridge units were inactive, port 2302 was not listening, `nai2.port` matched 2302, and the bridge/setup scripts retained the prefetch guard. Do not infer live Colab session count from local unit state.

## Transfer contract

`Settings.from_env` reads `NAI_COMFY_LORA_DRIVE=gdrive:nai-colab/loras`. `create_app` passes it to `ProvisionService`. The same per-SHA transfer path serves the provisioning profile and missing-file sync before a render. `ConnectService._plan` can include preset siblings and extra LoRAs. On demand means that selected set, not necessarily a single file and not the full mirror.

1. Check the destination size and existing digest marker or calculated digest. A hit needs neither a mirror copy nor an upload.
2. For a missing item, the GPU's configured rclone copies only `<sha256>.safetensors` to `<name>.drive.part`. The copy has a default 1800-second limit and a longer SSH deadline. Do not pass Drive credentials from the website or surface raw rclone diagnostics.
3. Verify byte count and SHA-256 before an atomic rename and digest marker. A missing remote/object, copy failure, timeout or rejected file falls back to the independent SFTP `<name>.part` followed by the same checks. An actual SSH outage is a transport failure, not a successful fallback. Without a mirror setting retain SFTP behavior.

## Publication and recovery

- Review and commit only the six requested files with explicit approval. The deployer rejects dirty app inputs, not unrelated changes outside its allowlist. Do not stash, reset or stage unrelated work. No API contract, schema or Web source changes are intended.
- In an idle window set only the approved key if absent, preserving other bytes, ownership and permissions. Accept exactly one matching assignment on retry; stop on conflicting assignments. Never display the file or process environment. Let the full, pinned deployment handle the restart.
- Retain the lock, all idle checks, no-kill stop guard, private verified backup and API-first verification. Before new startup let the deployer recover the prior service if safe. After a startup attempt retain the new API and use forward repair; only Web may roll back. Never restore live SQLite or force a job to terminate.

## Evidence and cost controls

Prepare the verification path before allocation. Use the released backend and the real bridge, with isolated synthetic state for controlled probes. Use only permitted mirror file metadata to select one known hit; verify transfer outcome with counts, sizes, hashes, timings and upload-call counts. Test an intentional miss with a tiny synthetic fixture in a private directory, never by altering the mirror or the production library. Use the pinned host key and existing service-account SSH identity without exposing key material.

Use `profile=anima` (overseas) and verify remote `GET /system_stats` by status only. Do not retrieve private accounts, profile records, job logs or application payloads. Distinguish an isolated invocation of the released provisioning path from an authenticated website connection; where the latter requires operator action, report it separately. Do not generate an image. Report the measured observation interval; it cannot prove permanent stability or explain earlier losses.

Limit acquisition to the existing bounded A100 then H100 policy. Stop on an unexpected model or an unusable bridge. Release only this task's test session after verification or failure, provided it has not been taken into active use by the operator. Never interrupt unrelated sessions or leave unattended retries.
