"""FastAPI entry point with stable errors and cookie-based authentication."""

import asyncio
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager
from contextvars import Context, ContextVar
from dataclasses import dataclass, fields
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ._image_cache import private_image_response
from .account_balance import AccountBalance, BalanceFailure, BalanceProvider, BalanceService
from .advice import (
    TRAIT_TIMEOUT_SECONDS,
    AdviceFailure,
    AdviceRequest,
    AdviceResult,
    AdviceRunner,
    AdviceService,
    TraitAdviceResult,
    trait_advice_text,
)
from .auth import (
    authenticate_session,
    current_user,
    issue_session,
    prune_sessions,
    revoke_session,
)
from .character_workflows import WorkflowFailure, WorkflowService, WorkflowStore
from .codex_advice import CodexAdviceRunner
from .comfy.auto_base import AutoBaseService
from .comfy.base_uploads import UPLOAD_DIRECTORY, BaseUploadStore
from .comfy.colab import ColabService
from .comfy.colab_host import ColabHost
from .comfy.connect import ConnectService
from .comfy.drafts import SceneDraftStore
from .comfy.images import IMAGE_DIRECTORY, ComfyImageStore
from .comfy.keys import KeyStore, key_root
from .comfy.loras import LoraLibrary, lora_root
from .comfy.pose3d_presets import POSE3D_PRESET_DIRECTORY, Pose3DPresetStore
from .comfy.pose_renders import POSE_RENDER_DIRECTORY, PoseRenderStore
from .comfy.presets import CharacterPresetStore, PosePresetStore
from .comfy.profiles import ProfileStore
from .comfy.provision import ProvisionService
from .comfy.retention import LoraRetention
from .comfy.routes import register_comfy_routes
from .comfy.runs import RunService, RunStore
from .comfy.servers import ComfyFailure, ServerService, ServerStore
from .comfy.ssh import AsyncsshConnector, RemoteConnector
from .comfy.style_presets import StylePresetStore
from .comfy.templates import TemplateStore
from .comfy.training import TrainingService
from .comfy.training_sets import SET_DIRECTORY, TrainingSetStore
from .config import Settings
from .dataset_collections import (
    CollectionCreate,
    CollectionDetail,
    CollectionPage,
    CollectionStore,
    CollectionSummary,
    CollectionUpdate,
    InvalidMembers,
)
from .dataset_plan import DatasetRunCreate, StudioRandomRunCreate
from .dataset_recipes import (
    RecipeConflict,
    RecipeSave,
    RecipeStore,
    RecipeSummary,
    SampleRequest,
    StoredRecipe,
)
from .dataset_review import DatasetReviewStore, register_dataset_review_routes
from .db import Database
from .gemini_images import GeminiImageProvider
from .generations import (
    DiscardedImagesDeleted,
    ExperimentConflict,
    ExperimentDeleted,
    ExperimentDetail,
    ExperimentPage,
    ExperimentRename,
    GenerationManager,
    GenerationNotConfigured,
    GenerationRequest,
    GenerationView,
    HistoryPage,
    ImageProvider,
    ReferenceImageUse,
    ResultStorageUnavailable,
    ResultStore,
)
from .gpt_images import GptImageProvider
from .image_results import DiskResultStore
from .mcp_account import NovelAiMcpBalanceProvider
from .mcp_images import NovelAiMcpProvider
from .preferences import (
    PREFERENCES_DIRECTORY,
    PreferencesStorageError,
    UserPreferences,
    UserPreferencesStore,
    UserPreferencesUpdate,
)
from .prompt_snapshots import (
    PromptSnapshot,
    PromptSnapshotConflict,
    PromptSnapshotCreate,
    PromptSnapshotPage,
    PromptSnapshotStore,
)
from .recipe_engine import DatasetRecipe, SampleResult, SampleStyleError, sample
from .recipe_templates import basic_template, character_drawing_template
from .reference_images import (
    MAX_REFERENCE_BYTES,
    ReferenceFailure,
    ReferenceImage,
    ReferenceImageList,
    ReferenceImageStore,
)
from .reruns import (
    RerunBatchCreate,
    RerunEdits,
    RerunRefused,
    rerun_parameters,
)
from .security import SESSION_COOKIE, SESSION_LIFETIME_SECONDS
from .style_experiments import (
    ActiveRun,
    ActiveRuns,
    ContinuationRefused,
    ReferenceMissing,
    RunConflict,
    RunCreate,
    RunState,
    StyleExperimentService,
    run_lane,
)
from .tag_glossary import TagGlossaryStore, register_glossary_routes
from .tags import SearchFailure, SearchRequest, SearchResults, TagSearch
from .thumbnails import ThumbnailBusy, ThumbnailCache
from .workflow_routes import register_workflow_routes


class ApiError(BaseModel):
    code: str
    message: str
    retryable: bool = False


class UserInfo(BaseModel):
    id: str
    label: str


class SessionRequest(BaseModel):
    token: str = Field(min_length=1, max_length=512)


class HealthStatus(BaseModel):
    status: str


class GenerationAccepted(BaseModel):
    id: str
    status: str


class RerunRequest(RerunEdits):
    pass


def rerun_refusal(refused: RerunRefused) -> JSONResponse:
    if refused.code == "rerun_image_missing":
        raise HTTPException(
            status_code=404,
            detail=ApiError(code="not_found", message="Image not found").model_dump(),
        )
    return error(409 if refused.code == "job_active" else 422, refused.code, refused.message)


def error(status: int, code: str, message: str, *, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content=ApiError(code=code, message=message, retryable=retryable).model_dump(),
        headers={"Cache-Control": "no-store"},
    )


def _set_session_cookie(response: Response, session: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session,
        max_age=SESSION_LIFETIME_SECONDS,
        secure=True,
        httponly=True,
        samesite="lax",
        path="/",
    )


class LoginLimiter:
    def __init__(self) -> None:
        self._attempts: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._attempts) >= 4096:
                self._attempts = {
                    key: attempts
                    for key, attempts in self._attempts.items()
                    if attempts and attempts[-1] > now - 60
                }
                if len(self._attempts) >= 4096 and client not in self._attempts:
                    del self._attempts[next(iter(self._attempts))]
            attempts = self._attempts.setdefault(client, deque())
            while attempts and attempts[0] <= now - 60:
                attempts.popleft()
            if len(attempts) >= 5:
                return False
            attempts.append(now)
            return True



@dataclass(frozen=True)
class _AppContainer:
    settings: Settings
    database: Database
    limiter: LoginLimiter
    manager: GenerationManager
    experiments: StyleExperimentService
    thumbnails: ThumbnailCache
    snapshots: PromptSnapshotStore
    recipes: RecipeStore
    references: ReferenceImageStore
    collections: CollectionStore
    tag_search: TagSearch
    advice_service: AdviceService
    balance_service: BalanceService
    workflows: WorkflowStore
    workflow_service: WorkflowService
    dataset_review: DatasetReviewStore
    glossary: TagGlossaryStore
    comfy_keys: KeyStore
    comfy_servers: ServerService
    comfy_profiles: ProfileStore
    comfy_provisioning: ProvisionService
    comfy_templates: TemplateStore
    comfy_runs: RunService
    comfy_loras: LoraLibrary
    comfy_characters: CharacterPresetStore
    comfy_poses: PosePresetStore
    comfy_connect: ConnectService
    comfy_drafts: SceneDraftStore
    colab: ColabService
    comfy_training: TrainingService
    comfy_styles: StylePresetStore
    comfy_autos: AutoBaseService
    comfy_uploads: BaseUploadStore
    comfy_training_sets: TrainingSetStore
    comfy_pose_renders: PoseRenderStore
    comfy_poses3d: Pose3DPresetStore
    preferences: UserPreferencesStore


_CURRENT_CONTAINER: ContextVar[_AppContainer] = ContextVar("novelai_current_container")
_ROUTES_LOCK = threading.Lock()
_COMPILED_ROUTES: tuple[Any, ...] | None = None


class _ServiceSlot:
    """Per-request proxy used only by the once-compiled shared API route table."""

    __slots__ = ("_path",)

    def __init__(self, *path: str) -> None:
        object.__setattr__(self, "_path", path)

    def _resolve(self) -> Any:
        target: Any = _CURRENT_CONTAINER.get()
        for part in object.__getattribute__(self, "_path"):
            target = getattr(target, part)
        return target

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        if _CURRENT_CONTAINER.get(None) is None:
            return _ServiceSlot(*object.__getattribute__(self, "_path"), name)
        return getattr(self._resolve(), name)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._resolve()(*args, **kwargs)

    def __bool__(self) -> bool:
        return bool(self._resolve())


