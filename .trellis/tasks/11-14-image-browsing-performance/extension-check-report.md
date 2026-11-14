# Future Recipe Snapshot Hit Lookup: Independent Quality Review

Date: 2026-11-14. Reviewed the approved future-template extension together with
the existing image-browsing performance boundaries. Source and synthetic/local
verification only; no deployment, production migration, service operation,
commit, automatic archival/journal, paid call or real private-data access.

## Findings Fixed

- `apps/api/tests/test_default_recipe.py`: the full suite found an obsolete
  `len(item.draws) <= 128` assertion. The approved sampler now preserves complete
  traces, and the repository-owned synthetic default batch legitimately contains
  a 145-record item. The reviewer replaced this literal with the shared
  `MAX_DRAW_RECORDS` ceiling. The separate 140-record completeness regression in
  `test_dataset_recipe_snapshots.py` remains, so the larger ceiling does not mask
  renewed truncation. No product behavior or API changed in this fix.
- `apps/web/src/review-draws.ts` / `ReviewDrawPanel.tsx`: independent review
  identified eager expansion and per-batch cloning of every partition's shared
  slot values. The valid structural limits could produce up to 1.28 million
  redundant slot rows across 16 templates despite an 80-row render limit. The
  main session approved a scoped design correction; the frontend implementer
  replaced that expansion with shared slot-choice Maps, compact group references,
  sparse observed hit counts and current-group materialization. Independent
  re-review confirmed all zero-hit choices remain accessible, at most 80 choices
  mount per page, global search mounts at most 40 group links, and equal residual
  queries reuse searches of shared slot Maps. Standard template option groups
  contain at most 200 choices and slot groups at most 100 values.
- `apps/web/src/ReviewGrid.tsx`: independent review found the pagination footer
  still called `visible.length` images even though it includes failure/expired
  placeholders. The frontend implementer changed the footer to items (`项`),
  complementing the toolbar's separate successful-image/unavailable-record counts.
  The final fresh staged frontend gate was repeated after this correction.

## Findings Not Fixed

No unresolved in-scope defects or product decisions remain. Existing dependency
deprecation warnings and Vite main-chunk advice remain outside this feature;
the existing npm install-script policy was not weakened.

## Source and Contract Review

- Accepted sampling input is cloned only after the current request/key check.
  Batch entries share one detached snapshot, a different acceptance receives a
  new UUID, selected entries contribute only unique referenced templates, and
  item/create definitions are detached before uncertain-outcome reconciliation.
  The explicit POST allowlist forwards full snapshots once per run, with compact
  `recipe.snapshot_id` references on items and jobs.
- The backend bounds full templates, validates snapshot/reference/source ids and
  ordinary draw/value membership, rejects unused/duplicate/oversized catalogs,
  and canonicalizes snapshot order for retry identity. Changed content under the
  same run id conflicts. No current saved-recipe lookup reconstructs a template.
- Full templates persist in the immutable durable run JSON, remain private raw
  metadata during scheduler hydration, and are absent from recurring public
  RunState/queue responses. Continuations copy only referenced remaining versions;
  reruns inherit source snapshot and original experiment identity. The synthetic
  continuation is self-contained after its original set is deleted.
- Only detail page zero extracts the owner/run-keyed snapshot field. This path
  does not call whole-run hydration or deserialize its 4,000 frozen items; later
  pages do not load or serialize full snapshots. Existing validated membership
  paging, scalar summaries and narrow image-byte authorization remain intact.
- The grid accepts first-page snapshots under its existing abort/pass guard and
  publishes metadata before awaiting later pages. Snapshot inventories/counts are
  memoized from accepted metadata and discard visibility independently of preview
  arrivals. Bounded WebP ownership, ordinary PNG lifetime, purge invalidation,
  offset identity, mutation replay and incomplete-global-action guards remain.
- Coverage deduplicates option/value identities per job before multiplying by
  successful retained image slots; reruns count as images, failure/unfinished
  placeholders contribute zero, and hide-discarded/purged state is respected.
  The panel explains this population, partial counts, diagnostic outcomes and
  the difference between historical draws and final edited captions.
- Template scope changes clear incompatible conditions. Browsing another group
  preserves same-template filters; selected conditions include group labels and
  remain removable when catalog search hides their choices. Same-group OR and
  cross-group AND remain exact. Full frozen inventory provides genuinely
  never-selected zero-hit choices without inventing legacy template contents.

## Verification

The review used the existing Python **3.14** frozen environment. Disposable
mode-0700 test/cache directories were created only under `/var/tmp`, with
`TMPDIR`, `UV_CACHE_DIR` and `PYTHONDONTWRITEBYTECODE=1`. Provider credentials
`NAI_GPT_IMAGE_API_KEY`, `NAI_NOVELAI_MCP_TOKEN`, `NAI_CODEX_API_KEY`,
`NAI_DANBOORU_SEARCH_API_KEY`, `OPENAI_API_KEY` and `CODEX_API_KEY` were removed
from the test process environment. Tests used existing fakes/disposable data.
Private scratch was removed in Python `finally`; a final metadata-only check
confirmed zero remaining reviewer scratch directories.

Commands from `apps/api`, with those environment controls:

```sh
uv run --frozen --no-sync --extra test --extra lint python -m pytest -q -p no:cacheprovider tests/test_default_recipe.py --basetemp="$TMPDIR/focused"
uv run --frozen --no-sync --extra test --extra lint python -m pytest -q -p no:cacheprovider --basetemp="$TMPDIR/full"
uv run --frozen --no-sync --extra lint ruff check src tests --no-cache
uv lock --check --offline
```

- Initial full gate: **1 failed, 1362 passed**, 210.33 seconds; only the stale
  128-record assertion above failed. The failed run did not reach Ruff/lock.
- After the mechanical assertion fix, focused default-recipe module:
  **117 passed**, 22.98 seconds.
- Final complete backend suite: **1363 passed**, 251.08 seconds; two existing
  Starlette/httpx and AnyIO deprecation warnings.
- Final full backend Ruff (`src tests`): **passed**.
- Offline frozen lock: **passed**, 26 packages resolved in 8 ms.
- Python type checking: **not configured**, not reported as passed.
- Frontend independent source review: **passed**, including compact catalog
  re-review and final footer text. ESLint/TypeScript and the final fresh env-free
  locked staged production build: **passed** per the implementer's evidence in
  `frontend-extension-implementation.md`. The final gate ran `npm ci`, lint and
  build with `/novelai/` base, verified SHA-256/source-set parity for **56** explicit
  inputs, and removed all private staging/config/cache directories. It was rerun
  after the last web edit; no subsequent web edits were made by the reviewer.
- Final workspace `git diff --check`: **passed**.
- No frontend/helper/browser automated tests were added or run.

These checks establish source behavior and synthetic resource/work-count
contracts. They do not measure production latency, paid providers or the
operator's private interactive image acceptance.
