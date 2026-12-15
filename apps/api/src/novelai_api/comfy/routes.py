"""Authenticated /api/comfy routes; construction performs no storage or network work."""


import asyncio
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Query, Request, Response

from ..thumbnails import ThumbnailBusy
from .auto_base import AutoBaseService, ComfySceneAutoCreate, ComfySceneAutoList, ComfySceneAutoView
from .base_uploads import MAX_UPLOAD_BYTES, BaseUploadStore, ComfyBaseUpload, ComfyBaseUploadList
from .colab import (
    ColabConsent,
    ColabDriveRequest,
    ColabReuseRequest,
    ColabService,
    ColabStart,
    ColabStatus,
)
from .connect import ComfyConnectRequest, ComfyConnectResult, ConnectService
from .drafts import (
    ComfySceneDraftSave,
    ComfySceneDraftView,
    SceneDraftStore,
)
from .keys import KeyStore
from .lora_slice import LoraSliceError
from .loras import (
    FILE_NAME as LORA_FILE_NAME,
)
from .loras import (
    MAX_WEB_LORA_BYTES,
    ComfyLoraLabels,
    ComfyLoraList,
    ComfyLoraSliceRequest,
    ComfyLoraView,
    LoraArch,
    LoraImportError,
    LoraKind,
    LoraLibrary,
    LoraStorageFull,
    LoraUploadTooLarge,
)
from .pose3d_presets import (
    ComfyPose3DPresetCreate,
    ComfyPose3DPresetList,
    ComfyPose3DPresetView,
    Pose3DPresetStore,
)
from .pose_renders import MAX_POSE_RENDER_BYTES, ComfyPoseRender, PoseRenderStore
from .presets import (
    CharacterPresetStore,
    ComfyCharacterPresetCreate,
    ComfyCharacterPresetList,
    ComfyCharacterPresetView,
    ComfyPosePresetCreate,
    ComfyPosePresetList,
    ComfyPosePresetView,
    PosePresetStore,
)
from .profiles import (
    PRESETS,
    ComfyPresetList,
    ComfyProfileCreate,
    ComfyProfileList,
    ComfyProfileView,
    ProfileStore,
)
from .provision import (
    ComfyLatestProvisionJob,
    ComfyProvisionJobView,
    ComfyProvisionRequest,
    ProvisionService,
)
from .runs import (
    ComfyRequirementCheck,
    ComfyRequirementResult,
    ComfyRunCreate,
    ComfyRunDetail,
    ComfyRunPage,
    ComfySceneCompileRequest,
    ComfySceneCompileResult,
    ComfySceneRunCreate,
    RunService,
)
from .scene import render_pose
from .servers import (
    ComfyFailure,
    ComfyHostKeyTrust,
    ComfyKeyList,
    ComfyServerCreate,
    ComfyServerList,
    ComfyServerUpdate,
    ComfyServerView,
    ServerService,
    key_views,
)
from .style_presets import StylePresetCreate, StylePresetList, StylePresetStore, StylePresetView
from .templates import (
    ComfyAnalyzeRequest,
    ComfyRevisionList,
    ComfyTemplateCreate,
    ComfyTemplateDetail,
    ComfyTemplateList,
    ComfyTemplateUpdate,
    ComfyWorkflowAnalysis,
    TemplateStore,
    analyze,
)
from .training import (
    ComfyTrainingCreate,
    ComfyTrainingImport,
    ComfyTrainingList,
    ComfyTrainingView,
    TrainingService,
)
from .training_sets import (
    MAX_ZIP_BYTES,
    ComfyTrainingSetList,
    ComfyTrainingSetRename,
    ComfyTrainingSetView,
    TrainingSetStore,
    check_name,
)