class _ContainerMiddleware:
    """Bind this FastAPI instance's service container for the duration of each request."""

    def __init__(self, app: Any, *, container: _AppContainer) -> None:
        self.app = app
        self.container = container

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        token = _CURRENT_CONTAINER.set(self.container)
        try:
            await self.app(scope, receive, send)
        finally:
            _CURRENT_CONTAINER.reset(token)


def _register_api_routes(app: FastAPI, container: Any) -> None:
    settings = container.settings
    database = container.database
    limiter = container.limiter
    manager = container.manager
    experiments = container.experiments
    thumbnails = container.thumbnails
    snapshots = container.snapshots
    recipes = container.recipes
    references = container.references
    collections = container.collections
    tag_search = container.tag_search
    advice_service = container.advice_service
    balance_service = container.balance_service
    workflows = container.workflows
    workflow_service = container.workflow_service
    dataset_review = container.dataset_review
    glossary = container.glossary
    comfy_keys = container.comfy_keys
    comfy_servers = container.comfy_servers
    comfy_profiles = container.comfy_profiles
    comfy_provisioning = container.comfy_provisioning
    comfy_templates = container.comfy_templates
    comfy_runs = container.comfy_runs
    comfy_loras = container.comfy_loras
    comfy_characters = container.comfy_characters
    comfy_poses = container.comfy_poses
    comfy_connect = container.comfy_connect
    comfy_drafts = container.comfy_drafts
    colab = container.colab
    comfy_training = container.comfy_training
    comfy_styles = container.comfy_styles
    comfy_autos = container.comfy_autos
    comfy_uploads = container.comfy_uploads
    comfy_training_sets = container.comfy_training_sets
    comfy_pose_renders = container.comfy_pose_renders
    comfy_poses3d = container.comfy_poses3d
    preferences = container.preferences

    external_labels = {"gpt": "GPT", "gemini": "Gemini"}

    def external_unavailable(lane: str) -> JSONResponse | None:
        """503 when a GPT/Gemini lane's provider is not configured; None otherwise."""
        if lane in external_labels and manager.external_provider(lane) is None:
            return error(
                503, f"{lane}_image_unavailable",
                f"{external_labels[lane]} image generation is not configured",
            )
        return None
    def require_user(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> UserInfo:
        if session:
            is_logout = (
                request.method == "DELETE" and request.url.path == "/api/auth/session"
            )
            try:
                if is_logout:
                    user = current_user(database, session)
                    renewed = False
                else:
                    auth_result = authenticate_session(database, session)
                    user, renewed = auth_result if auth_result is not None else (None, False)
            except sqlite3.Error:
                raise HTTPException(
                    status_code=503,
                    detail=ApiError(
                        code="not_ready", message="Database unavailable", retryable=True
                    ).model_dump(),
                ) from None
            if user is not None:
                if renewed:
                    request.state.renew_session = session
                return UserInfo(**user)
        raise HTTPException(
            status_code=401,
            detail=ApiError(code="unauthenticated", message="Authentication required").model_dump(),
        )

    @app.get("/api/health/live", response_model=HealthStatus)
    def live() -> HealthStatus:
        return HealthStatus(status="ok")

    @app.get(
        "/api/account/balance",
        response_model=AccountBalance,
        responses={
            401: {"model": ApiError}, 422: {"model": ApiError}, 429: {"model": ApiError},
            502: {"model": ApiError}, 503: {"model": ApiError}, 504: {"model": ApiError},
        },
    )
    async def account_balance(
        _user: Annotated[UserInfo, Depends(require_user)],
    ) -> AccountBalance | JSONResponse:
        try:
            return await balance_service.get()
        except BalanceFailure as exception:
            return error(
                exception.status, exception.code, exception.message, retryable=exception.retryable,
            )

    @app.get(
        "/api/account/preferences",
        response_model=UserPreferences,
        responses={401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError}},
    )
    def get_account_preferences(
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> UserPreferences | JSONResponse:
        try:
            return preferences.get(user.id)
        except PreferencesStorageError:
            return error(503, "storage_unavailable", "Preferences unavailable", retryable=True)

    @app.patch(
        "/api/account/preferences",
        response_model=UserPreferences,
        responses={
            401: {"model": ApiError},
            403: {"model": ApiError},
            422: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def update_account_preferences(
        payload: UserPreferencesUpdate,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> UserPreferences | JSONResponse:
        try:
            return preferences.update(user.id, payload)
        except PreferencesStorageError:
            return error(503, "storage_unavailable", "Could not save preferences", retryable=True)

    @app.get("/api/health/ready", response_model=HealthStatus, responses={503: {"model": ApiError}})
    def ready() -> HealthStatus | JSONResponse:
        if not database.check_ready():
            return error(503, "not_ready", "Database unavailable", retryable=True)
        return HealthStatus(status="ok")

    @app.post(
        "/api/auth/session",
        response_model=UserInfo,
        responses={
            401: {"model": ApiError},
            403: {"model": ApiError},
            422: {"model": ApiError},
            429: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def login(
        payload: SessionRequest, request: Request, response: Response
    ) -> UserInfo | JSONResponse:
        client = request.client.host if request.client else "unknown"
        if not limiter.allow(client):
            return error(429, "rate_limited", "Too many login attempts", retryable=True)
        try:
            result = issue_session(database, payload.token)
        except sqlite3.Error:
            return error(503, "not_ready", "Database unavailable", retryable=True)
        if result is None:
            return error(401, "invalid_token", "Invalid access token")
        session, user = result
        _set_session_cookie(response, session)
        response.headers["Cache-Control"] = "no-store"
        return UserInfo(**user)

    @app.get(
        "/api/auth/session",
        response_model=UserInfo,
        responses={401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError}},
    )
    def session(user: Annotated[UserInfo, Depends(require_user)]) -> UserInfo:
        return user

    @app.delete(
        "/api/auth/session",
        status_code=204,
        responses={
            401: {"model": ApiError},
            403: {"model": ApiError},
            422: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def logout(
        response: Response,
        _user: Annotated[UserInfo, Depends(require_user)],
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> None:
        if session:
            revoke_session(database, session)
        response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="lax", path="/")

    def own_job(user: UserInfo, job_id: str):
        job = manager.store.get(user.id, job_id)
        if job is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Generation not found").model_dump(),
            )
        return job

    def own_image_job(user: UserInfo, job_id: str):
        job = manager.store.image_metadata(user.id, job_id)
        if job is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Generation not found").model_dump(),
            )
        return job

    @app.get(
        "/api/prompt-snapshots",
        response_model=PromptSnapshotPage,
        responses={401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError}},
    )
    def list_prompt_snapshots(
        user: Annotated[UserInfo, Depends(require_user)],
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=9_007_199_254_740_991),
    ) -> PromptSnapshotPage:
        return snapshots.list(user.id, limit=limit, offset=offset)

    @app.post(
        "/api/prompt-snapshots",
        status_code=201,
        response_model=PromptSnapshot,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 409: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def create_prompt_snapshot(
        payload: PromptSnapshotCreate, user: Annotated[UserInfo, Depends(require_user)],
    ) -> PromptSnapshot | JSONResponse:
        try:
            return snapshots.create(user.id, payload)
        except PromptSnapshotConflict:
            return error(
                409, "prompt_snapshot_conflict", "Prompt snapshot already exists or changed",
            )

    def own_snapshot(user: UserInfo, snapshot_id: str) -> PromptSnapshot:
        saved = snapshots.get(user.id, snapshot_id)
        if saved is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Prompt snapshot not found").model_dump(),
            )
        return saved

    @app.get(
        "/api/prompt-snapshots/{snapshot_id}",
        response_model=PromptSnapshot,
        responses={
            401: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def get_prompt_snapshot(
        snapshot_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> PromptSnapshot:
        return own_snapshot(user, str(snapshot_id))

    @app.delete(
        "/api/prompt-snapshots/{snapshot_id}",
        status_code=204,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def delete_prompt_snapshot(
        snapshot_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> None:
        if not snapshots.delete(user.id, str(snapshot_id)):
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Prompt snapshot not found").model_dump(),
            )

    def recipe_errors(*codes: int) -> dict:
        return {code: {"model": ApiError} for code in codes}

    @app.get("/api/dataset-recipes", response_model=list[RecipeSummary],
             responses=recipe_errors(401, 422, 503))
    def list_dataset_recipes(
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> list[RecipeSummary]:
        return recipes.list(user.id)

    @app.get("/api/dataset-recipes/templates/basic", response_model=DatasetRecipe,
             responses=recipe_errors(401, 422, 503))
    def basic_recipe_template(
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> DatasetRecipe:
        del user
        return basic_template()

    @app.get("/api/dataset-recipes/templates/character-drawing", response_model=DatasetRecipe,
             responses=recipe_errors(401, 422, 503))
    def character_drawing_recipe_template(
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> DatasetRecipe:
        del user
        return character_drawing_template()

    @app.post("/api/dataset-recipes/sample", response_model=SampleResult,
              responses=recipe_errors(401, 403, 422, 503))
    def sample_dataset_recipe(
        payload: SampleRequest, user: Annotated[UserInfo, Depends(require_user)],
    ) -> SampleResult | JSONResponse:
        # Pure and offline: previews never reach a provider and are not stored.
        del user
        try:
            return sample(
                payload.recipe, payload.n, payload.seed,
                include_segments=payload.include_segments,
                omit_groups=set(payload.omit_groups) or None,
            )
        except SampleStyleError as exception:
            return error(422, "recipe_invalid", str(exception)[:500])

    @app.get("/api/dataset-recipes/{recipe_id}", response_model=StoredRecipe,
             responses=recipe_errors(401, 404, 422, 503))
    def get_dataset_recipe(
        recipe_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> StoredRecipe:
        saved = recipes.get(user.id, str(recipe_id))
        if saved is None:
            raise HTTPException(status_code=404, detail=ApiError(
                code="not_found", message="Recipe not found").model_dump())
        return saved

    @app.put("/api/dataset-recipes/{recipe_id}", response_model=StoredRecipe,
             responses=recipe_errors(401, 403, 409, 422, 503))
    def save_dataset_recipe(
        recipe_id: UUID, payload: RecipeSave,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> StoredRecipe | JSONResponse:
        try:
            return recipes.save(user.id, str(recipe_id), payload)
        except RecipeConflict as exception:
            messages = {
                "recipe_conflict": "Recipe changed elsewhere; reload before saving",
                "recipe_limit": "Recipe limit reached",
                "recipe_too_large": "Recipe is too large",
            }
            return error(409, exception.code, messages[exception.code])

    @app.delete("/api/dataset-recipes/{recipe_id}", status_code=204,
                responses=recipe_errors(401, 403, 404, 422, 503))
    def delete_dataset_recipe(
        recipe_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> None:
        if not recipes.delete(user.id, str(recipe_id)):
            raise HTTPException(status_code=404, detail=ApiError(
                code="not_found", message="Recipe not found").model_dump())

    @app.post(
        "/api/generations",
        status_code=202,
        response_model=GenerationAccepted,
        responses={
            401: {"model": ApiError},
            403: {"model": ApiError},
            409: {"model": ApiError},
            422: {"model": ApiError},
            429: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def submit_generation(
        payload: GenerationRequest, user: Annotated[UserInfo, Depends(require_user)]
    ) -> GenerationAccepted | JSONResponse:
        if payload.preparation is not None:
            return error(422, "validation_error", "Preparation requires a saved workflow")
        if payload.reference is not None:
            # Reference images are frozen only by server-owned character dataset runs.
            return error(422, "validation_error", "Reference images are only used by dataset runs")
        try:
            job_id = manager.submit(user.id, payload)
        except GenerationNotConfigured:
            return error(503, "provider_unavailable", "Image generation is not configured")
        except ResultStorageUnavailable:
            return error(503, "result_storage_unavailable", "Image storage is unavailable")
        except ExperimentConflict:
            return error(409, "experiment_conflict", "Experiment group already exists or changed")
        if job_id is None:
            return error(429, "queue_full", "Generation queue is full", retryable=True)
        return GenerationAccepted(id=job_id, status="queued")

    @app.get(
        "/api/generations",
        response_model=HistoryPage,
        responses={
            401: {"model": ApiError},
            422: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def list_generations(
        user: Annotated[UserInfo, Depends(require_user)],
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=9_007_199_254_740_991),
        manual_only: bool = Query(default=False),
    ) -> HistoryPage:
        return manager.store.list(user.id, limit=limit, offset=offset, manual_only=manual_only)

    @app.get(
        "/api/generations/{job_id}",
        response_model=GenerationView,
        responses={
            401: {"model": ApiError},
            404: {"model": ApiError},
            422: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def get_generation(
        job_id: str, user: Annotated[UserInfo, Depends(require_user)]
    ) -> GenerationView:
        job = own_job(user, job_id)
        return manager.view(job, user.id)

    @app.get(
        "/api/style-experiments",
        response_model=ExperimentPage,
        responses={
            401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def list_style_experiments(
        user: Annotated[UserInfo, Depends(require_user)],
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=9_007_199_254_740_991),
        kind: Annotated[Literal["style", "dataset", "studio_random"] | None, Query()] = None,
    ) -> ExperimentPage:
        return manager.store.experiments(user.id, limit=limit, offset=offset, kind=kind)

    def own_run(user: UserInfo, run_id: str) -> RunState:
        run = experiments.store.get(user.id, run_id)
        if run is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Experiment run not found").model_dump(),
            )
        return run

    @app.post(
        "/api/style-experiment-runs",
        status_code=202,
        response_model=RunState,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 409: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def create_style_run(
        payload: RunCreate, user: Annotated[UserInfo, Depends(require_user)],
    ) -> RunState | JSONResponse:
        try:
            return experiments.store.create(user.id, payload)
        except RunConflict as exception:
            return error(409, exception.code, "Experiment run conflicts with existing work")

    @app.post(
        "/api/dataset-runs",
        status_code=202,
        response_model=RunState,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 409: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def create_dataset_run(
        payload: DatasetRunCreate, user: Annotated[UserInfo, Depends(require_user)],
    ) -> RunState | JSONResponse:
        # Dataset runs share the durable run lifecycle; read/Stop use the style run routes.
        resolved = None
        lane = run_lane(payload)
        if (unavailable := external_unavailable(lane)) is not None:
            return unavailable
        if (
            payload.gpt_concurrency is not None
            and payload.gpt_concurrency > manager.parallelism(lane)
        ):
            return error(
                422, "gpt_concurrency_too_high", "GPT concurrency exceeds the server limit",
            )
        if payload.character is not None:
            # Pin each owner reference to its current digest; later edits cannot change a run.
            resolved = []
            for reference_id in payload.character.reference_ids:
                item = references.get(user.id, str(reference_id))
                if item is None:
                    return error(422, "reference_not_found", "Reference image not found")
                resolved.append(ReferenceImageUse(id=item.id, sha256=item.sha256))
        try:
            return experiments.store.create(user.id, payload, references=resolved)
        except ReferenceMissing:
            return error(422, "reference_not_found", "Reference image not found")
        except RunConflict as exception:
            return error(409, exception.code, "Experiment run conflicts with existing work")

    @app.post(
        "/api/studio-random-runs",
        status_code=202,
        response_model=RunState,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 409: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def create_studio_random_run(
        payload: StudioRandomRunCreate, user: Annotated[UserInfo, Depends(require_user)],
    ) -> RunState | JSONResponse:
        # Queued random-recipe batch for normal NovelAI drawing; shares the durable queue.
        try:
            return experiments.store.create(user.id, payload)
        except RunConflict as exception:
            return error(409, exception.code, "Experiment run conflicts with existing work")

    @app.get(
        "/api/style-experiment-runs/active",
        response_model=ActiveRun,
        responses={
            401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def active_style_run(user: Annotated[UserInfo, Depends(require_user)]) -> ActiveRun:
        return ActiveRun(run=experiments.store.active(user.id))

    @app.get(
        "/api/style-experiment-runs/queue",
        response_model=ActiveRuns,
        responses={
            401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def queued_style_runs(user: Annotated[UserInfo, Depends(require_user)]) -> ActiveRuns:
        # Unfinished runs oldest first; each lane executes its queue_position 0 run.
        return ActiveRuns(runs=experiments.store.queue(user.id))

    @app.get(
        "/api/style-experiment-runs/{run_id}",
        response_model=RunState,
        responses={
            401: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def get_style_run(
        run_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> RunState:
        return own_run(user, str(run_id))

    @app.post(
        "/api/style-experiment-runs/{run_id}/stop",
        response_model=RunState,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def stop_style_run(
        run_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> RunState:
        run = experiments.store.stop(user.id, str(run_id))
        return run if run is not None else own_run(user, str(run_id))

    class RunContinuation(BaseModel):
        id: UUID

    def reference_digest(user_id: str, reference_id: str) -> str | None:
        item = references.get(user_id, reference_id)
        if item is not None:
            return item.sha256
        with database.connect() as connection:
            row = connection.execute(
                "SELECT sha256 FROM character_workflow_revisions WHERE user_id = ? "
                "AND id = ? AND status = 'succeeded'", (user_id, reference_id),
            ).fetchone()
        return row["sha256"] if row else None

    @app.post(
        "/api/rerun-batches",
        status_code=202,
        response_model=RunState,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def create_rerun_batch(
        payload: RerunBatchCreate, user: Annotated[UserInfo, Depends(require_user)],
    ) -> RunState | JSONResponse:
        # A durable queued batch of paid re-runs of one training set's finished groups.
        # The server submits each item in turn, so the owner may close the page. Retrying
        # with the same id returns the same batch.
        existing = experiments.store.get(user.id, str(payload.id))
        if existing is None:
            source_run = own_run(user, str(payload.experiment_id))
            if source_run.kind != "dataset":
                return error(422, "rerun_unsupported", "Only training-set images can be re-run")
            if (unavailable := external_unavailable(source_run.lane)) is not None:
                return unavailable
            for position, item in enumerate(payload.items, start=1):
                job = manager.store.get(user.id, item.job_id)
                context = job.parameters.experiment if job is not None else None
                if job is None or context is None or str(context.id) != source_run.id:
                    return error(
                        422, "rerun_source_missing",
                        f"Item {position}: group is not part of this training set",
                    )
                try:
                    rerun_parameters(job, item)
                except RerunRefused as refused:
                    return error(
                        409 if refused.code == "job_active" else 422, refused.code,
                        f"Item {position}: {refused.message}",
                    )
            base = (source_run.parameters, source_run.lane)
        else:
            base = (existing.parameters, existing.lane)
        try:
            return experiments.store.create(user.id, payload, rerun_base=base)
        except RunConflict as exception:
            return error(409, exception.code, "Experiment run conflicts with existing work")

    @app.post(
        "/api/style-experiment-runs/{run_id}/continue",
        status_code=202,
        response_model=RunState,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def continue_style_run(
        run_id: UUID, payload: RunContinuation,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> RunState | JSONResponse:
        # A new run for the never-claimed items of a stopped dataset run; retries with the
        # same new id return the same run.
        source = own_run(user, str(run_id))
        if (unavailable := external_unavailable(source.lane)) is not None:
            return unavailable
        try:
            created = experiments.store.continue_run(
                user.id, str(run_id), payload.id, reference_digest,
                gpt_model=settings.gpt_image_model, gemini_model=settings.gemini_image_model,
            )
        except ContinuationRefused as exception:
            status = 409 if exception.code == "experiment_run_active" else 422
            return error(status, exception.code, "The run cannot be continued")
        except ReferenceMissing:
            return error(422, "reference_not_found", "Reference image not found")
        except RunConflict as exception:
            return error(409, exception.code, "Experiment run conflicts with existing work")
        if created is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Experiment run not found").model_dump(),
            )
        return created

    class RunParallelism(BaseModel):
        parallelism: int = Field(ge=1, le=16)

    @app.put(
        "/api/style-experiment-runs/{run_id}/parallelism",
        response_model=RunState,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def set_run_parallelism(
        run_id: UUID, payload: RunParallelism, user: Annotated[UserInfo, Depends(require_user)],
    ) -> RunState | JSONResponse:
        run = own_run(user, str(run_id))
        if run.lane not in external_labels:
            return error(
                422, "parallelism_unsupported", "Only GPT or Gemini image runs are concurrent",
            )
        if payload.parallelism > manager.parallelism(run.lane):
            return error(
                422, "gpt_concurrency_too_high",
                f"{external_labels[run.lane]} concurrency exceeds the server limit",
            )
        result = experiments.store.set_parallelism(user.id, str(run_id), payload.parallelism)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Experiment run not found").model_dump(),
            )
        if result == "not_external":
            return error(
                422, "parallelism_unsupported", "Only GPT or Gemini image runs are concurrent",
            )
        if result == "finished":
            return error(409, "experiment_run_finished", "The run has already finished")
        return result

    @app.get(
        "/api/style-experiments/{experiment_id}",
        response_model=ExperimentDetail,
        responses={
            401: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def get_style_experiment(
        experiment_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
        limit: int = Query(default=1, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=9_007_199_254_740_991),
    ) -> ExperimentDetail:
        saved = manager.store.experiment(user.id, str(experiment_id), limit=limit, offset=offset)
        if saved is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Experiment not found").model_dump(),
            )
        summary, items, next_offset = saved
        return ExperimentDetail(
            summary=summary, items=manager.views(items, user.id),
            next_offset=next_offset,
            recipe_snapshots=manager.store.recipe_snapshots(user.id, str(experiment_id))
            if offset == 0 else [],
        )

    class CaptionEdit(BaseModel):
        job_id: str = Field(min_length=1, max_length=64)
        # Content tags used as this group's training caption; null restores the derived one.
        caption: str | None = Field(default=None, max_length=3000)

    class CaptionEdits(BaseModel):
        items: list[CaptionEdit] = Field(min_length=1, max_length=3000)

    class CaptionsSaved(BaseModel):
        updated: int

    @app.put(
        "/api/style-experiments/{experiment_id}/captions",
        response_model=CaptionsSaved,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def set_experiment_captions(
        experiment_id: UUID, payload: CaptionEdits,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> CaptionsSaved | JSONResponse:
        # Training-only edits: the export uses them; generation parameters never change.
        entries = []
        for item in payload.items:
            caption = item.caption.strip() if item.caption is not None else None
            if caption == "":
                return error(422, "caption_blank", "Training caption cannot be blank")
            entries.append((item.job_id, caption))
        foreign = manager.store.set_captions(user.id, str(experiment_id), entries)
        if foreign is not None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(
                    code="not_found", message="Group not found in this training set",
                ).model_dump(),
            )
        return CaptionsSaved(updated=len(entries))

    @app.delete(
        "/api/style-experiments/{experiment_id}/discarded-images",
        response_model=DiscardedImagesDeleted,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def delete_discarded_images(
        experiment_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> DiscardedImagesDeleted | JSONResponse:
        outcome = manager.store.begin_discarded_cleanup(user.id, str(experiment_id))
        if outcome is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Training set not found").model_dump(),
            )
        status, targets = outcome
        if status == "unsupported":
            return error(422, "cleanup_unsupported", "Only training-set images can be cleaned up")
        return purge_targets(user, targets)

    def purge_targets(
        user: UserInfo, targets: Sequence[tuple[str, int]],
        result: DiscardedImagesDeleted | None = None,
    ) -> DiscardedImagesDeleted:
        result = result or DiscardedImagesDeleted()
        for job_id, index in targets:
            # Intent is committed first: failures/restarts keep the identity private and
            # leave unfinished physical removals available to an explicit retry.
            thumbnails.discard(job_id)
            try:
                removed = manager.cache.purge_image(job_id, user.id, index)
                manager.store.complete_image_purge(user.id, job_id, index)
            except (OSError, ResultStorageUnavailable, sqlite3.Error):
                result.failed_images += 1
            else:
                if removed:
                    result.deleted_images += 1
                else:
                    result.missing_images += 1
        return result

    @app.delete(
        "/api/style-experiments/{experiment_id}",
        response_model=ExperimentDeleted,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def delete_style_experiment(
        experiment_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> ExperimentDeleted | JSONResponse:
        outcome = manager.store.delete_experiment(user.id, str(experiment_id))
        if outcome is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Experiment not found").model_dump(),
            )
        status, job_ids, images = outcome
        if status == "experiment_active":
            return error(409, "experiment_run_active", "Experiment run is still active")
        if status == "active":
            return error(409, "job_active", "A group of this experiment is still running")
        for job_id in job_ids:
            manager.cache.discard(job_id)
            thumbnails.discard(job_id)
        return ExperimentDeleted(deleted_groups=len(job_ids), deleted_images=images)

    @app.put(
        "/api/style-experiments/{experiment_id}/name",
        status_code=204,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def rename_style_experiment(
        experiment_id: UUID, payload: ExperimentRename,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> None:
        if not manager.store.rename_experiment(user.id, str(experiment_id), payload.name):
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Experiment not found").model_dump(),
            )


    def collection_not_found() -> HTTPException:
        return HTTPException(
            status_code=404,
            detail=ApiError(code="not_found", message="Collection not found").model_dump(),
        )

    def invalid_members(exception: InvalidMembers) -> JSONResponse:
        return error(
            422, "invalid_members",
            f"Collection member is not a training set ({exception.reason}): "
            f"{exception.experiment_id}",
        )

    @app.get(
        "/api/dataset-collections",
        response_model=CollectionPage,
        responses={
            401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def list_dataset_collections(
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> CollectionPage:
        return collections.list(user.id)

    @app.post(
        "/api/dataset-collections",
        status_code=201,
        response_model=CollectionSummary,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def create_dataset_collection(
        payload: CollectionCreate, user: Annotated[UserInfo, Depends(require_user)],
    ) -> CollectionSummary | JSONResponse:
        try:
            return collections.create(
                user.id, payload.name, [str(value) for value in payload.experiment_ids],
            )
        except InvalidMembers as exception:
            return invalid_members(exception)

    @app.patch(
        "/api/dataset-collections/{collection_id}",
        response_model=CollectionSummary,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def update_dataset_collection(
        collection_id: UUID, payload: CollectionUpdate,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> CollectionSummary | JSONResponse:
        try:
            summary = collections.update(
                user.id, str(collection_id), name=payload.name,
                experiment_ids=None if payload.experiment_ids is None
                else [str(value) for value in payload.experiment_ids],
            )
        except InvalidMembers as exception:
            return invalid_members(exception)
        if summary is None:
            raise collection_not_found()
        return summary

    @app.delete(
        "/api/dataset-collections/{collection_id}",
        status_code=204,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def delete_dataset_collection(
        collection_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> None:
        # Only the grouping is removed; member sets and their images stay.
        if not collections.delete(user.id, str(collection_id)):
            raise collection_not_found()

    @app.get(
        "/api/dataset-collections/{collection_id}",
        response_model=CollectionDetail,
        responses={
            401: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def get_dataset_collection(
        collection_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
        limit: int = Query(default=1, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=9_007_199_254_740_991),
    ) -> CollectionDetail:
        saved = collections.page(user.id, str(collection_id), limit=limit, offset=offset)
        if saved is None:
            raise collection_not_found()
        summary, items, next_offset = saved
        return CollectionDetail(
            summary=summary, items=manager.views(items, user.id), next_offset=next_offset,
            recipe_snapshots=collections.recipe_snapshots(
                user.id, [member.id for member in summary.members],
            ) if offset == 0 else [],
        )

    @app.delete(
        "/api/dataset-collections/{collection_id}/discarded-images",
        response_model=DiscardedImagesDeleted,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def delete_collection_discarded_images(
        collection_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> DiscardedImagesDeleted:
        members = collections.members(user.id, str(collection_id))
        if members is None:
            raise collection_not_found()
        result = DiscardedImagesDeleted()
        # Each member set is cleaned independently, exactly like its own cleanup.
        for experiment_id in members:
            outcome = manager.store.begin_discarded_cleanup(user.id, experiment_id)
            if outcome is None or outcome[0] != "ready":
                continue
            purge_targets(user, outcome[1], result)
        return result

    @app.get(
        "/api/generation-results/{job_id}/images/{image_id}",
        response_class=Response,
        responses={
            200: {"content": {"image/png": {}}},
            401: {"model": ApiError},
            404: {"model": ApiError},
            422: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def get_image(
        job_id: str,
        image_id: int,
        request: Request,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> Response:
        job = own_image_job(user, job_id)
        image = (
            manager.cache.image(job_id, user.id, image_id)
            if job.status == "succeeded" and 0 <= image_id < job.image_count
            and not manager.store.is_purged(user.id, job_id, image_id)
            else None
        )
        if image is None or manager.store.is_purged(user.id, job_id, image_id):
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Image not found").model_dump(),
            )
        return private_image_response(
            image.data,
            "image/png",
            if_none_match=request.headers.get("if-none-match"),
            filename=f"generation-{job_id}-{image_id + 1}.png",
        )

    @app.get(
        "/api/generation-results/{job_id}/images/{image_id}/thumbnail",
        response_class=Response,
        responses={
            200: {"content": {"image/webp": {}}},
            401: {"model": ApiError},
            404: {"model": ApiError},
            422: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def get_thumbnail(
        job_id: str,
        image_id: int,
        request: Request,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> Response:
        # Same ownership/expiry rules as the full PNG; a cached preview is only served
        # while the retained original is still available.
        job = own_image_job(user, job_id)
        info = (
            manager.cache.describe(job_id, user.id)
            if job.status == "succeeded" and 0 <= image_id < job.image_count else None
        )
        data = None
        if info is not None and 0 <= image_id < info.image_count and not (
            manager.store.is_purged(user.id, job_id, image_id)
        ):
            def source() -> bytes | None:
                image = manager.cache.image(job_id, user.id, image_id)
                return image.data if image is not None else None

            disk = manager.cache if isinstance(manager.cache, DiskResultStore) else None
            try:
                data = thumbnails.get_or_render(
                    job_id, user.id, image_id, source,
                    read=(lambda: disk.thumbnail(job_id, user.id, image_id)) if disk else None,
                    write=(lambda value: disk.put_thumbnail(job_id, user.id, image_id, value))
                    if disk else None,
                )
            except ThumbnailBusy:
                return error(503, "thumbnail_busy", "Previews are busy", retryable=True)
            except (OSError, ValueError):
                data = None
        if manager.store.is_purged(user.id, job_id, image_id):
            thumbnails.discard(job_id)
            data = None
        if data is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Image not found").model_dump(),
            )
        return private_image_response(
            data,
            "image/webp",
            if_none_match=request.headers.get("if-none-match"),
            filename=f"generation-{job_id}-{image_id + 1}-preview.webp",
        )

    def discard_target(user: UserInfo, job_id: str, image_index: int) -> None:
        job = own_job(user, job_id)
        if job.status != "succeeded" or not 0 <= image_index < job.image_count:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Image not found").model_dump(),
            )

    @app.put(
        "/api/generations/{job_id}/images/{image_index}/discard",
        status_code=204,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def discard_image(
        job_id: str, image_index: int, user: Annotated[UserInfo, Depends(require_user)],
    ) -> None:
        discard_target(user, job_id, image_index)
        manager.store.set_discarded(user.id, job_id, image_index, True)

    @app.delete(
        "/api/generations/{job_id}/images/{image_index}/discard",
        status_code=204,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def restore_image(
        job_id: str, image_index: int, user: Annotated[UserInfo, Depends(require_user)],
    ) -> Response:
        discard_target(user, job_id, image_index)
        if not manager.store.set_discarded(user.id, job_id, image_index, False):
            return error(409, "image_purged", "This image was permanently deleted")
        return Response(status_code=204)

    def set_image_mirror(user: UserInfo, job_id: str, index: int, mirrored: bool) -> Response:
        job = own_job(user, job_id)
        if job.status != "succeeded" or not 0 <= index < job.image_count:
            return error(404, "not_found", "Image not found")
        if job.parameters.experiment is None or job.parameters.experiment.kind != "dataset":
            return error(422, "mirror_dataset_required", "Only training-set images can be mirrored")
        if manager.store.is_purged(user.id, job_id, index):
            return error(409, "image_purged", "This image was permanently deleted")
        info = manager.cache.describe(job_id, user.id)
        if info is None or index >= info.image_count:
            return error(404, "not_found", "Image not found")
        outcome = manager.store.set_mirrored(user.id, job_id, index, mirrored)
        if outcome == "missing":
            return error(404, "not_found", "Image not found")
        if outcome == "unsupported":
            return error(422, "mirror_dataset_required", "Only training-set images can be mirrored")
        if outcome == "purged":
            return error(409, "image_purged", "This image was permanently deleted")
        return Response(status_code=204)

    @app.put(
        "/api/generations/{job_id}/images/{image_index}/mirror",
        status_code=204,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def mirror_image(
        job_id: str, image_index: int, user: Annotated[UserInfo, Depends(require_user)],
    ) -> Response:
        return set_image_mirror(user, job_id, image_index, True)

    @app.delete(
        "/api/generations/{job_id}/images/{image_index}/mirror",
        status_code=204,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def restore_image_orientation(
        job_id: str, image_index: int, user: Annotated[UserInfo, Depends(require_user)],
    ) -> Response:
        return set_image_mirror(user, job_id, image_index, False)

    @app.post(
        "/api/generations/{job_id}/rerun",
        status_code=202,
        response_model=GenerationAccepted,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 429: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def rerun_generation(
        job_id: str, payload: RerunRequest, user: Annotated[UserInfo, Depends(require_user)],
    ) -> GenerationAccepted | JSONResponse:
        # One explicit paid generation: the same frozen dataset group with a new random
        # seed and one sample. The shown image may be marked discarded in the same click.
        job = own_job(user, job_id)
        try:
            parameters = rerun_parameters(job, payload)
        except RerunRefused as refused:
            return rerun_refusal(refused)
        if (unavailable := external_unavailable(manager.lane(job.parameters))) is not None:
            return unavailable
        try:
            new_id = manager.submit(user.id, parameters, create=manager.store.create_rerun)
        except GenerationNotConfigured:
            return error(503, "provider_unavailable", "Image generation is not configured")
        except ResultStorageUnavailable:
            return error(503, "result_storage_unavailable", "Image storage is unavailable")
        except ExperimentConflict:
            return error(409, "experiment_conflict", "Training-set group is not available")
        if new_id is None:
            return error(429, "queue_full", "Generation queue is full", retryable=True)
        if payload.discard_index is not None:
            manager.store.set_discarded(user.id, job.id, payload.discard_index, True)
        return GenerationAccepted(id=new_id, status="queued")

    @app.delete(
        "/api/generations/{job_id}",
        status_code=204,
        responses={
            401: {"model": ApiError},
            403: {"model": ApiError},
            404: {"model": ApiError},
            409: {"model": ApiError},
            422: {"model": ApiError},
            503: {"model": ApiError},
        },
    )
    def delete_generation(job_id: str, user: Annotated[UserInfo, Depends(require_user)]) -> None:
        outcome = manager.store.delete(user.id, job_id)
        if outcome is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Generation not found").model_dump(),
            )
        if outcome == "workflow_in_use":
            return error(409, "workflow_in_use", "Image is retained by a saved workflow")
        if outcome == "active":
            raise HTTPException(
                status_code=409,
                detail=ApiError(
                    code="job_active", message="Generation is still running"
                ).model_dump(),
            )
        if outcome == "experiment_active":
            raise HTTPException(
                status_code=409,
                detail=ApiError(
                    code="experiment_run_active", message="Experiment run is still active",
                ).model_dump(),
            )
        manager.cache.discard(job_id)
        thumbnails.discard(job_id)

    @app.post(
        "/api/tags/search",
        response_model=SearchResults,
        responses={
            401: {"model": ApiError},
            403: {"model": ApiError},
            422: {"model": ApiError},
            429: {
                "model": ApiError,
                "headers": {
                    "Retry-After": {
                        "description": (
                            "Optional on upstream rate limits; delta-seconds or HTTP-date."
                        ),
                        "schema": {"type": "string"},
                    }
                },
            },
            502: {"model": ApiError},
            503: {"model": ApiError},
            504: {"model": ApiError},
        },
    )
    def search_tags(
        payload: SearchRequest, _user: Annotated[UserInfo, Depends(require_user)]
    ) -> SearchResults | JSONResponse:
        try:
            return tag_search.search(payload)
        except SearchFailure as exception:
            response = error(
                exception.status,
                exception.code,
                exception.message,
                retryable=exception.retryable,
            )
            if exception.status == 429 and exception.retry_after is not None:
                response.headers["Retry-After"] = exception.retry_after
            return response

    class Capabilities(BaseModel):
        gpt_image: bool
        gpt_image_model: str | None
        # Server cap for one GPT run's concurrency (NAI_GPT_IMAGE_CONCURRENCY).
        gpt_concurrency_max: int | None = None
        gemini_image: bool = False
        gemini_image_model: str | None = None
        # Server cap for one Gemini run's concurrency (NAI_GEMINI_IMAGE_CONCURRENCY).
        gemini_concurrency_max: int | None = None
        novelai_images: bool = False
        trait_advice: bool = False

    @app.get(
        "/api/capabilities",
        response_model=Capabilities,
        responses={401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError}},
    )
    def capabilities(_user: Annotated[UserInfo, Depends(require_user)]) -> Capabilities:
        available = manager.gpt_provider is not None
        gemini = manager.gemini_provider is not None
        return Capabilities(
            gpt_image=available,
            gpt_image_model=settings.gpt_image_model if available else None,
            gpt_concurrency_max=manager.parallelism("gpt") if available else None,
            gemini_image=gemini,
            gemini_image_model=settings.gemini_image_model if gemini else None,
            gemini_concurrency_max=manager.parallelism("gemini") if gemini else None,
            novelai_images=manager.provider is not None,
            trait_advice=advice_service.runner is not None,
        )

    def reference_error(exception: ReferenceFailure) -> JSONResponse:
        return error(exception.status, exception.code, exception.message)

    @app.get(
        "/api/reference-images",
        response_model=ReferenceImageList,
        responses={401: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError}},
    )
    def list_reference_images(
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> ReferenceImageList:
        return ReferenceImageList(items=references.list(user.id))

    @app.post(
        "/api/reference-images",
        status_code=201,
        response_model=ReferenceImage,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 409: {"model": ApiError},
            413: {"model": ApiError}, 415: {"model": ApiError}, 422: {"model": ApiError},
            503: {"model": ApiError},
        },
        openapi_extra={"requestBody": {"required": True, "content": {
            "image/png": {"schema": {"type": "string", "format": "binary"}},
            "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
        }}},
    )
    async def upload_reference_image(
        request: Request, user: Annotated[UserInfo, Depends(require_user)],
    ) -> ReferenceImage | JSONResponse:
        # Raw image body: no multipart dependency, bounded before decoding anything.
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type not in ("image/png", "image/jpeg"):
            return error(415, "unsupported_media_type", "Upload a PNG or JPEG image")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_REFERENCE_BYTES:
                return error(413, "reference_too_large", "Reference image exceeds 8 MiB")
        try:
            return await asyncio.to_thread(references.add, user.id, bytes(body), source="upload")
        except ReferenceFailure as exception:
            return reference_error(exception)

    class ReferenceFromResult(BaseModel):
        job_id: str = Field(min_length=1, max_length=64)
        image_index: int = Field(ge=0, le=7)

    @app.post(
        "/api/reference-images/from-result",
        status_code=201,
        response_model=ReferenceImage,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def reference_from_result(
        payload: ReferenceFromResult, user: Annotated[UserInfo, Depends(require_user)],
    ) -> ReferenceImage | JSONResponse:
        job = own_job(user, payload.job_id)
        image = (
            manager.cache.image(payload.job_id, user.id, payload.image_index)
            if job.status == "succeeded" and not manager.store.is_purged(
                user.id, payload.job_id, payload.image_index,
            ) else None
        )
        if image is None or manager.store.is_purged(user.id, payload.job_id, payload.image_index):
            return error(404, "not_found", "Image not found or expired")
        try:
            return references.add(user.id, image.data, source="result")
        except ReferenceFailure as exception:
            return reference_error(exception)

    @app.get(
        "/api/reference-images/{image_id}/image",
        response_class=Response,
        responses={
            200: {"content": {"image/png": {}, "image/jpeg": {}}},
            401: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def get_reference_image(
        image_id: UUID,
        request: Request,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> Response:
        found = references.read(user.id, str(image_id))
        if found is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Reference image not found").model_dump(),
            )
        item, data = found
        return private_image_response(
            data,
            item.mime_type,
            if_none_match=request.headers.get("if-none-match"),
            digest=item.sha256,
        )

    @app.get(
        "/api/reference-images/{image_id}/thumbnail",
        response_class=Response,
        responses={
            200: {"content": {"image/webp": {}}},
            401: {"model": ApiError}, 404: {"model": ApiError},
            422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def get_reference_thumbnail(
        image_id: UUID,
        request: Request,
        user: Annotated[UserInfo, Depends(require_user)],
    ) -> Response:
        # Reference bytes never change under one id, so a cached preview stays valid until
        # deletion; ownership is re-checked against the stored image on every request.
        found = references.read(user.id, str(image_id))
        if found is None:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Reference image not found").model_dump(),
            )
        item, original = found
        key = f"reference:{item.id}:{item.sha256}"
        data = thumbnails.get(key, user.id, 0)
        if data is None:
            try:
                data = thumbnails.render(key, user.id, 0, original, formats=("PNG", "JPEG"))
            except ThumbnailBusy:
                return error(503, "thumbnail_busy", "Previews are busy", retryable=True)
            except (OSError, ValueError) as exception:
                raise HTTPException(
                    status_code=404,
                    detail=ApiError(code="not_found", message="Reference image not found")
                    .model_dump(),
                ) from exception
        return private_image_response(
            data,
            "image/webp",
            if_none_match=request.headers.get("if-none-match"),
        )

    @app.delete(
        "/api/reference-images/{image_id}",
        status_code=204,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError},
            409: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError},
        },
    )
    def delete_reference_image(
        image_id: UUID, user: Annotated[UserInfo, Depends(require_user)],
    ) -> None:
        try:
            deleted = references.delete(user.id, str(image_id))
        except ReferenceFailure as exception:
            raise HTTPException(
                status_code=exception.status,
                detail=ApiError(code=exception.code, message=exception.message).model_dump(),
            ) from exception
        if not deleted:
            raise HTTPException(
                status_code=404,
                detail=ApiError(code="not_found", message="Reference image not found").model_dump(),
            )
        thumbnails.discard_prefix(f"reference:{image_id}:")

    class TraitAdviceRequest(BaseModel):
        reference_ids: list[UUID] = Field(min_length=1, max_length=4)
        traits: str = Field(default="", max_length=1000)

    @app.post(
        "/api/reference-images/trait-advice",
        response_model=TraitAdviceResult,
        responses={
            401: {"model": ApiError}, 403: {"model": ApiError}, 422: {"model": ApiError},
            429: {"model": ApiError}, 502: {"model": ApiError}, 503: {"model": ApiError},
            504: {"model": ApiError},
        },
    )
    async def trait_advice(
        payload: TraitAdviceRequest, user: Annotated[UserInfo, Depends(require_user)],
    ) -> TraitAdviceResult | JSONResponse:
        if len(set(payload.reference_ids)) != len(payload.reference_ids):
            return error(422, "validation_error", "Duplicate reference image")
        images = []
        for reference_id in payload.reference_ids:
            found = await asyncio.to_thread(references.read, user.id, str(reference_id))
            if found is None:
                return error(422, "reference_not_found", "Reference image not found")
            images.append(found[1])
        try:
            return await advice_service.advise(
                trait_advice_text(payload.traits), images=images, timeout=TRAIT_TIMEOUT_SECONDS,
            )
        except AdviceFailure as exception:
            return error(
                exception.status, exception.code, exception.message,
                retryable=exception.retryable,
            )

    @app.post(
        "/api/advice",
        response_model=AdviceResult,
        responses={
            401: {"model": ApiError},
            403: {"model": ApiError},
            422: {"model": ApiError},
            429: {"model": ApiError},
            502: {"model": ApiError},
            503: {"model": ApiError},
            504: {"model": ApiError},
        },
    )
    async def advise(
        payload: AdviceRequest, _user: Annotated[UserInfo, Depends(require_user)]
    ) -> AdviceResult | JSONResponse:
        try:
            return await advice_service.advise(payload.input)
        except AdviceFailure as exception:
            return error(
                exception.status,
                exception.code,
                exception.message,
                retryable=exception.retryable,
            )

    register_dataset_review_routes(
        app, dataset_review, require_user=require_user, error_model=ApiError,
        error=error,
    )
    register_glossary_routes(
        app, glossary, require_user=require_user, error_model=ApiError,
        error=error,
    )
    register_workflow_routes(
        app, workflows, workflow_service, require_user=require_user, error_model=ApiError,
        thumbnails=thumbnails, gpt_model=lambda: settings.gpt_image_model,
        gemini_model=lambda: settings.gemini_image_model,
    )
    register_comfy_routes(
        app, comfy_keys, comfy_servers, comfy_profiles, comfy_provisioning,
        comfy_templates, comfy_runs, comfy_loras, require_user=require_user,
        error_model=ApiError, thumbnails=thumbnails,
        characters=comfy_characters, poses=comfy_poses, connect=comfy_connect,
        drafts=comfy_drafts, training=comfy_training, colab=colab,
        styles=comfy_styles, autos=comfy_autos,
        uploads=comfy_uploads, training_sets=comfy_training_sets,
        pose_renders=comfy_pose_renders, poses3d=comfy_poses3d,
    )


def _compiled_routes() -> tuple[Any, ...]:
    global _COMPILED_ROUTES
    if _COMPILED_ROUTES is not None:
        return _COMPILED_ROUTES
    with _ROUTES_LOCK:
        if _COMPILED_ROUTES is None:
            scratch = FastAPI(title="NovelAI Workspace API")
            proxy_container = _AppContainer(
                **{item.name: _ServiceSlot(item.name) for item in fields(_AppContainer)}
            )
            Context().run(_register_api_routes, scratch, proxy_container)
            _COMPILED_ROUTES = tuple(
                route for route in scratch.router.routes
                if getattr(route, "path", "").startswith("/api/")
            )
    return _COMPILED_ROUTES


def create_app(
    settings: Settings | None = None,
    database: Database | None = None,
    *,
    image_provider: ImageProvider | None = None,
    result_cache: ResultStore | None = None,
    tag_search: TagSearch | None = None,
    advice_runner: AdviceRunner | None = None,
    balance_provider: BalanceProvider | None = None,
    gpt_image_provider: ImageProvider | None = None,
    gemini_image_provider: ImageProvider | None = None,
    comfy_connector: RemoteConnector | None = None,
    colab_host: ColabHost | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    database = database or Database(settings.sqlite_path)
    limiter = LoginLimiter()
    if image_provider is None and settings.novelai_mcp_token is not None:
        image_provider = NovelAiMcpProvider(settings.novelai_mcp_url, settings.novelai_mcp_token)
    if gpt_image_provider is None and settings.gpt_image_api_key and settings.gpt_image_endpoint:
        gpt_image_provider = GptImageProvider(
            settings.gpt_image_endpoint, settings.gpt_image_api_key, settings.gpt_image_model,
        )
    if gemini_image_provider is None and settings.gemini_image_enabled:
        gemini_image_provider = GeminiImageProvider(
            settings.gemini_relay_url, settings.gemini_relay_token, settings.gemini_image_model,
        )
    manager = GenerationManager(
        database, image_provider, cache=result_cache, gpt_provider=gpt_image_provider,
        gpt_parallelism=settings.gpt_image_concurrency,
        gemini_provider=gemini_image_provider,
        gemini_parallelism=settings.gemini_image_concurrency,
    )
    experiments = StyleExperimentService(database, manager)
    thumbnails = ThumbnailCache()
    snapshots = PromptSnapshotStore(database)
    recipes = RecipeStore(database)
    references = ReferenceImageStore(database)
    tag_search = tag_search or TagSearch(
        settings.tag_search_url, settings.public_origin, settings.tag_search_key
    )
    if advice_runner is None and settings.codex_api_key:
        advice_runner = CodexAdviceRunner(
            settings.codex_api_key,
            base_url=settings.codex_base_url,
            model=settings.codex_model,
        )
    advice_service = AdviceService(advice_runner)
    workflows = WorkflowStore(database, manager, experiments.store)
    workflow_service = WorkflowService(workflows, advice_service)
    if balance_provider is None and settings.novelai_mcp_token:
        balance_provider = NovelAiMcpBalanceProvider(
            settings.novelai_mcp_url, settings.novelai_mcp_token,
        )
    balance_service = BalanceService(balance_provider)
    comfy_keys = KeyStore(key_root(database.path))
    comfy_connector = comfy_connector or AsyncsshConnector(comfy_keys)
    colab = ColabService(settings.comfy_colab_owner_id, colab_host or ColabHost(), database,
                         connector=comfy_connector)
    comfy_servers = ServerService(ServerStore(database, comfy_keys), comfy_connector, colab=colab)
    comfy_profiles = ProfileStore(database)
    comfy_loras = LoraLibrary(lora_root(database.path))
    comfy_provisioning = ProvisionService(
        database, comfy_servers.store, comfy_profiles, comfy_connector, loras=comfy_loras,
        lora_drive=settings.comfy_lora_drive, colab=colab,
    )
    comfy_templates = TemplateStore(database)
    comfy_characters = CharacterPresetStore(database)
    comfy_poses = PosePresetStore(database)
    comfy_drafts = SceneDraftStore(database)
    def read_owner_image(user_id: str, job_id: str, index: int) -> bytes | None:
        image = manager.cache.image(job_id, user_id, index)
        return image.data if image is not None else None

    comfy_uploads = BaseUploadStore(database, database.path.parent / UPLOAD_DIRECTORY)
    comfy_pose_renders = PoseRenderStore(database.path.parent / POSE_RENDER_DIRECTORY)
    comfy_poses3d = Pose3DPresetStore(database.path.parent / POSE3D_PRESET_DIRECTORY)
    comfy_runs = RunService(
        database, RunStore(database, comfy_servers.store, comfy_templates), comfy_servers.store,
        comfy_connector, ComfyImageStore(database.path.parent / IMAGE_DIRECTORY),
        characters=comfy_characters, base_reader=read_owner_image, uploads=comfy_uploads,
        pose_renders=comfy_pose_renders,
        sync_missing_loras=comfy_provisioning.sync_missing_loras, colab=colab,
    )
    comfy_connect = ConnectService(comfy_servers, comfy_keys, comfy_provisioning,
                                   comfy_characters, comfy_loras, colab=colab)

    comfy_autos = AutoBaseService(manager, comfy_runs, comfy_characters)
    comfy_training_sets = TrainingSetStore(database, database.path.parent / SET_DIRECTORY)
    comfy_training = TrainingService(
        database, comfy_servers.store, comfy_connector, comfy_loras, comfy_characters,
        comfy_provisioning, read_owner_image, training_sets=comfy_training_sets,
        retention=LoraRetention(comfy_loras) if settings.comfy_lora_retention else None,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if database.check_ready():
            try:
                prune_sessions(database)
            except sqlite3.OperationalError:
                pass
            manager.start()
            experiments.start()
            workflow_service.start()
            comfy_provisioning.start()
            comfy_runs.start()
            comfy_training.start()
            comfy_training_sets.sweep()
        try:
            yield
        finally:
            await colab.close()
            await comfy_training.stop()
            await comfy_autos.stop()
            await comfy_runs.stop()
            await comfy_provisioning.stop()
            await workflow_service.stop()
            await asyncio.to_thread(experiments.stop)
            await asyncio.to_thread(manager.stop)
            await balance_service.close()
            if isinstance(image_provider, NovelAiMcpProvider):
                await asyncio.to_thread(image_provider.close)
            if isinstance(advice_runner, CodexAdviceRunner):
                await advice_runner.close()

    app = FastAPI(title="NovelAI Workspace API", lifespan=lifespan)
    app.state.database = database
    app.state.generations = manager
    app.state.experiments = experiments
    app.state.thumbnails = thumbnails
    app.state.balance = balance_service
    app.state.workflows = workflows
    app.state.workflow_service = workflow_service

    @app.exception_handler(WorkflowFailure)
    async def workflow_error(_request: Request, exception: WorkflowFailure) -> JSONResponse:
        return error(exception.status, exception.code, exception.message,
                     retryable=exception.retryable)

    @app.exception_handler(ComfyFailure)
    async def comfy_error(_request: Request, exception: ComfyFailure) -> JSONResponse:
        if not exception.extra:
            return error(exception.status, exception.code, exception.message,
                         retryable=exception.retryable)
        content = ApiError(code=exception.code, message=exception.message,
                           retryable=exception.retryable).model_dump()
        return JSONResponse(status_code=exception.status, content={**content, **exception.extra},
                            headers={"Cache-Control": "no-store"})

    @app.exception_handler(RequestValidationError)
    async def validation_error(
        request: Request, exception: RequestValidationError
    ) -> JSONResponse:
        if request.url.path.startswith("/api/glossary") and exception.errors():
            first = exception.errors()[0]
            where = ".".join(str(part) for part in first.get("loc", ())[1:])
            message = str(first.get("msg", "Invalid glossary entry")).removeprefix(
                "Value error, "
            )
            return error(
                422, "glossary_invalid",
                f"{where}: {message}"[:500] if where else message[:500],
            )
        if request.url.path.startswith("/api/dataset-recipes") and exception.errors():
            # Recipe editors need the JSON path of the first problem. Recipes are the
            # caller's own data, so echoing paths and messages discloses nothing new.
            first = exception.errors()[0]
            where = ".".join(str(part) for part in first.get("loc", ())[1:])
            message = str(first.get("msg", "Invalid recipe")).removeprefix("Value error, ")
            return error(422, "recipe_invalid", f"{where}: {message}"[:500] if where
                         else message[:500])
        path = request.url.path
        if exception.errors() and (path == "/api/dataset-review-tag-filter" or (
                path.startswith("/api/dataset-review-requests/")
                and path.endswith("/tag-filter"))):
            # Tag filter editors need the first problem and its 1-based pattern number;
            # the patterns are the owner's own input.
            first = exception.errors()[0]
            location = first.get("loc", ())
            if len(location) > 1 and location[0] == "body" and location[1] == "patterns":
                message = str(first.get("msg", "Invalid pattern")).removeprefix("Value error, ")
                content = ApiError(code="tag_filter_invalid", message=message[:500]).model_dump()
                content["pattern_no"] = (int(location[2]) + 1 if len(location) > 2
                                         and isinstance(location[2], int) else None)
                return JSONResponse(status_code=422, content=content,
                                    headers={"Cache-Control": "no-store"})
        if path == "/api/dataset-review-requests" and exception.errors():
            # Imported review requests are the owner's own scorer output: name the first
            # problem and every invalid item number (1-based, as stored) so it can be fixed.
            numbers = sorted({
                int(location[2]) + 1 for problem in exception.errors()
                if len(location := problem.get("loc", ())) > 2
                and location[:2] == ("body", "items") and isinstance(location[2], int)
            })
            first = exception.errors()[0]
            where = ".".join(str(part) for part in first.get("loc", ())[1:])
            message = str(first.get("msg", "Invalid request")).removeprefix("Value error, ")
            content = ApiError(
                code="review_request_invalid",
                message=(f"{where}: {message}" if where else message)[:500],
            ).model_dump()
            content["items"] = [{"item_no": number, "reason": "invalid"}
                                for number in numbers[:100]]
            content["invalid_count"] = len(numbers)
            return JSONResponse(status_code=422, content=content,
                                headers={"Cache-Control": "no-store"})
        return error(422, "validation_error", "Invalid request")

    @app.exception_handler(sqlite3.Error)
    async def database_error(_request: Request, _exception: sqlite3.Error) -> JSONResponse:
        return error(503, "not_ready", "Database unavailable", retryable=True)

    @app.middleware("http")
    async def enforce_origin(request: Request, call_next: Callable) -> Response:
        if request.url.path.startswith("/api/") and request.method not in {
            "GET", "HEAD", "OPTIONS"
        }:
            if request.headers.get("origin") != settings.public_origin:
                return error(403, "forbidden_origin", "Invalid request origin")
        response = await call_next(request)
        renewed_session = getattr(request.state, "renew_session", None)
        if (
            renewed_session
            and response.status_code < 400
            and not (request.method == "DELETE" and request.url.path == "/api/auth/session")
        ):
            _set_session_cookie(response, renewed_session)
        if request.url.path.startswith("/api/") and (
            response.status_code not in (200, 304) or "cache-control" not in response.headers
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exception: HTTPException) -> JSONResponse:
        if isinstance(exception.detail, dict) and "code" in exception.detail:
            return JSONResponse(
                status_code=exception.status_code,
                content=exception.detail,
                headers={"Cache-Control": "no-store"},
            )
        return error(exception.status_code, "request_error", "Request failed")

    collections = CollectionStore(manager.store.database, manager.store)
    dataset_review = DatasetReviewStore(database)
    glossary = TagGlossaryStore(database)
    comfy_styles = StylePresetStore(database)
    preferences = UserPreferencesStore(database.path.parent / PREFERENCES_DIRECTORY)
    container = _AppContainer(
        settings=settings,
        database=database,
        limiter=limiter,
        manager=manager,
        experiments=experiments,
        thumbnails=thumbnails,
        snapshots=snapshots,
        recipes=recipes,
        references=references,
        collections=collections,
        tag_search=tag_search,
        advice_service=advice_service,
        balance_service=balance_service,
        workflows=workflows,
        workflow_service=workflow_service,
        dataset_review=dataset_review,
        glossary=glossary,
        comfy_keys=comfy_keys,
        comfy_servers=comfy_servers,
        comfy_profiles=comfy_profiles,
        comfy_provisioning=comfy_provisioning,
        comfy_templates=comfy_templates,
        comfy_runs=comfy_runs,
        comfy_loras=comfy_loras,
        comfy_characters=comfy_characters,
        comfy_poses=comfy_poses,
        comfy_connect=comfy_connect,
        comfy_drafts=comfy_drafts,
        colab=colab,
        comfy_training=comfy_training,
        comfy_styles=comfy_styles,
        comfy_autos=comfy_autos,
        comfy_uploads=comfy_uploads,
        comfy_training_sets=comfy_training_sets,
        comfy_pose_renders=comfy_pose_renders,
        comfy_poses3d=comfy_poses3d,
        preferences=preferences,
    )
    app.state.container = container
    app.state.comfy_provisioning = comfy_provisioning
    app.state.comfy_runs = comfy_runs
    app.state.comfy_training = comfy_training
    app.add_middleware(_ContainerMiddleware, container=container)
    app.router.routes.extend(_compiled_routes())
    return app


app = create_app()
