# Training-set collections (合集) for unified discard review

## Goal

Let the operator group several saved training sets into a named collection (合集)
and browse/discard them in one review grid, without changing the source sets.
Motivating case: 12 sets whose names contain `good` (~8547 retained images) should
be reviewed as one pool instead of 12 separate grids.

## Decision (operator, 2026-11-19)

Collection *view*, not a physical merge. Source sets, their frozen generation
requests and membership stay unchanged; a collection only references them.

## Requirements

- Create a collection from the training sets checked in the saved list
  (selection may span pages), with a name (same rules as set names, ≤80 chars).
- Only `dataset`-kind sets can be members. A set may belong to several collections.
- Collections are listed in the saved-results panel with name, member count,
  group/image counts and a cover; they can be opened, renamed, have their members
  edited (add checked sets / remove a member) and deleted.
- Opening a collection shows the same thumbnail review grid and single-image
  viewer as a set, covering all member groups in member order, then the normal
  ordinal/rerun order of each set.
- Discard / restore, mirror, hide-discarded filtering and caption edits made in a
  collection are written to the underlying images/groups, so the source set shows
  the same state and vice versa.
- "清理已弃置" in a collection permanently cleans the discarded images of every
  member set, with the same confirm/count/retry semantics as per-set cleanup.
- Export a collection as one zip (reuses the existing multi-set merged export with
  the member IDs).
- Re-runs are not offered inside a collection (open the source set for that); the
  UI says so.
- Deleting a collection never deletes sets or images. Deleting a source set removes
  it from every collection.
- Each tile/detail in a collection shows which source set it comes from.

## Constraints

- Privacy rule: no inspection of real DB records or images; verify only with
  synthetic fixtures and the mock-based test suite.
- Existing per-set APIs, contracts and tests keep working unchanged.
- Grid still loads metadata only (bounded by existing `MAX_GROUPS` = 12000).

## Acceptance Criteria

- [ ] Migration 0022 adds collection tables; existing DBs migrate without data change.
- [ ] Collection CRUD API with owner scoping, validation (unknown / non-dataset /
      foreign sets refused, member limit) and tests.
- [ ] Collection detail API returns `ExperimentDetail`-compatible pages across
      members in the specified order; summary aggregates counts and cover; tests.
- [ ] Collection cleanup API purges discarded images of all members; tests.
- [ ] Source-set delete removes its collection memberships; test.
- [ ] Web: create/list/open/rename/edit/delete/export collections; grid + viewer
      work in a collection; discard state is shared with source sets; captions saved
      per source set; re-run disabled with an explanation.
- [ ] `pytest` (api) and web typecheck/tests/build pass.
- [ ] Spec updated (dataset-review contract + database guidelines schema range).
