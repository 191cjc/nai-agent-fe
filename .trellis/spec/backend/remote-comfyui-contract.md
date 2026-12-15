# Remote ComfyUI Contract

## Scope / Trigger

Use when changing `apps/api/src/novelai_api/comfy/`, migrations `0021_comfy.sql` /
`0023_comfy_scenes.sql`,
the `/api/comfy/*` routes, `novelai-admin comfy-*` commands, or the web files
`comfy-api.ts`, `comfy-store.ts` and `ComfyWorkspace.tsx`. The operator rents
GPU hosts that start nearly empty; this host (no GPU) owns every durable fact
and a rented host is a disposable worker reached over SSH (2026-11-16).

## Signatures

- Keys: `novelai-admin comfy-import-key PATH [--name N] [--state-dir DIR]`,
  `comfy-list-keys`, `comfy-remove-key ID`. Files live in
  `<state>/comfy-keys/<uuid>.key|.json` (dir 0700, files 0600, chowned to the
  state-directory owner when run as root). `GET /api/comfy/keys` returns only
  id, name, algorithm, SHA256 fingerprint and created_at.
- Servers: `GET|POST /api/comfy/servers`, `GET|PUT|DELETE /api/comfy/servers/{id}`,
  `POST .../host-key/scan`, `POST .../host-key/trust {fingerprint}`,
  `POST .../probe`, `POST .../comfyui/stop`, `POST .../check`.
- Profiles: `GET /api/comfy/profile-presets`, `GET|POST /api/comfy/profiles`,
  `GET|PUT|DELETE /api/comfy/profiles/{id}`.
- Provisioning: `POST /api/comfy/servers/{id}/provision {mode: full|start,
  profile_id}` -> 202; `GET .../provision-jobs/latest`,
  `GET /api/comfy/provision-jobs/{id}`, `POST .../stop`.
- Unmanaged hosts only: `NAI_COMFY_LORA_DRIVE=gdrive:nai-colab/loras` names an
  rclone remote and relative directory on the GPU host, not a credential.
- Templates: `POST /api/comfy/templates/analyze`, `GET|POST /api/comfy/templates`,
  `GET|PUT|DELETE /api/comfy/templates/{id}` (`?revision=`), `GET .../revisions`.
- Runs: `POST /api/comfy/runs {id, server_id, template_id, revision?, values,
  count 1..500, seed_mode random|increment|fixed}` -> 202; `GET /api/comfy/runs`,
  `GET|DELETE /api/comfy/runs/{id}`, `POST .../stop`.
- Images: `GET /api/comfy/images/{id}` (PNG/JPEG/WebP original),
  `GET .../thumbnail` (WebP via `ThumbnailCache`), `DELETE /api/comfy/images/{id}`.
- LoRA library: `novelai-admin comfy-import-lora PATH [--name F.safetensors]`,
  `comfy-list-loras`, `comfy-remove-lora SHA`; files in
  `<state>/comfy-loras/<sha256>.safetensors|.json` (0700/0600, service-owned).
  `GET /api/comfy/loras`, `DELETE /api/comfy/loras/{sha256}`. Profiles list
  `library_loras` (SHA-256 ids). Nginx caps bodies at 32 MiB, so there is no
  browser upload; imports are CLI/automation only.
  `PATCH /api/comfy/loras/{sha256}` `{display_name ≤80, kind character|style|other,
  note ≤500}` rewrites only the sidecar labels (atomic, same mode/owner); sidecars
  without labels read as `""`/`other`, and re-importing identical bytes keeps them.
  A character LoRA's trigger/feature/negative tags are NOT stored in the library:
  the library editor edits the character preset whose `lora_name` equals the file
  name (first match; creates one when none), so the prompt exists once.
- Scene builder (schema 23): `GET|POST /api/comfy/character-presets`,
  `GET|PUT|DELETE .../{id}`; `GET|POST /api/comfy/pose-presets`, `GET|PUT|DELETE .../{id}`
  (built-ins read-only, 409 `comfy_pose_builtin`); `POST /api/comfy/scenes/compile {scene}`
  -> `{graph, pose_png_sha256, outputs, loras, warnings}`; `POST /api/comfy/scenes/pose-image
  {scene}` -> PNG; `POST /api/comfy/scene-runs {id, server_id, name?, scene}` -> 202
  `ComfyRunDetail`. One-line connect: `POST /api/comfy/connect {command, name?,
  confirm_fingerprint?, style_lora?}` -> `{status: needs_confirmation|provisioning, server,
  fingerprint, auto_trusted, job}`.
- Scene draft (schema 23): `GET /api/comfy/scene-draft` -> `ComfySceneDraftView {scene|null,
  actions, revision, updated_at}` (`revision 0`/`scene null` = none yet); `PUT
  /api/comfy/scene-draft {scene, actions?, base_revision}` -> the saved view with
  `revision + 1`. A stale `base_revision` is `409 comfy_scene_draft_conflict` whose
  `ApiError` body adds `current` (the server view). Over 2 MiB canonical JSON is `413
  comfy_scene_draft_too_large`.
- Single-figure Anima 3D VRM pose control (2026-12-15): `POST /api/comfy/pose-renders`
  (raw PNG/JPEG/WebP body ≤16 MiB, normalised onto black RGB PNG, owner-scoped private
  disk store `<state>/comfy-pose-renders/<user_id>/`, deduped by SHA-256, pruned >200) ->
  `201 ComfyPoseRender`; `GET /api/comfy/pose-renders/{id}/image` -> PNG;
  `GET|POST|PUT|DELETE /api/comfy/pose3d-presets` (read-only built-ins from
  `builtin_poses3d.json`, owner-saved presets under `<state>/comfy-pose3d-presets/<user_id>.json`).
  `ComfyScene.pose3d` wires `AnimaLLLiteApply_sdscripts` (`anima_3dpose_outline_7000.safetensors` /
  `anima_3dpose_6200.safetensors`) before first-pass `KSampler` only (not upscale pass),
  freezing the render into the run's `.pose.png` with SHA-256 verification. Reopened external-upload 3D pose scenes carry `pose3d.source_run_id` and fall back to the owner's frozen `.pose.png` (also previewable via `GET /api/comfy/runs/{run_id}/pose-image`) when the temporary `render_id` was pruned. Character presets accept optional `pose3d_body`, stored privately in `<state>/comfy-character-bodies/<sha256(user_id)>.json` (`0700`/`0600`, preserved when omitted from `PUT`, removed on delete).
- All API models carry a `Comfy` prefix. A plain `RunCreate` collided with the
  style-experiment schema and silently renamed it in OpenAPI.

## Contracts

- Transport goes through `RemoteConnector`/`RemoteSession` (`ssh.py`). Production
  uses asyncssh with `config=None`, `agent_path=None`, publickey only and the
  pinned host key as the sole trusted key. ComfyUI stays bound to remote
  `127.0.0.1`; HTTP uses a loopback-only local forward per session.
- Host keys are trust-on-first-use with explicit confirmation: scanning uses
  `get_server_host_key` (no authentication); trust requires the scanned
  fingerprint; a mismatch is `409 ssh_host_key_mismatch` until rescan + trust.
  Changing host/port clears the pin. A change of address, pin, SSH user, key,
  install directory or ComfyUI port clears the probe. Only accept a returning
  probe for the same complete SSH target, including the ComfyUI port.
- Remote commands are argv lists joined with `shlex.join`; scripts are static
  strings in `scripts.py` fed to `bash -s --` with values as positional args.
  Host, user, install dir, node names, refs, model names and URLs are validated
  (https only, no credentials, plain file names, no `..`).
- Provisioning is idempotent: probe -> base (git clone, venv with system site
  packages, torch only if CUDA torch is missing, requirements keyed by hash) ->
  nodes -> models (curl resume into `.part`, verify size/SHA-256, atomic rename,
  `.<file>.sha256` marker) -> start (setsid, pid file) -> verify `/system_stats`.
  One running job per server (partial unique index). Restart marks running
  jobs `interrupted`; stop cancels the SSH channel. Logs are bounded (1500 lines,
  128 KiB) and flushed about once a second.
- Provisioning and missing-file sync before rendering share a per-SHA lock and
  `LORA_CHECK` (0 cached, 10 transfer needed). On an unmanaged host with a mirror,
  the GPU runs `rclone copyto <remote:path>/<sha256>.safetensors <file>.drive.part`
  with its own credentials. Default copy deadline: 1800 seconds; SSH: 1920 seconds.
  A successful copy goes through `LORA_FINALIZE ... drive` (size and SHA-256,
  atomic rename, digest marker). No mirror, failed fetch or rejected copy uses
  SFTP to `<file>.part` and the same checks. Never include raw rclone diagnostics
  in the job log. The managed Colab reader below has no such fallback.
- Host keys: scans and connections prefer ED25519 (then ECDSA, RSA) so the
  fingerprint matches what `ssh`/`ssh-keyscan` show; connections negotiate only
  the pinned key's algorithm.
