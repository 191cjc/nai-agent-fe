# Backend Development Guidelines

> Best practices for backend development in this project.

---

## Overview

The backend is the FastAPI/SQLite application under `apps/api`. Read the
applicable contracts before editing; entries marked **To fill** are still
templates and do not establish project conventions.

---

## Guidelines Index

| Guide | Description | Status |
|-------|-------------|--------|
| [Directory Structure](./directory-structure.md) | Module organization and file layout | In use |
| [Database Guidelines](./database-guidelines.md) | SQLite privacy, migrations and online backup contracts | In use |
| [Error Handling](./error-handling.md) | Error types, handling strategies | In use |
| [Quality Guidelines](./quality-guidelines.md) | Frozen dependency checks, offline pytest, Ruff and API regression boundaries | In use |
| [Tag Provider Adapter Contract](./provider-adapter-contract.md) | Documented wire fields and offline normalization checks | In use |
| [Bounded HTTP Response Contract](./http-response-contract.md) | Shared MCP/tag raw streaming, decoded caps and cooperative deadlines | In use |
| [Browser API Contract](./api-contract.md) | OpenAPI snapshot, status responses, and secret-free browser boundary | In use |
| [Image-service Balance](./account-balance-contract.md) | Read-only normalized Anlas, cache/freshness and protected header lifecycle | In use |
| [Durable Experiments](./durable-experiment-contract.md) | Server runs, failure continuation, Stop and restart recovery | In use |
| [Character Dataset Runs](./character-dataset-contract.md) | Reference images, vibe/img2img runs, style pools, trait-free captions and trait advice | In use |
| [Saved Character LoRA Workflow](./character-workflow-contract.md) | View revisions, saved advice, workflow references and atomic selected-provider datasets | In use |
| [Dataset Runs and Export](./dataset-run-contract.md) | Fixed-style LoRA training runs, per-item seeds, content-only captions and zip export | In use |
| [Random Dataset Recipes](./dataset-recipe-contract.md) | Stored recipes, deterministic sampler, per-item style edits and draw filters | In use |
| [Dataset Review and Cleanup](./dataset-review-contract.md) | Thumbnail defaults, current-set permanent purge, stable image indexes and retryable physical cleanup | In use |
| [Training-set Change Requests](./dataset-review-request-contract.md) | Imported scorer/tagger requests, all-or-nothing import, accept/reject/undo, per-image training-word edits (schema28), accept-time tag filters (schema29) | In use |
| [Private LoRA Training Operations](./lora-training-contract.md) | Private exports, immutable queues, concurrent uploads, dependent stages, shared GPU locks and verified final backups | In use |
| [Source-first Dataset Staging](./source-first-dataset-upload-contract.md) | Private recorded-link benchmarks, verified source downloads, local fallback and upload-only readiness | In use |
| [Merged Style Training](./merged-style-training-contract.md) | Pinned uploaded sources, private remote merge, isolated latent caches and single accepted style trainer | In use |
| [Private Image Retention](./image-retention-contract.md) | Private disk images until explicit deletion, capacity admission and saved experiments | In use |
| [Native Character Prompt Contract](./native-character-contract.md) | Structured style/shared/character prompts, native mapping and legacy history | In use |
| [Individual Hidden Tags](../backend/prompt-comments-contract.md) | Whole-line comments, blur formatting, effective provider projection and frozen syntax compatibility | In use |
| [Prompt Sections and Snapshots](./prompt-sections-contract.md) | Fixed editor sections, hidden-text projection, private schema4 snapshots and atomic import | In use |
| [Codex Advice Runtime Contract](./codex-advice-contract.md) | Isolated restricted turns, error mapping and cleanup | In use |
| [Remote ComfyUI](./remote-comfyui-contract.md) | SSH-pinned rented GPU hosts, idempotent provisioning, API-format templates, no-resubmit runs and private image collection | In use |
| [Host Deployment Contract](./deployment-contract.md) | Nginx/systemd routes, private storage, secrets and recovery | In use |
| [Logging Guidelines](./logging-guidelines.md) | Structured logging, log levels | In use |
| [Deprecation Inventory](./deprecation-inventory.md) | Retired UI surfaces, legacy SDXL paths, and durable sidecar JSON inventory | In use |

---

## Pre-Development Checklist

- Read [Quality Guidelines](./quality-guidelines.md) for backend verification.
- Read [Testing, Privacy & GPU Experiment Guidelines](../guides/testing-and-experiment-guidelines.md) for the SQLite privacy matrix, unified `./scripts/check.sh` gate, and GPU/gallery SOP.
- Read the API, provider, database, advice or deployment contract listed above
  when the change touches that boundary.
- Read `.trellis/spec/guides/index.md` and the active task's PRD/design/plan.

## Quality Check

Run the pytest, Ruff and lock-check commands in
[Quality Guidelines](./quality-guidelines.md). Review OpenAPI and its browser
consumer for API changes. Record actual execution results separately from
pending real-provider and production-host validation.

## How to Fill These Guidelines

For each guideline file:

1. Document your project's **actual conventions** (not ideals)
2. Include **code examples** from your codebase
3. List **forbidden patterns** and why
4. Add **common mistakes** your team has made

The goal is to help AI assistants and new team members understand how YOUR project works.

---

**Language**: All documentation should be written in **English**.
