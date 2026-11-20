# State Management

> How state is managed in this project.

---

## Overview

<!--
Document your project's state management conventions here.

Questions to answer:
- What state management solution do you use?
- How is local vs global state decided?
- How do you handle server state?
- What are the patterns for derived state?
-->

(To be filled by the team)

---

## State Categories

<!-- Local state, global state, server state, URL state -->

(To be filled by the team)

---

## When to Use Global State

<!-- Criteria for promoting state to global -->

(To be filled by the team)

---

## Server State

<!-- How server data is cached and synchronized -->

- Editor drafts that contain prompts are server state, not browser storage: the ComfyUI
  scene draft (`scene-store.ts`) loads from `/api/comfy/scene-draft`, saves debounced and
  on pagehide with a revision check (409 -> user picks server or local), and is cleared
  from memory on logout. See
  [Remote ComfyUI](../backend/remote-comfyui-contract.md#scene-builder-schema-23-2026-11-20).

---

## Common Mistakes

<!-- State management mistakes your team has made -->

(To be filled by the team)
