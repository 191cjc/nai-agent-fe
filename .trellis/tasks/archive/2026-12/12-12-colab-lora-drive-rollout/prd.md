# Colab on-demand LoRA rollout

## Goal

Reduce paid Colab time spent waiting for website uploads by enabling and verifying GPU-side downloads for requested LoRAs.

## Background

The handoff reports about 100 KB/s over SFTP. Earlier sessions disappeared after 42-121 seconds around a full 86-file, 17.59 GB sync; causality is unproven. The six-file change is uncommitted. The previous session reported 18 provisioning tests and Ruff passing; the production API still runs the earlier revision.

## Requirements

- R1. Publish only the reviewed revision through the official deployment process. Preserve unrelated work, credentials and active jobs. Do not rent compute until the release is healthy.
- R2. Keep nai2 startup prefetch disabled. Reuse valid GPU files and fetch missing selections from Drive first, retaining verified SFTP fallback. Selection includes the profile's existing preset and variant rules.
- R3. Verify the deployed version with the overseas Anima v1.0 profile on an A100 or H100 through the pinned website bridge on port 2302. Bound test rental time and avoid interfering with operator sessions.
- R4. Restrict production database observations to aggregate statuses and counts. Use synthetic fixtures and private disposable directories. Do not expose credentials or read protected content, including via responses or logs.

## Acceptance Criteria

- [ ] R1: Release and running service match the selected commit, readiness passes, and the mirror setting is enabled without disturbing other settings.
- [ ] R2: No startup library sync. A requested mirror hit completes with matching size and SHA-256 without website upload; a repeat skips transfer. A controlled miss completes over SFTP with the same integrity checks.
- [ ] R3: Record actual GPU model, SSH reachability, provisioning outcome and repeated HTTP 200 checks on remote loopback 8188 for at least three minutes after readiness. Report the final rental state.
- [ ] R4: Report only permitted metadata. Distinguish offline tests, real GPU verification using isolated state and any authenticated website verification. Unobserved stages remain explicitly unverified.

## Out of scope

- Changing which presets or variants a profile requests, rewriting bridge services, editing the Drive library, changing schema, or diagnosing all historical session losses.
- L4, G4, T4 or other GPU substitutions; image generation, training and unrelated application changes.
