"""Full-auto NovelAI base scenes: NovelAI draws the base, then each image is repainted.

``POST /api/comfy/scene-autos`` takes a scene with ``novelai`` set and no ``base``. The
character prompts are built from the figures (SD weights -> NovelAI weights, LoRA
triggers removed) at the centres of their regions, the NovelAI job is submitted through
the generation manager, and a background task waits for it. Each resulting image becomes
one scene run (``ComfyScene.base`` = that image, regions re-split by detected faces).

Pending chains live in memory: an API restart interrupts the NovelAI job too (it is
marked ``outcome_unknown``), and its images, if any, can still be sent to repaint by hand.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..generations import (
    CharacterPrompt,
    GenerationNotConfigured,
    GenerationRequest,
    ResultStorageUnavailable,
)
from .runs import ComfySceneRunCreate
from .scene import (
    _POSITIONS,
    ComfyScene,
    ComfySceneBase,
    ComfySceneRegion,
    base_regions,
    figure_region,
    split_tags,
)
from .servers import ComfyFailure

logger = logging.getLogger(__name__)
MAX_CHAINS_PER_USER = 20
POLL_SECONDS = 2.0
KEEP_SECONDS = 6 * 3600
_SD_WEIGHT = re.compile(r"^\((.+):(-?\d+(?:\.\d+)?)\)$")


class ComfySceneAutoCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: uuid.UUID
    server_id: uuid.UUID
    name: str | None = Field(None, max_length=80)
    scene: ComfyScene


class ComfySceneAutoView(BaseModel):
    id: str
    name: str
    server_id: str
    status: Literal["generating", "repainting", "completed", "failed"]
    generation_id: str | None
    image_count: int
    run_ids: list[str]
    error_code: str | None = None
    error_message: str | None = None
    created_at: int
    updated_at: int


class ComfySceneAutoList(BaseModel):
    items: list[ComfySceneAutoView]


@dataclass
class _Chain:
    view: ComfySceneAutoView
    user_id: str
    scene: ComfyScene
    task: asyncio.Task | None = field(default=None, repr=False)


def sd_to_novelai(text: str, drop: set[str] = frozenset()) -> str:
    """``(tag:1.4)`` -> ``1.4::tag::``; tags in ``drop`` (LoRA triggers) are removed."""
    out = []
    for tag in split_tags(text.replace(_POSITIONS, "")):
        match = _SD_WEIGHT.match(tag)
        name = (match[1] if match else tag).strip()
        if not name or name.lower() in drop:
            continue
        if match and abs(float(match[2]) - 1) > 0.005:
            out.append(f"{float(match[2]):g}::{name}::")
        else:
            out.append(name)
    return ", ".join(out)


def novelai_request(scene: ComfyScene, presets: dict) -> GenerationRequest:
    """The NovelAI generation for a full-auto scene (validated like a user request)."""
    settings = scene.novelai
    assert settings is not None
    if not 1 <= len(scene.figures) <= 6:
        raise ComfyFailure(422, "comfy_scene_auto_figures", "NovelAI 自动底图需要 1-6 个人物")
    if scene.canvas.w % 64 or scene.canvas.h % 64 or max(scene.canvas.w, scene.canvas.h) > 2048:
        raise ComfyFailure(422, "comfy_scene_auto_size",
                           "NovelAI 底图的宽高必须是 64 的倍数且不超过 2048")
    triggers = {preset.trigger.strip().lower() for preset in presets.values() if preset.trigger}
    regions = [figure_region(figure) for figure in scene.figures]
    fallback = base_regions(scene.figures)
    characters = []
    for index, figure in enumerate(scene.figures):
        preset = presets.get(str(figure.character_preset)) if figure.character_preset else None
        prompt = sd_to_novelai(figure.prompt or (preset.positive if preset else ""), triggers)
        if not prompt:
            raise ComfyFailure(422, "comfy_scene_auto_prompt",
                               f"人物 {index + 1} 没有提示词，也没有角色预设特征")
        region = regions[index] or fallback[index]
        x = 0.5 if len(scene.figures) == 1 else region.x + region.w / 2
        y = 0.5 if len(scene.figures) == 1 else region.y + region.h / 2
        characters.append(CharacterPrompt(prompt=prompt, x=round(min(0.9, max(0.1, x)), 3),
                                          y=round(min(0.9, max(0.1, y)), 3)))
    return GenerationRequest(
        positive_prompt=sd_to_novelai(scene.base_prompt, triggers),
        style_prompt=settings.style_prompt, character_prompts=characters,
        negative_prompt=settings.negative_prompt, model=settings.model,
        width=scene.canvas.w, height=scene.canvas.h, steps=settings.steps,
        cfg_scale=settings.cfg_scale, sampler=settings.sampler,
        sample_count=settings.sample_count, quality=settings.quality,
    )


def centre_strips(scene: ComfyScene) -> list[ComfySceneRegion]:
    """Non-overlapping full-height strips split halfway between the figure centres (the
    repaint regions before face detection refines them)."""
    fallback = base_regions(scene.figures)
    centres = [(region.x + region.w / 2) for region in
               (figure_region(figure) or fallback[index]
                for index, figure in enumerate(scene.figures))]
    order = sorted(range(len(centres)), key=lambda i: centres[i])
    ranked = [centres[i] for i in order]
    edges = [0.0, *(round((a + b) / 2, 4) for a, b in zip(ranked, ranked[1:], strict=False)),
             1.0]
    strips: list[ComfySceneRegion] = [fallback[0]] * len(centres)
    for rank, index in enumerate(order):
        strips[index] = ComfySceneRegion(x=edges[rank], y=0,
                                         w=round(edges[rank + 1] - edges[rank], 4), h=1)
    return strips


class AutoBaseService:
    def __init__(self, manager, runs, characters):
        self._manager = manager
        self._runs = runs
        self._characters = characters
        self._chains: dict[str, _Chain] = {}

    def _prune(self) -> None:
        cutoff = time.time() - KEEP_SECONDS
        for key, chain in list(self._chains.items()):
            if chain.view.status in ("completed", "failed") and chain.view.updated_at < cutoff:
                self._chains.pop(key, None)

    def list(self, user_id: str) -> list[ComfySceneAutoView]:
        self._prune()
        views = [chain.view for chain in self._chains.values() if chain.user_id == user_id]
        return sorted(views, key=lambda view: view.created_at, reverse=True)

    async def create(self, user_id: str, payload: ComfySceneAutoCreate) -> ComfySceneAutoView:
        chain_id = str(payload.id)
        existing = self._chains.get(chain_id)
        if existing is not None:
            if existing.user_id != user_id:
                raise ComfyFailure(409, "comfy_run_conflict", "Run id already used")
            return existing.view
        scene = payload.scene
        if scene.novelai is None or scene.base is not None:
            raise ComfyFailure(422, "comfy_scene_auto_required",
                               "Full-auto scenes need NovelAI settings and no base image")
        active = sum(1 for chain in self._chains.values() if chain.user_id == user_id
                     and chain.view.status in ("generating", "repainting"))
        if active >= MAX_CHAINS_PER_USER:
            raise ComfyFailure(409, "comfy_run_limit", "Too many unfinished runs")
        # The server must exist and be usable before NovelAI work is spent.
        await asyncio.to_thread(self._runs._servers.target, user_id, str(payload.server_id))
        presets = await asyncio.to_thread(self._characters.resolve, user_id, {
            str(figure.character_preset) for figure in scene.figures
            if figure.character_preset is not None})
        request = novelai_request(scene, presets)
        if not self._manager.lane_ready("novelai"):
            raise ComfyFailure(503, "novelai_paused", "NovelAI 暂时不可用，请稍后再试",
                               retryable=True)
        try:
            job_id = await asyncio.to_thread(self._manager.submit, user_id, request)
        except GenerationNotConfigured:
            raise ComfyFailure(503, "generation_not_configured",
                               "NovelAI 生成服务未配置") from None
        except ResultStorageUnavailable:
            raise ComfyFailure(503, "result_storage_unavailable",
                               "Not enough storage for the run", retryable=True) from None
        if job_id is None:
            raise ComfyFailure(429, "queue_full", "NovelAI 队列已满，请稍后再试", retryable=True)
        now = int(time.time())
        view = ComfySceneAutoView(
            id=chain_id, name=(payload.name or "").strip() or "NovelAI 自动底图",
            server_id=str(payload.server_id), status="generating", generation_id=job_id,
            image_count=request.sample_count, run_ids=[], created_at=now, updated_at=now)
        chain = _Chain(view=view, user_id=user_id, scene=scene)
        self._chains[chain_id] = chain
        chain.task = asyncio.create_task(self._follow(chain))
        return view

    def _set(self, chain: _Chain, **changes) -> None:
        chain.view = chain.view.model_copy(update={**changes, "updated_at": int(time.time())})

    async def _follow(self, chain: _Chain) -> None:
        try:
            await self._wait_for_novelai(chain)
            if chain.view.status == "failed":
                return
            await self._repaint(chain)
        except asyncio.CancelledError:
            raise
        except Exception as exception:  # noqa: BLE001 - surfaced on the chain
            logger.exception("Full-auto scene %s failed", chain.view.id)
            message = exception.message if isinstance(exception, ComfyFailure) else str(exception)
            code = exception.code if isinstance(exception, ComfyFailure) else "internal_error"
            self._set(chain, status="failed", error_code=code, error_message=message[:300])

    async def _wait_for_novelai(self, chain: _Chain) -> None:
        job_id = chain.view.generation_id
        while True:
            job = await asyncio.to_thread(self._manager.store.get, chain.user_id, job_id)
            if job is not None and job.status == "succeeded":
                return
            if job is None or job.status == "failed":
                code = job.error_code if job is not None else "outcome_unknown"
                self._set(chain, status="failed", error_code=code or "provider_error",
                          error_message="NovelAI 生成底图失败")
                return
            if not self._manager.is_inflight(job_id):
                job = await asyncio.to_thread(self._manager.store.get, chain.user_id, job_id)
                if job is not None and job.status in ("succeeded", "failed"):
                    continue
                self._set(chain, status="failed", error_code="outcome_unknown",
                          error_message="NovelAI 生成结果未知")
                return
            await asyncio.sleep(POLL_SECONDS)

    async def _repaint(self, chain: _Chain) -> None:
        settings = chain.scene.novelai
        assert settings is not None
        self._set(chain, status="repainting")
        run_ids: list[str] = []
        for index in range(chain.view.image_count):
            base = ComfySceneBase(generation_id=uuid.UUID(chain.view.generation_id),
                                  image_index=index, denoise=settings.denoise,
                                  upscale=settings.upscale,
                                  upscale_denoise=settings.upscale_denoise,
                                  upscale_model=settings.upscale_model,
                                  repaint_mode=settings.repaint_mode)
            figures = chain.scene.figures
            regions = centre_strips(chain.scene) if len(figures) > 1 else [None]
            scene = chain.scene.model_copy(update={
                "base": base,
                "figures": [figure.model_copy(update={"region": region, "joints": [None] * 18,
                                                      "mask": None})
                            for figure, region in zip(figures, regions, strict=True)],
            })
            name = chain.view.name if chain.view.image_count == 1 \
                else f"{chain.view.name} #{index + 1}"
            detail = await self._runs.create_scene(chain.user_id, ComfySceneRunCreate(
                id=uuid.uuid5(uuid.UUID(chain.view.id), str(index)),
                server_id=uuid.UUID(chain.view.server_id), name=name[:80], scene=scene))
            run_ids.append(detail.id)
            self._set(chain, run_ids=list(run_ids))
        self._set(chain, status="completed")

    async def stop(self) -> None:
        tasks = [chain.task for chain in self._chains.values() if chain.task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
