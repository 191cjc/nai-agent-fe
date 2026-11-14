# Research: Backend plan review

- Query: Check the proposed design and execution plan for material projection,
  migration, summary-parity and private-thumbnail deletion errors.
- Scope: Internal planning documents, source and contracts only.
- Date: 2026-11-14

## Findings

### Required clarification 1: Projection fields and same-ordinal order

`design.md:41-46` lists job/owner/experiment/ordinal/total and indexes "job
identity" as the tie-breaker. The current detail query instead orders by
`row_order`, the original `generation_jobs.rowid`
(`generations.py:582`, `generations.py:1063-1066`). UUID order can place reruns
before the original or reorder same-ordinal historical jobs.

Concrete correction: persist original job creation rowid (or an equivalent
immutable creation sequence) in the projection and index/order by
`owner, experiment, length(ordinal), ordinal, creation_sequence`. Do not use
job UUID as that tie-breaker. Add `kind`, `rerun_of`, and `has_reference_object`
explicitly to the projected scalar fields so summary/type/cover and duplicate
queries need no read-time settings JSON. Require the exact summary parity
checklist in `research/api-metadata.md`, including grouping by exact total,
original-only group/completed counts, all-job historical image count, and cover
index-0 discard/purge eligibility. These details belong in the existing scope.

### Required clarification 2: Publication and purge cross two boundaries

`design.md:151-155` says purge intent prevents late sidecar publication, but
SQLite intent commits before physical cleanup
(`app.py:940`, `app.py:950-956`). Storage mutation locking by itself does not
make an earlier database check atomic with the later sidecar rename.

Concrete correction: state both safety guarantees explicitly:

1. Every cache hit/render completion checks durable purge intent before serving,
   so pending physical cleanup never makes tombstoned bytes available.
2. Immediately before sidecar publication, under the same mutation boundary as
   physical purge/delete, revalidate the current result/original and manifest's
   deleted-image marker. Never recreate a missing result directory. A late
   renderer cannot restore a slot after filesystem cleanup has committed.

These requirements are implementable without holding a lock during rendering.
If claiming the stronger guarantee of no derivative write after the instant of
SQLite intent commit, the plan needs an explicit shared coordinator covering
that commit as well. Otherwise use the narrower, sufficient guarantees above
instead of implying cross-store atomicity. A final DB check and discard of any
late result remain necessary even if publication is safely serialized.

### Required clarification 3: Retry derivative removal when original is absent

The current `DiskResultStore.purge_image` returns `False` immediately if the
original member is missing (`image_results.py:373-378`). After adding sidecars,
that path must still attempt selected derivative/temp cleanup. Likewise, if an
original unlink succeeds but derivative cleanup fails, an explicit retry must
finish cleanup despite the now-absent PNG. Do not mark purge completed or return
a misleading all-success/missing count while a derivative selected for physical
cleanup remains. Keep count semantics tied to original deletion and preserve
truthful pending status for cleanup failures.

## Plan readiness

The design is technically reviewable after the above concrete clarifications;
none requires new product scope. Its explicit administrative migration,
transactional version publication, synthetic-only verification, compatible-API
rollback policy, scalar summary joins, live purge gates and HTTP no-store policy
are appropriate. No additional unresolved operator-owned decision was found in
the backend scope. The operator's final planning/implementation phase gate still
applies as documented.

## Caveats / Not Found

- This is a planning review, not implementation verification. No product code,
  database, image, log, production API or provider was accessed or modified.
- No new benchmark was needed; deterministic synthetic evidence is already in
  `research/api-metadata.md`.
