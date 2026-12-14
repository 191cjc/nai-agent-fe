# Journal - codex (Part 1)

> AI development session journal
> Started: 2026-11-13

---



## Session 1: Character LoRA workflow implementation and deployment
<!-- trellis-session: v=2 fp=fdf6b77e8d5e932d -->

**Date**: 2026-11-13
**Task**: Character LoRA workflow implementation and deployment
**Branch**: `feat/character-lora-workflow`

### Summary

Implemented saved three-stage character workflow and deployed release 20261113T081510Z-78c6b93; verified private backup/schema16 migration, retained 18799 file checksums, exact OpenAPI and public assets. Preserved concurrent recipe/editor work; no private content inspection or paid probes.

### Git Commits

| Hash | Message |
|------|---------|
| `3412dae` | feat: add saved character LoRA dataset workflow |
| `78c6b93` | fix(api): align OpenAPI snapshot with committed style limit |
| `9909f08` | docs: require OpenAPI verification from committed source |

### Status

[OK] **Completed**


## Session 2: One-command host redeployment
<!-- trellis-session: v=2 fp=da1b885e23d5a349 -->

**Date**: 2026-11-13
**Task**: One-command host redeployment
**Branch**: `feat/character-lora-workflow`

### Summary

Added the committed-source redeployment command with safe builds, private backup, API-first activation and phase-aware recovery. Independent deployment checks passed; no production deployment was performed.

### Main Changes

- Added redeploy.sh/redeploy.py, synthetic deployment regressions, README usage and executable host deployment contracts.
- Preserved all parallel API/frontend/test/spec changes; scoped archive commit repaired the initial untracked-task pathspec auto-commit failure.

### Git Commits

| Hash | Message |
|------|---------|
| `2ec594e` | feat: add one-command host redeployment |

### Testing

- [OK] 40 synthetic deployment/cleanup tests passed; Ruff E/F/I/UP/B, Bash syntax/help and whitespace checks passed.
- [OK] Committed-source isolated TypeScript/Vite build and locked HTTPS dependency metadata checks passed; private /var/tmp scratch removed.

### Status

[OK] **Completed**

### Next Steps

- Operator acceptance on live systemd/Nginx remains deferred; commit parallel application work before publishing and use an idle maintenance window.


## Session 3: Consistent four-view character preparation
<!-- trellis-session: v=2 fp=a839123e70edced6 -->

**Date**: 2026-11-13
**Task**: Consistent four-view character preparation
**Branch**: `feat/character-lora-workflow`

### Summary

Added confirmed-front four-view preparation, frozen design notes, anatomical/occlusion constraints and schema17 compatibility;1281 API tests plus frontend/deployment checks passed; not deployed.

### Main Changes

## Changes

Committed consistent four-view preparation as aff15c8. New browser workflows generate and explicitly confirm front first, then use retained immutable front and unified anatomical design notes for left/back/right. Frozen anchor/notes consistency gates advice and paired datasets; correcting or changing selections retains historical versions. Prompt constraints cover anatomical side, true occlusion, garment construction and strict profile T-pose. Legacy three-mode records, canonical operation retries and side histories remain compatible; explicit upgrade preserves histories.

Schema17 migration preserves revision rowids, all existing columns, indexes and foreign keys. Deployment status gate accepts schema17. This session did not deploy or migrate production, inspect real records, or make paid calls during implementation.

## Validation

Exact isolated HEAD8a1f437 plus owned overlays matched all163 selected source files and Git file sets in aff15c8. Full API1281 passed in202.62s with2 existing dependency deprecations; focused workflow/GPT55 and schema regressions229 passed; deployment unittest41 passed. API/deploy Ruff from the API directory with the project config and frozen offline uv lock passed. Frontend isolated source review, ESLint, TypeScript and environment-free /novelai/ build passed with11 artifacts. Independent contract and final lifecycle/source review found no blocker. Current combined working-tree OpenAPI equals the current source; its unrelated parallel recipe schema delta is preserved outside the four-view commit.

All test/build verification used private /var/tmp scratch. Remove the session-owned context, fixtures and exports after this record. Other sessions' recipe modifications and task directories are left intact. No active task was created or archived for this user-approved no-task continuation.


### Git Commits

| Hash | Message |
|------|---------|
| `aff15c8` | feat: anchor four-view preparation to a confirmed front |

### Status

[OK] **Completed**


## Session 4: Deploy combined four-view and recipe improvements
<!-- trellis-session: v=2 fp=4aa057f6307c7e77 -->

**Date**: 2026-11-13
**Task**: Deploy combined four-view and recipe improvements
**Branch**: `feat/character-lora-workflow`

### Summary

Published verified combined commit 99d22c4 through the new redeployer with checksum/count-only supplemental gates; schema16 to17 migrated, existing records/configuration and 18811 media files preserved.

### Main Changes

- Combined the completed bulk style-tag filling and coordinated outfit/footwear recipe changes with the confirmed-front four-view workflow; preserved unrelated parallel task metadata.
- Detected a concurrent recipe-only release during preflight; verified its recipe code matches the combined snapshot before continuing with the full release.

### Git Commits

| Hash | Message |
|------|---------|
| `99d22c4` | feat: refine recipe style filling and coordinated outfit draws |
| `aff15c8` | feat: anchor four-view preparation to a confirmed front |

### Testing

