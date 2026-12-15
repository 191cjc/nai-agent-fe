# December 13 afternoon character shards (Asia/Shanghai)

Separate upload-only follow-up. The operator selected the two completed afternoon
launches, excluding the 22:34 launch and the December 12 sets. The source and
review snapshots matched before and after export. All 302 retained images had a
matching caption, and every one of the 604 tar members passed SHA-256 verification.

| Launch time | Workflow / launch fingerprints | Key | GPT branch (retained) | NovelAI branch (retained) | Pairs |
| --- | --- | --- | --- | --- | ---: |
| 16:01:23 | `09ea538c8c` / `c1ad05caa9` | `c1601` | `e2e948ae2c` (71) | `a279bd334e` (76) | 147 |
| 15:37:00 | `1a86a1bffc` / `8ac860a0cc` | `c1537` | `c6364e0af9` (73) | `1da13440f1` (82) | 155 |

Keys are archive identifiers only. No trigger or quality prefix was added. Before
any separately authorized training, confirm each display name, intended trigger
and base traits from permitted sources. Never construct a trigger from the key.
The tar files contain flat `gpt_NNNN` and `novelai_NNNN` PNG/TXT pairs. The
sidecars list individual member hashes, not the tar hashes.

## Local and Drive verification

Verified parent: `gdrive:nai-colab/datasets/`. Both directories were absent before
transfer and present exactly once at final verification on 2026-12-13. Each passed
`rclone check` with exactly its tar and checksum file. All four remote sizes,
SHA-256, SHA-1 and MD5 values matched the local copies. No GPU was used and no
training was submitted, scheduled or started as part of this operation.

| Relative path | Bytes | SHA-256 |
| --- | ---: | --- |
| `shards_c16011213/c1601.tar` | 305489920 | `52302f4d695390c76c70de018d9af8ebf1172c96eb2fd41d8dbd9ae8f92a4f4f` |
| `shards_c16011213/c1601.sha256` | 23834 | `e062555da7279e74009a482c5fb2a434e543139c3cf6a085bcab7c0357fa5244` |
| `shards_c15371213/c1537.tar` | 327956480 | `9cfc50fb0fbbdbb3d1c24186c21f72bd74cf21dae056e24ec4c3fb93d34b9e96` |
| `shards_c15371213/c1537.sha256` | 25146 | `c7409f5badcc10f590df7d76eaa6ed13115ec781891b75969d1fe419e42b2df4` |
