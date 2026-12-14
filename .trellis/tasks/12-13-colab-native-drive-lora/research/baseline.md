# Working-tree baseline, 2026-12-13 (Asia/Shanghai)

Scope: working tree, Git refs, installed source, release symlink, operator handoff and synthetic tests only. No live Colab operations, service state, logs, CLI history, private database contents, accounts, tokens or dataset contents were inspected. The handoff snapshot is not a live status check.

## Reuse verification

The owner approved the local acquisition implementation as the starting point. The `main` worktree at `fa9f9f2` contains uncommitted edits and untracked modules needed together; neither that commit nor the remote `main` at `0286d3f` contains the acquisition implementation. Do not replace these files with a checkout or duplicate the allocator.

Before product edits, Python 3.14 ran `test_comfy_colab.py`, `test_comfy_colab_host.py` and `test_api_contract.py`: 101 passed with two dependency deprecation warnings. Node ran `src/comfy-colab.test.ts`: 7 passed. These offline results cover the existing owner gate, retries, simulated sessions, cancellation, polling and API contract, not native Drive consent, same-model replacement, real GPU readiness or weight retention.

## Drawing

- `/srv/novelai/current` resolved to `20261212T111831Z-fa9f9f23ddc0`. Its `comfy/routes.py` lacks Colab routes, it has no `comfy/colab.py`, and `comfy/provision.py:422` still allows the previous mirror-to-SFTP path. Preserve unpublished working-tree files including the local route, controller, tests, UI and deployment path unit. Never deploy the dirty tree.
- `apps/api/src/novelai_api/comfy/colab.py:53` refreshes in-memory status; `_inspect` and `_confirm_bridge` report ready after SSH. `comfy/colab_host.py:150` discards assignment identity and returns only a GPU model. `apps/web/src/ComfyWorkspace.tsx:46` already asks for paid confirmation and `apps/web/src/comfy-colab.ts:39` manages single-flight observation. `comfy-store.ts:233` uses the normal Anima connection flow. Provisioning verifies `/system_stats` in `comfy/provision.py:346`.
- Installed host scripts outside the release, `/var/lib/novelai/colab-bridge/bridge.sh:49` and `remote-setup.sh:9`, still reference rclone and its configuration independently of prefetch. The active external service can maintain the live bridge. Do not stop, signal, edit or test it.
- Installed `colab_cli/commands/session.py:309` prints the assignment endpoint as well as name and hardware. Compare identities privately, never by hardware alone. `colab_cli/commands/automation.py:105` normally prints and opens the authorization URI; line 192 logs it in CLI history and then waits on the controlling terminal or stdin. Line 82 records failure bodies and line 252 records outputs. Capturing stdout alone does not prevent a leak. `colab_cli/common.py:74` creates the history writer lazily. Use a per-process no-history adapter, never change the live installation. The real consent redirect shape is not established by this source; unknown shapes must fail closed pending authorized validation.
- `comfy/connect.py:189` already defers Anima LoRAs on the fixed bridge. `comfy/runs.py:915` collects missing graph names and rechecks after sync. `comfy/provision.py:382` currently swallows `_StepFailed`, and line 422 can fall through to SFTP. `comfy/scripts.py:260` and `:280` own cache check and publication. Non-Colab behavior has regression tests in `test_comfy_provision.py:708` and `test_comfy_connect.py:314`.

## Retention

- `comfy/training.py:240` treats an interrupted import as failed; `:409` supports explicit epoch imports. `:611` monitors outputs; `:702` imports the final and creates a character preset without a second verified copy. `comfy/loras.py:147` hashes and deduplicates, returning the existing record on a digest match; `:207` replaces labels. Avoid relabeling an unrelated shared object.
- Backend `colab-bridge/lora-drive-sync.sh:24` uses cloud copy and line 25 references MD5. Neither MD5 nor object presence proves the required SHA-256. No assumption that this script runs automatically.
- External and website trainers are distinct. The handoff explicitly states that the current external verifier still requires all intermediate files. Do not infer completion from SSH success, a marker of acceptance, a numbered weight or a missing PID.
