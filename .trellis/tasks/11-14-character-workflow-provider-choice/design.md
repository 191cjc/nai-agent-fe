# Provider Choice Design

## Boundary and Data Flow

The gap lives in dataset-stage draft presentation and server launch selection.
Add a saved mode, then choose existing provider request builders; do not fork
preparation, advice, scheduler, review, export or ordinary generation behavior.
Frontend draft -> existing versioned save -> one unchanged WorkflowOperation ->
selected DatasetRunCreate(s) -> one transaction -> nullable typed launch history.

## Wire and Compatibility

- `WorkflowDraft.dataset_mode: Literal["both","gpt","novelai"] = "both"`,
  excluded when both. Browser optional field defaults to both and removes default
  from canonical `workflowDraftPayload`, preserving old create/save/retry identity.
- Existing `WorkflowOperation {operation_id, expected_version}` stays unchanged;
  branch choice comes from the acknowledged version. Replay lookup precedes new
  provider/config/version checks exactly as today.
- `WorkflowLaunch.gpt_run_id` / `novelai_run_id`: required nullable strings.
  Both run-state fields stay nullable. At least one id exists. A null id means
  unrequested; a nonnull id with null run means a deleted selected dataset. Do
  not add a redundant launch-mode field; ids already preserve selection history.
- Browser validation rejects both-null ids, invalid nonnull UUIDs, a run without
  its id or mismatched run ids. History renders only requested branches and still
  shows deleted requested branches. Existing paired history remains readable.

## Launch Transaction

Resolve saved draft/version, mode and shared reference/trait prerequisites.
Only selected providers/configurations need executable launch validation. Preserve
unselected draft configs; do not clear/rewrite them. Existing draft structural
validation remains, while launch-specific validation is selected-only.
Build selected existing requests outside the short write transaction, use the
same frozen references/traits and mode-specific naming/settings, then recheck
identity/version/dependencies and create all selected runs plus launch atomically.
A single consumes one queue slot, a pair two; any conflict rolls all back. No new
paid execution or provider retry path is introduced. Store null for absent branch
id; never create a dummy run or sentinel id. Replay returns original branch(es)
after later mode edits/config changes/provider absence; deleted runs stay deleted.

## Schema19 and Forward Recovery

Add explicit migration `0019_workflow_dataset_modes.sql`, transactionally rebuild
`character_workflow_launches` with nullable gpt/novelai ids and
`CHECK(gpt_run_id IS NOT NULL OR novelai_run_id IS NOT NULL)`. Copy explicit rowid
and every existing column unchanged, preserve owner/workflow FK and composite PK,
rename atomically and publish version19. No other tables/JSON are rewritten.
Wire Database.SCHEMA_VERSION/migration iteration and latest-schema tests carefully:
historical migration18 failure assertions still target their specific version.
Source-only deploy preflight supports schema19; validate with disposable fixtures.
No real database migration/deployment is authorized. Future release needs an
explicit migration and compatible API retained for old/new clients.

## Frontend Presentation

Rename “双训练集” stage to “训练集”. A three-way choice in that stage selects
both(default), GPT only or NovelAI only, persisted through existing save/flush.
Keep inactive config values so switching back restores edits. Render selected
provider editors only, compute executable errors and capability requirements only
for selected branches, and label paid action/description accurately as one or two
sets. Do not add implementation details to the user flow. Mode changes do not
invalidate view/trait review unless existing actual view/trait inputs change.
History derives requested branches from nonnull ids and uses existing per-branch
Stop/review/caption/export behavior. Existing pending identity is immutable.

## Expected Files and Ownership

Backend implementer: `character_workflows.py`, new migration, `db.py`, reviewed
OpenAPI snapshot, meaningful workflow/migration tests and mechanical latest-schema
expectations in apps/api; `deploy/redeploy.py` plus its synthetic schema test.
Frontend implementer: `CharacterWorkflow.tsx`, `character-workflow-types.ts`,
`api.ts`, optional small lifecycle change only if needed; styles only if existing
controls cannot express the selector. Main: task/spec updates. Checker: independent
cross-layer review and final gates. Preserve all prior dirty performance/snapshot
code and the unrelated test-suite-simplification task.

## Verification

Synthetic single-GPT/single-NovelAI/pair matrix, selected-only service/config
requirements, one/two-slot rollback, origin/owner/version protections, replay after
mode edits/provider loss/restart/deletion, full prior launch migration preservation
and constraint/readiness/backup. Final full backend pytest/Ruff/offline lock;
synthetic deploy source tests. Web ESLint/TypeScript plus independent source review
and clean locked env-free production build with explicit input hash parity under
private `/var/tmp`. No frontend/helper/browser automated tests or live content.
