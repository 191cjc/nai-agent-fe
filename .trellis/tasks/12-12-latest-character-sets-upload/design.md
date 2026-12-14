# Upload-only design

## Sources and privacy

Use the PRD's two launches as separate destinations, with branch-qualified filenames inside each. Match the reviewed launch and run fingerprints, owner, timestamp and membership in a consistent read-only snapshot. Do not follow a moving latest pointer. Check status, counts, review state and absence of active member jobs before freezing. Stop on drift, ambiguity or missing files.

Use a dedicated private exporter, not a database dump or a browser response. Only the exporter may consume protected source values needed by the established export logic. Keep group overrides, accepted image edits and mirror marks; clean image metadata. Do not choose a training trigger or introduce a new prefix. Reject unsafe names, collisions, unpaired or invalid files. Retain only permitted counts, hashes, timestamps, paths and status outside private staging. No credentials, source text, images or raw diagnostics in the repository.

## Destination and verification

Transfer directly from the website backend to `gdrive:nai-colab/datasets/` using the website service account's existing rclone remote and proxy. Use distinct unused `shards_<key>1212/` directories and a `<key>.tar` plus `<key>.sha256` in each. Use a stable non-content key per launch to prevent collisions. Do not use the `loras/` mirror, `train*/` outputs, public links, GPU SSH, compute allocation, training APIs or automatic launchers. Leave existing sessions and services alone.

Verify the exact relative filename inventory, paired PNG/TXT stems, sizes and SHA-256 in each local archive against the manifest before upload. Copy only these four files without overwrite, archive before checksum file. Verify each Drive object independently by size and matching server hash against the local file, and reject extras or duplicate names. Do not treat a transfer exit status as proof of integrity. If a hash is unavailable, stop short of reporting success. On failure report partial progress; never delete or replace unrelated objects. No schema or deployment changes.