- [OK] Isolated exact-commit source proof: 204 tracked files, 107 deployment inputs and11 Web artifacts matched file sets and SHA256.
- [OK] 1326 API tests passed in230.96s with2 existing dependency warnings;41 deployment tests, API/deploy Ruff, offline uv lock, frontend ESLint/TypeScript and clean-environment production build passed.
- [OK] New redeployer succeeded: release20261113T131617Z-99d22c44b043; schema17, zero foreign-key violations, exact running OpenAPI, public readiness,401/no-store boundaries, all-table count preservation, configuration checksum,18811 retained-media hashes and11 public artifacts verified. Normal65-second stop deadline restored; no paid probes or private content inspection.

### Status

[OK] **Completed**

### Next Steps

- Audit and backup retained privately under /var/lib/novelai/backups/20261113T131617Z-99d22c44b043; retain the schema17-compatible API and fix forward after migration.


## Session 5: Add shared default NovelAI negative prompt
<!-- trellis-session: v=2 fp=6aea254295509f06 -->

**Date**: 2026-11-13
**Task**: Add shared default NovelAI negative prompt
**Branch**: `feat/character-lora-workflow`

### Summary

Initialized new/reset NovelAI generation drafts and new NovelAI character-workflow branches from a shared negative-prompt constant; preserved restored/manual/empty values and GPT behavior. Not deployed.

### Main Changes

- Shared generation-defaults.ts is used only by emptyDraft() and the non-GPT providerDefaults(); ordinary and standalone character datasets inherit the editable manual draft. Existing workflows and history remain authoritative.

### Git Commits

| Hash | Message |
|------|---------|
| `b8eedfc` | feat: initialize NovelAI drafts with default negative prompts |

### Testing

- [OK] Independent source review and git diff --check passed; isolated frontend ESLint, TypeScript and /novelai/ production build passed.54 frontend source files matched the tested export and committed file set/SHA256.
- [OK] No frontend/helper/browser automated tests, paid provider calls or real database/training-set inspections; all disposable verification material stayed under /var/tmp and was removed afterward.

### Status

[OK] **Completed**

### Next Steps

- Code committed as b8eedfc; production remains on the previously deployed combined release until a deployment is requested.


## Session 6: Clarify NovelAI character dataset poses
<!-- trellis-session: v=2 fp=cc96a83920d20286 -->

**Date**: 2026-11-14
**Task**: Clarify NovelAI character dataset poses
**Branch**: `feat/character-lora-workflow`

### Summary

Refined 74 Precise action defaults with modest action emphasis, clear support geometry and simpler views while preserving saved workflow content.

### Main Changes

- Kept all 86 item IDs/order/default selections, GPT prompts, 12 identity prompts and plain canvas-shape markers unchanged; documented the default-library contract.

### Git Commits

| Hash | Message |
|------|---------|
| `bb6da79` | fix: clarify NovelAI character dataset poses |

### Testing

- [OK] Independent source review and git diff --check passed. Isolated clean-environment ESLint/TypeScript and /novelai/ production build passed; all 52 build-input paths and SHA-256 hashes match bb6da79. No frontend/helper/browser tests, paid generation or private-content inspection.

### Status

[OK] **Completed**

### Next Steps

- Not deployed. Existing workflows can adopt updated text through NovelAI content library Restore defaults, which replaces edited/custom entries. Actual provider pose accuracy remains unverified. Leave parallel test-suite-simplification task untouched.


## Session 7: Start Heilong Bailong and Bojiaqiu LoRA training
<!-- trellis-session: v=2 fp=5e2391cfd3ca62fb -->

**Date**: 2026-11-15
**Task**: Start Heilong Bailong and Bojiaqiu LoRA training
**Branch**: `feat/character-lora-workflow`

### Summary

Provisioned i-2:50371; verified original two roles complete and launched guarded Bojiaqiu tail. Final tail completion remains pending.

### Main Changes

- Prepared privacy-preserving92/96/124-pair snapshots; preserved accepted original identities and remote-only weights.
- Fixed actual-trainer lock inheritance and post-readiness artifact validation; recorded executable contracts.

### Git Commits

(No commits - planning session)

### Testing

- [OK] Independent source checks:38 original and17 tail synthetic tests, Ruff and compilation passed; no typechecker configured.
- [OK] Live CUDA/bf16/tokenizers/base hash, original12 artifact hashes, overlap timestamps and actual tail GPU/FD locks verified.

### Status

[OK] **Completed**

### Next Steps

- Observe Bojiaqiu status, then verify-completion after actual success; preserve all accepted state and keep task in progress.


## Session 8: Anima studio prompt controls and web-only release
<!-- trellis-session: v=2 fp=4a42ed648fb25849 -->

**Date**: 2026-12-13
**Task**: Anima studio prompt controls and web-only release
**Branch**: `main`

### Summary

Added per-tag weights, Chinese/English lookup and movable positions in Anima scenes. Retained historical compatibility. Passed 161 synthetic web tests, lint, build and mocked desktop/mobile checks. Released 20261213T120620Z-f2e0d11768cb using --web-only; verified public assets, API readiness and unchanged API and Nginx processes. No GPU, bridge or training operations.

### Git Commits

| Hash | Message |
|------|---------|
| `f2e0d11` | feat(web): streamline Anima scenes with prompt weights and tag lookup |

### Status

[OK] **Completed**