def register_comfy_routes(app, keys: KeyStore, servers: ServerService, profiles: ProfileStore,
                          provisioning: ProvisionService, templates: TemplateStore,
                          runs: RunService, loras: LoraLibrary, *, require_user, error_model,
                          thumbnails, characters: CharacterPresetStore, poses: PosePresetStore,
                          connect: ConnectService, drafts: SceneDraftStore, colab: ColabService,
                          training: TrainingService | None = None,
                          styles: StylePresetStore | None = None,
                          autos: AutoBaseService | None = None,
                          uploads: BaseUploadStore | None = None,
                          training_sets: TrainingSetStore | None = None,
                          pose_renders: PoseRenderStore | None = None,
                          poses3d: Pose3DPresetStore | None = None):
    store = servers.store
    read_errors = {code: {"model": error_model} for code in (401, 404, 422, 503)}
    write_errors = {code: {"model": error_model} for code in (401, 403, 404, 409, 422, 503)}
    remote_errors = {code: {"model": error_model}
                     for code in (401, 403, 404, 409, 422, 502, 503, 504)}

    @app.get("/api/comfy/colab", response_model=ColabStatus, responses=read_errors)
    async def comfy_colab_status(user: Annotated[object, Depends(require_user)]):
        return await colab.status(user.id)

    @app.post("/api/comfy/colab/reuse", response_model=ColabStatus, responses=write_errors)
    async def comfy_colab_reuse(payload: ColabReuseRequest,
                                user: Annotated[object, Depends(require_user)]):
        return await colab.reuse(user.id, payload.request_id)

    @app.post("/api/comfy/colab/start", status_code=202, response_model=ColabStatus,
              responses=write_errors)
    async def comfy_colab_start(payload: ColabStart,
                                user: Annotated[object, Depends(require_user)]):
        return await colab.start(user.id, payload.gpu)

    @app.post("/api/comfy/colab/cancel", response_model=ColabStatus, responses=write_errors)
    async def comfy_colab_cancel(user: Annotated[object, Depends(require_user)]):
        return colab.cancel(user.id)

    @app.post("/api/comfy/colab/drive/mount", status_code=202, response_model=ColabStatus,
              responses=write_errors)
    async def comfy_colab_mount(user: Annotated[object, Depends(require_user)]):
        return await colab.mount(user.id)

    @app.post("/api/comfy/colab/drive/consent", response_model=ColabConsent, responses=write_errors)
    async def comfy_colab_consent(payload: ColabDriveRequest, response: Response,
                                  user: Annotated[object, Depends(require_user)]):
        response.headers["Referrer-Policy"] = "no-referrer"
        return await colab.consent(user.id, payload.request_id)

    @app.post("/api/comfy/colab/drive/confirm", status_code=202, response_model=ColabStatus,
              responses=write_errors)
    async def comfy_colab_confirm(payload: ColabDriveRequest,
                                  user: Annotated[object, Depends(require_user)]):
        return await colab.confirm(user.id, payload.request_id)

    @app.get("/api/comfy/keys", response_model=ComfyKeyList,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_keys(_user: Annotated[object, Depends(require_user)]):
        return key_views(keys)

    @app.get("/api/comfy/servers", response_model=ComfyServerList,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_servers(user: Annotated[object, Depends(require_user)]):
        return ComfyServerList(items=store.list(user.id))

    @app.post("/api/comfy/servers", status_code=201, response_model=ComfyServerView,
              responses={c: {"model": error_model} for c in (401, 403, 409, 422, 503)})
    async def comfy_server_create(payload: ComfyServerCreate,
                                  user: Annotated[object, Depends(require_user)]):
        created = await asyncio.to_thread(store.create, user.id, payload)
        # Best effort: a scan failure leaves host_key_unknown for an explicit retry.
        try:
            return await servers.scan_host_key(user.id, created.id)
        except ComfyFailure:  # creation already committed; report the saved state
            return await asyncio.to_thread(store.get, user.id, created.id)

    @app.post("/api/comfy/connect", response_model=ComfyConnectResult,
              responses=remote_errors)
    async def comfy_connect(payload: ComfyConnectRequest,
                            user: Annotated[object, Depends(require_user)]):
        return await connect.connect(user.id, payload)

    @app.get("/api/comfy/servers/{server_id}", response_model=ComfyServerView,
             responses=read_errors)
    def comfy_server_get(server_id: UUID, user: Annotated[object, Depends(require_user)]):
        return store.get(user.id, str(server_id))

    @app.put("/api/comfy/servers/{server_id}", response_model=ComfyServerView,
             responses=write_errors)
    def comfy_server_update(server_id: UUID, payload: ComfyServerUpdate,
                            user: Annotated[object, Depends(require_user)]):
        return store.update(user.id, str(server_id), payload)

    @app.delete("/api/comfy/servers/{server_id}", status_code=204, responses=write_errors)
    def comfy_server_delete(server_id: UUID, user: Annotated[object, Depends(require_user)]):
        store.delete(user.id, str(server_id))
        return Response(status_code=204)

    @app.post("/api/comfy/servers/{server_id}/host-key/scan", response_model=ComfyServerView,
              responses=remote_errors)
    async def comfy_host_key_scan(server_id: UUID,
                                  user: Annotated[object, Depends(require_user)]):
        return await servers.scan_host_key(user.id, str(server_id))

    @app.post("/api/comfy/servers/{server_id}/host-key/trust", response_model=ComfyServerView,
              responses=write_errors)
    def comfy_host_key_trust(server_id: UUID, payload: ComfyHostKeyTrust,
                             user: Annotated[object, Depends(require_user)]):
        return store.trust_pending(user.id, str(server_id), payload.fingerprint)

    @app.post("/api/comfy/servers/{server_id}/probe", response_model=ComfyServerView,
              responses=remote_errors)
    async def comfy_server_probe(server_id: UUID,
                                 user: Annotated[object, Depends(require_user)]):
        return await servers.probe(user.id, str(server_id))

    @app.post("/api/comfy/servers/{server_id}/comfyui/stop", status_code=204,
              responses=remote_errors)
    async def comfy_server_stop_comfyui(server_id: UUID,
                                        user: Annotated[object, Depends(require_user)]):
        await provisioning.stop_comfyui(user.id, str(server_id))
        return Response(status_code=204)

    @app.post("/api/comfy/servers/{server_id}/provision", status_code=202,
              response_model=ComfyProvisionJobView, responses=remote_errors)
    async def comfy_server_provision(server_id: UUID, payload: ComfyProvisionRequest,
                                     user: Annotated[object, Depends(require_user)]):
        return await provisioning.create(user.id, str(server_id), payload)

    @app.get("/api/comfy/servers/{server_id}/provision-jobs/latest",
             response_model=ComfyLatestProvisionJob, responses=read_errors)
    def comfy_server_latest_provision(server_id: UUID,
                                      user: Annotated[object, Depends(require_user)]):
        return provisioning.latest(user.id, str(server_id))

    @app.get("/api/comfy/provision-jobs/{job_id}", response_model=ComfyProvisionJobView,
             responses=read_errors)
    def comfy_provision_get(job_id: UUID, user: Annotated[object, Depends(require_user)]):
        return provisioning.get(user.id, str(job_id))

    @app.post("/api/comfy/provision-jobs/{job_id}/stop", response_model=ComfyProvisionJobView,
              responses=write_errors)
    async def comfy_provision_stop(job_id: UUID,
                                   user: Annotated[object, Depends(require_user)]):
        return await provisioning.stop_job(user.id, str(job_id))

    @app.get("/api/comfy/loras", response_model=ComfyLoraList,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_loras(_user: Annotated[object, Depends(require_user)]):
        return ComfyLoraList(items=[ComfyLoraView(**vars(item)) for item in loras.list()])

    @app.patch("/api/comfy/loras/{sha256}", response_model=ComfyLoraView, responses=write_errors)
    def comfy_lora_label(sha256: str, body: ComfyLoraLabels,
                         _user: Annotated[object, Depends(require_user)]):
        item = loras.label(sha256, body)
        if item is None:
            raise ComfyFailure(404, "comfy_lora_not_found", "LoRA not found")
        return ComfyLoraView(**vars(item))

    @app.post("/api/comfy/loras/upload", status_code=201, response_model=ComfyLoraView,
              responses={c: {"model": error_model}
                         for c in (401, 403, 409, 413, 415, 422, 503)},
              openapi_extra={"requestBody": {"required": True, "content": {
                  "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
              }}})
    async def comfy_lora_upload(
        request: Request,
        _user: Annotated[object, Depends(require_user)],
        name: Annotated[str, Query(min_length=13, max_length=165)],
        arch: LoraArch | None = None,
        kind: LoraKind = "other",
        display_name: Annotated[str, Query(max_length=80)] = "",
        note: Annotated[str, Query(max_length=500)] = "",
    ):
        cleaned = name.strip()
        if not LORA_FILE_NAME.match(cleaned):
            raise ComfyFailure(422, "comfy_lora_name_invalid",
                               "Name must be a plain *.safetensors file name")
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type not in ("application/octet-stream", ""):
            raise ComfyFailure(415, "unsupported_media_type",
                               "Upload raw .safetensors bytes as application/octet-stream")
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_WEB_LORA_BYTES:
            raise ComfyFailure(413, "comfy_lora_too_large", "The LoRA file exceeds 2 GiB")
        try:
            item = await loras.receive_upload(
                request.stream(), cleaned, arch=arch, kind=kind,
                display_name=display_name, note=note,
            )
        except LoraUploadTooLarge as exception:
            raise ComfyFailure(413, "comfy_lora_too_large", str(exception)) from None
        except LoraStorageFull as exception:
            raise ComfyFailure(503, "result_storage_unavailable", str(exception),
                               retryable=True) from None
        except LoraImportError as exception:
            text = str(exception)
            if "already uses" in text:
                raise ComfyFailure(409, "comfy_lora_name_taken", text) from None
            raise ComfyFailure(422, "comfy_lora_invalid", text) from None
        return ComfyLoraView(**vars(item))

    @app.delete("/api/comfy/loras/{sha256}", status_code=204, responses=write_errors)
    def comfy_lora_delete(sha256: str, _user: Annotated[object, Depends(require_user)]):
        if not loras.remove(sha256):
            raise ComfyFailure(404, "comfy_lora_not_found", "LoRA not found")
        return Response(status_code=204)

    @app.post("/api/comfy/loras/{sha256}/slice", status_code=201, response_model=ComfyLoraView,
              responses=write_errors)
    async def comfy_lora_slice(sha256: str, body: ComfyLoraSliceRequest,
                               _user: Annotated[object, Depends(require_user)]):
        try:
            item = await asyncio.to_thread(loras.slice_lora, sha256, body.recipe, body.output_name)
        except LoraSliceError as exception:
            raise ComfyFailure(422, "comfy_lora_slice_unsupported", str(exception)) from None
        except LoraImportError as exception:
            text = str(exception)
            if "already uses" in text:
                raise ComfyFailure(409, "comfy_lora_name_taken", text) from None
            raise ComfyFailure(422, "comfy_lora_slice_failed", text) from None
        if item is None:
            raise ComfyFailure(404, "comfy_lora_not_found", "LoRA not found")
        return ComfyLoraView(**vars(item))

    if training_sets is not None:
        zip_types = ("application/zip", "application/x-zip-compressed",
                     "application/octet-stream")

        @app.post("/api/comfy/training-sets/upload", status_code=202,
                  response_model=ComfyTrainingSetView,
                  responses={c: {"model": error_model}
                             for c in (401, 403, 409, 413, 415, 422, 503)},
                  openapi_extra={"requestBody": {"required": True, "content": {
                      kind: {"schema": {"type": "string", "format": "binary"}}
                      for kind in zip_types}}})
        async def comfy_training_set_upload(
                request: Request, user: Annotated[object, Depends(require_user)],
                name: str = Query(min_length=1, max_length=80)):
            # Raw zip body streamed to disk; converted in a background thread afterwards.
            try:
                name = check_name(name)
            except ValueError:
                raise ComfyFailure(422, "comfy_training_set_name_invalid",
                                   "Name must be 1-80 characters") from None
            kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind not in zip_types:
                raise ComfyFailure(415, "unsupported_media_type", "Upload a zip file")
            length = request.headers.get("content-length", "")
            if length.isdigit() and int(length) > MAX_ZIP_BYTES:
                raise ComfyFailure(413, "comfy_training_set_too_large", "The zip exceeds 4 GiB")
            return await training_sets.receive(user.id, name, request.stream())

        @app.get("/api/comfy/training-sets", response_model=ComfyTrainingSetList,
                 responses={c: {"model": error_model} for c in (401, 422, 503)})
        def comfy_training_sets(user: Annotated[object, Depends(require_user)]):
            return ComfyTrainingSetList(items=training_sets.list(user.id))

        @app.get("/api/comfy/training-sets/{set_id}", response_model=ComfyTrainingSetView,
                 responses=read_errors)
        def comfy_training_set(set_id: UUID, user: Annotated[object, Depends(require_user)]):
            return training_sets.get(user.id, str(set_id))

        @app.patch("/api/comfy/training-sets/{set_id}", response_model=ComfyTrainingSetView,
                   responses=write_errors)
        def comfy_training_set_rename(set_id: UUID, body: ComfyTrainingSetRename,
                                      user: Annotated[object, Depends(require_user)]):
            return training_sets.rename(user.id, str(set_id), body.name)

        @app.delete("/api/comfy/training-sets/{set_id}", status_code=204,
                    responses=write_errors)
        def comfy_training_set_delete(set_id: UUID,
                                      user: Annotated[object, Depends(require_user)]):
            training_sets.delete(user.id, str(set_id))
            return Response(status_code=204)

    if training is not None:
        @app.get("/api/comfy/trainings", response_model=ComfyTrainingList,
                 responses={c: {"model": error_model} for c in (401, 422, 503)})
        def comfy_trainings(user: Annotated[object, Depends(require_user)]):
            return training.list(user.id)

        @app.post("/api/comfy/trainings", status_code=202, response_model=ComfyTrainingView,
                  responses=remote_errors)
        async def comfy_training_create(body: ComfyTrainingCreate,
                                        user: Annotated[object, Depends(require_user)]):
            return await training.create(user.id, body)

        @app.get("/api/comfy/trainings/{training_id}", response_model=ComfyTrainingView,
                 responses=read_errors)
        def comfy_training(training_id: UUID, user: Annotated[object, Depends(require_user)]):
            return training.get(user.id, str(training_id))

        @app.post("/api/comfy/trainings/{training_id}/stop", response_model=ComfyTrainingView,
                  responses=remote_errors)
        async def comfy_training_stop(training_id: UUID,
                                      user: Annotated[object, Depends(require_user)]):
            return await training.stop_training(user.id, str(training_id))

        @app.post("/api/comfy/trainings/{training_id}/retention/retry",
                  response_model=ComfyTrainingView, responses=remote_errors)
        async def comfy_training_retry_retention(training_id: UUID,
                                                 user: Annotated[object, Depends(require_user)]):
            return await training.retry_retention(user.id, str(training_id))

        @app.post("/api/comfy/trainings/{training_id}/import", response_model=ComfyTrainingView,
                  responses=remote_errors)
        async def comfy_training_import(training_id: UUID, body: ComfyTrainingImport,
                                        user: Annotated[object, Depends(require_user)]):
            return await training.import_artifact(user.id, str(training_id), body.file_name)

    @app.get("/api/comfy/profile-presets", response_model=ComfyPresetList,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_profile_presets(_user: Annotated[object, Depends(require_user)]):
        return ComfyPresetList(items=list(PRESETS))

    @app.get("/api/comfy/profiles", response_model=ComfyProfileList,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_profiles(user: Annotated[object, Depends(require_user)]):
        return ComfyProfileList(items=profiles.list(user.id))

    @app.post("/api/comfy/profiles", status_code=201, response_model=ComfyProfileView,
              responses={c: {"model": error_model} for c in (401, 403, 409, 422, 503)})
    def comfy_profile_create(payload: ComfyProfileCreate,
                             user: Annotated[object, Depends(require_user)]):
        return profiles.create(user.id, payload)

    @app.get("/api/comfy/profiles/{profile_id}", response_model=ComfyProfileView,
             responses=read_errors)
    def comfy_profile_get(profile_id: UUID, user: Annotated[object, Depends(require_user)]):
        return profiles.get(user.id, str(profile_id))

    @app.put("/api/comfy/profiles/{profile_id}", response_model=ComfyProfileView,
             responses=write_errors)
    def comfy_profile_update(profile_id: UUID, payload: ComfyProfileCreate,
                             user: Annotated[object, Depends(require_user)]):
        return profiles.update(user.id, str(profile_id), payload)

    @app.delete("/api/comfy/profiles/{profile_id}", status_code=204, responses=write_errors)
    def comfy_profile_delete(profile_id: UUID, user: Annotated[object, Depends(require_user)]):
        profiles.delete(user.id, str(profile_id))
        return Response(status_code=204)

    @app.get("/api/comfy/character-presets", response_model=ComfyCharacterPresetList,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_character_presets(user: Annotated[object, Depends(require_user)]):
        return ComfyCharacterPresetList(items=characters.list(user.id))

    @app.post("/api/comfy/character-presets", status_code=201,
              response_model=ComfyCharacterPresetView,
              responses={c: {"model": error_model} for c in (401, 403, 409, 422, 503)})
    def comfy_character_create(payload: ComfyCharacterPresetCreate,
                               user: Annotated[object, Depends(require_user)]):
        return characters.create(user.id, payload)

    @app.get("/api/comfy/character-presets/{preset_id}",
             response_model=ComfyCharacterPresetView, responses=read_errors)
    def comfy_character_get(preset_id: UUID, user: Annotated[object, Depends(require_user)]):
        return characters.get(user.id, str(preset_id))

    @app.put("/api/comfy/character-presets/{preset_id}",
             response_model=ComfyCharacterPresetView, responses=write_errors)
    def comfy_character_update(preset_id: UUID, payload: ComfyCharacterPresetCreate,
                               user: Annotated[object, Depends(require_user)]):
        return characters.update(user.id, str(preset_id), payload)

    @app.delete("/api/comfy/character-presets/{preset_id}", status_code=204,
                responses=write_errors)
    def comfy_character_delete(preset_id: UUID, user: Annotated[object, Depends(require_user)]):
        characters.delete(user.id, str(preset_id))
        return Response(status_code=204)

    if styles is not None:
        @app.get("/api/comfy/style-presets", response_model=StylePresetList,
                 responses={c: {"model": error_model} for c in (401, 422, 503)})
        def style_presets(user: Annotated[object, Depends(require_user)],
                          target: Literal["novelai", "comfy"] | None = None):
            return StylePresetList(items=styles.list(user.id, target))

        @app.post("/api/comfy/style-presets", status_code=201, response_model=StylePresetView,
                  responses={c: {"model": error_model} for c in (401, 403, 409, 422, 503)})
        def style_preset_create(payload: StylePresetCreate,
                                user: Annotated[object, Depends(require_user)]):
            return styles.create(user.id, payload)

        @app.put("/api/comfy/style-presets/{preset_id}", response_model=StylePresetView,
                 responses=write_errors)
        def style_preset_update(preset_id: UUID, payload: StylePresetCreate,
                                user: Annotated[object, Depends(require_user)]):
            return styles.update(user.id, str(preset_id), payload)

        @app.delete("/api/comfy/style-presets/{preset_id}", status_code=204, responses=write_errors)
        def style_preset_delete(preset_id: UUID, user: Annotated[object, Depends(require_user)]):
            styles.delete(user.id, str(preset_id))
            return Response(status_code=204)

    @app.get("/api/comfy/pose-presets", response_model=ComfyPosePresetList,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_pose_presets(user: Annotated[object, Depends(require_user)]):
        return ComfyPosePresetList(items=poses.list(user.id))

    @app.post("/api/comfy/pose-presets", status_code=201, response_model=ComfyPosePresetView,
              responses={c: {"model": error_model} for c in (401, 403, 409, 422, 503)})
    def comfy_pose_create(payload: ComfyPosePresetCreate,
                          user: Annotated[object, Depends(require_user)]):
        return poses.create(user.id, payload)

    @app.get("/api/comfy/pose-presets/{preset_id}", response_model=ComfyPosePresetView,
             responses=read_errors)
    def comfy_pose_get(preset_id: UUID, user: Annotated[object, Depends(require_user)]):
        return poses.get(user.id, str(preset_id))

    @app.put("/api/comfy/pose-presets/{preset_id}", response_model=ComfyPosePresetView,
             responses=write_errors)
    def comfy_pose_update(preset_id: UUID, payload: ComfyPosePresetCreate,
                          user: Annotated[object, Depends(require_user)]):
        return poses.update(user.id, str(preset_id), payload)

    @app.delete("/api/comfy/pose-presets/{preset_id}", status_code=204, responses=write_errors)
    def comfy_pose_delete(preset_id: UUID, user: Annotated[object, Depends(require_user)]):
        poses.delete(user.id, str(preset_id))
        return Response(status_code=204)

    if poses3d is not None:
        @app.get("/api/comfy/pose3d-presets", response_model=ComfyPose3DPresetList,
                 responses={c: {"model": error_model} for c in (401, 422, 503)})
        def comfy_pose3d_presets(user: Annotated[object, Depends(require_user)]):
            return ComfyPose3DPresetList(items=poses3d.list(user.id))

        @app.post("/api/comfy/pose3d-presets", status_code=201,
                  response_model=ComfyPose3DPresetView,
                  responses={c: {"model": error_model} for c in (401, 403, 409, 422, 503)})
        def comfy_pose3d_create(payload: ComfyPose3DPresetCreate,
                                user: Annotated[object, Depends(require_user)]):
            return poses3d.create(user.id, payload)

        @app.get("/api/comfy/pose3d-presets/{preset_id}", response_model=ComfyPose3DPresetView,
                 responses=read_errors)
        def comfy_pose3d_get(preset_id: UUID, user: Annotated[object, Depends(require_user)]):
            return poses3d.get(user.id, str(preset_id))

        @app.put("/api/comfy/pose3d-presets/{preset_id}", response_model=ComfyPose3DPresetView,
                 responses=write_errors)
        def comfy_pose3d_update(preset_id: UUID, payload: ComfyPose3DPresetCreate,
                                user: Annotated[object, Depends(require_user)]):
            return poses3d.update(user.id, str(preset_id), payload)

        @app.delete("/api/comfy/pose3d-presets/{preset_id}", status_code=204,
                    responses=write_errors)
        def comfy_pose3d_delete(preset_id: UUID, user: Annotated[object, Depends(require_user)]):
            poses3d.delete(user.id, str(preset_id))
            return Response(status_code=204)

    if pose_renders is not None:
        pose_render_types = ("image/png", "image/jpeg", "image/webp")

        @app.post("/api/comfy/pose-renders", status_code=201, response_model=ComfyPoseRender,
                  responses={c: {"model": error_model}
                             for c in (401, 403, 413, 415, 422, 503)},
                  openapi_extra={"requestBody": {"required": True, "content": {
                      kind: {"schema": {"type": "string", "format": "binary"}}
                      for kind in pose_render_types}}})
        async def comfy_pose_render_create(request: Request,
                                           user: Annotated[object, Depends(require_user)]):
            kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind not in pose_render_types:
                raise ComfyFailure(415, "unsupported_media_type",
                                   "Upload a PNG, JPEG or WebP 3D pose image")
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > MAX_POSE_RENDER_BYTES:
                    raise ComfyFailure(413, "comfy_pose_render_too_large",
                                       "The 3D pose image exceeds 16 MiB")
            return await asyncio.to_thread(pose_renders.add, user.id, bytes(body))

        @app.get("/api/comfy/pose-renders/{render_id}/image", response_class=Response,
                 responses={200: {"content": {"image/png": {}}}, **read_errors})
        def comfy_pose_render_image(render_id: UUID,
                                    user: Annotated[object, Depends(require_user)]):
            pose_renders.get(user.id, str(render_id))
            data = pose_renders.read(user.id, str(render_id))
            if data is None:
                raise ComfyFailure(404, "comfy_pose_render_not_found",
                                   "3D pose image not found")
            return Response(data, media_type="image/png",
                            headers={"X-Content-Type-Options": "nosniff",
                                     "Cache-Control": "no-store"})

    @app.get("/api/comfy/scene-draft", response_model=ComfySceneDraftView,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_scene_draft_get(user: Annotated[object, Depends(require_user)]):
        return drafts.get(user.id)

    @app.put("/api/comfy/scene-draft", response_model=ComfySceneDraftView,
             responses={409: {"model": error_model, "description":
                              "comfy_scene_draft_conflict: the body adds `current`, the "
                              "server ComfySceneDraftView"},
                        **{c: {"model": error_model} for c in (401, 403, 413, 422, 503)}})
    def comfy_scene_draft_put(payload: ComfySceneDraftSave,
                              user: Annotated[object, Depends(require_user)]):
        return drafts.save(user.id, payload)

    @app.post("/api/comfy/scenes/compile", response_model=ComfySceneCompileResult,
              responses={c: {"model": error_model} for c in (401, 403, 422, 503)})
    async def comfy_scene_compile(payload: ComfySceneCompileRequest,
                                  user: Annotated[object, Depends(require_user)]):
        return await runs.compile_preview(user.id, payload.scene)

    @app.post("/api/comfy/scenes/pose-image", response_class=Response,
              responses={200: {"content": {"image/png": {}}},
                         **{c: {"model": error_model} for c in (401, 403, 422, 503)}})
    async def comfy_scene_pose_image(payload: ComfySceneCompileRequest,
                                     _user: Annotated[object, Depends(require_user)]):
        scene = payload.scene
        data = await asyncio.to_thread(render_pose, scene.canvas,
                                       [figure.joints for figure in scene.figures])
        return Response(data, media_type="image/png",
                        headers={"X-Content-Type-Options": "nosniff",
                                 "Cache-Control": "no-store"})

    if uploads is not None:
        upload_types = ("image/png", "image/jpeg", "image/webp")

        @app.post("/api/comfy/base-uploads", status_code=201, response_model=ComfyBaseUpload,
                  responses={c: {"model": error_model}
                             for c in (401, 403, 409, 413, 415, 422, 503)},
                  openapi_extra={"requestBody": {"required": True, "content": {
                      kind: {"schema": {"type": "string", "format": "binary"}}
                      for kind in upload_types}}})
        async def comfy_base_upload_create(request: Request,
                                           user: Annotated[object, Depends(require_user)]):
            # Raw picture body, bounded while streaming; normalised off the event loop.
            kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind not in upload_types:
                raise ComfyFailure(415, "unsupported_media_type",
                                   "Upload a PNG, JPEG or WebP picture")
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > MAX_UPLOAD_BYTES:
                    raise ComfyFailure(413, "comfy_base_upload_too_large",
                                       "The picture exceeds 20 MiB")
            return await asyncio.to_thread(uploads.add, user.id, bytes(body))

        @app.get("/api/comfy/base-uploads", response_model=ComfyBaseUploadList,
                 responses={c: {"model": error_model} for c in (401, 422, 503)})
        def comfy_base_upload_list(user: Annotated[object, Depends(require_user)]):
            return ComfyBaseUploadList(items=uploads.list(user.id))

        @app.get("/api/comfy/base-uploads/{upload_id}/image", response_class=Response,
                 responses={200: {"content": {"image/png": {}}}, **read_errors})
        def comfy_base_upload_image(upload_id: UUID,
                                    user: Annotated[object, Depends(require_user)]):
            uploads.get(user.id, str(upload_id))
            data = uploads.read(user.id, str(upload_id))
            if data is None:
                raise ComfyFailure(404, "comfy_base_upload_not_found",
                                   "Uploaded picture not found")
            return Response(data, media_type="image/png",
                            headers={"X-Content-Type-Options": "nosniff",
                                     "Cache-Control": "no-store"})

        @app.get("/api/comfy/base-uploads/{upload_id}/thumbnail", response_class=Response,
                 responses={200: {"content": {"image/webp": {}}}, **read_errors})
        def comfy_base_upload_thumbnail(upload_id: UUID,
                                        user: Annotated[object, Depends(require_user)]):
            data = uploads.thumbnail(user.id, str(upload_id))
            if data is None:
                raise ComfyFailure(404, "comfy_base_upload_not_found",
                                   "Uploaded picture not found")
            return Response(data, media_type="image/webp",
                            headers={"X-Content-Type-Options": "nosniff",
                                     "Cache-Control": "no-store"})

        @app.delete("/api/comfy/base-uploads/{upload_id}", status_code=204,
                    responses=write_errors)
        def comfy_base_upload_delete(upload_id: UUID,
                                     user: Annotated[object, Depends(require_user)]):
            uploads.delete(user.id, str(upload_id))
            return Response(status_code=204)

    @app.post("/api/comfy/scene-runs", status_code=202, response_model=ComfyRunDetail,
              responses={c: {"model": error_model} for c in (401, 403, 404, 409, 422, 503)})
    async def comfy_scene_run_create(payload: ComfySceneRunCreate,
                                     user: Annotated[object, Depends(require_user)]):
        return await runs.create_scene(user.id, payload)

    if autos is not None:
        @app.post("/api/comfy/scene-autos", status_code=202, response_model=ComfySceneAutoView,
                  responses={c: {"model": error_model}
                             for c in (401, 403, 404, 409, 422, 429, 503)})
        async def comfy_scene_auto_create(payload: ComfySceneAutoCreate,
                                          user: Annotated[object, Depends(require_user)]):
            return await autos.create(user.id, payload)

        @app.get("/api/comfy/scene-autos", response_model=ComfySceneAutoList,
                 responses={c: {"model": error_model} for c in (401, 422, 503)})
        def comfy_scene_autos(user: Annotated[object, Depends(require_user)]):
            return ComfySceneAutoList(items=autos.list(user.id))

    @app.post("/api/comfy/templates/analyze", response_model=ComfyWorkflowAnalysis,
              responses={c: {"model": error_model} for c in (401, 403, 422, 503)})
    def comfy_template_analyze(payload: ComfyAnalyzeRequest,
                               _user: Annotated[object, Depends(require_user)]):
        return analyze(payload.workflow)

    @app.get("/api/comfy/templates", response_model=ComfyTemplateList,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_templates(user: Annotated[object, Depends(require_user)]):
        return ComfyTemplateList(items=templates.list(user.id))

    @app.post("/api/comfy/templates", status_code=201, response_model=ComfyTemplateDetail,
              responses={c: {"model": error_model} for c in (401, 403, 409, 422, 503)})
    def comfy_template_create(payload: ComfyTemplateCreate,
                              user: Annotated[object, Depends(require_user)]):
        return templates.create(user.id, payload)

    @app.get("/api/comfy/templates/{template_id}", response_model=ComfyTemplateDetail,
             responses=read_errors)
    def comfy_template_get(template_id: UUID, user: Annotated[object, Depends(require_user)],
                           revision: int | None = Query(None, ge=1, le=1_000_000)):
        return templates.get(user.id, str(template_id), revision)

    @app.get("/api/comfy/templates/{template_id}/revisions", response_model=ComfyRevisionList,
             responses=read_errors)
    def comfy_template_revisions(template_id: UUID,
                                 user: Annotated[object, Depends(require_user)]):
        return ComfyRevisionList(items=templates.revisions(user.id, str(template_id)))

    @app.put("/api/comfy/templates/{template_id}", response_model=ComfyTemplateDetail,
             responses=write_errors)
    def comfy_template_update(template_id: UUID, payload: ComfyTemplateUpdate,
                              user: Annotated[object, Depends(require_user)]):
        return templates.update(user.id, str(template_id), payload)

    @app.delete("/api/comfy/templates/{template_id}", status_code=204, responses=write_errors)
    def comfy_template_delete(template_id: UUID,
                              user: Annotated[object, Depends(require_user)]):
        templates.delete(user.id, str(template_id))
        return Response(status_code=204)

    image_responses = {
        200: {"content": {"image/png": {}, "image/jpeg": {}, "image/webp": {}}},
        **{code: {"model": error_model} for code in (401, 404, 422, 503)},
    }

    @app.post("/api/comfy/servers/{server_id}/check", response_model=ComfyRequirementResult,
              responses=remote_errors)
    async def comfy_server_check(server_id: UUID, payload: ComfyRequirementCheck,
                                 user: Annotated[object, Depends(require_user)]):
        return await runs.check(user.id, str(server_id), payload)

    @app.post("/api/comfy/servers/{server_id}/check-scene", response_model=ComfyRequirementResult,
              responses=remote_errors)
    async def comfy_server_check_scene(server_id: UUID, payload: ComfySceneCompileRequest,
                                       user: Annotated[object, Depends(require_user)]):
        return await runs.check_scene(user.id, str(server_id), payload.scene)

    @app.post("/api/comfy/runs", status_code=202, response_model=ComfyRunDetail,
              responses={c: {"model": error_model} for c in (401, 403, 404, 409, 422, 503)})
    async def comfy_run_create(payload: ComfyRunCreate,
                               user: Annotated[object, Depends(require_user)]):
        return await runs.create(user.id, payload)

    @app.get("/api/comfy/runs", response_model=ComfyRunPage,
             responses={c: {"model": error_model} for c in (401, 422, 503)})
    def comfy_run_list(user: Annotated[object, Depends(require_user)],
                       limit: int = Query(20, ge=1, le=100),
                       offset: int = Query(0, ge=0, le=1_000_000)):
        return runs.store.page(user.id, limit, offset, runs.live)

    @app.get("/api/comfy/runs/{run_id}", response_model=ComfyRunDetail, responses=read_errors)
    def comfy_run_get(run_id: UUID, user: Annotated[object, Depends(require_user)]):
        detail = runs.store.get(user.id, str(run_id))
        live = runs.live(detail.id, detail.server_id)
        return detail.model_copy(update={key: live.get(key) for key in
                                         ("phase", "remote_queue_position", "server_error")})

    @app.get("/api/comfy/runs/{run_id}/pose-image", response_class=Response,
             responses={200: {"content": {"image/png": {}}}, **read_errors})
    def comfy_run_pose_image(run_id: UUID, user: Annotated[object, Depends(require_user)]):
        data = runs.read_run_pose(user.id, str(run_id))
        if data is None:
            raise ComfyFailure(404, "comfy_pose_render_not_found", "Pose image not found")
        return Response(data, media_type="image/png",
                        headers={"X-Content-Type-Options": "nosniff",
                                 "Cache-Control": "no-store"})

    @app.post("/api/comfy/runs/{run_id}/stop", response_model=ComfyRunDetail,
              responses=write_errors)
    async def comfy_run_stop(run_id: UUID, user: Annotated[object, Depends(require_user)]):
        return await runs.stop_run(user.id, str(run_id))

    @app.delete("/api/comfy/runs/{run_id}", status_code=204, responses=write_errors)
    def comfy_run_delete(run_id: UUID, user: Annotated[object, Depends(require_user)]):
        runs.store.delete_run(user.id, str(run_id))
        runs.images.delete_run(str(run_id))
        thumbnails.discard_prefix(f"comfy:{run_id}:")
        return Response(status_code=204)

    def _image_headers(name: str) -> dict[str, str]:
        return {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
                "Content-Disposition": f'inline; filename="{name}"'}

    @app.get("/api/comfy/images/{image_id}", response_class=Response, responses=image_responses)
    def comfy_image(image_id: UUID, user: Annotated[object, Depends(require_user)]):
        row = runs.store.image(user.id, str(image_id))
        data = runs.images.read(row["run_id"], row["file_name"])
        if data is None:
            raise ComfyFailure(404, "comfy_image_not_found", "Image file is unavailable")
        return Response(data, media_type=row["content_type"],
                        headers=_image_headers(row["file_name"]))

    @app.get("/api/comfy/images/{image_id}/thumbnail", response_class=Response,
             responses={200: {"content": {"image/webp": {}}},
                        **{c: {"model": error_model} for c in (401, 404, 422, 503)}})
    def comfy_image_thumbnail(image_id: UUID, user: Annotated[object, Depends(require_user)]):
        row = runs.store.image(user.id, str(image_id))
        key = f"comfy:{row['run_id']}:{row['id']}"
        try:
            data = thumbnails.get_or_render(
                key, user.id, 0, lambda: runs.images.read(row["run_id"], row["file_name"]),
                read=lambda: runs.images.thumbnail(row["run_id"], row["file_name"]),
                write=lambda value: runs.images.put_thumbnail(row["run_id"], row["file_name"],
                                                              value),
                formats=("PNG", "JPEG", "WEBP"),
            )
        except ThumbnailBusy:
            raise ComfyFailure(503, "thumbnail_busy", "Previews are busy",
                               retryable=True) from None
        except (OSError, ValueError):
            data = None
        if data is None:
            raise ComfyFailure(404, "comfy_image_not_found", "Preview is unavailable")
        return Response(data, media_type="image/webp",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    @app.delete("/api/comfy/images/{image_id}", status_code=204, responses=write_errors)
    def comfy_image_delete(image_id: UUID, user: Annotated[object, Depends(require_user)]):
        row = runs.store.delete_image(user.id, str(image_id))
        runs.images.delete_file(row["run_id"], row["file_name"])
        thumbnails.discard(f"comfy:{row['run_id']}:{row['id']}")
        return Response(status_code=204)
