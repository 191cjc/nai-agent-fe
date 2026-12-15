# Source and operational evidence

Only metadata, code and specs were inspected. Refer to PRD for authoritative
source counts and identity. User requested upload/speed testing; task creation
and recording the plan were approved separately.

- DB `/var/lib/novelai/novelai.sqlite3`, image root
  `/var/lib/novelai/generation-images`; SQLite must be opened read-only.
- Schema15 `provider_image_links(job_id, links_json, recorded_at)` holds
  index-aligned signed URLs. Local originals remain authoritative; URLs can
  expire. Source values must never be printed or passed visibly on command lines.
- Schema18 membership provides owner/run/job IDs, ordering and reference flags
  without parsing settings for selection. Export settings only inside the
  authorized exporter to derive captions, never to inspect formats.
- Reference source: `/home/ubuntu/lora-kit/aoqi_training_1115_heilong_bailong/`
  `prepare.py`, `common.py`, `ops.py`; source-only copies are placed in the
  staging `reference/` folder. Do not run those modules or touch their datasets.
- Existing sanitizer converts RGB, clears channel LSBs and recreates PNG without
  metadata. Its content caption helper handles weights, per-person prompts and
  overrides; for style export omit fixed style/trigger/prefix tags.
- Local Python/Pillow 3.14.4/12.3.0; remote 3.11.12/11.0.0. Actual training PID
  8346, controller 8343, Bojiaqiu operation. Remote has curl, wget, python3, rsync.
- SSH: `root@i-2.gpushare.com`, port 50371, fixed key
  `/home/ubuntu/.ssh/gpushare_ed25519`, explicit
  `/home/ubuntu/.ssh/known_hosts`, BatchMode/IdentitiesOnly/strict checking.
- Local `/var/tmp` has about 36 GiB free; remote `/hy-tmp` about 41 GiB. Keep
  benchmark/test scratch in private `/var/tmp`; persistent datasets in new
  operation roots. Use network-only workers with at most two CPU normalizations
  if necessary to avoid competing with active training data workers.
