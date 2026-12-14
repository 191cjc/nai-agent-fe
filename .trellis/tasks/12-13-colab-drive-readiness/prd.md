# Owner-confirmed Colab and native Drive readiness

## Goal

Show the owner when a requested GPU starts costing money, when personal Drive approval is needed and when drawing is actually possible.

## Background

The owner approved reusing the unpublished acquisition implementation already in the local `main` working tree. It is not a separate branch or part of the deployed release. Its GPU panel confirms a paid A100 or H100 request, but the current ready state covers SSH only. The host CLI can record consent data by default. See the parent baseline.

## Requirements

- A1. Extend the existing GPU panel, API and controller in place. Retain owner-only access, explicit confirmation of the model and paid allocation, bounded same-model retries, no automatic release, and observation across refresh. An external controller or unclear assignment prevents takeover and paid retries.
- A2. Distinguish allocation, bridge and hardware verification, Drive check, owner consent, mount verification, initialization and rendering readiness. Warn while charged but not ready. Cancel waiting without releasing the GPU.
- A3. Use an SSH-only drawing bridge. Reuse the correct mount. Only the owner may open a time-limited official Google consent flow for the current request and runtime. No delegated consent, stored links or exposed CLI details.
- A4. Check the real mount and expected location after authorization. Retry once on the same runtime if consent succeeded without a mount. Expiry permits a fresh Drive attempt only. Keep the existing explicit Anima connection and host trust checks.

## Acceptance Criteria

- [x] A1: Disabled or unauthorized callers cause no host I/O. Repeated clicks and lost responses cannot duplicate allocation. Cancelling during an in-flight request reconciles the assignment without releasing it. An external controller is read-only, without a GPU probe.
- [x] A2: SSH alone never enables drawing; a failed or stale initialization cannot mark a replacement runtime ready. Refresh recovers the current phase without repeating a mutation.
- [x] A3: A valid existing mount skips consent. A foreign redirect, expired request, wrong owner, replaced runtime of the same model or replayed confirmation is rejected. Synthetic secrets never reach history, ordinary status, logs or browser storage.
- [x] A4: A zero exit without a mount stays unready. One same-runtime retry can recover without repeat consent. Persistent failure stops, and retrying authorization cannot allocate. The drawing bridge neither installs rclone nor transfers its config or prefetches LoRAs.

## Out of scope

No deployment, live service or GPU actions, testing against real authorization, training, dataset staging, service-account alternative, or assumption that a prior disconnect was caused by rclone.

## Follow-up: reuse an idle external rental

The operator reported that the canonical 2302 connection became unusable after stopping initialization. Allow the previously verified website bridge owner to explicitly confirm that external training, verification and queued work are finished and reuse that same bridge for drawing. Paid controls stay separate. Observation, an untrusted saved address and an old confirmation must never grant access. No rental, release, bridge change, automatic mount, unattended handoff or real GPU acceptance is part of this fix.

## Follow-up: disappearing ready server during a batch

One completed item followed by `colab_forbidden` while assignment and ComfyUI stayed healthy exposed a failure mode: a single inconclusive health poll can erase a verified handoff. Suspend new work during uncertain checks. Allow recovery only after a complete same-runtime recheck, without replaying any prompt. A replacement, explicit mount loss or conflict must still revoke access. An explicit new handoff must distinguish an idle website-launched ComfyUI holding VRAM from actual GPU use. No automatic replay of failed runs, live GPU actions, deployment or changes to the external service.
