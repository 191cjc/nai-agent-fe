# Frontend Development Guidelines

> Best practices for frontend development in this project.

---

## Overview

This directory contains guidelines for frontend development. Fill in each file with your project's specific conventions.

---

## Guidelines Index

| Guide | Description | Status |
|-------|-------------|--------|
| [Directory Structure](./directory-structure.md) | Module organization and file layout | In use |
| [Component Guidelines](./component-guidelines.md) | Component patterns, props, composition | In use |
| [Hook Guidelines](./hook-guidelines.md) | Custom hooks, data fetching patterns | In use |
| [State Management](./state-management.md) | Local state, global state, server state | In use |
| [Quality Guidelines](./quality-guidelines.md) | Code standards, forbidden patterns | In use |
| [Testing, Privacy & GPU Experiment Guidelines](../guides/testing-and-experiment-guidelines.md) | Data privacy matrix, L1–L4 testing methods, and GPU/gallery SOP | In use |
| [Type Safety](./type-safety.md) | Type patterns, validation | In use |
| [Web Workspace Contract](./workspace-contract.md) | Same-origin paths, auth state and retained-result viewing | In use |
| [Saved Character LoRA Workflow](../backend/character-workflow-contract.md) | Saved three-stage dialog, explicit revision/advice application and selected-provider dataset launches | In use |
| [Image-service Balance](../backend/account-balance-contract.md) | Protected Anlas header, truthful freshness, coalesced refresh and session cleanup | In use |
| [Individual Hidden Tags](../backend/prompt-comments-contract.md) | Whole-line comments, blur formatting, effective provider projection and frozen syntax compatibility | In use |
| [Prompt Sections and Snapshots](../backend/prompt-sections-contract.md) | Cross-layer fixed sections, hidden states, private snapshots and atomic append/replace import | In use |
| [Per-section Assistant](./section-assistant-contract.md) | Anchored advice/translation/search tabs, explicit current-section requests and stable validated append/replace | In use |
| [Style Experiment Contract](./style-experiment-contract.md) | Exact Cartesian weights, sequential runs, seeds and result ownership | In use |
| [Viewer Cache Contract](./viewer-cache-contract.md) | Bounded in-page PNG reuse, expiry, metadata and URL lifecycle | In use |
| [Dataset Review and Cleanup](../backend/dataset-review-contract.md) | Default thumbnails, hidden discards, confirmed current-set purge and cache/export consistency | In use |
| [Dataset Image Editing](../backend/dataset-image-edit-contract.md) | Reversible per-image horizontal mirror, immutable originals and consistent preview/Save/ZIP orientation | In use |
| [Training-set Change Requests](../backend/dataset-review-request-contract.md) | 「修改请求」 page, request import, batch decisions, tag filters, discard while reviewing and per-image caption edits on export | In use |
| [Random Dataset Recipes](../backend/dataset-recipe-contract.md) | Recipe editor, bulk edits, glosses and review draw filter | In use |
| [Remote ComfyUI](../backend/remote-comfyui-contract.md) | Lazy full-screen ComfyUI page: servers, profiles, templates, compose and gallery with bounded object-URL cache | In use |
| [Canvas Layout Contract](./canvas-layout-contract.md) | Main image canvas, collapsible prompt dock and persistent operation controls | In use |
| [Comic Lettering](./comic-lettering-contract.md) | Front-end manga balloons/captions/SFX and local blur/mosaic regions over gallery images, WYSIWYG PNG export and bounded local layouts | In use |

---

## How to Fill These Guidelines

For each guideline file:

1. Document your project's **actual conventions** (not ideals)
2. Include **code examples** from your codebase
3. List **forbidden patterns** and why
4. Add **common mistakes** your team has made

The goal is to help AI assistants and new team members understand how YOUR project works.

---

**Language**: All documentation should be written in **English**.
