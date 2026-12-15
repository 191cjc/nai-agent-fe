# Design

## 1. Storage (new module `comfy/base_uploads.py`)

- Table (migration `0026_comfy_base_uploads.sql`):

  ```sql
  CREATE TABLE comfy_base_uploads (
    id TEXT PRIMARY KEY,               -- uuid4
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sha256 TEXT NOT NULL,              -- of the stored (normalised) PNG
    width INTEGER NOT NULL, height INTEGER NOT NULL,              -- stored size
    source_width INTEGER NOT NULL, source_height INTEGER NOT NULL, -- uploaded size
    byte_size INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (user_id, sha256)
  );
  CREATE INDEX comfy_base_uploads_user ON comfy_base_uploads(user_id, created_at DESC);
  ```

  Check the users table name and FK style against the existing migrations before writing.
- Files: `<state>/comfy-base-uploads/<id>.png` plus `<id>.thumb.webp`. Same rules as
  `ComfyImageStore`: directory 0700, files 0600, write to a temp name then `os.replace`, no
  symlink following, refuse when free disk < `FREE_DISK_RESERVE_BYTES`. Reuse or factor the
  helpers in `comfy/images.py` rather than copying them.
- Re-uploading the same picture returns the existing row (dedupe on the normalised sha).
- Deleting removes the row and both files. Runs keep their own copy (`BASE_FILE` in the run
  directory), so existing runs are not affected.

## 2. Normalisation (pure function, unit-tested)

```python
TARGET_PIXELS = 1024 * 1024
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_SOURCE_EDGE = 8192
MAX_ASPECT = 4.0

def normalise_base(data: bytes) -> tuple[bytes, int, int, int, int]:
    """-> (png, width, height, source_width, source_height)"""
```

- Accept PNG / JPEG / WebP (`comfy.images.inspect_image` checks the header and bounds without
  decoding pixels first; also keep Pillow's decompression-bomb guard).
- `ImageOps.exif_transpose`; source size is taken after the transpose.
- Reject aspect > 4:1 (`comfy_base_upload_aspect`); this keeps both sides in 256..4096.
- Scale `s = sqrt(TARGET_PIXELS / (w * h))` (up or down). Target `W = round(w * s / 8) * 8`,
  `H = round(h * s / 8) * 8`, clamped to 256..4096. Resize with LANCZOS to cover W×H keeping the
  aspect, then centre-crop to exactly W×H (loss at most a few pixels).
- RGBA / LA / P with transparency → composite on white; output RGB PNG without metadata.
- No resize when the picture already has 0.85–1.15 × `TARGET_PIXELS` and both sides are
  multiples of 8 (NovelAI sizes such as 1216×832 and 832×1216 stay pixel-identical).
- Examples pinned by tests: 3000×2000 → 1256×840; 1216×832 unchanged; 500×500 → 1024×1024.

## 3. API (`comfy/routes.py`, same auth / origin checks as the other comfy routes)

| method | path | body / result |
|---|---|---|
| POST | `/api/comfy/base-uploads` | raw `image/png` / `image/jpeg` / `image/webp` body (streamed, bounded like `/api/reference-images`) → `ComfyBaseUpload` 201 |
| GET | `/api/comfy/base-uploads` | `{items: ComfyBaseUpload[]}`, newest first, at most 100 |
| GET | `/api/comfy/base-uploads/{id}/image` | stored PNG, `no-store`, `nosniff` |
| GET | `/api/comfy/base-uploads/{id}/thumbnail` | WebP thumbnail |
| DELETE | `/api/comfy/base-uploads/{id}` | 204 |

`ComfyBaseUpload = {id, width, height, source_width, source_height, byte_size, created_at}`.
Errors: 413 `comfy_base_upload_too_large`, 415 `unsupported_media_type`, 422
`comfy_base_upload_invalid` / `comfy_base_upload_aspect`, 404 for other users' ids, 507/503
when storage is unavailable (match the existing comfy storage error).

## 4. Scene model (`comfy/scene.py`)

```python
class ComfySceneBase(BaseModel):
    generation_id: uuid.UUID | None = None   # NovelAI result
    image_index: int = Field(0, ge=0, le=7)
    upload_id: uuid.UUID | None = None       # manual upload
    ...
    @model_validator(mode="after")
    def _one_source(self):  # exactly one of generation_id / upload_id
```

- Old JSON (generation_id only) validates unchanged. `auto_base.py` keeps setting
  `generation_id`.
- The compiler does not care about the source: it only sees `base_sha256`.

## 5. Run service (`comfy/runs.py`)

- `_base_image` reads `scene.base.upload_id` from the upload store (owner-scoped), else the
  NovelAI reader as today. Missing → 404 `comfy_scene_base_unavailable` (same code, so
  re-running a run whose upload was deleted shows the existing message).
- The size check against the canvas stays; uploads already match because the draft takes the
  stored size.
- Wire the store in `app.py` next to `ComfyImageStore`.

## 6. Frontend

- `comfy-api.ts`: `ComfyBaseUpload` type; `uploadBase(file)` (raw body with the file's MIME
  type), `baseUploads()`, `deleteBaseUpload(id)`.
- `scene-geometry.ts`:
  - `SceneBase` gets `upload_id: string | null`, `generation_id: string | null`;
  - `withBase(draft, source, w, h, sources?, basePrompt?)` where `source` is
    `{generation_id, image_index} | {upload_id}`; with no `sources` the current figures are kept
    (presets, prompts) and regions become equal strips;
  - `normalizeBase` accepts either source (uuid check), else null;
  - `baseImagePath(base, thumbnail)` returns the generation-result or upload URL. Used by
    `SceneBuilder` and `SkeletonEditor` (background).
- `scene-store.ts`: `uploadBase(file)` → API → `useUploadedBase(item)`; `baseUploads` list with
  `loadBaseUploads()` / `deleteBaseUpload(id)`; notices in Chinese.
- `SceneBuilder.tsx` (底图 step):
  - no base: section 「上传图片重绘」 — file input (`accept="image/png,image/jpeg,image/webp"`),
    hint about the ~1 MP scaling and 4:1 limit, the 「最近上传」 thumbnail grid (choose / delete
    with confirm);
  - with base: title 「NovelAI 底图」 or 「上传的底图」, the help text without the prompt sentence
    for uploads, the source size when it was scaled (「原图 3000×2000，已缩放为 1256×840」).
- Mobile uses the same components; check the layout of the thumbnail grid on a phone width.

## 7. Spec and contract

- `remote-comfyui-contract.md`: base sources, the upload store, normalisation and the
  endpoints. Regenerate `contracts/openapi.json`.

## Open questions

- Should the upload list have a cap (e.g. keep the newest 200, delete older) or stay manual?
  Default: manual only.