- Base venv: when `python3 -m venv` lacks ensurepip (common rental images), build
  `--without-pip` and reuse the system pip. Default pip index is the host's
  own config (Tsinghua measured ~35x slower than the host's Aliyun mirror).
- Templates accept only ComfyUI API format; UI format (`nodes` + `links`) is
  `422 comfy_workflow_ui_format`. Revisions are immutable; renaming alone does
  not create one. Bindings target literal inputs only.
- Runs freeze workflow, bindings and coerced values. One worker per server,
  runs oldest first, one item in flight. `prompt_id` and `client_id` are stored
  before `POST /prompt`; recovery looks the id up in `/history` and `/queue` and
  never resubmits (unknown -> `outcome_unknown`). Item failures continue.
  SSH/HTTP loss pauses the server lane with 15 s -> 2 min backoff and surfaces
  `server_error`; a stopping run settles even while offline. Requirements
  (`/object_info/{class}` combo lists) are checked before the first item.
- Images are validated (PNG/JPEG/WebP, <= 64 MiB, <= 16384 px), stored under
  `<state>/comfy-images/<run_id>/` with 0700/0600 and atomic rename, keep the
  3 GiB free-disk reserve and are inserted idempotently by
  `(run_id, ordinal, image_index)`. SQLite stores metadata only.
- Servers cannot be deleted while provisioning or with unfinished runs;
  deletion keeps runs (`server_id` set NULL) and images. Template deletion keeps
  runs, which own their frozen copy.

## Scene builder (schema 23, 2026-11-20)

- `comfy/scene.py` is pure: `ComfyScene` (version 1) -> `compile_scene(scene, presets, seed)`
  -> graph + pose PNG + `outputs` roles. Golden tests (`test_comfy_scene.py`) compare the
  graph canonically (links by upstream signature, reachable from SaveImage) with the
  verified duo T4 / duo regional / trio T4 jobs in `tests/fixtures/comfy_scene/` (minus the
  figure text-encoder nodes, see below). Keep
  that parity when changing node layout; node ids are fixed (figure i: 1000+i LoRA,
  1100+i prompt, 1200+i mask, 1300..1500+i regional copies; first-pass save `81`).
- T4 repaint character LoRA (2026-11-26): `repaint.character_lora_scale` in [0, 1], API
  default `0` = style-only repaint (old scenes/runs/fixtures unchanged). When > 0 in `t4`
  mode, each LoRA figure adds `LoraLoader` `1601+i` (model **and** clip, strength = figure
  strength x scale) after the repaint style LoRA `60`; repaint texts `61/62` use its clip,
  repaint samplers its model, and `61` is prefixed with those figures' triggers (the graph
  tested on GPU 11-24/25; ~0.35 kept details such as forehead marks). Several LoRA figures
  add a warning (whole-image LoRAs may mix features). `regional`/`off` ignore it. The web
  editor defaults new drafts and drafts without the field to 0.35; run summaries read the
  frozen value (missing = 0).
- Character LoRAs are always `LoraLoaderModelOnly` on the model side (also for one figure).
  Figures without a LoRA get no trigger. Preset and extra negatives always apply (weight 1.0).
- Figure-scoped character text encoder (2026-12-08; GPU test 12-07: trigger-only captions +
  model-only loading lost identity/hair colour). Each LoRA figure i (0-based) also loads its
  LoRA clip-only: `LoraLoader` `{1001+i}c` (strength_model 0, strength_clip = figure strength,
  model `[4,0]`) on the style clip (`11`/`4`), plus `CLIPNegPip` `{1001+i}n` in skeleton
  scenes. That clip encodes **only that figure's own positive prompts**: regional prompt
  `1101+i` (one figure: the merged prompt `6`), regional repaint `1401+i` on `{1301+i}c`/`n`
  (repaint clip `60`/`4`, full figure strength — `regional_lora_scale` scales the model half
  only; one figure: `111`), base scenes `1101{s}` / `{2100+10i+1}{s}` in both passes, face
  detailer `{3000+10i+2}`. Scene prompts, negatives, other figures, hand detailer and the
  whole-image T4 repaint (`61/62`; its `1601+i` already loads model+clip when
  `character_lora_scale > 0`) keep the shared clip. Scenes without character LoRAs are
  unchanged; golden tests compare after `strip_te` removes these nodes.
- Conflict negatives (`ComfyScene.conflict_negatives`, `"auto"` default / `"off"`;
  `comfy/feature_conflicts.py`): with 2+ figures each figure negates the other figures'
  preset positive tags that conflict with its own tags (figure prompt + preset positive),
  in all three paths (skeleton, NovelAI base, full-auto) and in the face detailer.
  Tier 1 exclusive slots (hair colour, eye colour, hair length, skin): 1.3 when the
  figure states a different value, 1.0 when it states none; colour groups (white/silver/
  grey, blonde/yellow/amber, aqua/light blue, ...) never negate each other; hair length
  only 2+ steps apart. Tier 2 parts (horns, animal/pointy ears, tail, wings, halo, mark,
  mole, scar, glasses, fang, freckles) and hairstyles: 1.0; a missing part also negates
  the generic part tag (`dragon horns` → + `horns`); both having the part → only the
  other's specific tag. Tier 3 (clothes, misc): 0.8. Never: count/group, quality, style
  and LoRA triggers, body/age words, tags the author weighted negative. At most 24
  (`CONFLICT_LIMIT`) per figure, cut tier 3 first. Preset/extra negatives stay as written
  (1.0) and are not repeated by the conflicts; character presets are meant to carry no
  hand-written negatives (the conflicts replace them). Figures without a
  preset contribute nothing but still receive. Rendering: NegPiP regions `(tag:-w)`;
  plain negatives (base/full-auto regions, face detailer) `tag` at 1.0 else `(tag:w)`.
  Legacy: scene JSON without `conflict_negatives` and with `cross_negatives: false` maps
  to `"off"` (frozen runs replay unchanged); `true`/missing → `"auto"`; the web
  normaliser applies the same rule. The compile preview returns `figure_negatives`
  (per figure, as rendered) for the 「自动负面词」 block in each figure card.
  Position hints (`<hair> girl on left|in middle|on right`) come from region centres and
  go at `{positions}` in the base prompt, else after its leading count/group tags. `<hair>`
  is the first whole `<colour> hair` tag (preset positive, then figure prompt) with emphasis,
  weights and underscores removed (`(white_hair:1.2)`, `((x))`, `[x]` → `white hair`);
  weights ≤ 0 are skipped and `hair flower` / `(dark blue hair flower:1.1)` never match.
- Pose PNG: COCO-18 limb table/colours of the reference scripts, joints normalized to
  the canvas, hidden joints `null` (their limbs skipped), half line width
  `max(4, round(line_width * h))` with default `1/64`. Built-in poses
  (`comfy/builtin_poses.json`) render pixel-identically to the reference scripts.
- Scene runs reuse `comfy_runs`: compiled graph in `workflow_json`, synthetic seed
  binding on KSampler `3`, `source_kind='scene'`, frozen `scene_json`, `compiled_json`
  (output roles, pose name, preset snapshots), `pose_png_sha256`; template columns hold
  `''`/`0` and the API returns `template_id/revision = null`. The pose PNG is kept as
  `comfy-images/<run>/.pose.png` and uploaded (`/upload/image`, `<sha256>.png`,
  overwrite) once per SSH session **before** the first claim, so an upload failure never
  creates an `outcome_unknown` item. Images carry `role` `final|first_pass`.
- Character presets: Heilong/Bailong/Miya are inserted once per owner on first list or
  create (`comfy_character_seeds` marker); LoRAs are referenced by library file name.
- Scene draft: one row per owner in `comfy_scene_drafts(user_id PK, scene_json,
  actions_json, revision, updated_at)`. `scene` is validated by the same `ComfyScene` model as
  runs (stored canonically, so text is trimmed); `actions` are the editor's per-figure pose
  action texts (index-aligned, at most one per figure, <= 2000 chars, no control characters)
  which `ComfyScene` forbids. A stored draft that no longer validates reads as `scene: null`
  with its revision kept. Optimistic concurrency only; no history, no deletion route.
- Connect: strict shlex parser (`ssh`, `-p N|-pN`, ignored `-i/-o` values, one
  `user@host`); the command is never executed. Upsert by (owner, host, port, user) with
  the oldest imported key; a scanned host key equal to one this owner already trusts for
  another server is trusted automatically, otherwise `needs_confirmation` until the same
  fingerprint is sent back. Probe `/root/comfyui-nai` first and pin it as install dir when
  ComfyUI is there. Provisioning uses the `custom-image` profile (NoobAI v1.1, openpose
  and Canny ControlNet, `ultralytics/bbox/face_yolov8m.pt` + `hand_yolov8s.pt`, `upscale_models/4x-AnimeSharp.safetensors`, ComfyUI-ppm, Impact Pack + Subpack) plus
  library LoRAs named by presets + style LoRA
  (missing library entries are logged and skipped). `NODE` treats an existing non-empty
  node directory as installed (installs publish by atomic rename).

