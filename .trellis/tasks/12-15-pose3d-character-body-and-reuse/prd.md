# PRD: Pose3D Character Body Binding & Reuse Polish

1. Optional default 3D mannequin body (`pose3d_body`) stored per character preset in a private owner-scoped sidecar JSON (`<state>/comfy-character-bodies/<sha256(user_id)>.json`, `0700`/`0600`, zero SQLite schema bump, omitted fields preserved on `PUT`, removed on `DELETE`).
2. Auto-apply bound `pose3d_body` when entering 3D pose mode for the first time or switching the single-figure character preset (undoable); provide edit/capture in `CharacterForm` and a one-click save/sync button in `Pose3DSettingsPanel`.
3. Attach `source_run_id` when reopening external-upload 3D pose runs; fall back to the owner's frozen `.pose.png` on re-submit and preview via `GET /api/comfy/runs/{run_id}/pose-image` when temporary `render_id` was evicted.
4. Derive `Pose3DSettingsPanel` preset dropdown selection directly from `state.preset_key` (no stale local state on history reuse).
