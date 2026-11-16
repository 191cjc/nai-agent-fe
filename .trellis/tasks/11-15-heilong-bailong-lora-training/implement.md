# Execution plan

## Gate: final planning review

- [x] Operator approved task creation and planning.
- [x] Inspect source/specs, permitted source metadata and new server preflight.
- [x] Resolve source selection, fixed order and established training baseline.
- [x] Write PRD, design, execution plan and context manifests.
- [x] Present concrete final summary and obtain a subsequent execution approval
  (“开始”); operator reaffirmed immediate first-ready training during later upload.
- [x] Only then run `task.py start` for this task.

## Implement and independently check

- [x] Load Phase 2.1 instructions and dispatch Trellis implement agent with this
  active task first in the prompt. Ownership: ONLY the new external operation's
  source/docs/synthetic tests; no production or SSH access. Main owns task docs.
- [x] Load applicable guidelines; create private source-only staging and test
  directories under `/var/tmp`, set `TMPDIR`, and clean them after verification.
- [x] Derive the new two-job operation from reviewed templates. Remove the old
  unrelated predecessor dependency in new source only; retain a fixed queue,
  private exporter, inherited locks and remote-only model outputs.
- [x] Add per-job upload; use metadata-only acceptance validation plus actual
  first-job readiness so absent Bailong does not block ready Heilong.
- [x] Preserve true trainer exits, fresh artifacts, prior-success revalidation,
  inherited GPU exclusion, lost-reply reconciliation and fail-stop behavior.
- [x] Add focused synthetic fixtures covering the two separate pools per role,
  discard/purge/override handling, fixed source/order, ready-first launch with
  later data absent, immutable readiness, corruption, nonzero exits, stale or
  missing artifacts, inherited locks and reconnect/no duplicate acceptance.
- [x] Dispatch independent Trellis check agent on new source/tests only; resolve
  findings before production export or launch.

Validation command patterns, inside the new source-only staging directory:

```sh
env TMPDIR=/var/tmp/<private-verification-dir> /home/ubuntu/nai-agent-fe/apps/api/.venv/bin/python -m unittest -q
/home/ubuntu/nai-agent-fe/apps/api/.venv/bin/ruff check --select E,F,I,UP,B --target-version py312 --line-length 100 .
env PYTHONPYCACHEPREFIX=/var/tmp/<private-verification-dir>/pycache /home/ubuntu/nai-agent-fe/apps/api/.venv/bin/python -m compileall -q .
```

There is no configured Python type checker. Do not run tests against real data.

## Main-only provisioning and launch

- [x] Verify root/service SSH with the fixed key and explicit trusted-host file;
  recheck GPU process metadata, disk space and absence of acceptance at new root.
- [x] Restore pinned public sd-scripts; keep torch/CUDA pinned, validate trainer
  CLI/imports and both public tokenizer caches offline.
- [x] Download the pinned single base checkpoint; validate exact size/SHA-256.
  Dependency/download diagnostics stay private; metadata-only status is visible.
- [x] Install reviewed new source; record source hashes and fixed plan identity.
- [x] Recheck the four source metadata selections. Invoke the private exporter
  with `/var/lib/novelai/novelai.sqlite3` and
  `/var/lib/novelai/generation-images`; inspect only metadata summary/hash fields.
- [x] Confirm 92/96 retained pairs or resolve selection drift before acceptance.
- [x] Bootstrap metadata, upload Heilong only and publish verified readiness.
- [x] Launch exactly once after full environment/base preflight; establish live
  controller/trainer PID/start-time identity and real GPU activity metadata.
- [x] Upload/verify Bailong while Heilong trains. Preserve accepted source/data.
- [x] Observe structured status; distinguish launched/training/waiting/completed.
  On transport loss reconcile existing acceptance; never infer absent work.
- [ ] Verify actual zero exits and all recorded remote artifact sizes/hashes.
  Only then report completed; otherwise record the actual ongoing/failure state.
- [x] No legacy backup/watch/workflow call, local weights or server release.

## Finish and rollback points

- [x] Record metadata-only validation and runtime evidence in `research/`.
- [x] Update reusable spec contracts only if a new general rule was learned.
- [x] Remove disposable `/var/tmp` directories. Preserve persistent snapshots,
  accepted runtime state, final/checkpoint weights and private diagnostics.
- [x] Use finish-work instructions appropriate to actual completion; keep task
  in progress while either training result remains outstanding.

Before acceptance, a failed check blocks promotion/launch. After acceptance,
source/state replacement, automatic retraining or output deletion is forbidden.

## Bojiaqiu extension

- [x] Operator authorized adding Bojiaqiu after Bailong upload.
- [x] Verify exact two completed GPT sources: 55/69 retained, 124 total,
  no missing files; pin original plan/prepared identities.
- [x] Observe original upload exit 0 with both readiness markers before starting
  the additional upload.
- [x] Resolve upload-only versus automatic successor training scope: operator
  explicitly approved “上传后接着训练” with the same parameters.
- [x] Implement/check a separate new operation without touching accepted source.
- [x] Export 124 pairs privately, initialize/bootstrap/upload and verify readiness.
- [x] Independently verify the pinned prerequisite gate; poll without GPU locks
  and automatically start the new role once uploaded and predecessor succeeds.
  Main remains active through actual startup; a detached waiter is optional.
- [x] Preserve original operation/PID identity and record actual runtime metadata.