- Web (`SceneBuilder.tsx`, `SceneCanvas.tsx`, `ScenePresets.tsx`, `scene-store.ts`,
  `scene-geometry.ts`): "场景" is the default ComfyUI tab. The scene-builder server
  is remembered in `localStorage['comfy-scene-server']` (id only, `comfy-server-memory.ts`;
  operator request 2026-11-29): reopening picks it while it is still `ready`, else the most
  recently updated ready server, and prefills the connect box with that server's
  `ssh [-p N] user@host` (a typed, unsaved command is never overwritten). `scene-geometry.ts` mirrors
  `LIMBS`/`COLORS`/`REGION_*`/line width and `auto_region` (Python `round` semantics);
  `src/test-fixtures/scene-parity.json` is generated from the Python functions (built-in
  poses + seeded random joints) and must be regenerated if those rules change. The draft
  keeps browser-only `id`/`action` per figure; `toScene()` strips them (the API forbids
  extra fields). Undo/redo snapshots the whole draft (drag = one step, typing coalesces
  per field). The draft lives on the server (operator request 2026-11-20, so another
  device continues it): loaded when the ComfyUI page opens on / switches to the scene tab
  (a newer server revision replaces an unchanged local draft, undoably), saved ~1 s after
  edits and immediately on `pagehide`/hidden visibility/closing the page (`fetch keepalive`,
  bodies < 60 KB; a keepalive 401 never ends the session). One save is in flight at a time;
  edits during it are saved afterwards. A 409 shows a banner: "load server version"
  (undoable) or "overwrite" (resend with the server revision). The toolbar shows
  加载中/待保存/保存中/已保存/保存失败(重试)/冲突. Logout/session end clears the in-memory
  draft and history; nothing is kept in browser storage. One-time migration: a legacy
  `localStorage` `nai.comfy.scene-draft.v1` is uploaded with `base_revision 0` when the
  server has no draft (a 4xx rejection opens it locally, unsaved) and the key is removed
  once the server has a draft. Web tests:
  `npm test` (`node --test`, type stripping; tested modules import with `.ts` extensions).

## NovelAI-base scenes (2026-11-28)

- `ComfyScene.base = {generation_id, image_index 0..7, denoise 0.05..1 (0.55), upscale 1..2
  (1.5; 1 = no second pass), upscale_denoise (0.5), upscale_model}` repaints a stored owner image instead
  of drawing from a skeleton. `RunService(base_reader=...)` reads it via
  `manager.cache.image`; the run re-encodes it RGB without metadata, requires its size to
  equal `canvas.w/h` (`comfy_scene_base_size` 422; missing → `comfy_scene_base_unavailable`
  404), stores `.base.png` in the run's image dir and uploads it as `base-<sha256>.png`
  before the first claim (`comfy_base_upload_failed`). Compile/preview use the same sha.
- `compile_base_scene`: LoadImage "20" → VAEEncode "21"; one figure = plain KSampler "3";
  several = Impact `RegionalSampler` "3" (base pipe 2000/2001, figure b=2100+10i:
  pipe b+3, provider b+4, LatentToMaskBB b+5, RegionalPrompt b+6, Combine 2200,
  `base_only_steps` 2). Region = figure box, else equal vertical strips by figure order.
  Character LoRA per figure (1001+i, model-only); prompts are plain text (trigger, style
  trigger, quality, figure prompt, scene prompt) and conflict negatives go into each
  region's negative text, not NegPiP. Ancestral sampler names are reduced to the plain
  sampler with a warning (ancestral + RegionalSampler = colour noise). Upscale > 1 adds
  ImageScaleBy "82" + VAEEncode "83" and a second regional pass "88" (suffix `u` on its
  nodes), reseeded like repaint passes. Verified on the AutoDL 4090 host 2026-11-28.
- Web: 「送去 ComfyUI 角色重绘」 in the generation viewers calls
  `ComfyStore.repaintFrom(job, index)` → `SceneStore.useBase` (loads presets, applied after
  the server draft loads). `repaint-base.ts` `repaintSource`: scene prompt =
  `positive_prompt`, figure prompts = character prompts (comments compiled when
  `prompt_comments`), both via `novelaiToSd` (`w::tag::`, `{}`/`[]` → `(tag:w)`, negative
  weights dropped); `matchPresets` assigns each preset once by share of its feature tags
  (≥ 0.5, or its trigger present). `withBase`: canvas = image size, figures sorted by x,
  regions = `midpointRegions` (split halfway between neighbouring centres, no overlap),
  joints cleared, conflict negatives kept as set, face detail switched on the first time.
- Uploaded bases (2026-12-04): `ComfySceneBase` has exactly one source, `generation_id`
  (+ `image_index`) or `upload_id` (`comfy_base_uploads`); both or neither → 422. Old JSON
  (generation_id only) is unchanged. `comfy/base_uploads.py`: `POST /api/comfy/base-uploads`
  (raw `image/png|jpeg|webp` body, ≤ 20 MiB streamed; 415/413/422
  `comfy_base_upload_invalid|_aspect`, 409 `comfy_base_upload_limit` at 1000, 503
  `result_storage_unavailable`) → `{id, width, height, source_width, source_height,
  byte_size, created_at}`; `GET` list (newest 100), `GET {id}/image` (PNG) and
  `{id}/thumbnail` (WebP), `DELETE {id}`; all owner-scoped (other owners → 404).
  Normalisation once at upload: EXIF transpose, transparency on white, aspect ≤ 4:1, source
  edge ≤ 8192, scaled (LANCZOS cover + centre crop) to about 1024² pixels with sides that
  are multiples of 8 in 256..4096; pictures already at 0.85–1.15 MP with sides multiple of
  8 (NovelAI sizes) stay pixel-identical; fresh RGB PNG without metadata. Same picture →
  same row (UNIQUE user_id + sha256 of the stored PNG). Files `<state>/comfy-base-uploads/
  <id>/base.png` + `.base.png.thumb.webp` via `ComfyImageStore` (0700/0600, atomic, disk
  reserve); schema 26 holds metadata only. `RunService(uploads=...)` reads the upload for
  `_base_image`; a run copies it to `.base.png`, so deleting an upload never touches
  started runs, but new runs on it get `comfy_scene_base_unavailable`. Uploads are operator
  content: never view or decode them; tests use synthetic pictures. Web: 「上传图片重绘」
  in the 底图 step (file picker + 最近上传 grid, pick / delete); `SceneStore.uploadBase` →
  `useUploadedBase` = `withBase(draft, {upload_id}, w, h)` keeping the current figures
  (count ≥ 1, equal strips), clearing `novelai`; `baseImagePath(base, thumbnail)` serves
  both sources (builder thumbnail, canvas background).
- Figure regions of NovelAI-base scenes are always the manual boxes / brush masks as sent.
  The `regions` = `faces` split (face detection over SSH before the run, `face_regions`)
  was removed on 2026-12-02 (operator request: always manual regions); `ComfySceneBase` /
  `ComfySceneNovelAi` drop a legacy `regions` key on validation so older saved scenes and
  drafts still load.
