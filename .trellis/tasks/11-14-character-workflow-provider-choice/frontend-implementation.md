# Dataset Provider Choice: Frontend Implementation

Date: 2026-11-14. Code and local static validation only. No deployment, service
operation, real-state migration, commit, archive/journal action, paid request,
private-data read, browser preview or frontend/helper/browser automated test.

## Changed Files

- `apps/web/src/character-workflow-types.ts`: optional saved `dataset_mode`
  (`both | gpt | novelai`) and required nullable launch branch ids. Canonical
  `workflowDraftPayload` omits missing/default `both`, preserving legacy create,
  save and uncertain-save reconciliation identities.
- `apps/web/src/CharacterWorkflow.tsx`: final stage renamed to “训练集”; saved
  selector “仅 GPT / 仅 NovelAI / 同时使用”; only selected editor(s), config errors
  and image-service capabilities participate in launch admission. Action text
  and explanation reflect one or two datasets. History renders only requested
  branch ids, retaining the existing deleted-run message and Stop/review/caption/
  export actions. GPT reference copy uses the current three/four-view label.
- `apps/web/src/api.ts`: validates optional draft mode; one shared launch guard
  covers POST, single GET and paged launch history. It rejects missing/invalid
  nullable UUID ids, both-null ids, a run without its matching branch id and
  mismatched run ids. Configuration error text refers to selected datasets.
- `apps/web/src/styles.css`: a single provider/history child spans the existing
  two-column layout; paired and narrow-screen layouts retain existing rules.
- `apps/web/src/DatasetRun.tsx`: one entry-point text update to “角色视图 → 特征 →
  训练集”, agreed with the main agent; previous snapshot/performance code retained.

## Source Review

- Mode changes spread the existing draft and change only `dataset_mode`; both
  configurations and their full editor entries remain saved. Only mounted
  selected editors compute their errors. Missing capabilities keep the launch
  action disabled without requiring an inactive provider.
- `CharacterWorkflowStore.update` already invalidates trait review only for
  selected views, view mode, design notes or trait text. Dataset mode therefore
  preserves review. No store changes were needed.
- Existing save/flush acknowledges the full draft before constructing the
  unchanged `{operation_id, expected_version}` launch body. Pending identities
  remain fixed across mode edits, navigation and uncertain-outcome retries.
  Default omission is shared by POST/PUT and save-response reconciliation.
- History derives requested branches from each accepted launch rather than the
  current draft mode. Null id hides an unrequested branch; retained id with a
  null run uses the existing deleted message and offers no automatic recreation.
- View preparation/correction provider gates and actions are unchanged. The
  provider selector lives solely in the final dataset stage.
- Independent cross-layer review remains with the dispatched checker; the
  statements above are implementation source review, not browser acceptance.

## Verification

- Fresh private `/var/tmp/nai-provider-web-build-*` stage: `npm ci --no-audit
  --no-fund`, `npm run lint` (ESLint plus TypeScript no-emit), and `npm run build`
  all passed with `NAI_WEB_BASE_PATH=/novelai/`.
- Build inherited only explicit PATH, scratch TMPDIR/npm cache/config paths,
  HTTPS registry, disabled npm update notification and the base path. Explicit
  inputs were six build/config/package files plus all 50 `.ts`/`.tsx`/`.css`
  source files. No `.env`, provider credential or private application input was
  copied or inherited. Public assets are absent in this source tree.
- Every locked package origin is HTTPS `mirrors.tencentyun.com` and carries a
  SHA-512 integrity value; the existing lock and script policy were preserved.
- Exact staged input set and SHA-256 parity matched all **56** final source/build
  files after the build. Hashes are recorded in `frontend-build-inputs.sha256`.
  Scratch, dependency tree, temporary npm configuration and cache were removed.
- `git diff --check` passed after these product changes. No frontend/helper/
  browser automated tests were added or run. npm's existing esbuild install-script
  policy notice and Vite's main-chunk size advice remain; the locked build passed.

Interactive operator acceptance remains outstanding. Any later edit to a listed
web input requires refreshing final staged build/hash evidence.
