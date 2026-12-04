# Design

## 1. Data (migration `0027_training_uploads.sql`, schema 27)

```sql
CREATE TABLE comfy_training_sets (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,                      -- 1..80 chars, no control chars
  status TEXT NOT NULL CHECK (status IN ('processing', 'ready', 'failed')),
  upload_size INTEGER NOT NULL,            -- received zip bytes
  image_count INTEGER NOT NULL DEFAULT 0,
  byte_size INTEGER NOT NULL DEFAULT 0,    -- stored PNG + TXT bytes
  ignored_count INTEGER NOT NULL DEFAULT 0,
  error_code TEXT, error_detail TEXT,      -- detail = up to 20 offending file names
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX comfy_training_sets_owner ON comfy_training_sets(user_id, created_at);
```

`comfy_trainings` gets nullable `training_set_id TEXT` (no FK: deleting a set must not touch
training history) so the view can show the source.

Check the schema number at implementation time (the upload-base task uses 26).

## 2. Files

`<state>/comfy-training-sets/<id>/`:
- `upload.zip` (0600) written while the request streams in, removed after processing;
- `data/00001.png`, `data/00001.txt`, ... published atomically: process into
  `.tmp-<uuid>/`, then `os.replace` to `data/`; `manifest.json` (count, per-file sha256 and
  size; no original file names, no caption text).
- Directory 0700, files 0600, no symlink following, disk reserve
  (`FREE_DISK_RESERVE_BYTES`) checked before accepting a chunk and before writing each PNG.
- The row is inserted only after the whole body has arrived; an aborted or oversized upload
  removes its directory and leaves no row.
- Startup sweep: sets left in `processing` (process died) → `failed`
  (`comfy_training_set_interrupted`); stale `.tmp-*` and orphan directories without a row are
  removed.

## 3. API (`comfy/training_sets.py` + routes)

| method | path | notes |
|---|---|---|
| POST | `/api/comfy/training-sets/upload?name=...` | raw `application/zip` (or `application/x-zip-compressed`, `application/octet-stream`) body streamed to `upload.zip`; > 4 GiB → 413 while streaming (file removed); disk reserve checked per chunk (503); `Content-Length` above the cap rejected before reading → 202 set view, status `processing`; processing runs in a worker thread |
| GET | `/api/comfy/training-sets` | list of views (newest first) |
| GET | `/api/comfy/training-sets/{id}` | view (the client polls while `processing`) |
| PATCH | `/api/comfy/training-sets/{id}` | `{name}` |
| DELETE | `/api/comfy/training-sets/{id}` | removes row and directory; 409 while `processing` |

View: `{id, name, status, upload_size, image_count, byte_size, ignored_count,
error_code, error_detail, created_at, updated_at}`. Owner-scoped; other owners → 404.
Max 100 sets per owner (409).

## 4. Processing (pure-ish, unit-tested with synthetic zips)

- `zipfile.ZipFile` on the part file; never `extractall`, never use member names as paths.
- Limits: ≤ 20 000 entries; per member uncompressed ≤ 64 MiB (images) / 64 KiB (txt); total
  uncompressed ≤ 8 GiB; compression ratio check per member (> 200 : 1 → bomb); encrypted
  members → error. Read members in bounded streams.
- Ignore directories, `__MACOSX/`, names starting with `.` in any path part, and extensions
  other than png/jpg/jpeg/webp/txt (counted in `ignored_count`).
- Pair by lower-cased stem of the base name. Errors (all collected, first 20 names in the
  detail): image without txt (`comfy_training_set_caption_missing`), empty caption
  (`_caption_empty`), caption > 4000 chars or not UTF-8 (`_caption_invalid`), duplicate stem
  (`_duplicate_name`), undecodable image (`_image_invalid`), 0 images (`_empty`),
  > 5000 images (`_too_many`). txt without image → ignored.
- Caption: decode UTF-8 (BOM allowed), lines joined with ", ", whitespace collapsed.
- Image: Pillow with decompression-bomb guard; `exif_transpose`; transparency composited on
  white; RGB; longest side > 4096 → LANCZOS to 4096; fresh image → PNG (no metadata).
- Output names `00001.png/txt` in sorted original-path order (deterministic).
- Any error → status `failed`, temp output removed, part file removed (the operator re-uploads a
  fixed zip).

## 5. Training (`comfy/training.py`)

- `ComfyTrainingCreate`: `items` becomes optional (`[]` default) and a new
  `training_set_id: str | None`; exactly one source (validator). The set must be `ready` and
  owned (`comfy_training_set_not_ready` 409 / 404).
- `_pack`: for a set, read `data/*.png|txt` in order, verify the manifest sha256 (refuse a
  tampered/missing file: `comfy_training_source_not_found`), prepend the trigger exactly like
  today (`if caption.split(",",1)[0].strip() != trigger`), write into the same tar layout.
  No discard / mirror handling (those belong to site datasets).
- `image_count` comes from the set; `training_set_id` stored on the training row and returned in
  `ComfyTrainingView`.

## 6. Frontend

- `comfy-api.ts`: types and calls; `uploadTrainingSet(file, name, onProgress, signal)` uses
  `XMLHttpRequest` (fetch has no upload progress) with the same credentials / origin / error
  parsing as the API client; abort = cancel.
- `ComfyWorkspace.tsx` training tab: card 「上传的训练集」 above the training list:
  - name field + file picker (`accept=".zip,application/zip"`) + progress bar + cancel;
  - list rows: name, status (处理中 / 可用 / 失败: reason + file names), image count, size, date;
    actions 训练 (ready), 改名, 删除; the upload in progress shows its own progress bar;
  - polls `GET /api/comfy/training-sets/{id}` every 2 s while any set is `processing`.
- 「训练」 opens the training form. Factor the form out of `TrainingLauncher` into a shared
  `TrainingForm` (server, kind, trigger (editable here), output/display names, params, stop
  ComfyUI) so both entry points use one component; the dataset entry keeps its current
  behaviour and texts.
- Training list rows show 「来源：上传的训练集 <name>」 when `training_set_id` is set.
- Error texts in Chinese for the new codes in `comfyErrorText`.

## 7. nginx

The live `/etc/nginx/snippets/novelai.conf` is included in a server block with
`client_max_body_size 32m` and the API location has `proxy_read_timeout 90s`. Add, before the
generic `/novelai/api/` location, in both the live snippet and
`deploy/nginx-novelai.conf.example`:

```nginx
location = /novelai/api/comfy/training-sets/upload {
    proxy_pass http://127.0.0.1:18080/api/comfy/training-sets/upload;
    # same proxy_set_header lines as /novelai/api/
    client_max_body_size 4g;
    proxy_request_buffering off;   # stream to the API, no nginx temp copy
    client_body_timeout 300s;
    proxy_send_timeout 600s;
    proxy_read_timeout 600s;
}
```

`proxy_pass` with an exact location keeps the query string. Apply at deploy time: back up the
snippet, edit, `sudo nginx -t`, `sudo systemctl reload nginx` (operator-approved change; confirm
before touching the live file).

## 8. Spec and contract

- New section in `lora-training-contract.md` (or `remote-comfyui-contract.md` training part):
  upload protocol, limits, processing rules, privacy rule. Update `database-guidelines.md`
  schema range. Regenerate `contracts/openapi.json`.

## Open questions

- Retention of failed / abandoned uploads: failed rows stay (so the operator sees why) until
  deleted; abandoned `uploading` sets are removed after 7 days. Adjust if wanted.