- Brush regions (2026-11-30): `ComfySceneFigure.mask` = run lengths ("unpainted,painted,…",
  row-major) over the `MASK_CELL` = 8 px grid (`mask_grid` = ceil(w/8) × ceil(h/8)); a size
  mismatch is `comfy_scene_mask_size` 422. Base scenes with ≥ 2 figures and any mask use
  `brush_masks`: painted figures own their cells (first figure wins an overlap), box
  figures own their box minus all painted cells; one image-sized L PNG per figure,
  `mask-<sha256>.png`, loaded by `LoadImageMask` 2300+i (channel red) for both regional
  passes; face-detail pairing uses each mask's bounding box. Masks are stored as
  `.<name>` in the run dir, listed in `compiled_json.mask_images` and uploaded with the
  base. Skeleton scenes ignore masks with a warning; full-auto chains drop them. Web:
  `mask-paint.ts` (encode/decode/stroke/overlay), `SceneStore.brushMode/brushSize/
  paintStroke` (painting clears others' cells), brush tools in the NovelAI 底图 panel.
  Verified on the 4090 with an irregular mask and a 1.5× pass.
- Run lanes: when SSH works but ComfyUI answers `comfy_unreachable` (e.g. rental restarted),
  `RunService._auto_start` runs `scripts.START` (install dir, comfy port) at most every
  180 s per server; the lane keeps its normal backoff. Person segmentation (`person_yolov8m-seg`) was rejected: 0/12 correct
  person counts on two-girl NovelAI bases vs 12/12 faces (2026-11-29).
- `ComfyScene.face_detail = {enabled (False), denoise 0.05..1 (0.4), steps (20), threshold
  0.05..0.95 (0.4)}`, both scene kinds, after the final VAEDecode "8":
  UltralyticsDetectorProvider "300" (`bbox/face_yolov8m.pt`, Impact Subpack) →
  BboxDetectorSEGS "301" on the decoded image. Faces are paired with figures by region
  overlap (2026-12-02; was left-to-right rank, which shifted a LoRA onto the wrong face on
  any extra/missing detection — operator saw eye colour / forehead mark bleed): figure i
  (b = 3000+10i) builds its canvas-size region mask (brush: LoadImageMask 2300+i; box:
  SolidMask "{b}r1" added onto the shared empty SolidMask "306" by MaskComposite "{b}r2"),
  scales it to the detected image via GetImageSize "305" (MaskToImage r3 → ImageScale r4 →
  ImageToMask r5; the masks must match the SEGS shape exactly or Impact drops every face),
  inverts it (r6), MaskToSEGS combined (r7), `ImpactSEGSIntersectionFilter` r8 removes
  faces with more than `FACE_OUTSIDE_MAX` 0.5 of their area outside, then
  `ImpactSEGSOrderedFilter` b+1 keeps the largest; texts b+2/+3, `DetailerForEach` b+4
  chained image to image. Faces in no region are left alone (single figure: no filter,
  every face). Model = the figure's own
  character LoRA (base scenes reuse 1001+i; skeleton scenes add model-only 3000+10i+5 on
  the style model, no NegPiP/coupling); text = `figure_detail_texts` (trigger, style
  trigger, quality, figure prompt, scene prompt / negative + conflict negatives). Seeds
  `face_seed(seed, i) = repaint_seed(seed, 10 + i)` (figure index), re-derived by `reseed_repaint`.
  Requirement checks read `model_name` choices for `NAMED_MODEL_LOADERS`
  (UpscaleModelLoader, UltralyticsDetectorProvider). Verified on the 4090 2026-11-28/29.
- `ComfyScene.hand_detail = {enabled (False), denoise 0.05..1 (0.4), steps (20), threshold
  0.05..0.95 (0.3)}` (2026-12-01), both scene kinds, after the face detailers:
  UltralyticsDetectorProvider "302" (`bbox/hand_yolov8s.pt`, Bingsu/adetailer @53cc19de,
  22 507 643 B, sha256 70b54006…; `profiles.HAND_YOLO` in `CUSTOM_IMAGE`) → BboxDetectorSEGS
  "303" → one `DetailerForEach` "3504" over every hand (texts 3502/3503) with the style model
  (base scenes: model after style LoRA; skeleton: [STYLE|CKPT, 0]), no character LoRA and no
  figure pairing; text = style trigger, quality, `HAND_PROMPT` (no scene prompt, so crops do
  not grow extra people) / scene negative. Seed `hand_seed(seed) = repaint_seed(seed, 30)`, re-derived by `reseed_repaint`.
  Face and hand share `_detect` / `_detailer` (face node ids and inputs unchanged). Per-figure
  hand pairing (region crops) is the fallback if the GPU check shows the plain pass is not
  enough. Web: 「手部细化」 section (`data-step="repaint"`), normalised off by default.
- Structure lock (2026-12-01): `ComfyScene.structure = {enabled (True), model
  (`noob_sdxl_controlnet_canny.fp16.safetensors`, Eugeoter/noob-sdxl-controlnet-canny @3c1b6e45,
  2 502 139 104 B, sha256 e37bcdb2…; in `profiles.CUSTOM_IMAGE` as `NOOB_CANNY`), strength 0..2
  (0.25), end 0..1 (0.6; start always 0), low/high 0.01..0.99 (0.4/0.8, high >= low)}`.
  Only `compile_base_scene` (base and full-auto repaint runs) uses it; skeleton scenes ignore
  it. Enabled adds ControlNetLoader "150" + core `Canny` "151" on LoadImage "20", and a
  `ControlNetApplyAdvanced` (vae = checkpoint VAE) around every repaint conditioning pair,
  both passes (suffix "" / "u"): single figure "1102{s}" between texts 1101/1151 and the
  KSampler; regional base pipe "2002{s}" before "2000{s}", figure i "{2100+10i+7}{s}" before
  "{2100+10i+3}{s}". The upscale pass reuses the base-size Canny image (ControlNet resizes the
  hint to the latent). Face/hand detailers are not locked. Disabled = the graph without
  these nodes (insertion order unchanged). Old scene JSON without `structure` gets the
  default, so re-running an old frozen base run adds the lock. A missing model surfaces as
  `comfy_requirements_missing` via the `control_net_name` folder check. Web: 「结构锁定」 section (`data-step="base"`) when `base || novelai`;
  `normalizeDraft` defaults it on and keeps high >= low; editing one threshold pushes the
  other along.
- Defaults from the 12-01 GPU A/B on the operator's manual tasks (operator picked "21": no
  wrong limbs, sharper lines): base/novelai `denoise` 0.65 → 0.55, `upscale_denoise` 0.4 →
  0.5, structure strength 0.45 → 0.25 (end 0.6), AI upscale on. Softness came from the
  first pass + interpolated upscale, not the style LoRA.
- AI upscale (2026-12-01): `base.upscale_model` / `novelai.upscale_model` (plain file name;
  "" = interpolate with `repaint.upscale_method`; default `4x-AnimeSharp.safetensors`,
  Kim2091/AnimeSharp @7696d95c, 33 467 822 B, sha256 7fc60054…, CC BY-NC-SA 4.0 — the site
  is non-commercial; `profiles.ANIME_SHARP` in `CUSTOM_IMAGE`). With upscale > 1 the base
  graph adds UpscaleModelLoader "84" → ImageUpscaleWithModel "85" on the first-pass decode
  "80", and ImageScaleBy "82" scales by `upscale / 4`. The full-auto chain copies it into each
  repaint run's base. Old scene JSON without it gets the default (AI upscale on). Missing
  model → `comfy_requirements_missing` via the `upscale_models` folder check. Web: 「AI 放大」
  checkbox under the upscale factor in both base sections.

## Full-auto NovelAI base scenes (2026-11-29)

- `ComfyScene.novelai {model V5/V4.5 full|curated, style_prompt, negative_prompt, steps,
  cfg_scale, sampler, quality, sample_count 1..4, denoise, upscale, upscale_denoise,
  upscale_model, regions}`; with `novelai` set and no `base`, `POST /api/comfy/scene-runs` answers 422
  `comfy_scene_auto_required`; such scenes go to `POST /api/comfy/scene-autos {id,
  server_id, name, scene}` (202, idempotent by id) / `GET /api/comfy/scene-autos`.
- `comfy/auto_base.py` `novelai_request`: canvas must be multiples of 64 ≤ 2048
  (`comfy_scene_auto_size`), 1..6 figures, character prompt = figure prompt or preset
  positive via `sd_to_novelai` (`(tag:w)` → `w::tag::`, preset triggers dropped,
  `comfy_scene_auto_prompt` when empty) at the figure region / auto-region centre clamped
  to 0.1..0.9 (single figure 0.5); scene prompt = base prompt. Submitted with
  `GenerationManager.submit` (`novelai_paused` 503 when the lane is paused, `queue_full`
  429). A task polls `store.get` / `is_inflight`; each image i becomes a scene run
  `uuid5(chain id, i)` named `<name> #i` with `base` from the settings, joints cleared and
  regions = `centre_strips` (split between figure centres), then face re-split as usual.
- Chains are in memory (`generating|repainting|completed|failed`, kept 6 h after the end,
  20 unfinished per owner); a restart interrupts the NovelAI job as well. The web polls
  every 3 s while a chain works and adds created runs via `GET /api/comfy/runs/{id}`.

## Refining a gallery image (2026-11-29, no schema change)

