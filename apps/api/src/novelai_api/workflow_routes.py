"""Authenticated workflow routes; construction performs no storage or provider work."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Query, Request, Response

from ._image_cache import private_image_response
from .character_workflows import (
    AdvicePage,
    LaunchPage,
    PreparationAccepted,
    RevisionPage,
    SimilarWorkflowList,
    View,
    WorkflowAdvice,
    WorkflowCreate,
    WorkflowDetail,
    WorkflowFailure,
    WorkflowLaunch,
    WorkflowOperation,
    WorkflowPage,
    WorkflowPreparation,
    WorkflowRevision,
    WorkflowRevisionImport,
    WorkflowRevisionTransform,
    WorkflowSave,
    WorkflowService,
    WorkflowStore,
)
from .generations import ReferenceImageUse
from .thumbnails import ThumbnailBusy


def register_workflow_routes(
    app,
    store: WorkflowStore,
    service: WorkflowService,
    *,
    require_user,
    error_model,
    thumbnails,
    gpt_model,
    gemini_model=None,
):
    def _model_value(value):
        return value() if callable(value) else value

    read_errors = {code: {"model": error_model} for code in (401, 404, 422, 503)}
    write_errors = {code: {"model": error_model} for code in (401, 403, 404, 409, 422, 503)}

    @app.get(
        "/api/character-workflows",
        response_model=WorkflowPage,
        responses={c: {"model": error_model} for c in (401, 422, 503)},
    )
    def workflow_list(
        user: Annotated[object, Depends(require_user)],
        limit: int = Query(20, ge=1, le=100),
        offset: int = Query(0, ge=0, le=9_007_199_254_740_991),
    ):
        return store.list(user.id, limit=limit, offset=offset)

    @app.post(
        "/api/character-workflows",
        status_code=201,
        response_model=WorkflowDetail,
        responses={c: {"model": error_model} for c in (401, 403, 409, 422, 503)},
    )
    def workflow_create(payload: WorkflowCreate, user: Annotated[object, Depends(require_user)]):
        return store.create(user.id, payload)

    @app.get(
        "/api/character-workflows/{workflow_id}",
        response_model=WorkflowDetail,
        responses=read_errors,
    )
    def workflow_get(workflow_id: UUID, user: Annotated[object, Depends(require_user)]):
        return store.get(user.id, str(workflow_id))

    @app.get(
        "/api/character-workflows/{workflow_id}/similar",
        response_model=SimilarWorkflowList,
        responses=read_errors,
    )
    def workflow_similar(workflow_id: UUID, user: Annotated[object, Depends(require_user)]):
        return store.similar(user.id, str(workflow_id))

    @app.put(
        "/api/character-workflows/{workflow_id}",
        response_model=WorkflowDetail,
        responses=write_errors,
    )
    def workflow_save(
        workflow_id: UUID, payload: WorkflowSave, user: Annotated[object, Depends(require_user)]
    ):
        return store.save(user.id, str(workflow_id), payload)

    @app.post(
        "/api/character-workflows/{workflow_id}/preparations",
        status_code=202,
        response_model=PreparationAccepted,
        responses=write_errors,
    )
    def workflow_prepare(
        workflow_id: UUID,
        payload: WorkflowPreparation,
        user: Annotated[object, Depends(require_user)],
    ):
        return store.prepare(
            user.id, str(workflow_id), payload, model=_model_value(gpt_model),
            gemini_model=_model_value(gemini_model),
        )

    @app.get(
        "/api/character-workflows/{workflow_id}/revisions",
        response_model=RevisionPage,
        responses=read_errors,
    )
    def workflow_revisions(
        workflow_id: UUID,
        user: Annotated[object, Depends(require_user)],
        limit: int = Query(20, ge=1, le=100),
        offset: int = Query(0, ge=0, le=9_007_199_254_740_991),
        view: View | None = None,
    ):
        return store.revisions(user.id, str(workflow_id), limit=limit, offset=offset, view=view)

    @app.post(
        "/api/character-workflows/{workflow_id}/revisions/import-reference",
        status_code=201,
        response_model=WorkflowRevision,
        responses=write_errors,
    )
    def workflow_revision_import(
        workflow_id: UUID,
        payload: WorkflowRevisionImport,
        user: Annotated[object, Depends(require_user)],
    ):
        return store.import_reference_revision(user.id, str(workflow_id), payload)

    @app.get(
        "/api/character-workflows/{workflow_id}/revisions/{revision_id}",
        response_model=WorkflowRevision,
        responses=read_errors,
    )
    def workflow_revision_get(
        workflow_id: UUID, revision_id: UUID, user: Annotated[object, Depends(require_user)]
    ):
        return store.revision_get(user.id, str(workflow_id), str(revision_id))

    @app.post(
        "/api/character-workflows/{workflow_id}/revisions/{revision_id}/transform",
        status_code=201,
        response_model=WorkflowRevision,
        responses=write_errors,
    )
    def workflow_revision_transform(
        workflow_id: UUID,
        revision_id: UUID,
        payload: WorkflowRevisionTransform,
        user: Annotated[object, Depends(require_user)],
    ):
        return store.transform_revision(user.id, str(workflow_id), str(revision_id), payload)

    @app.post(
        "/api/character-workflows/{workflow_id}/advice",
        status_code=202,
        response_model=WorkflowAdvice,
        responses=write_errors,
    )
    def workflow_advice_create(
        workflow_id: UUID,
        payload: WorkflowOperation,
        user: Annotated[object, Depends(require_user)],
    ):
        return store.advice_create(
            user.id, str(workflow_id), payload, available=service.advice.runner is not None
        )

    @app.get(
        "/api/character-workflows/{workflow_id}/advice",
        response_model=AdvicePage,
        responses=read_errors,
    )
    def workflow_advice_list(
        workflow_id: UUID,
        user: Annotated[object, Depends(require_user)],
        limit: int = Query(20, ge=1, le=100),
        offset: int = Query(0, ge=0, le=9_007_199_254_740_991),
    ):
        return store.advice_list(user.id, str(workflow_id), limit=limit, offset=offset)

    @app.get(
        "/api/character-workflows/{workflow_id}/advice/{operation_id}",
        response_model=WorkflowAdvice,
        responses=read_errors,
    )
    def workflow_advice_get(
        workflow_id: UUID, operation_id: UUID, user: Annotated[object, Depends(require_user)]
    ):
        return store.advice_get(user.id, str(workflow_id), str(operation_id))

    @app.post(
        "/api/character-workflows/{workflow_id}/launches",
        status_code=202,
        response_model=WorkflowLaunch,
        responses=write_errors,
    )
    def workflow_launch(
        workflow_id: UUID,
        payload: WorkflowOperation,
        user: Annotated[object, Depends(require_user)],
    ):
        return store.launch(
            user.id, str(workflow_id), payload, gpt_model=_model_value(gpt_model),
            gemini_model=_model_value(gemini_model),
        )

    @app.get(
        "/api/character-workflows/{workflow_id}/launches",
        response_model=LaunchPage,
        responses=read_errors,
    )
    def workflow_launches(
        workflow_id: UUID,
        user: Annotated[object, Depends(require_user)],
        limit: int = Query(20, ge=1, le=100),
        offset: int = Query(0, ge=0, le=9_007_199_254_740_991),
    ):
        return store.launch_list(user.id, str(workflow_id), limit=limit, offset=offset)

    @app.get(
        "/api/character-workflows/{workflow_id}/launches/{launch_id}",
        response_model=WorkflowLaunch,
        responses=read_errors,
    )
    def workflow_launch_get(
        workflow_id: UUID, launch_id: UUID, user: Annotated[object, Depends(require_user)]
    ):
        return store.launch_get(user.id, str(workflow_id), str(launch_id))

    def revision_image(user_id, revision_id):
        with store.database.connect() as connection:
            row = connection.execute(
                "SELECT sha256 FROM character_workflow_revisions WHERE user_id = ? "
                "AND id = ? AND status = 'succeeded'",
                (user_id, revision_id),
            ).fetchone()
        data = (
            store.resolver.read(
                user_id,
                ReferenceImageUse(
                    id=revision_id,
                    sha256=row["sha256"],
                    origin="workflow",
                ),
            )
            if row
            else None
        )
        if data is None:
            raise WorkflowFailure(404, "not_found", "Workflow image is unavailable")
        return data, row["sha256"]

    @app.get(
        "/api/character-workflow-references/{revision_id}/image",
        response_class=Response,
        responses={200: {"content": {"image/png": {}}}, **read_errors},
    )
    def workflow_image(
        revision_id: UUID,
        request: Request,
        user: Annotated[object, Depends(require_user)],
    ):
        data, digest = revision_image(user.id, str(revision_id))
        return private_image_response(
            data,
            "image/png",
            if_none_match=request.headers.get("if-none-match"),
            digest=digest,
        )

    @app.get(
        "/api/character-workflow-references/{revision_id}/thumbnail",
        response_class=Response,
        responses={200: {"content": {"image/webp": {}}}, **read_errors},
    )
    def workflow_thumbnail(
        revision_id: UUID,
        request: Request,
        user: Annotated[object, Depends(require_user)],
    ):
        data, digest = revision_image(user.id, str(revision_id))
        key = f"workflow:{revision_id}:{digest}"
        thumbnail = thumbnails.get(key, user.id, 0)
        if thumbnail is None:
            try:
                thumbnail = thumbnails.render(key, user.id, 0, data)
            except ThumbnailBusy:
                raise WorkflowFailure(
                    503, "thumbnail_busy", "Previews are busy", retryable=True
                ) from None
            except (ValueError, OSError):
                raise WorkflowFailure(404, "not_found", "Workflow preview unavailable") from None
        return private_image_response(
            thumbnail,
            "image/webp",
            if_none_match=request.headers.get("if-none-match"),
        )
