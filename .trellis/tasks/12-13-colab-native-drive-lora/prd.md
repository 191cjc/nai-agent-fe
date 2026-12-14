# Colab drawing readiness, native Drive and LoRA retention

## Goal

Let the owner acquire one paid Colab drawing runtime, authorize Drive when necessary, and render with just the required LoRAs. Protect new training outputs without disturbing an active trainer or retaining every epoch.

## Background

The 2026-12-13 handoff describes an external serial training controller on the same bridge. Treat it as occupied until independently cleared by the operator. The working tree includes unpublished acquisition work; the installed release is different. See `research/baseline.md` for static evidence. The older GPU-rclone rollout is not the desired Colab behavior.

## Requirements and task map

- R1. Paid allocation, personal consent, drawing, uploads and training are separate actions. Never take over a training session. Preserve existing work and owner controls.
- R2. `12-13-colab-drive-readiness` owns confirmed acquisition, SSH-only bridge preparation, native mount and truthful drawing readiness.
- R3. `12-13-colab-native-lora` owns verified on-demand mirror reads on that runtime and compatibility elsewhere.
- R4. `12-13-lora-verified-retention` owns verified recovery rotation, two final copies and narrowly scoped cleanup for new character and style jobs.

## Acceptance Criteria

- [x] R1/R2: A simulated external controller prevents allocation, GPU access, mount and provisioning. Refresh, repeated clicks, lost responses, runtime replacement or cancellation cannot bypass vacancy checks or cause a second rental or a release.
- [x] R2/R3: A verified mount and healthy ComfyUI precede drawing. A missing workflow hash transfers once, reuse transfers nothing, and bad data blocks rendering with an actionable error. No consent material is logged or persisted.
- [x] R3/R4: Both character and style finals pass a synthetic publish-and-read round trip under the same digest. Temporary recovery versions never appear in the drawing mirror by default.
- [x] R4: Faults preserve the last verified recovery copy. Cleanup requires successful completion, controller release and two matching finals, and never touches other or pinned artifacts.

## Out of scope

No real GPU inspection, allocation, release, training, uploads, owner consent, deployment, service changes, historical imports or cleanup. No inspection of private data. Do not change the current controller or its files. Real runtime acceptance requires a separate authorization and an idle window.