- `ComfySceneBase` has exactly one source: `generation_id` (+ `image_index`, NovelAI),
  `upload_id` (owner-uploaded base) or `comfy_image_id` (an owner's ComfyUI gallery image;
  another owner's id reads as 404 `comfy_scene_base_unavailable`). `source_run_id` is
  informational only (web "查看上一版"). The base is copied into the run like a NovelAI base
  (`.base.png`), so a refine run survives deleting its source. Canvas must equal the image size.
- `base.inpaint` (default false): only figures with `repaint` (default true) are sampled;
  each needs an explicit `region` (`comfy_scene_inpaint_region`, none ticked =
  `comfy_scene_inpaint_figures`). `repaint=false` is ignored without inpaint. Conflict
  negatives still use every figure; brush masks are ignored in inpaint mode (box masks only).
- Graph tail (core nodes only): when `hand_detail.enabled`, hand detail runs on the decoded
  repaint before the composite so hands outside ticked boxes never change. Empty `SolidMask`
  4000 at canvas size; per ticked figure rank i, `SolidMask` box 4010+10i -> `FeatherMask`
  +1 (`base.feather` × shorter side, capped at half the box, no feather on canvas-border
  edges) -> `MaskComposite add` +2 at the box offset -> `ImageCompositeMasked` +3 pasting
  onto the base (scaled by `ImageScaleBy` 4001 when `upscale` > 1; the mask is resized to
  the source). With face detail each ticked figure re-draws every face (3000+10i+4,
  unfiltered SEGS, with that figure's LoRA model + text encoder) before its paste, so only
  faces inside its own box change.
- Web: gallery viewer 「精修」 (scene runs with a frozen scene) opens that scene through
  `withComfyBase` (canvas = image size, figures keep presets/prompts/LoRA strengths, clear
  brush masks and get explicit boxes, inpaint on, denoise 0.45, upscale 1). Optional base
  fields (`inpaint`, `feather`) and `repaint: false` stay absent from drafts unless set.
- Structure lock passes (2026-12-04): `ComfySceneStructure.passes` (`"both"` default /
  `"upscale"`): `"upscale"` leaves the first repaint pass free and locks only the upscale
  pass (`u`) to Canny edges of the upscaled first-pass result (warns and skips if `upscale == 1`).

## Style presets (schema 25, 2026-11-29)

- `comfy/style_presets.py`, routes `GET /api/comfy/style-presets[?target=]`, `POST` (201),
  `PUT|DELETE /api/comfy/style-presets/{id}`; errors `style_preset_name_taken` 409,
  `style_preset_limit` 409 (500 per owner), `style_preset_not_found` 404. Body
  `{name ≤80, target, model (file/model id), settings}`; `settings.kind` must equal target:
  `novelai {style_prompt, negative_prompt ≤3000, steps 1..50, cfg_scale 0..20, sampler,
  quality}`, `comfy {lora, strength, trigger, quality, negative, steps, cfg, sampler,
  scheduler}`.
- Web `StylePresetBar` shows only presets of the current model (NovelAI page: `draft.model`;
  scene page: `sampler.checkpoint`); applying on a NovelAI-base scene strips `_ancestral`.
- Character import (web only): `CharacterPresetImport.tsx` fills a NovelAI character's
  「角色」 section from a ComfyUI character preset via `novelaiFeatures` (drops the LoRA
  trigger, `(tag:w)` → `w::tag::`); the text is editable and can be saved back to the preset.

## LoRA training (schema 24, 2026-11-27)

- Routes: `GET|POST /api/comfy/trainings` (POST 202), `GET /api/comfy/trainings/{id}`,
  `POST .../stop`, `POST .../import {file_name}`, `POST .../retention/retry`
  (see [verified retention](./lora-training-contract.md)). Create body: `{server_id, kind
  character|style, trigger ^[A-Za-z0-9][A-Za-z0-9_]{1,39}$, output_name (no suffix),
  display_name ≤80, stop_comfyui=true, params{epochs, network_dim/alpha, unet_lr,
  text_encoder_lr, batch_size, resolution%64, save_every, repeats, seed}, items[1..5000]
  {generation_id, image_index, caption}}`.
- The browser builds captions with the zip-export rules (`trainingItems` in
  `dataset-export.ts`) and posts references only. The API owner-checks every
  generation, skips discarded/purged images, applies `mirrored_images`, re-encodes
  RGB PNG without metadata (`clean_png`), forces the trigger as the first caption tag
  (`keep_tokens 1`), and writes `NNNNN.png/.txt` into a private
  `<state>/training-staging/<id>/dataset.tar` that is deleted after upload (and on
  startup). Captions/images are never stored in SQLite.
- One active training per server (`preparing|uploading|training|importing`); output
  names must be free in the LoRA library (final and `-NNNNNN` epoch files) and among
  non-failed trainings. `stop_comfyui` refuses while comfy runs are active, then stops
  ComfyUI via the provisioning stop script; restart is the operator's choice.
- Remote scripts (`scripts.TRAIN_*`): PREPARE finds sd-scripts (`~/sd-scripts`,
  `/root/sd-scripts`, `<install>/sd-scripts`), a Python with torch+accelerate, the
  NoobAI checkpoint under `<install>/ComfyUI/models/checkpoints`, and creates
  `<autodl-tmp|hy-tmp|$HOME>/nai-train/<id>` (exit 20 trainer, 21 checkpoint). LAUNCH
  unpacks into `img/<repeats>_data`, writes `run.sh` (v1 character recipe flags) and
  starts it with `setsid nohup` (PID = process-group leader; `exit_code` file at the
  end). STATUS prints only `state, exit_code, steps=N/M, loss, epoch, file=<size>
  <name>`; trainer logs never leave the host. STOP kills the process group.
- The monitor polls every 30 s with a fresh SSH session; transport errors are
  retried, not fatal. Restart: local stages become `failed/interrupted`, `training`
  rows are re-monitored. Exit 0 + final file → `importing`: SFTP download into
  staging, `LoraLibrary.import_file` + labels (display name, kind, note with date,
  trigger, image count); character kind creates a preset (name = display name with
  ` (n)` on conflict, trigger, strength 1.0). Epoch files are imported on request with
  display name `<name> 第N轮`.
- Uploaded training sets (schema 27, 2026-12-04; `comfy/training_sets.py`): `POST
  /api/comfy/training-sets/upload?name=` (raw `application/zip|x-zip-compressed|
  octet-stream`, streamed to `<state>/comfy-training-sets/<id>/upload.zip` in 8 MiB
  writes; > 4 GiB → 413 `comfy_training_set_too_large` while streaming or from
  Content-Length; disk reserve → 503; abort/failure removes the directory, no row) → 202
  view `processing`; `GET` list / one, `PATCH {name}`, `DELETE` (409 while processing);
  ≤ 100 sets per owner. A worker thread (one conversion at a time) converts the zip
  without extracting by name: ≤ 20 000 entries, ≤ 8 GiB uncompressed, ratio ≤ 200 for
  members > 1 MiB, encrypted → error; ignores directories, `__MACOSX`, dot-paths, other
  extensions and captions without a picture (`ignored_count`); pairs pictures
  (png/jpg/jpeg/webp) with the same-stem `.txt` (case-insensitive, any folder); errors
  `caption_missing|caption_empty|caption_invalid (non-UTF-8, > 4000)|duplicate_name|
  image_invalid|empty|too_many (> 5000)|zip_invalid|zip_bomb|encrypted`
  (`comfy_training_set_*`, up to 20 file names in `error_detail`). Captions: UTF-8 (BOM
  ok), lines joined with ", ". Pictures: EXIF upright, transparency on white, RGB PNG
  without metadata, longest side > 4096 → 4096. Output `data/NNNNN.png|txt` in sorted
  path order + `manifest.json` (sizes, sha256), published by rename; the zip is deleted.
  Startup sweep: `processing` → failed `interrupted`, orphan dirs / temp data removed.
- Training from a set: create body takes exactly one of `items` and `training_set_id`
  (422 otherwise); the set must be owned and `ready` (404 / 409
  `comfy_training_set_not_ready`). `_pack` reads the pairs, verifies the manifest
  (changed file → `comfy_training_source_not_found`) and writes the same tar with the
  trigger rule; no discard/mirror handling. `comfy_trainings.training_set_id` (no FK)
  is returned in the view. Uploaded sets are operator training-set content: the web
  shows only names, counts, sizes, status and offending file names; assistants never
  open them; tests use synthetic zips.
- nginx: only `location = /novelai/api/comfy/training-sets/upload` gets
  `client_max_body_size 4g`, `proxy_request_buffering off` and 300/600 s timeouts
  (`deploy/nginx-novelai.conf.example`); the rest of the API keeps the site limit.
- Web: 「LoRA 训练」 tab card 「上传的训练集」 (name + zip picker, XHR upload progress /
  cancel via `xhrUpload`, list with status, 训练 / 改名 / 删除, polling while
  processing); 「训练」 opens `TrainingLauncher` with `source {kind: 'upload'}` (trigger
  typed there); dataset exports use `source {kind: 'dataset'}`.

## Multi-character workflows (verified 2026-11-16 on RTX 4090, ComfyUI-ppm 4826dfd)

- Works: `AttentionCouplePPM` with `LatentToMaskBB` regions (global 0.6, left/right
  0.4, 10% overlap); character LoRAs loaded model-wide (0.7) and their text-encoder
  parts per region via `CreateHookLora(strength_model=0)` + `SetClipHooks`.
- Fails: area conditioning with hook LoRAs that patch the model
  (`strength_model > 0`) -> `mat1 and mat2 must have the same dtype (Half vs
  BFloat16)` in KSampler. Do not ship that variant.
- GitHub custom nodes install from codeload tarballs pinned to a commit.

## Anima v1.0 Pipeline & ComfyUI Studio UI (Schema 32, 2026-12-11)

- Schema 32 (`0032_comfy_anima.sql`):
  - `comfy_character_presets` adds `anima_lora_name TEXT`, `anima_strength REAL NOT NULL DEFAULT 1.0`,
    `anima_negative_lora TEXT`, and `anima_negative_strength REAL NOT NULL DEFAULT -1.0`.
    Each character preset maintains ONE shared appearance prompt (`positive` / `negative` / `trigger`),
    dual LoRA slots (Anima primary + SDXL legacy), and an optional per-character Anima negative
    style-strip LoRA (e.g. GPT vs Gemini style LoRA at `-1.0`).
  - `comfy_trainings` adds `arch TEXT NOT NULL DEFAULT 'sdxl'` (`"sdxl" | "anima"`).
- LoRA library arch & slicer (`comfy/loras.py`, `comfy/lora_slice.py`, `comfy/routes.py`, `admin.py`):
  - Sidecar metadata adds `arch: "sdxl" | "anima" | "other"` (legacy sidecars default to `"sdxl"`;
    `comfy-import-lora` supports `--arch` and auto-infers `"anima"` when `"anima"` appears in the
    filename; `PATCH /api/comfy/loras/{sha256}` accepts `arch`).
  - Zero-dependency pure-Python safetensors slicer supports BF16/F16/F32 tensors via 65536-entry LUTs
    (`combobody`: drop blocks ≥ 18 and scale blocks 0–17 `cross_attn` `lora_up` × 0.3; `nostyleleak`:
    scale all `cross_attn` `lora_up` × 0.2). Available both via CLI (`novelai-admin comfy-slice-lora
    <src> --recipe {combobody,nostyleleak} [--output ...] [--import-to-library]`) and via Web API
    `POST /api/comfy/loras/{sha256}/slice {recipe, output_name?}` -> `201 ComfyLoraView` (rejects
    non-Anima / already-taken output names with `422 comfy_lora_slice_unsupported` / `409
    comfy_lora_name_taken`, imports with `arch="anima"` and recipe note).
  - Browser direct streaming upload: `POST /api/comfy/loras/upload?name=*.safetensors&arch=&kind=&display_name=&note=`
    (`application/octet-stream`, up to 2 GiB, validated safetensors header -> `201 ComfyLoraView`;
    Nginx template adds dedicated streaming location `/novelai/api/comfy/loras/upload`).
- Profiles, one-click connect & pre-flight checks (`comfy/profiles.py`, `comfy/connect.py`,
  `comfy/templates.py`, `comfy/runs.py`, `comfy/routes.py`):
  - `MODEL_FOLDERS` includes `"model_patches"`; `LOADER_MODEL_INPUTS` maps
    `("ModelPatchLoader", "name") -> "model_patches"`, `("UpscaleModelLoader", "model_name") ->
    "upscale_models"`, and `("UltralyticsDetectorProvider", "model_name") -> "ultralytics"` for
    pre-flight requirement checking.
  - `POST /api/comfy/servers/{server_id}/check-scene {scene}` compiles the scene and runs
    `check_requirements()` over SSH against the server's `/object_info/*`, returning missing nodes
    and missing models before a run is submitted.
  - Built-in presets prepend `anima-colab` (`huggingface.co`) and `anima-mirror` (`hf-mirror.com`),
    provisioning `anima-base-v1.0.safetensors`, `qwen_3_06b_base.safetensors`,
    `qwen_image_vae.safetensors`, `anima-lllite-any-test-like-v2.safetensors`,
    `anima-lllite-inpainting-v2.safetensors`, `4x-AnimeSharp.safetensors`, `face_yolov8m.pt`,
    `hand_yolov8s.pt`, and custom nodes `ComfyUI-Impact-Pack`, `ComfyUI-Impact-Subpack`,
    `ComfyUI-Anima-LLLite` (**zero `ComfyUI-ppm` dependency** for all Anima workflows).
  - `POST /api/comfy/connect` accepts `profile: "sdxl" | "anima" | "anima-mirror"` (API default
    `"sdxl"` for compatibility; web defaults to `"anima"`) plus optional `negative_lora` and
    `extra_loras`, uploading `anima_lora_names` (including bound `anima_negative_lora`), sibling
    full/`_combobody`/`_nostyleleak` variants present in the local library, `style_lora`,
    `negative_lora`, and `extra_loras` for Anima profiles except the Colab bridge below.
  - For `profile="anima"` and the pinned target `root@127.0.0.1:2302`, both first connection
    and reconnect use `ANIMA_IMAGE` without library LoRAs. Retain preset seeding, SSH trust,
    nodes, base models, start and verification. Scene checks and the run worker call
    `_check_with_loras` to fetch only missing workflow LoRAs before rechecking requirements.
    Do not infer this policy from a GPU model or port alone. Other hosts, users, ports,
    `anima-mirror`, SDXL and explicitly saved profiles retain their existing selection rules.
    `NAI_SKIP_LORA_PREFETCH=1` affects bridge setup only; the website plan is independent.
    Exercise `POST /api/comfy/connect` with populated synthetic presets and variants in
    `test_comfy_connect.py`, not just an empty `anima-colab` saved-profile provision.
- Anima scene compiler (`comfy/scene.py`, `comfy/style_presets.py`, `comfy/auto_base.py`):
  - Dispatch: `is_anima_checkpoint(scene.sampler.checkpoint)` (`checkpoint.lower().startswith("anima")`).
    SDXL (`NoobAI-XL-v1.1.safetensors`) remains fully supported for legacy scenes and frozen replay.
  - `ComfySceneStyle` & `ComfyStyleSettings` add optional `negative_lora` / `negative_strength`;
    `ComfySceneBase` & `ComfySceneNovelAi` add `repaint_mode: "regional" | "seq_inpaint"` (default
    `"regional"`); `ComfySceneStructure` adds optional `upscale_strength` / `upscale_end`.
  - `ComfySceneFigure` adds optional per-figure overrides `lora_name` (switch between full and
    `_combobody` / `_nostyleleak` sliced variants per figure), `negative_lora` (`null` = inherit
    preset -> scene, `""` = explicitly disabled, filename = override), and `negative_strength`,
    allowing mixed GPT/Gemini/sliced characters in the same multi-person scene.
  - Base repaints (`compile_anima_base_scene`):
    - Box region masks use pure ComfyUI core (`SolidMask` + `MaskComposite`), never `LatentToMaskBB`.
    - `regional` (default, Phase 2 Col 4): `UNETLoader` + `CLIPLoader(qwen_image)` + `VAELoader` +
      style LoRA (+ optional `negative_lora`) + inverted `Canny(0.17, 0.45)` -> `ImageInvert` ->
      `ModelPatchLoader(any-v2)` -> `AnimaLLLiteApply` (Pass 1 `0.28 @ 0–0.45`; Pass 2 1.5×
      `4x-AnimeSharp` `0.45 @ 0–0.65`) + `RegionalSampler(euler/simple, denoise 0.50 / 0.35)` +
      region-matched `DetailerForEach(er_sde/simple, denoise 0.42)`.
    - `seq_inpaint` or `base.inpaint=True` (Phase 2 Col 5): sequential per-figure masked inpaint
      via `anima-lllite-inpainting-v2`, `SetLatentNoiseMask`, feathered masks, `ImageCompositeMasked`,
      and `reseed_repaint()` across `SEQ_INPAINT_SAMPLER_BASE + 10*i`.
    - When `base.inpaint=True`, both `face_detail(..., force_region_filter=True)` and `hand_detail()`
      execute **before** the final `ImageCompositeMasked` onto the untouched base image (and when
      `upscale > 1`, soft masks are resized via `GetImageSize` + `MaskToImage` + `ImageScale` +
      `ImageToMask` to match `INPAINT_BASE_SCALE`), keeping pixels outside repainted regions identical.
    - Supports `keep_first_pass=True` when `upscale > 1` (emits `FIRST_SAVE` with role `"first_pass"`).
  - No-base scenes (`compile_anima_scene`): single/0-figure `KSampler(er_sde/simple, 32 steps,
    CFG 4.5)` + optional 1.5× AnimeSharp upscale + detailers; multi-figure without a base raises
    422 `comfy_scene_anima_base_required`.
- Anima v1.0 LoRA training (`comfy/scripts.py`, `comfy/training.py`, `TrainingLauncher.tsx`):
  - `POST /api/comfy/trainings` accepts `arch: "sdxl" | "anima"` (API default `"sdxl"`; web explicitly
    sends `"anima"` with `epochs 12, save_every 2, repeats 3, batch 4, res 1024, dim 32, alpha 16,
    unet_lr 1e-4, text_encoder_lr 0`).
  - The optional SDXL quality prefix is for ZIP export only; `TrainingLauncher` passes an empty
    prefix to `trainingItems` for Anima dataset launches.
  - `TRAIN_ANIMA_PREPARE` / `TRAIN_ANIMA_LAUNCH` run `anima_train_network.py` (`networks.lora_anima`,
    `--network_train_unet_only`, `AdamW8bit`, `cosine`, `lr_warmup_steps 50`,
    `--timestep_sampling sigmoid`, `--discrete_flow_shift 1.0`, `--vae_chunk_size 64`,
    `--vae_disable_cache`, `bf16`, gradient checkpointing, latent/TE disk caching).
  - Imported weights keep `arch=row["arch"]`. For completed Anima character trainings, `_create_preset()`
    binds `anima_lora_name` + `anima_strength=1.0` **in-place** onto an existing character preset
    matching `trigger` (case-insensitive) to preserve the single shared feature-tag dictionary, or
    creates a new preset with `lora_name=None, anima_lora_name=...` if none exists.
- Web studio UI (`scene-geometry.ts`, `scene-store.ts`, `comfy-store.ts`, `ComfyWorkspace.tsx`,
  `SceneBuilder.tsx`, `ScenePresets.tsx`, `SceneCanvas.tsx`, `TrainingLauncher.tsx`, `TasksPage.tsx`):
  - New scenes, GPU initialization, training and new character bindings use Anima. Offer the
    `anima-colab` and `anima-mirror` presets; the Colab bridge stays pinned to Anima. Keep saved
    profiles, library metadata, historical badges and the hidden SDXL character slots intact.
    `normalizeDraft()` infers architecture from checkpoint. Legacy gallery previews must not
    autosave over the current draft. Block check/run until explicit undoable conversion; reset
    incompatible LoRA overrides and retain prompts, people and base-image selections.
  - No pose controls or pose-preset fetch on entry. Direct and single-person automatic modes
    have no position canvas. For 2–6 NovelAI figures show move-only positions centered on
    `figure.region ?? autoRegion(figure.joints) ?? equalStrip`, clamped to 0.1–0.9 on both axes
    and rounded to 3 decimals as in `auto_base.novelai_request`. Store deliberate moves in
    `region`; selection alone must not dirty a draft or clear redo. Image repaint instead uses
    an explicit rectangle or equal strip (no joint fallback), brush masks and local inpainting.
  - `SceneStore.clearBase()` removes image-specific boxes, masks and inpaint flags, not people.
    `useDirectMode` leaves automatic generation and, only for multi-figure Anima, asks before
    keeping the selected figure (first if none). Cancel must not mutate the draft; undo restores
    the previous composition. No-base drafts must load and submit with `mask: null` and without
    per-figure `repaint`, including drafts saved by older clients. Preserve scene-level `repaint`
    for direct upscaling and keep multi-figure SDXL skeletons intact.
  - `ScenePromptField` reuses `PromptEditor` with a scene dialect. Adjust a safe tag by exactly
    0.1 without reformatting siblings or enabling line comments. `(sky:1.1)` is the shared
    Comfy syntax; `sd_to_novelai()` translates it for automatic bases. Only NovelAI's dedicated
    style/negative fields use `1.1::sky::` directly. Neutral 1.0 unwraps, ambiguous expressions
    stay manual, and exceeding the field length leaves the original intact. Appearance and action
    share the 20,000-character joined limit including the separator; action is at most 2,000. Explicit lookup
    calls `WorkspaceApi.search(query, signal)` with just a query, never the prompt; append only
    `candidate.tag` to the originating field. Cancel stale requests on query change or unmount.
    Regression checks: duplicate spans, both dialects, untouched main workspace formatting,
    legacy preview/undo, saved position centers and base-mask cleanup with synthetic fixtures.

## Colab acquisition from the GPU popover (2026-12-13)

- **Scope:** `comfy/colab.py`, `comfy/colab_host.py`, the ComfyUI GPU popover
  and `deploy/novelai-colab-nai2.path`. One website API worker controls one
  paid session. Do not give the API sudo or access to arbitrary unit names.
- **Signatures:** authenticated `GET /api/comfy/colab`, same-origin
  `POST /api/comfy/colab/start {gpu: "A100" | "H100"}` (202), and
  `POST /api/comfy/colab/cancel` return `ColabStatus {state, gpu, attempt,
  retry_at, reason, billing, request_id}`. The timestamp is UTC or null; attempts are 0..12.
  No user names, commands, credentials, endpoint IDs or CLI output in responses.
- **Contracts:** `NAI_COMFY_COLAB_OWNER_ID` is one canonical workspace user
  UUID. Missing or different owner: paid operations are forbidden with no
  host I/O. The separate external handoff below grants no paid control.
  A paid start needs explicit confirmation in the UI. Retry only the chosen GPU
  after a transient failure and a confirmed empty session list, 300 s apart.
  Check for an external grabber, the fixed path trigger, sessions, bridge and
  port before acquisition. Closing a page stops observation only. API restart
  does not replay acquisition. See `deploy/README.md` for the operator setup.
- **Errors:** 401 unauthenticated, 403 origin/owner, 422 invalid GPU or extra
  fields, 409 concurrent acquisition. Unknown session state, occupied port,
  conflicting session or wrong GPU blocks further requests. A timeout is not
  evidence that allocation failed. A bridge failure may still incur charges.
- **Cases:** idle opens on A100; H100 is explicit, never a fallback. Once the
  CLI confirms `nai2`, signal only the existing bridge and verify actual hardware
  by pinned SSH on `127.0.0.1:2302`. An in-flight cancellation still reconciles
  the result but must not request a bridge. Verify the native mount before
  offering the explicit `anima` connect. SSH readiness is not ComfyUI readiness.
- **Tests:** synthetic `test_comfy_colab*.py` and `comfy-colab.test.ts` cover
  authorization, contradictory state, CLI redaction, retry limits, stale polling,
  cancellation races and hardware verification. Keep the OpenAPI snapshot in sync.
- **Wrong vs correct:** never assume that cancelling or a network error undoes a
  submitted assignment. Reconcile the session before retrying, preserve an existing
  rental, and leave explicit release to the operator.

## Managed native Drive drawing (2026-12-13)

- **Trigger:** Always reserve local port `2302`. Reject local aliases, other
  usernames and disabled owners instead of using the unmanaged transport.
  Reject new website trainings here with `colab_training_unavailable`, even
  without a ComfyUI stop request. Existing monitoring is independent. Apply
  `ColabService.guard` to `root@127.0.0.1:2302` before SSH, including manual connect,
  probe, direct provision, preflight and queued work. Active website training
  or an external controller without a verified handoff blocks drawing. Bind the owner,
  keyed assignment identity, bridge invocation and provisioning job in memory.
  A replacement of the same model is a new runtime. Only a current successful
  job and fresh `/system_stats` health can report `ready`.
- **Signatures:** Same-origin owner POSTs under `/api/comfy/colab/drive`:
  `/mount` (202 status), `/consent` (200 `{url}`), `/confirm` (202 status).
  The latter two take only `{request_id: <32 lowercase hex>}`. Expose this ID
  only during `authorizing` for consent. A handoff request ID is separate and
  cannot authorize Drive. No-store status never includes a consent URL.
  Expired, stale or replayed requests return 409. Do not store consent data
  in logs, CLI history, analytics, browser state or request paths.
- **Host:** Require the reviewed [SSH-only artifacts and exact consent policy](../../../deploy/colab/README.md).
  Never guess the Google callback. Use a bounded isolated no-history child,
  a five-minute in-memory owner challenge, no opener or referrer, and explicit
  owner confirmation before resuming the child. Recheck `mountpoint` plus the
  expected usable mirror directory, even on exit zero. If propagation succeeded
  but the mount is absent, retry once on that same runtime. A mount retry
  cannot dispatch acquisition. A valid mount skips the challenge.
- **Reader:** Managed startup omits library and profile LoRAs. Keep base model
  downloads. Resolve missing graph-selected filenames to library metadata only.
  Under the per-digest lock, recheck cache, copy only
  `/content/drive/MyDrive/nai-colab/loras/<sha256>.safetensors` via
  `LORA_FETCH_NATIVE`, recheck readiness and publish with `LORA_FINALIZE`.
  Require size and digest before atomic rename; isolate and retire only the
  current attempt's partial. Recheck ComfyUI requirements. Never run GPU rclone
  or fall through to SFTP, including on timeout, mount loss or invalid bytes.
- **Tests:** `test_comfy_connect.py`, `test_comfy_provision_native.py`,
  `test_comfy_colab*.py`, `test_comfy_retention.py` and `comfy-colab.test.ts`
  cover cold/warm, same-hash contention, stale publication, replacement,
  confirmation expiry, interrupted copy, synthetic publish/read and no render
  after a failed check. Live Google behavior is not exercised by these tests.

## Explicit handoff of an existing external bridge (2026-12-13)

- **Scope:** Allow the previous website operator to reconnect after training
  without restarting `novelai-grab-nai2.service`. Do not infer training
  completion from a listening socket, service liveness or an idle GPU.
- **Signatures:** `GET /api/comfy/colab` can return `reuse_available` and an
  opaque one-use `request_id` (32 lowercase hex, five minutes). Same-origin
  `POST /api/comfy/colab/reuse {request_id, confirm_training_finished: true}`
  returns `ColabStatus` (200). No host, key, account or GPU selection in the body.
- **Contracts:** Only a unique previous website owner of the exact 2302 root
  target with `comfy_port=8188`, non-null successful probe and trusted host
  key, no pending key and a matching local Ed25519 pin qualifies. A configured
  paid owner must also match. Observation checks local eligibility and the
  external service instance, never GPU or assignment before confirmation.
  Bind the offer to that instance and saved target. Confirmation attests that
  the external queue, trainer and final verification have finished. Check no
  conflicting service or website training, a stable single `nai2` assignment,
  a real login with the website connector and pinned saved key, matching GPU,
  empty compute PID list (or the verified idle process below) and existing
  native mirror. Keep the binding in memory.
  Recheck the assignment, invocation, owner, training and mount on guarded work.
  Recheck occupancy on connection, at job entry and immediately before the
  start script, not after ComfyUI starts using the GPU. A late status poll
  must not restore a stopped provisioning job.
- **Validation:** 401 unauthenticated; 403 wrong origin or unauthorized account;
  422 missing/false/nonboolean confirmation, malformed ID or extra fields;
  409 expired or replayed offer. During handoff `gpu_busy`, `website_login_failed`
  and `drive_unavailable` require explicit recovery, not automatic retries. Never
  return SSH output, keys, assignment details or service invocation IDs.
- **Cases:** Success gives `mounted`, not `ready`; explicitly connect Anima
  and verify current provisioning and health. Stop allows rechecking and
  reconnecting. A replacement, including the same GPU model, revokes access.
  Other remote hosts retain their normal connection profiles.
- **Tests:** `test_comfy_colab_reuse.py`, `test_comfy_colab_reuse_guards.py`,
  `test_comfy_colab_host.py` and `comfy-colab.test.ts` cover owner/Origin,
  replay, instance changes, stale probes, connector selection with fake keys,
  resumed compute before launch, missing mount, stopped
  initialization, no silent acquisition, key installation or SFTP fallback.
- **Wrong vs correct:** Do not enable the generic SSH path when the paid owner
  is unset. Only the confirmed, previously pinned website target may be reused;
  paid actions, mounting and training remain independently protected.

### Loss of readiness after successful external handoff

- **Trigger:** An inconclusive read can otherwise discard the drawing owner.
  The next claim then fails with `colab_forbidden` even for the original owner.
  Absence from `readyServers` does not prove the rental ended.
- **Guard contract:** Only a verified external runtime can pause for an
  inconclusive assignment read, Drive SSH timeout/exit 255 or unavailable
  ComfyUI health check. Return `blocked` with a billing warning and no offer;
  `guard(..., drawing=True)` raises retryable 409 `colab_not_ready`. Do not
  authorize work from the previous positive check. Keep a single monotonic
  60-second deadline, checked before and after revalidation. Never extend it
  for another failed probe. Recheck owner, pin, service instance, training,
  assignment, mount and health before returning to `ready`.
- **Hard loss:** An absent or changed assignment, changed service or target,
  conflicting training, definite mount loss or expired window revokes the
  handoff. Never follow a same-model replacement. No grace period during
  initial handoff or provisioning. Return to explicit confirmation when eligible.
- **Worker:** Cap the wait on the retryable guard error at five seconds so
  normal 15/30/60-second backoff cannot skip the end of the recovery window.
  Never resubmit an uncertain prompt or restart a failed batch. Normal terminal
  authorization failures remain terminal when there is no in-flight item.
  Reject a new handoff while drawing or another provision is unfinished, even
  if a replacement GPU reports no compute PIDs.
- **Resident process:** On explicit reuse only, require prior `succeeded` at
  `verify` for this owner/server, no other active provisioning or drawing,
  and a fresh `only_idle_comfy(install_dir)` plus health check. Verify the sole
  compute PID against the website PID file, interpreter, working directory,
  exact launch arguments and loopback listener before and after reading only
  `GET /prompt`'s integer `exec_info.queue_remaining == 0`. Reject unknowns.
  Reuse gives `mounted`; the next explicit Anima connection must verify this
  process again, including occupancy at job entry and exit. No install, model
  transfer, restart or remote log tail in this path.
- **Tests:** `test_comfy_colab_recheck_runs.py` checks two-item batches across
  lost polls, failed guards and replacement. The reuse guard, HTTP reuse and
  host suites cover deadline races, wrong owners, resumed work, failed verify,
  foreign PID/listener, malformed queue responses and a read-only reconnect.

## Colab bridge diagnostics (2026-12-12)

- **Scope:** host-only files under `/var/lib/novelai/colab-bridge/`, outside the
  website release. `novelai-colab-bridge@nai2.service` runs `bridge.sh nai2`;
  the website and observer use pinned SSH on `127.0.0.1:2302` only. Keep
  `NAI_SKIP_LORA_PREFETCH=1`. The observer must never allocate, prune or stop a session.
- **Signals:** `proxy.py` emits `[nai2-proxy]` with a UTC timestamp, direction,
  event and optional numeric close code or allowlisted error class. A close without
  a status code is `code=none`. Never log a reason string, frame, key, URL or exception.
  `nai2-monitor.py` emits `[nai2-health]` samples of memory, free disk, OOM counters,
  GPU utilization, VRAM and HTTP status only. Its separate assignment check uses
  `list_assignments()` directly, without CLI session synchronization.
- **Interpretation:** `present` means the local endpoint is in the service list;
  `empty` means no assignments were returned; `unmatched` means assignments exist
  but none match the local mapping. `query_error` is unknown, not an empty list.
  An early `ssh_exit=255` can precede sshd readiness. `http=000` is not an HTTP
  response. `-1` denotes an unavailable cgroup value or unlimited memory limit.
- **Cases and checks:** verify byte-preserving transport with synthetic frames,
  error redaction, clean teardown and correct close-code decoding. On an authorized
  rental, verify hardware first, provision `anima-colab` with zero library LoRAs,
  measure repeated loopback `8188/system_stats` status 200, then isolate a single
  verified native Drive hit, cache repeat and a blocked synthetic miss with no fallback.
- **Wrong vs correct:** neither `Broken pipe` nor local `pruned` identifies a
  termination cause. Compare the first transport event, last resource samples,
  independent assignment checks and explicit unassign events on the same clock.

## Validation & Error Matrix

| Condition | Result |
| --- | --- |
| No/unknown imported key | 422 `ssh_key_missing` |
| Host key not yet trusted | 409 `ssh_host_key_unpinned` |
| Host key changed | 409 `ssh_host_key_mismatch` |
| SSH refused / timeout | 502 `ssh_unreachable` / 504 `remote_timeout` (retryable) |
| Second provision on a server | 409 `comfy_provision_active` |
| Malformed mirror or `..` path segment | Reject configuration before serving |
| Missing library item during provisioning | `provision_lora_missing` |
| Unmanaged: no rclone/remote (11), failed fetch (12), bad digest (33), mirror timeout | Try isolated SFTP upload; other SSH errors propagate |
| Managed runtime unavailable / mount lost | 409 `colab_not_ready` / `colab_drive_unmounted` |
| Managed mirror absent / invalid size or digest | 409 `colab_lora_missing` / `colab_lora_invalid`; no prompt |
| Managed transfer timeout / other failure | 504 `colab_lora_timeout` / 502 `colab_lora_failed`; no fallback |
| UI-format workflow | 422 `comfy_workflow_ui_format` |
| Unknown/invalid run value | 422 `comfy_value_invalid` |
| Same run id, other definition | 409 `comfy_run_conflict` |
| 20 unfinished runs | 409 `comfy_run_queue_full` |
| Missing nodes/models | run `failed`, `comfy_requirements_missing` |
| `/prompt` 400 / execution error | item `comfy_prompt_rejected` / `comfy_execution_failed` |
| Storage below reserve | item `result_storage_unavailable`, no retry |
| Anima direct scene with a brush mask | 422 `comfy_scene_mask_without_base` |
| Anima multi-figure without base | 422 `comfy_scene_anima_base_required` |
| Anima 3D pose on SDXL / with 2D base / >1 figure | 422 `comfy_scene_pose3d_anima_only` / `comfy_scene_pose3d_no_base` / `comfy_scene_pose3d_single_only` |
| Anima 3D pose render missing or canvas mismatch | 404/422 `comfy_scene_pose3d_unavailable` / 422 `comfy_scene_pose3d_size` |
| Built-in 3D pose preset modify/delete | 409 `comfy_pose3d_builtin` |
| Slice non-Anima / incompatible LoRA | 422 `comfy_lora_slice_unsupported` / `comfy_lora_slice_failed` |
| Slice target filename already exists | 409 `comfy_lora_name_taken` |

## Good / Base / Bad Cases

For a mirror hit, verify no website upload. With no mirror, retain the original
upload path only on unmanaged hosts. A corrupt mirror item must never replace the destination or an
in-flight SFTP partial.

## Test and training bridge isolation (2026-12-15)

- **Independent lifecycle (default):** Separate tests/experiments manage their
  own GPU rental, session name, `2400`–`2410` bridge port, and release
  independently; never interfere with or stop another active test/training session.
- **Port reservation & bridge isolation:** `127.0.0.1:2302` is reserved
  exclusively for production online drawing (`nai2`). All non-production GPU
  tasks MUST reserve a free port in **`127.0.0.1:2400`–`2410`** (using
  `./scripts/gpu-test/port_lease.py`) and run a standalone SSH-only bridge
  wrapper under a private `novelai`-owned `0700` directory in `/var/tmp`
  (forwarding to remote `127.0.0.1:2223` with the pinned host key, no GPU-side
  rclone, no LoRA prefetch). Never bind `2302` during a test/training job, and
  never modify the SHA-256-pinned scripts in `/var/lib/novelai/colab-bridge/`.
  When releasing, run `colab.sh stop -s <session>` (**never `stop --all`**),
  confirm twice consecutively with `colab.sh sessions` plus `colab.sh usage`,
  and call `port_lease.py release --session <session>`. See
  [Testing, Privacy & GPU Experiment Guidelines](../guides/testing-and-experiment-guidelines.md)
  for the full 6-stage GPU and test gallery SOP.
- **Pre-grab release policy check:** Before grabbing/renting a GPU or running a
  GPU task, the assistant must explicitly ask the operator whether to release
  the GPU after completion or retain it. Never assume either behavior silently.
- **Session naming:** When `nai2` is already active for production drawing,
  use a distinct non-`nai2` session name on `2400`–`2410` so `2302` is untouched.
  When `nai2` is idle and the operator may hand the retained GPU off to online
  drawing after the task, allocate under session `nai2` while keeping the local
  bridge on `2400`–`2410` during execution.
- **Explicit handoff (`2400`–`2410` -> `2302`):** Switch the bridge to
  `127.0.0.1:2302` only after the operator explicitly requests online use,
  the prior task and artifact verification have completed, GPU compute is idle,
  and `2302` is unoccupied. Rebind only the local SSH forward (with website
  public keys exported via `export_keys.py` and pinned `host_ed25519`) without
  stopping or recreating the Colab runtime or losing `/content/drive`. Verify
  actual website-connector login with its own key on `127.0.0.1:2302` and report
  ComfyUI readiness separately.

## Tests Required

Offline only (`test_comfy_*.py`): fake connectors and an in-memory fake ComfyUI,
a loopback asyncssh server for the real connector, real bash scripts against PATH
shims (git/curl/python), synthetic Pillow images. Cover key privacy, host-key
pinning, quoting, owner/Origin isolation, provisioning order/failure/stop/
restart, script idempotency/resume/verification, template detection/revisions,
run rendering, recovery without resubmission, lost connections, stop, storage
refusal and backup. Never contact a real rented host in automated tests.
`test_comfy_provision.py` covers environment wiring, cache hits, mirror fetch,
missing configuration, timeouts, corruption, partial separation and redaction.
`scene-store.test.ts` checks the submitted scene after removing a painted base,
legacy drafts, confirmation, undo and deletion racing a replacement upload.

## Wrong vs Correct

- Wrong: synchronize the entire library before SSH provisioning. Correct: fetch
  only requested, missing hashes after the bridge is ready.
- Wrong: retry `POST /prompt` after a lost response. Correct: look up the stored
  `prompt_id`, otherwise `outcome_unknown`.
- Wrong: upload a 7 GB checkpoint from this host. Correct: the rented host
  downloads it (hf-mirror) and verifies SHA-256.
- Wrong: accept any host key or read the operator's `~/.ssh` from the service.
  Correct: imported key in private state plus explicitly trusted host key.
