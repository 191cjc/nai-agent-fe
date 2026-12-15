"""Scene builder: a scene spec (skeletons + characters + settings) compiled into a ComfyUI graph.

The compiled graph reproduces the workflow verified on 2026-11-17..20 (see the task
fixtures ``verified_*.json``): checkpoint -> style LoRA -> character LoRAs (model only,
chained) -> ``CLIPNegPip`` -> per-figure prompts + ``LatentToMaskBB`` regions ->
``AttentionCouplePPM`` -> OpenPose ``ControlNetApplyAdvanced`` -> KSampler -> repaint
(T4: upscale + style-only passes; regional: reduced character LoRAs + second coupling;
or off) -> SaveImage, optionally also saving the first pass.

A one-figure scene skips the coupling and merges the figure prompt into the main
prompt; a zero-figure scene is plain txt2img without ControlNet. Character LoRAs are
always model-only (text-encoder parts of several character LoRAs interfere; the
single-figure verified job used ``LoraLoader`` at 1.0 for its one character, which
this compiler deliberately does not reproduce).

Everything here is pure: no storage, network or randomness.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageFilter
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .feature_conflicts import GROUP_TAG as _GROUP_TAG
from .feature_conflicts import bare, conflict_tags
from .loras import FILE_NAME as LORA_FILE_NAME

QUALITY = "masterpiece, best quality, newest, absurdres, highres"
DEFAULT_NEGATIVE = (
    "worst quality, old, early, low quality, lowres, signature, username, bad id, bad hands, "
    "mutated hands, extra arms, extra legs, fused bodies, multiple views"
)
DEFAULT_CHECKPOINT = "NoobAI-XL-v1.1.safetensors"
DEFAULT_CONTROLNET = "noob_openpose_pre.safetensors"
DEFAULT_CANNY_CONTROLNET = "noob_sdxl_controlnet_canny.fp16.safetensors"
# NovelAI-base upscale pass: model 4x, then scale down to the target (sharper lines than
# interpolation, 12-01 A/B). CC BY-NC-SA; the site is non-commercial.
DEFAULT_UPSCALE_MODEL = "4x-AnimeSharp.safetensors"
DEFAULT_STYLE_LORA = "aoqistyle.safetensors"
ANIMA_CHECKPOINT = "anima-base-v1.0.safetensors"
ANIMA_CLIP = "qwen_3_06b_base.safetensors"
ANIMA_VAE = "qwen_image_vae.safetensors"
ANIMA_STYLE_LORA = "aoqistyle_anima_1208.safetensors"
ANIMA_LLLITE_ANY = "anima-lllite-any-test-like-v2.safetensors"
ANIMA_LLLITE_INPAINT = "anima-lllite-inpainting-v2.safetensors"
ANIMA_3DPOSE_OUTLINE = "anima_3dpose_outline_7000.safetensors"
ANIMA_3DPOSE_0PX = "anima_3dpose_6200.safetensors"
POSE3D_BONES = frozenset({
    "hips", "spine", "chest", "upperChest", "neck", "head",
    "leftEye", "rightEye", "jaw",
    "leftShoulder", "leftUpperArm", "leftLowerArm", "leftHand",
    "rightShoulder", "rightUpperArm", "rightLowerArm", "rightHand",
    "leftUpperLeg", "leftLowerLeg", "leftFoot", "leftToes",
    "rightUpperLeg", "rightLowerLeg", "rightFoot", "rightToes",
    "leftThumbMetacarpal", "leftThumbProximal", "leftThumbDistal",
    "leftIndexProximal", "leftIndexIntermediate", "leftIndexDistal",
    "leftMiddleProximal", "leftMiddleIntermediate", "leftMiddleDistal",
    "leftRingProximal", "leftRingIntermediate", "leftRingDistal",
    "leftLittleProximal", "leftLittleIntermediate", "leftLittleDistal",
    "rightThumbMetacarpal", "rightThumbProximal", "rightThumbDistal",
    "rightIndexProximal", "rightIndexIntermediate", "rightIndexDistal",
    "rightMiddleProximal", "rightMiddleIntermediate", "rightMiddleDistal",
    "rightRingProximal", "rightRingIntermediate", "rightRingDistal",
    "rightLittleProximal", "rightLittleIntermediate", "rightLittleDistal",
})
ANIMA_QUALITY = "masterpiece, best quality, score_7, safe"
ANIMA_NEGATIVE = (
    "worst quality, low quality, score_1, score_2, score_3, artist name, blurry, "
    "jpeg artifacts, chromatic aberration, bad hands, extra arms, extra legs, bad anatomy"
)
MAX_TEXT = 20_000
MAX_FIGURES = 16
JOINTS = 18
SEED_MAX = 2**64 - 1

# COCO-18 limb table (1-based joint pairs) and colours used by the OpenPose
# preprocessor; identical to the reference pose scripts and the browser preview.
LIMBS = (
    (2, 3), (2, 6), (3, 4), (4, 5), (6, 7), (7, 8), (2, 9), (9, 10), (10, 11), (2, 12),
    (12, 13), (13, 14), (2, 1), (1, 15), (15, 17), (1, 16), (16, 18),
)
COLORS = (
    (255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0), (85, 255, 0),
    (0, 255, 0), (0, 255, 85), (0, 255, 170), (0, 255, 255), (0, 170, 255), (0, 85, 255),
    (0, 0, 255), (85, 0, 255), (170, 0, 255), (255, 0, 255), (255, 0, 170), (255, 0, 85),
)
# Body/head joints used for automatic region boxes (arms excluded: they reach into
# neighbours' regions in hugs).
REGION_JOINTS = (0, 1, 2, 5, 8, 9, 11, 12, 14, 15, 16, 17)
REGION_PAD_X = 0.07
REGION_PAD_TOP = 0.1
REGION_PAD_BOTTOM = 0.08
DEFAULT_LINE_WIDTH = 1 / 64  # of the canvas height; equals the verified 1216x832 duo
_SAMPLERS = re.compile(r"^[a-z0-9_]{1,64}$")
_HAIR = re.compile(
    r"^(?:(?:light|dark|very light|platinum|pale) )?"
    r"(?:white|black|brown|blonde|red|blue|green|pink|purple|silver|grey|gray|orange|aqua)"
    r" hair$"
)
_POSITIONS = "{positions}"

# Fixed node ids. Figure i (1-based) uses 1000+i (LoRA), 1100+i (prompt), 1200+i (mask),
# and 1300/1400/1500+i for the regional repaint copies, so any figure count fits.
# A figure with a character LoRA also gets its text-encoder half for its own prompts:
# LoraLoader "{1000+i}c" (strength_model 0) on the style clip, plus CLIPNegPip "{1000+i}n"
# in skeleton scenes; regional repaint "{1300+i}c" / "{1300+i}n" on the repaint clip.
CKPT, LATENT, BASE_TEXT, NEGATIVE_TEXT, FIRST_SAMPLER, DECODE, SAVE = (
    "4", "5", "6", "7", "3", "8", "9")
STYLE, NEGPIP, BASE_MASK, COUPLE = "11", "14", "40", "50"
REPAINT_STYLE, REPAINT_TEXT, REPAINT_NEGATIVE = "60", "61", "62"
FIRST_DECODE, FIRST_SAVE, UPSCALE, ENCODE = "80", "81", "82", "83"
UPSCALE_LOADER, UPSCALE_WITH_MODEL = "84", "85"
REPAINT_SAMPLER_BASE = 88
REPAINT_LORA_BASE = 1601  # T4 repaint character LoRA of figure i (0-based): 1601 + i
R_NEGPIP, R_TEXT, R_NEGATIVE, R_BASE_MASK, R_COUPLE = "110", "111", "112", "113", "114"
CN_LOADER, POSE_IMAGE, CN_APPLY = "140", "141", "142"
# Structure lock of NovelAI-base repaints: Canny ControlNet 150 + Canny of the base 151;
# ControlNetApplyAdvanced 1102{pass} (one figure), 2002{pass} (regional base pipe) and
# 2100 + 10 * i + 7{pass} (figure i, 0-based); pass = "" first, "u" upscale pass.
CN_CANNY, CANNY = "150", "151"
BASE_IMAGE, BASE_ENCODE = "20", "21"
MASK_CELL = 8  # brush grid cell in canvas pixels (= one latent cell)
MASK_BASE = 2300  # LoadImageMask of figure i (0-based): 2300 + i
# Face detailer: detector 300, SEGS 301; the i-th face from the left (0-based) uses
# 3000 + 10 * i + 1 (filter), +2/+3 (texts), +4 (detailer); skeleton scenes add figure i's
# own character LoRA as 3000 + 10 * i + 5.
FACE_DETECTOR, FACE_SEGS, FACE_BASE = "300", "301", 3000
# Face pairing: size of the detected image and an empty canvas-size mask (shared).
FACE_SIZE, FACE_EMPTY = "305", "306"
# A face belongs to a figure when at most this share of it lies outside the figure region.
FACE_OUTSIDE_MAX = 0.5
FACE_MODEL = "bbox/face_yolov8m.pt"
# Hand detailer: detector 302, SEGS 303, texts 3502/3503, one DetailerForEach 3504 over all
# hands with the scene prompt and the style model (no character LoRA).
HAND_DETECTOR, HAND_SEGS, HAND_BASE = "302", "303", 3500
HAND_MODEL = "bbox/hand_yolov8s.pt"
HAND_PROMPT = "hands, fingers, detailed hands"
HAND_SEED = 30  # repaint_seed number of the hand detailer (faces use 10 + rank)
# Inpaint composite: empty canvas mask 4000, scaled base 4001; repainted figure i (0-based
# among the ticked ones) uses 4010 + 10 * i (+0 box, +1 feather, +2 placed mask, +3 paste).
INPAINT_ZERO, INPAINT_BASE_SCALE, INPAINT_BASE = "4000", "4001", 4010
ANIMA_CLIP_NODE, ANIMA_VAE_NODE, ANIMA_INPAINT_PATCH = "4c", "4v", "152"
SEQ_INPAINT_SAMPLER_BASE = 4500


def is_anima_checkpoint(name: str) -> bool:
    return name.strip().lower().startswith("anima")


class SceneError(ValueError):
    """Static, user-facing compile failure (no prompt content)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _clean_text(value: str) -> str:
    if any(ord(char) < 32 and char not in "\n\t" for char in value):
        raise ValueError("Text must not contain control characters")
    return value.strip()


def _lora_name(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not LORA_FILE_NAME.match(value):
        raise ValueError("LoRA must be a plain *.safetensors file name")
    return value


def _model_name(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,199}", value):
        raise ValueError("Model must be a plain file name")
    return value


def _upscale_model(value: str) -> str:
    return _model_name(value) if value.strip() else ""


class ComfySceneCanvas(BaseModel):
    model_config = ConfigDict(extra="forbid")
    w: int = Field(1216, ge=256, le=4096, multiple_of=8)
    h: int = Field(832, ge=256, le=4096, multiple_of=8)
    # Pose line half-width as a fraction of the canvas height; null = 1/64.
    line_width: float | None = Field(None, ge=0.001, le=0.05)


class ComfySceneStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lora: str | None = Field(DEFAULT_STYLE_LORA, max_length=160)
    strength: float = Field(1.0, ge=-4, le=4)
    trigger: str = Field("aoqistyle", max_length=200)
    negative_lora: str | None = Field(None, max_length=160)
    negative_strength: float = Field(0.0, ge=-4, le=4)

    @field_validator("lora", "negative_lora")
    @classmethod
    def check_lora(cls, value: str | None) -> str | None:
        return _lora_name(value)

    @field_validator("trigger")
    @classmethod
    def check_trigger(cls, value: str) -> str:
        return _clean_text(value)


class ComfySceneControlNet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(DEFAULT_CONTROLNET, max_length=200)
    strength: float = Field(0.6, ge=0, le=2)
    start: float = Field(0.0, ge=0, le=1)
    end: float = Field(0.6, ge=0, le=1)

    @field_validator("model")
    @classmethod
    def check_model(cls, value: str) -> str:
        return _model_name(value)

    @model_validator(mode="after")
    def _range(self) -> ComfySceneControlNet:
        if self.end < self.start:
            raise ValueError("ControlNet end must not be before start")
        return self


class ComfySceneSampler(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checkpoint: str = Field(DEFAULT_CHECKPOINT, max_length=200)
    steps: int = Field(28, ge=1, le=150)
    cfg: float = Field(5.0, ge=0, le=30)
    name: str = Field("euler_ancestral", max_length=64)
    scheduler: str = Field("normal", max_length=64)

    @field_validator("checkpoint")
    @classmethod
    def check_checkpoint(cls, value: str) -> str:
        return _model_name(value)

    @field_validator("name", "scheduler")
    @classmethod
    def _identifier(cls, value: str) -> str:
        if not _SAMPLERS.match(value):
            raise ValueError("Sampler and scheduler must be ComfyUI identifiers")
        return value


class ComfySceneCoupling(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base: float = Field(0.3, ge=0, le=1)
    region: float = Field(0.7, ge=0, le=1)


class ComfySceneRegion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def _inside(self) -> ComfySceneRegion:
        if self.x + self.w > 1 + 1e-6 or self.y + self.h > 1 + 1e-6:
            raise ValueError("Region must lie inside the canvas")
        return self


Joint = tuple[float, float] | None


def validate_joints(value: list[Joint]) -> list[Joint]:
    for joint in value:
        if joint is not None and not all(math.isfinite(c) and -1 <= c <= 2 for c in joint):
            raise ValueError("Joint coordinates must be finite and within -1..2")
    return value


class ComfySceneFigure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    joints: list[Joint] = Field(min_length=JOINTS, max_length=JOINTS)
    region: ComfySceneRegion | None = None  # null = automatic from the skeleton
    character_preset: uuid.UUID | None = None
    # Optional per-figure LoRA override (e.g. switch between full vs _combobody slice).
    lora_name: str | None = Field(None, max_length=160)
    lora_strength: float | None = Field(None, ge=-4, le=4)  # null = preset default
    # Per-figure Anima negative style-strip LoRA override:
    # null = inherit (preset -> scene); "" = explicitly disabled; "*.safetensors" = override.
    negative_lora: str | None = Field(None, max_length=160)
    negative_strength: float | None = Field(None, ge=-4, le=4)
    prompt: str = Field("", max_length=MAX_TEXT)
    extra_negative: str = Field("", max_length=MAX_TEXT)
    # Brush region (NovelAI-base repaints): run lengths over the MASK_CELL grid of the
    # canvas, row-major, alternating unpainted/painted and starting with unpainted.
    mask: str | None = Field(None, max_length=400_000, pattern=r"^\d+(,\d+)*$")
    repaint: bool = True  # inpaint bases: false = keep this figure exactly as in the base

    @field_validator("joints")
    @classmethod
    def check_joints(cls, value: list[Joint]) -> list[Joint]:
        return validate_joints(value)

    @field_validator("lora_name")
    @classmethod
    def check_lora(cls, value: str | None) -> str | None:
        return _lora_name(value)

    @field_validator("negative_lora")
    @classmethod
    def check_negative_lora(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            return ""
        return _lora_name(value)

    @field_validator("prompt", "extra_negative")
    @classmethod
    def check_text(cls, value: str) -> str:
        return _clean_text(value)


class ComfySceneRepaint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["t4", "regional", "off"] = "t4"
    scale: float = Field(1.5, ge=1, le=2)
    passes: list[float] = Field(default_factory=lambda: [0.4, 0.35, 0.3], min_length=1,
                                max_length=6)
    steps: int = Field(20, ge=1, le=150)
    regional_lora_scale: float = Field(0.5, ge=0, le=1)
    # T4 only: keep each figure's character LoRA at this fraction of its strength during
    # repaint (0 = style-only repaint, the historical behaviour).
    character_lora_scale: float = Field(0, ge=0, le=1)
    upscale_method: Literal["lanczos", "bicubic", "bilinear", "nearest-exact", "area"] = \
        "lanczos"

    @field_validator("passes")
    @classmethod
    def _passes(cls, value: list[float]) -> list[float]:
        if any(not 0.01 <= item <= 1 for item in value):
            raise ValueError("Repaint denoise must be within 0.01..1")
        return value


def _drop_legacy_regions(data: Any) -> Any:
    """Scenes saved before 2026-12-02 carry `regions` ("faces" | "position"); the face split
    was removed (regions are always the manual boxes / brush), so the key is ignored."""
    if isinstance(data, dict) and "regions" in data:
        data = {key: value for key, value in data.items() if key != "regions"}
    return data


class ComfySceneBase(BaseModel):
    """The img2img base: a NovelAI result, an uploaded picture or a ComfyUI gallery image."""

    model_config = ConfigDict(extra="forbid")
    generation_id: uuid.UUID | None = None
    image_index: int = Field(0, ge=0, le=7)
    upload_id: uuid.UUID | None = None  # comfy_base_uploads
    # Refining: a ComfyUI gallery image of this owner; source_run_id only links back to it.
    comfy_image_id: uuid.UUID | None = None
    source_run_id: uuid.UUID | None = None
    denoise: float = Field(0.55, ge=0.05, le=1)
    # 1 = no second pass; otherwise upscale by this factor and repaint at upscale_denoise
    upscale: float = Field(1.5, ge=1, le=2)
    upscale_denoise: float = Field(0.5, ge=0.05, le=1)
    # "" = interpolate (repaint.upscale_method); otherwise this upscale model, then scale down
    upscale_model: str = Field(DEFAULT_UPSCALE_MODEL, max_length=200)
    # Inpaint: only figures with ``repaint`` are redrawn, inside their region boxes; the
    # result is composited back onto the base so everything outside stays identical.
    inpaint: bool = False
    feather: float = Field(0.03, ge=0, le=0.2)  # mask edge, fraction of the shorter side
    # Anima multi-person repaint route: regional (4_lightlock) or seq_inpaint (5_seq_inpaint).
    repaint_mode: Literal["regional", "seq_inpaint"] = "regional"

    @model_validator(mode="before")
    @classmethod
    def drop_legacy_regions(cls, data: Any) -> Any:
        return _drop_legacy_regions(data)

    @field_validator("upscale_model")
    @classmethod
    def check_upscale_model(cls, value: str) -> str:
        return _upscale_model(value)

    @model_validator(mode="after")
    def _one_source(self) -> ComfySceneBase:
        sources = (self.generation_id is not None, self.upload_id is not None,
                   self.comfy_image_id is not None)
        if sum(sources) != 1:
            raise ValueError(
                "The base needs exactly one of generation_id, upload_id or comfy_image_id"
            )
        return self


NOVELAI_BASE_MODELS = ("nai-diffusion-5-full", "nai-diffusion-5-curated",
                      "nai-diffusion-4-5-full", "nai-diffusion-4-5-curated")


class ComfySceneNovelAi(BaseModel):
    """Full-auto mode: draw the base with NovelAI first, then repaint it (one run per image).

    Character prompts come from the figures (feature tags, LoRA triggers removed) at the
    centres of their regions; the scene prompt is the NovelAI base prompt.
    """

    model_config = ConfigDict(extra="forbid")
    model: Literal[NOVELAI_BASE_MODELS] = "nai-diffusion-5-full"  # type: ignore[valid-type]
    style_prompt: str = Field("", max_length=3000)
    negative_prompt: str = Field("", max_length=3000)
    steps: int = Field(28, ge=1, le=50)
    cfg_scale: float = Field(5, ge=0, le=20)
    sampler: str = Field("k_euler_ancestral", pattern=r"^[A-Za-z0-9_+.-]{1,80}$")
    quality: bool = True
    sample_count: int = Field(1, ge=1, le=4)
    denoise: float = Field(0.55, ge=0.05, le=1)
    upscale: float = Field(1.5, ge=1, le=2)
    upscale_denoise: float = Field(0.5, ge=0.05, le=1)
    upscale_model: str = Field(DEFAULT_UPSCALE_MODEL, max_length=200)
    repaint_mode: Literal["regional", "seq_inpaint"] = "regional"

    @model_validator(mode="before")
    @classmethod
    def drop_legacy_regions(cls, data: Any) -> Any:
        return _drop_legacy_regions(data)

    @field_validator("upscale_model")
    @classmethod
    def check_upscale_model(cls, value: str) -> str:
        return _upscale_model(value)

    @field_validator("style_prompt", "negative_prompt")
    @classmethod
    def check_text(cls, value: str) -> str:
        return _clean_text(value)


class ComfySceneFaceDetail(BaseModel):
    """Re-draw each detected face with its figure's character LoRA (Impact FaceDetailer)."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    denoise: float = Field(0.4, ge=0.05, le=1)
    steps: int = Field(20, ge=1, le=150)
    threshold: float = Field(0.4, ge=0.05, le=0.95)


class ComfySceneHandDetail(BaseModel):
    """Re-draw every detected hand with the scene prompt and style (Impact detailer)."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    denoise: float = Field(0.4, ge=0.05, le=1)
    steps: int = Field(20, ge=1, le=150)
    threshold: float = Field(0.3, ge=0.05, le=0.95)


class ComfySceneStructure(BaseModel):
    """Lock composition and limbs of a NovelAI-base repaint with the base's Canny lines."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    # both = both repaint passes follow the base's lines; upscale = the first pass is free
    # (style / character LoRAs may change details) and only the upscale pass follows the
    # lines of the first pass's (upscaled) result.
    passes: Literal["both", "upscale"] = "both"
    model: str = Field(DEFAULT_CANNY_CONTROLNET, max_length=200)
    strength: float = Field(0.25, ge=0, le=2)
    end: float = Field(0.6, ge=0, le=1)  # of the sampling progress; start is always 0
    upscale_strength: float | None = Field(None, ge=0, le=2)
    upscale_end: float | None = Field(None, ge=0, le=1)
    low: float = Field(0.4, ge=0.01, le=0.99)  # Canny thresholds (ComfyUI Canny node)
    high: float = Field(0.8, ge=0.01, le=0.99)

    @field_validator("model")
    @classmethod
    def check_model(cls, value: str) -> str:
        return _model_name(value)

    @model_validator(mode="after")
    def _thresholds(self) -> ComfySceneStructure:
        if self.high < self.low:
            raise ValueError("Canny high threshold must not be below the low threshold")
        return self


def _check_vec3(value: tuple[float, float, float], bound: float, label: str
                ) -> tuple[float, float, float]:
    for item in value:
        if not math.isfinite(item) or abs(item) > bound:
            raise ValueError(f"{label} must be finite within [-{bound:g}, {bound:g}]")
    return (round(float(value[0]), 5), round(float(value[1]), 5), round(float(value[2]), 5))


class ComfyScenePose3DBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset: Literal["petite", "standard", "tall", "custom"] = "standard"
    scale: float = Field(1.0, ge=0.75, le=1.25)
    head_scale: float = Field(1.0, ge=0.8, le=1.2)
    bust: float = Field(0.0, ge=-0.03, le=0.06)
    waist: float = Field(0.95, ge=0.8, le=1.15)
    hip: float = Field(1.0, ge=0.85, le=1.2)
    color: str = Field("#5fa2d6", pattern=r"^#[0-9a-fA-F]{6}$")


class ComfyScenePose3DCamera(BaseModel):
    model_config = ConfigDict(extra="forbid")
    position: tuple[float, float, float] = (0.0, 0.92, 2.85)
    target: tuple[float, float, float] = (0.0, 0.85, 0.0)
    fov: float = Field(36.0, ge=15.0, le=75.0)

    @field_validator("position", "target")
    @classmethod
    def check_vec(cls, value: tuple[float, float, float]) -> tuple[float, float, float]:
        return _check_vec3(value, 50.0, "Camera coordinate")


class ComfyScenePose3DState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: ComfyScenePose3DBody = Field(default_factory=ComfyScenePose3DBody)
    camera: ComfyScenePose3DCamera = Field(default_factory=ComfyScenePose3DCamera)
    root_position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    root_rotation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    bones: dict[str, tuple[float, float, float]] = Field(default_factory=dict)
    preset_key: str | None = Field(None, max_length=80)
    source: Literal["editor", "upload"] = "editor"

    @field_validator("root_position")
    @classmethod
    def check_root_pos(cls, value: tuple[float, float, float]) -> tuple[float, float, float]:
        return _check_vec3(value, 10.0, "Root position")

    @field_validator("root_rotation")
    @classmethod
    def check_root_rot(cls, value: tuple[float, float, float]) -> tuple[float, float, float]:
        return _check_vec3(value, 7.0, "Root rotation")

    @field_validator("bones")
    @classmethod
    def check_bones(cls, value: dict[str, tuple[float, float, float]]
                    ) -> dict[str, tuple[float, float, float]]:
        if len(value) > 64:
            raise ValueError("Too many 3D pose bones")
        cleaned: dict[str, tuple[float, float, float]] = {}
        for name, angles in value.items():
            if name not in POSE3D_BONES:
                raise ValueError(f"Unknown VRM humanoid bone: {name}")
            cleaned[name] = _check_vec3(angles, 7.0, f"Bone {name}")
        return cleaned


class ComfyScenePose3D(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    model: Literal[
        "anima_3dpose_outline_7000.safetensors",
        "anima_3dpose_6200.safetensors",
    ] = ANIMA_3DPOSE_OUTLINE
    strength: float = Field(1.0, ge=0.0, le=2.0)
    start: float = Field(0.0, ge=0.0, le=1.0)
    end: float = Field(1.0, ge=0.0, le=1.0)
    render_id: uuid.UUID | None = None
    source_run_id: uuid.UUID | None = None
    state: ComfyScenePose3DState | None = None

    @model_validator(mode="after")
    def _range(self) -> ComfyScenePose3D:
        if self.end < self.start:
            raise ValueError("3D pose end must not be before start")
        return self


class ComfySceneSeeds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["random", "fixed", "increment"] = "random"
    value: int | None = Field(None, ge=0, le=SEED_MAX)


class ComfyScene(BaseModel):
    """Frozen with every scene run; re-openable in the builder."""

    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    canvas: ComfySceneCanvas = Field(default_factory=ComfySceneCanvas)
    quality: str = Field(QUALITY, max_length=2000)
    style: ComfySceneStyle = Field(default_factory=ComfySceneStyle)
    base_prompt: str = Field("", max_length=MAX_TEXT)
    negative: str = Field(DEFAULT_NEGATIVE, max_length=MAX_TEXT)
    position_hints: bool = True
    controlnet: ComfySceneControlNet = Field(default_factory=ComfySceneControlNet)
    sampler: ComfySceneSampler = Field(default_factory=ComfySceneSampler)
    coupling: ComfySceneCoupling = Field(default_factory=ComfySceneCoupling)
    figures: list[ComfySceneFigure] = Field(default_factory=list, max_length=MAX_FIGURES)
    # auto = each figure's region negates the other figures' conflicting features when
    # there are two or more figures (see feature_conflicts).
    conflict_negatives: Literal["auto", "off"] = "auto"
    cross_negatives: bool | None = None  # deprecated; read only for scenes without the above
    repaint: ComfySceneRepaint = Field(default_factory=ComfySceneRepaint)
    base: ComfySceneBase | None = None  # set = repaint this NovelAI image instead of drawing
    face_detail: ComfySceneFaceDetail = Field(default_factory=ComfySceneFaceDetail)
    hand_detail: ComfySceneHandDetail = Field(default_factory=ComfySceneHandDetail)
    # NovelAI-base repaints only (base / novelai); skeleton scenes ignore it.
    structure: ComfySceneStructure = Field(default_factory=ComfySceneStructure)
    novelai: ComfySceneNovelAi | None = None  # set (without base) = full-auto NovelAI base
    pose3d: ComfyScenePose3D | None = None  # Anima single-figure no-base 3D pose control
    keep_first_pass: bool = False
    seeds: ComfySceneSeeds = Field(default_factory=ComfySceneSeeds)
    count: int = Field(1, ge=1, le=500)

    @field_validator("quality", "base_prompt", "negative")
    @classmethod
    def check_text(cls, value: str) -> str:
        return _clean_text(value)

    @model_validator(mode="before")
    @classmethod
    def _legacy_cross_negatives(cls, data: Any) -> Any:
        # Scenes saved before conflict_negatives: an explicit cross_negatives=false stays
        # off so frozen runs replay as they were; true or missing becomes auto.
        if isinstance(data, dict) and "conflict_negatives" not in data \
                and data.get("cross_negatives") is False:
            data = {**data, "conflict_negatives": "off"}
        return data


@dataclass(frozen=True)
class CharacterPreset:
    """The compile-time view of a stored character preset."""

    id: str
    name: str
    lora_name: str | None
    trigger: str
    strength: float
    positive: str
    negative: str
    anima_lora_name: str | None = None
    anima_strength: float = 1.0
    anima_negative_lora: str | None = None
    anima_negative_strength: float = -1.0
    pose3d_body: ComfyScenePose3DBody | dict[str, Any] | None = None

    def lora_for(self, anima: bool) -> tuple[str | None, float]:
        if anima:
            return self.anima_lora_name, self.anima_strength
        return self.lora_name, self.strength


@dataclass
class CompiledScene:
    graph: dict[str, Any]
    pose_png: bytes | None
    pose_sha256: str | None
    outputs: dict[str, str]  # SaveImage node id -> "final" | "first_pass"
    seed_node: str
    loras: list[str]
    warnings: list[str] = field(default_factory=list)
    base_sha256: str | None = None
    masks: dict[str, bytes] = field(default_factory=dict)  # uploaded name -> PNG

    @property
    def mask_image_names(self) -> list[str]:
        return list(self.masks)

    @property
    def pose_image_name(self) -> str | None:
        return f"{self.pose_sha256}.png" if self.pose_sha256 else None

    @property
    def base_image_name(self) -> str | None:
        return f"base-{self.base_sha256}.png" if self.base_sha256 else None


# Tags ------------------------------------------------------------------------------------
def split_tags(text: str) -> list[str]:
    """Comma-separated tags, keeping parenthesised weights intact."""
    tags, depth, current = [], 0, []
    for char in text:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            tags.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    tags.append("".join(current).strip())
    return [tag for tag in tags if tag]


def _norm(tag: str) -> str:
    return " ".join(tag.replace("_", " ").lower().split())


def _join(*parts: str) -> str:
    return ", ".join(part for part in (p.strip() for p in parts) if part)


_WEIGHTED = re.compile(r"^\((.+):\s*([+-]?\d+(?:\.\d+)?)\s*\)$", re.S)


def _negative_tag(tag: str, weight: float = 1.0) -> str:
    """NegPiP form of a negative tag: ``(tag:-weight)``."""
    tag = tag.strip()
    weighted = _WEIGHTED.match(tag)
    if weighted:
        if float(weighted.group(2)) < 0:
            return tag  # already a negative weight chosen by the author
        # A positively weighted feature (e.g. "(center part:1.4)") must be negated, not kept.
        return f"({weighted.group(1).strip()}:-{weight})"
    if tag.startswith("(") and tag.endswith(")"):
        return f"({tag[1:-1].strip()}:-{weight})"  # bare emphasis "(tag)"
    return f"({tag}:-{weight})"


def _plain_negative(tag: str, weight: float = 1.0) -> str:
    """Negative-prompt form: weight 1.0 or an author-weighted tag as is, else ``(tag:w)``."""
    tag = tag.strip()
    if weight == 1.0 or _WEIGHTED.match(tag):
        return tag
    return f"({tag}:{weight})"


def _dedupe(tags: list[str], exclude: set[str]) -> list[str]:
    seen = set(exclude)
    result = []
    for tag in tags:
        key = _norm(tag)
        if key and key not in seen:
            seen.add(key)
            result.append(tag)
    return result


def _figure_preset(figure: ComfySceneFigure,
                   presets: dict[str, CharacterPreset]) -> CharacterPreset | None:
    return presets.get(str(figure.character_preset)) if figure.character_preset else None


def _own_tags(figure: ComfySceneFigure, preset: CharacterPreset | None) -> list[str]:
    return split_tags(figure.prompt) + (split_tags(preset.positive) if preset else [])


def _conflicts(scene: ComfyScene, presets: dict[str, CharacterPreset], index: int,
               exclude: set[str]) -> list[tuple[str, float]]:
    """Automatic conflict negatives of one figure (empty when off or with one figure).

    Own features are the figure prompt plus its preset positive; the other figures
    contribute their preset positive only (figures without a preset contribute nothing).
    """
    if scene.conflict_negatives != "auto" or len(scene.figures) < 2:
        return []
    figure = scene.figures[index]
    others = []
    for other_index, other in enumerate(scene.figures):
        other_preset = _figure_preset(other, presets) if other_index != index else None
        if other_preset is not None:
            others.append(split_tags(other_preset.positive))
    if not others:
        return []
    skip = {_norm(tag) for tag in split_tags(scene.quality) + split_tags(scene.style.trigger)}
    for item in presets.values():
        skip.update(_norm(tag) for tag in split_tags(item.trigger))
    own = _own_tags(figure, _figure_preset(figure, presets))
    return conflict_tags(own, others, skip=skip, exclude=exclude)


def _negative_parts(scene: ComfyScene, presets: dict[str, CharacterPreset], index: int
                    ) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """(manual, automatic) negative (tag, weight) pairs of one figure.

    Manual: preset negatives then extra negatives as written, minus the figure's own tags
    (so tags shared by both characters, e.g. ``very long hair``, are never negated).
    Automatic: conflict negatives not already among the manual ones.
    """
    figure = scene.figures[index]
    preset = _figure_preset(figure, presets)
    own = {_norm(tag) for tag in _own_tags(figure, preset)}
    tags = (split_tags(preset.negative) if preset else []) + split_tags(figure.extra_negative)
    manual = _dedupe(tags, own)
    exclude = {_norm(bare(tag)[0]) for tag in manual}
    return [(tag, 1.0) for tag in manual], _conflicts(scene, presets, index, exclude)


def figure_negatives(scene: ComfyScene, presets: dict[str, CharacterPreset],
                     index: int) -> list[tuple[str, float]]:
    """All negative (tag, weight) pairs of one figure: manual first, then automatic."""
    manual, automatic = _negative_parts(scene, presets, index)
    return manual + automatic


def negpip_negatives(scene: ComfyScene, presets: dict[str, CharacterPreset],
                     index: int) -> str:
    return ", ".join(_negative_tag(tag, weight)
                     for tag, weight in figure_negatives(scene, presets, index))


def rendered_conflicts(scene: ComfyScene, presets: dict[str, CharacterPreset]
                       ) -> list[list[str]]:
    """Each figure's automatic conflict negatives as they appear in its region prompt."""
    plain = scene.base is not None or scene.novelai is not None
    render = _plain_negative if plain else _negative_tag
    return [[render(tag, weight) for tag, weight in _negative_parts(scene, presets, index)[1]]
            for index in range(len(scene.figures))]


# Geometry ----------------------------------------------------------------------------------
def auto_region(joints: list[Joint]) -> ComfySceneRegion | None:
    points = [joints[k] for k in REGION_JOINTS if joints[k] is not None]
    if not points:
        points = [joint for joint in joints if joint is not None]
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x0 = min(1.0, max(0.0, min(xs) - REGION_PAD_X))
    x1 = max(0.0, min(1.0, max(xs) + REGION_PAD_X))
    y0 = min(1.0, max(0.0, min(ys) - REGION_PAD_TOP))
    y1 = max(0.0, min(1.0, max(ys) + REGION_PAD_BOTTOM))
    if x1 - x0 < 0.01 or y1 - y0 < 0.01:
        return None
    return ComfySceneRegion(x=round(x0, 4), y=round(y0, 4), w=round(x1 - x0, 4),
                            h=round(y1 - y0, 4))


def figure_region(figure: ComfySceneFigure) -> ComfySceneRegion | None:
    return figure.region or auto_region(figure.joints)


def line_width_px(canvas: ComfySceneCanvas) -> int:
    fraction = canvas.line_width if canvas.line_width is not None else DEFAULT_LINE_WIDTH
    return max(4, round(fraction * canvas.h))


def render_pose(canvas: ComfySceneCanvas, figures: list[list[Joint]]) -> bytes:
    """OpenPose COCO-18 image: ellipse limbs at 60 % colour, then joint dots, per figure."""
    width, height = canvas.w, canvas.h
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    stroke = line_width_px(canvas)
    steps = [index * math.pi / 18 for index in range(36)]
    for joints in figures:
        points = {k: (joint[0] * width, joint[1] * height)
                  for k, joint in enumerate(joints) if joint is not None}
        for limb, (a, b) in enumerate(LIMBS):
            if a - 1 not in points or b - 1 not in points:
                continue
            (x1, y1), (x2, y2) = points[a - 1], points[b - 1]
            length = math.hypot(x2 - x1, y2 - y1)
            angle = math.atan2(y2 - y1, x2 - x1)
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            polygon = [
                (mx + math.cos(angle) * length / 2 * math.cos(t)
                 - math.sin(angle) * stroke * math.sin(t),
                 my + math.sin(angle) * length / 2 * math.cos(t)
                 + math.cos(angle) * stroke * math.sin(t))
                for t in steps
            ]
            draw.polygon(polygon, fill=tuple(int(c * 0.6) for c in COLORS[limb]))
        for k, (x, y) in points.items():
            draw.ellipse([x - stroke, y - stroke, x + stroke, y + stroke], fill=COLORS[k])
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=False)
    return output.getvalue()


# Prompts -------------------------------------------------------------------------------------
def _figure_noun(figure: ComfySceneFigure) -> str:
    tags = {_norm(tag) for tag in split_tags(figure.prompt)}
    return "boy" if any(re.fullmatch(r"\d+boys?", tag) for tag in tags) else "girl"


def _hair(figure: ComfySceneFigure, preset: CharacterPreset | None) -> str | None:
    """The first hair-colour tag (preset first), plain: ``(white_hair:1.2)`` -> ``white hair``.

    Emphasis/weights (``(x:1.2)``, ``((x))``, ``[x]``, ``{x}``) and underscores are ignored;
    a tag weighted to zero or below is not the figure's colour. Only whole ``<colour> hair``
    tags count, so ``hair flower`` / ``(dark blue hair flower:1.1)`` never do.
    """
    for source in ((preset.positive if preset else ""), figure.prompt):
        for tag in split_tags(source):
            text, weight = bare(tag)
            if weight is not None and weight <= 0:
                continue
            if _HAIR.match(_norm(text)):
                return _norm(text)
    return None


def position_hints(scene: ComfyScene, presets: dict[str, CharacterPreset]) -> list[str]:
    """``<hair> girl on left`` style hints from left-to-right region centres."""
    if len(scene.figures) < 2:
        return []
    placed = []
    for index, figure in enumerate(scene.figures):
        region = figure_region(figure)
        if region is None:
            return []
        placed.append((region.x + region.w / 2, index))
    placed.sort()
    if any(b[0] - a[0] < 0.05 for a, b in zip(placed, placed[1:], strict=False)):
        return []  # stacked vertically or overlapping: left/right would be wrong
    count = len(placed)
    ordinals = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh"}
    hints = []
    for rank, (_centre, index) in enumerate(placed):
        figure = scene.figures[index]
        preset = presets.get(str(figure.character_preset)) if figure.character_preset else None
        hair = _hair(figure, preset)
        if hair is None:
            continue
        if rank == 0:
            where = "on left"
        elif rank == count - 1:
            where = "on right"
        elif count == 3:
            where = "in middle"
        else:
            where = f"{ordinals.get(rank + 1, f'#{rank + 1}')} from left"
        hints.append(f"{hair} {_figure_noun(figure)} {where}")
    return hints


def base_text(scene: ComfyScene, presets: dict[str, CharacterPreset]) -> str:
    """Scene prompt: style trigger, quality, base prompt with position hints."""
    base = scene.base_prompt
    hints = position_hints(scene, presets) if scene.position_hints else []
    hint_text = ", ".join(hints)
    if _POSITIONS in base:
        before, after = base.split(_POSITIONS, 1)
        base = _join(before.strip(" ,"), hint_text, after.replace(_POSITIONS, "").strip(" ,"))
    elif hints:
        tags = split_tags(base)
        lead = 0
        while lead < len(tags) and _GROUP_TAG.match(_norm(tags[lead])):
            lead += 1
        base = ", ".join(tags[:lead] + hints + tags[lead:])
    return _join(scene.style.trigger, scene.quality, base)


def _preset_for(figure: ComfySceneFigure,
                presets: dict[str, CharacterPreset]) -> CharacterPreset | None:
    if figure.character_preset is None:
        return None
    preset = presets.get(str(figure.character_preset))
    if preset is None:
        raise SceneError("comfy_scene_preset_missing", "A figure uses a missing character preset")
    return preset


def _figure_lora(figure: ComfySceneFigure, preset: CharacterPreset | None,
                 anima: bool) -> tuple[str | None, float]:
    """Effective (lora_name, strength) for one figure: figure override wins over preset."""
    default_name, default_strength = preset.lora_for(anima) if preset is not None else (None, 1.0)
    lora_name = figure.lora_name or default_name
    strength = figure.lora_strength if figure.lora_strength is not None else default_strength
    return lora_name, strength


def figure_text(scene: ComfyScene, presets: dict[str, CharacterPreset], index: int) -> str:
    """Regional prompt: trigger (only with a LoRA), quality, figure prompt, NegPiP negatives."""
    figure = scene.figures[index]
    preset = _preset_for(figure, presets)
    anima = is_anima_checkpoint(scene.sampler.checkpoint)
    lora_name, _ = _figure_lora(figure, preset, anima)
    trigger = preset.trigger if preset and lora_name else ""
    if anima:
        return _join(trigger, scene.quality, figure.prompt)
    return _join(trigger, scene.quality, figure.prompt, negpip_negatives(scene, presets, index))


# Graph ---------------------------------------------------------------------------------------
def _round(value: float) -> float:
    return round(float(value), 6)


class _Graph:
    def __init__(self):
        self.nodes: dict[str, Any] = {}

    def add(self, node_id: str, class_type: str, title: str | None = None, **inputs) -> list:
        node: dict[str, Any] = {"class_type": class_type, "inputs": inputs}
        if title:
            node["_meta"] = {"title": title}
        self.nodes[node_id] = node
        return [node_id, 0]


def _text(graph: _Graph, node_id: str, clip: list, text: str, title: str | None = None):
    return graph.add(node_id, "CLIPTextEncode", title, clip=clip, text=text)


def _figure_clip(graph: _Graph, prefix: str, lora_name: str, strength: float, clip: list,
                 negpip: bool = False) -> list:
    """``clip`` + the text-encoder half of a figure's character LoRA (``{prefix}c``).

    Character LoRAs are trained with trigger-only captions and a trained text encoder, so
    the trigger only means the character through this clip (GPU test 12-07). It encodes
    nothing but that figure's own positive prompts; other figures and the scene prompt keep
    ``clip``, so one character's text encoder cannot bleed into another. The model half
    stays in the model-only loaders (``strength_model`` 0 here). ``negpip`` adds a
    ``CLIPNegPip`` ``{prefix}n`` for prompts with NegPiP negatives.
    """
    graph.add(f"{prefix}c", "LoraLoader", "角色 LoRA 文本编码", lora_name=lora_name,
              strength_model=0.0, strength_clip=_round(strength), model=[CKPT, 0], clip=clip)
    figure_clip = [f"{prefix}c", 1]
    if negpip:
        graph.add(f"{prefix}n", "CLIPNegPip", model=[CKPT, 0], clip=figure_clip)
        figure_clip = [f"{prefix}n", 1]
    return figure_clip


def _sampler(graph: _Graph, node_id: str, scene: ComfyScene, *, seed: int, steps: int,
             denoise: float, model: list, positive: list, negative: list, latent: list):
    return graph.add(node_id, "KSampler", seed=seed, steps=steps, cfg=_round(scene.sampler.cfg),
                     sampler_name=scene.sampler.name, scheduler=scene.sampler.scheduler,
                     denoise=_round(denoise), model=model, positive=positive, negative=negative,
                     latent_image=latent)


def _mask(graph: _Graph, node_id: str, latent: list, region: ComfySceneRegion | None,
          value: float, title: str | None = None):
    region = region or ComfySceneRegion(x=0, y=0, w=1, h=1)
    return graph.add(node_id, "LatentToMaskBB", title, latent=latent, x=float(region.x),
                     y=float(region.y), w=float(region.w), h=float(region.h),
                     value=_round(value), outer_value=0.0)


def repaint_seed(seed: int, number: int) -> int:
    """Seed of repaint pass ``number``: derived from the image seed so images differ."""
    return (seed + number + 1) % (SEED_MAX + 1)


def face_seed(seed: int, index: int) -> int:
    return repaint_seed(seed, 10 + index)


def hand_seed(seed: int) -> int:
    return repaint_seed(seed, HAND_SEED)


def reseed_repaint(graph: dict[str, Any], seed: int) -> None:
    """Re-derive the repaint pass and face detailer seeds of a graph for one item's seed."""
    for number in range(6):
        node = graph.get(str(REPAINT_SAMPLER_BASE + number))
        if node is None or node.get("class_type") not in ("KSampler", "RegionalSampler"):
            break
        node["inputs"]["seed"] = repaint_seed(seed, number)
    for index in range(MAX_FIGURES):
        node = graph.get(str(FACE_BASE + 10 * index + 4))
        if node is None or node.get("class_type") != "DetailerForEach":
            break
        node["inputs"]["seed"] = face_seed(seed, index)
    hand = graph.get(str(HAND_BASE + 4))
    if hand is not None and hand.get("class_type") == "DetailerForEach":
        hand["inputs"]["seed"] = hand_seed(seed)
    for index in range(MAX_FIGURES):
        node = graph.get(str(SEQ_INPAINT_SAMPLER_BASE + 10 * index))
        if node is not None and node.get("class_type") == "KSampler":
            node["inputs"]["seed"] = repaint_seed(seed, 20 + index)


def figure_detail_texts(scene: ComfyScene, presets: dict[str, CharacterPreset],
                        index: int) -> tuple[str, str]:
    """One figure's own prompt (img2img / face detailer): LoRA trigger first."""
    figure = scene.figures[index]
    preset = _preset_for(figure, presets)
    anima = is_anima_checkpoint(scene.sampler.checkpoint)
    lora_name, _ = _figure_lora(figure, preset, anima)
    trigger = preset.trigger if preset is not None and lora_name else ""
    base = ", ".join(split_tags(scene.base_prompt.replace(_POSITIONS, "")))
    positive = _join(trigger, scene.style.trigger, scene.quality, figure.prompt, base)
    negative = _join(scene.negative, *(_plain_negative(tag, weight)
                                       for tag, weight in figure_negatives(scene, presets, index)))
    return positive, negative


def face_detail(graph: _Graph, scene: ComfyScene, seed: int, image: list, clip: list,
                vae: list, figures: list[tuple[list, list, str, str]],
                regions: list[ComfySceneRegion | None],
                masks: list[list] | None = None, *,
                force_region_filter: bool = False) -> list:
    """Detect faces once, then re-draw each figure's face with that figure's LoRA/prompt.

    ``figures`` holds (model, positive clip, positive, negative) per figure; the positive
    clip carries the figure's own character LoRA text encoder (see ``_figure_clip``), the
    negative and the detailer use the shared ``clip``. With several figures a face
    belongs to the figure whose region (brush mask when given, else its box) holds at least
    half of it; the largest such face is re-drawn. Faces in no region are left alone, so a
    stray or missing detection cannot shift another figure's LoRA onto a face. A single
    figure re-draws every detected face.
    """
    settings = scene.face_detail
    segs = _detect(graph, FACE_DETECTOR, FACE_SEGS, "人脸检测", FACE_MODEL, image,
                   settings.threshold)
    several = len(figures) > 1 or force_region_filter
    if several:
        graph.add(FACE_SIZE, "GetImageSize", image=image)
        if not masks:
            graph.add(FACE_EMPTY, "SolidMask", value=0.0, width=scene.canvas.w,
                      height=scene.canvas.h)
    for index, (figure_model, figure_clip, positive, negative) in enumerate(figures):
        b = FACE_BASE + 10 * index
        figure_segs = segs
        if several:
            figure_segs = _figure_faces(graph, scene, b, segs, regions[index],
                                        masks[index] if masks else None)
        image = _detailer(graph, b, f"脸部细化 {index + 1}", scene, settings, image,
                          figure_segs, figure_model, clip, vae, face_seed(seed, index),
                          positive, negative, figure_clip)
    return image


def _figure_faces(graph: _Graph, scene: ComfyScene, b: int, segs: list,
                  region: ComfySceneRegion | None, mask: list | None) -> list:
    """The largest detected face lying mostly inside the figure's region (``{b}r*`` nodes)."""
    if mask is None:
        if region is None:
            raise SceneError("comfy_scene_region_missing",
                             "Each figure needs a region box or visible joints")
        w, h = scene.canvas.w, scene.canvas.h
        x0, y0 = round(region.x * w), round(region.y * h)
        box = graph.add(f"{b}r1", "SolidMask", value=1.0,
                        width=max(1, min(w, round((region.x + region.w) * w)) - x0),
                        height=max(1, min(h, round((region.y + region.h) * h)) - y0))
        mask = graph.add(f"{b}r2", "MaskComposite", destination=[FACE_EMPTY, 0], source=box,
                         x=x0, y=y0, operation="add")
    # Canvas-size mask -> the detected image's size (the upscale pass changes it).
    picture = graph.add(f"{b}r3", "MaskToImage", mask=mask)
    scaled = graph.add(f"{b}r4", "ImageScale", image=picture, upscale_method="bilinear",
                       width=[FACE_SIZE, 0], height=[FACE_SIZE, 1], crop="disabled")
    inside = graph.add(f"{b}r5", "ImageToMask", image=scaled, channel="red")
    outside = graph.add(f"{b}r6", "InvertMask", mask=inside)
    outside_segs = graph.add(f"{b}r7", "MaskToSEGS", mask=outside, combined=True,
                             crop_factor=1.0, bbox_fill=False, drop_size=1, contour_fill=False)
    # Drops every face whose share outside the region exceeds the threshold.
    faces = graph.add(f"{b}r8", "ImpactSEGSIntersectionFilter", segs1=segs,
                      segs2=outside_segs, ioa_threshold=FACE_OUTSIDE_MAX)
    return graph.add(str(b + 1), "ImpactSEGSOrderedFilter", segs=faces, target="area(=w*h)",
                     order=True, take_start=0, take_count=1)


def _detect(graph: _Graph, detector_id: str, segs_id: str, title: str, model_name: str,
            image: list, threshold: float) -> list:
    graph.add(detector_id, "UltralyticsDetectorProvider", title, model_name=model_name)
    return graph.add(segs_id, "BboxDetectorSEGS", bbox_detector=[detector_id, 0],
                     image=image, threshold=_round(threshold), dilation=10,
                     crop_factor=3.0, drop_size=10, labels="all")


def _detailer(graph: _Graph, b: int, title: str, scene: ComfyScene,
              settings: ComfySceneFaceDetail | ComfySceneHandDetail, image: list, segs: list,
              model: list, clip: list, vae: list, seed: int, positive: str,
              negative: str, positive_clip: list | None = None) -> list:
    """DetailerForEach ``b + 4`` with texts ``b + 2`` / ``b + 3``.

    ``positive_clip`` (default ``clip``) encodes the positive text only.
    """
    return graph.add(
        str(b + 4), "DetailerForEach", title, image=image, segs=segs, model=model, clip=clip,
        vae=vae, guide_size=512, guide_size_for=True, max_size=1024, seed=seed,
        steps=settings.steps, cfg=_round(scene.sampler.cfg), sampler_name=scene.sampler.name,
        scheduler=scene.sampler.scheduler,
        positive=_text(graph, str(b + 2), positive_clip or clip, positive),
        negative=_text(graph, str(b + 3), clip, negative), denoise=_round(settings.denoise),
        feather=5, noise_mask=True, force_inpaint=True, wildcard="", cycle=1)


def hand_detail(graph: _Graph, scene: ComfyScene, seed: int, image: list, model: list,
                clip: list, vae: list) -> list:
    """Re-draw every detected hand once with the style model and a hand-only prompt.

    Hands carry little character identity, so no character LoRA and no figure pairing; the
    scene prompt is left out so crops do not grow extra people or faces.
    """
    settings = scene.hand_detail
    segs = _detect(graph, HAND_DETECTOR, HAND_SEGS, "手部检测", HAND_MODEL, image,
                   settings.threshold)
    return _detailer(graph, HAND_BASE, "手部细化", scene, settings, image, segs, model, clip,
                     vae, hand_seed(seed), _join(scene.style.trigger, scene.quality, HAND_PROMPT),
                     scene.negative)


def box_mask_pixels(canvas: ComfySceneCanvas, region: ComfySceneRegion,
                    feather: float) -> tuple[int, int, int, int, tuple[int, int, int, int]]:
    """Pixel box (x, y, w, h) of a region and its feather (left, top, right, bottom).

    Edges on the canvas border are not feathered so the mask reaches the image edge.
    """
    width, height = canvas.w, canvas.h
    x = min(width - 1, max(0, round(region.x * width)))
    y = min(height - 1, max(0, round(region.y * height)))
    w = max(1, min(width - x, round(region.w * width)))
    h = max(1, min(height - y, round(region.h * height)))
    size = min(round(feather * min(width, height)), w // 2, h // 2)
    edges = (size if x > 0 else 0, size if y > 0 else 0,
             size if x + w < width else 0, size if y + h < height else 0)
    return x, y, w, h, edges


def inpaint_composite(graph: _Graph, scene: ComfyScene, seed: int, base_image: list,
                      repainted: list, clip: list, vae: list,
                      parts: list[tuple[list, list, str, str]],
                      regions: list[ComfySceneRegion]) -> list:
    """Paste each repainted figure back onto the base through its feathered box mask.

    With face detail, every detected face is re-drawn once per repainted figure with that
    figure's LoRA and text encoder; only the faces inside its own box survive the composite,
    so faces of figures that are kept (or of other figures) never change.
    """
    assert scene.base is not None
    canvas = scene.canvas
    destination = base_image
    if scene.base.upscale > 1:
        destination = graph.add(INPAINT_BASE_SCALE, "ImageScaleBy", "原图放大（贴回用）",
                                image=base_image, upscale_method=scene.repaint.upscale_method,
                                scale_by=_round(scene.base.upscale))
    segs = (_detect(graph, FACE_DETECTOR, FACE_SEGS, "人脸检测", FACE_MODEL, repainted,
                    scene.face_detail.threshold) if scene.face_detail.enabled else None)
    zero = graph.add(INPAINT_ZERO, "SolidMask", value=0.0, width=canvas.w, height=canvas.h)
    for rank, (part, region) in enumerate(zip(parts, regions, strict=True)):
        source = repainted
        if segs is not None:
            figure_model, figure_clip, positive, negative = part
            source = _detailer(graph, FACE_BASE + 10 * rank, f"脸部细化 {rank + 1}", scene,
                               scene.face_detail, repainted, segs, figure_model, clip, vae,
                               face_seed(seed, rank), positive, negative, figure_clip)
        x, y, w, h, edges = box_mask_pixels(canvas, region, scene.base.feather)
        b = INPAINT_BASE + 10 * rank
        mask = graph.add(str(b), "SolidMask", value=1.0, width=w, height=h)
        if any(edges):
            left, top, right, bottom = edges
            mask = graph.add(str(b + 1), "FeatherMask", mask=mask, left=left, top=top,
                             right=right, bottom=bottom)
        mask = graph.add(str(b + 2), "MaskComposite", f"区域 {rank + 1}", destination=zero,
                         source=mask, x=x, y=y, operation="add")
        destination = graph.add(str(b + 3), "ImageCompositeMasked", f"贴回区域 {rank + 1}",
                                destination=destination, source=source, x=0, y=0,
                                resize_source=False, mask=mask)
    return destination


def base_regions(figures: list[ComfySceneFigure]) -> list[ComfySceneRegion]:
    """Explicit boxes, else equal vertical strips in figure order (no overlap)."""
    count = len(figures)
    return [figure.region or ComfySceneRegion(x=index / count, y=0, w=1 / count, h=1)
            for index, figure in enumerate(figures)]


def mask_grid(canvas: ComfySceneCanvas) -> tuple[int, int]:
    return -(-canvas.w // MASK_CELL), -(-canvas.h // MASK_CELL)


def decode_mask(text: str, cols: int, rows: int) -> bytearray:
    cells = bytearray(cols * rows)
    position, painted = 0, False
    for run in (int(part) for part in text.split(",")):
        if position + run > len(cells):
            raise SceneError("comfy_scene_mask_size", "A brush region does not fit the canvas")
        if painted:
            cells[position:position + run] = b"\x01" * run
        position += run
        painted = not painted
    if position != len(cells):
        raise SceneError("comfy_scene_mask_size", "A brush region does not fit the canvas")
    return cells


def _cells(start: float, size: float, count: int) -> tuple[int, int]:
    """Grid cells covered by [start, start + size) (fractions; rounding noise ignored)."""
    first = max(0, min(count, int(start * count + 1e-6)))
    last = max(first, min(count, math.ceil((start + size) * count - 1e-6)))
    return first, last


def brush_masks(scene: ComfyScene, regions: list[ComfySceneRegion]
                ) -> tuple[list[bytes], list[ComfySceneRegion]] | None:
    """Per-figure region masks (image-sized PNGs) when any figure has a brush region.

    Painted figures own their painted cells (the first figure wins an overlap); box
    figures own their box minus every painted cell. Also returns each mask's bounding box
    (region geometry). None = no brush regions (boxes only).
    """
    if not any(figure.mask for figure in scene.figures):
        return None
    cols, rows = mask_grid(scene.canvas)
    taken = bytearray(cols * rows)
    owned: list[bytearray | None] = []
    for figure in scene.figures:
        if not figure.mask:
            owned.append(None)
            continue
        cells = decode_mask(figure.mask, cols, rows)
        for index, value in enumerate(cells):
            if value and taken[index]:
                cells[index] = 0
            elif value:
                taken[index] = 1
        owned.append(cells)
    pngs, boxes = [], []
    for figure_index, cells in enumerate(owned):
        if cells is None:
            region = regions[figure_index]
            x0, x1 = _cells(region.x, region.w, cols)
            y0, y1 = _cells(region.y, region.h, rows)
            cells = bytearray(cols * rows)
            for row in range(y0, y1):
                for col in range(x0, x1):
                    index = row * cols + col
                    if not taken[index]:
                        cells[index] = 1
        grid = Image.frombytes("L", (cols, rows), bytes(value * 255 for value in cells))
        image = grid.resize((cols * MASK_CELL, rows * MASK_CELL), Image.NEAREST).crop(
            (0, 0, scene.canvas.w, scene.canvas.h))
        output = io.BytesIO()
        image.save(output, "PNG")
        pngs.append(output.getvalue())
        box = grid.getbbox()
        boxes.append(ComfySceneRegion(x=box[0] / cols, y=box[1] / rows,
                                      w=(box[2] - box[0]) / cols, h=(box[3] - box[1]) / rows)
                     if box else regions[figure_index])
    return pngs, boxes


def _plain_sampler(name: str) -> str:
    # Impact RegionalSampler samples step segments; ancestral samplers re-noise each
    # segment and produce pure colour noise (verified 2026-11-26).
    return name.removesuffix("_ancestral").removesuffix("_ancestral_cfg_pp") or "euler"


def compile_base_scene(scene: ComfyScene, presets: dict[str, CharacterPreset], seed: int,
                       base_sha256: str) -> CompiledScene:
    """NovelAI image -> img2img with per-figure character LoRAs (RegionalSampler) + style."""
    assert scene.base is not None
    graph = _Graph()
    warnings: list[str] = []
    figures = scene.figures
    if not figures:
        raise SceneError("comfy_scene_figures_required", "Add at least one figure")
    resolved = [_preset_for(figure, presets) for figure in figures]
    inpaint = scene.base.inpaint
    active = [index for index, figure in enumerate(figures) if figure.repaint or not inpaint]
    if not active:
        raise SceneError("comfy_scene_inpaint_figures", "Tick at least one figure to repaint")
    if inpaint and any(figures[index].region is None for index in active):
        raise SceneError("comfy_scene_inpaint_region",
                         "Each repainted figure needs its own region box")
    graph.add(CKPT, "CheckpointLoaderSimple", "底模", ckpt_name=scene.sampler.checkpoint)
    model, clip, vae = [CKPT, 0], [CKPT, 1], [CKPT, 2]
    if scene.style.lora:
        graph.add(STYLE, "LoraLoader", "画风 LoRA", lora_name=scene.style.lora,
                  strength_model=_round(scene.style.strength),
                  strength_clip=_round(scene.style.strength), model=model, clip=clip)
        model, clip = [STYLE, 0], [STYLE, 1]
    image = graph.add(BASE_IMAGE, "LoadImage",
                      "NovelAI 底图" if scene.base.comfy_image_id is None else "精修底图",
                      image=f"base-{base_sha256}.png")
    latent = graph.add(BASE_ENCODE, "VAEEncode", pixels=image, vae=vae)
    base = ", ".join(split_tags(scene.base_prompt.replace(_POSITIONS, "")))
    sampler = _plain_sampler(scene.sampler.name)
    if sampler != scene.sampler.name:
        warnings.append(f"底图重绘使用 {sampler}（区域采样不能用 ancestral 采样器）")
    loras = [scene.style.lora] if scene.style.lora else []

    def figure_parts(index: int) -> tuple[list, list, str, str]:
        """(model, clip of the figure's positive text, positive, negative) of one figure."""
        figure, preset = figures[index], resolved[index]
        figure_model, figure_clip = model, clip
        lora_name, strength = _figure_lora(figure, preset, False)
        if lora_name:
            figure_model = graph.add(str(1001 + index), "LoraLoaderModelOnly",
                                     lora_name=lora_name,
                                     strength_model=_round(strength), model=model)
            figure_clip = _figure_clip(graph, str(1001 + index), lora_name, strength, clip)
            loras.append(lora_name)
        positive, negative = figure_detail_texts(scene, presets, index)
        return figure_model, figure_clip, positive, negative

    structure = scene.structure
    lock_first = structure.enabled and structure.passes == "both"
    lock_upscale = structure.enabled and scene.base.upscale > 1
    if structure.enabled and not (lock_first or lock_upscale):
        warnings.append("结构锁定设为只锁放大后的重绘，但没有放大，这次不锁线稿")
    if lock_first or lock_upscale:
        graph.add(CN_CANNY, "ControlNetLoader", "线稿 ControlNet",
                  control_net_name=structure.model)
    if lock_first:
        graph.add(CANNY, "Canny", "底图线稿", image=image,
                  low_threshold=_round(structure.low), high_threshold=_round(structure.high))

    def locked(node_id: str, positive: list, negative: list) -> tuple[list, list]:
        """Attach the Canny ControlNet; the hint is resized to each pass's latent."""
        if not (lock_upscale if node_id.endswith("u") else lock_first):
            return positive, negative
        graph.add(node_id, "ControlNetApplyAdvanced", positive=positive, negative=negative,
                  control_net=[CN_CANNY, 0], image=[CANNY, 0],
                  strength=_round(structure.strength), start_percent=0.0,
                  end_percent=_round(structure.end), vae=vae)
        return [node_id, 0], [node_id, 1]

    def regional(node_id: str, samples: list, denoise: float, node_seed: int,
                 suffix: str) -> list:
        if len(parts) == 1:
            figure_model, figure_clip, positive, negative = parts[0]
            positive_cond, negative_cond = locked(
                f"1102{suffix}", _text(graph, f"1101{suffix}", figure_clip, positive),
                _text(graph, f"1151{suffix}", clip, negative))
            return graph.add(node_id, "KSampler", seed=node_seed, steps=scene.sampler.steps,
                             cfg=_round(scene.sampler.cfg), sampler_name=sampler,
                             scheduler=scene.sampler.scheduler, denoise=_round(denoise),
                             model=figure_model, positive=positive_cond,
                             negative=negative_cond, latent_image=samples)
        base_positive, base_negative = locked(
            f"2002{suffix}",
            _text(graph, f"{BASE_TEXT}{suffix}", clip,
                  _join(scene.style.trigger, scene.quality, base)),
            _text(graph, f"{NEGATIVE_TEXT}{suffix}", clip, scene.negative))
        pipe = graph.add(f"2000{suffix}", "ToBasicPipe", model=model, clip=clip, vae=vae,
                         positive=base_positive, negative=base_negative)
        provider = graph.add(f"2001{suffix}", "KSamplerAdvancedProvider",
                             cfg=_round(scene.sampler.cfg), sampler_name=sampler,
                             scheduler=scene.sampler.scheduler, sigma_factor=1.0,
                             basic_pipe=pipe)
        combined: dict[str, Any] = {}
        for index, (figure_model, figure_clip, positive, negative) in enumerate(parts):
            b = 2100 + 10 * index
            figure_positive, figure_negative = locked(
                f"{b + 7}{suffix}", _text(graph, f"{b + 1}{suffix}", figure_clip, positive),
                _text(graph, f"{b + 2}{suffix}", clip, negative))
            figure_pipe = graph.add(
                f"{b + 3}{suffix}", "ToBasicPipe", model=figure_model, clip=clip, vae=vae,
                positive=figure_positive, negative=figure_negative)
            figure_provider = graph.add(
                f"{b + 4}{suffix}", "KSamplerAdvancedProvider", cfg=_round(scene.sampler.cfg),
                sampler_name=sampler, scheduler=scene.sampler.scheduler, sigma_factor=1.0,
                basic_pipe=figure_pipe)
            mask = masks[index] if masks else _mask(graph, f"{b + 5}{suffix}", samples,
                                                    regions[index], 1.0)
            combined[f"regional_prompts{index + 1}"] = graph.add(
                f"{b + 6}{suffix}", "RegionalPrompt", mask=mask,
                advanced_sampler=figure_provider, variation_seed=0, variation_strength=0.0,
                variation_method="linear")
        prompts = graph.add(f"2200{suffix}", "CombineRegionalPrompts", **combined)
        return graph.add(node_id, "RegionalSampler", seed=node_seed, seed_2nd=0,
                         seed_2nd_mode="ignore", steps=scene.sampler.steps, base_only_steps=2,
                         denoise=_round(denoise), samples=samples, base_sampler=provider,
                         regional_prompts=prompts, overlap_factor=10, restore_latent=True,
                         additional_mode="ratio between", additional_sampler="AUTO",
                         additional_sigma_ratio=0.3)

    every_region = base_regions(figures)
    regions = [every_region[index] for index in active]
    parts = [figure_parts(index) for index in active]
    brushed = brush_masks(scene, regions) if (not inpaint and len(parts) > 1) else None
    masks: list[list] = []
    mask_files: dict[str, bytes] = {}
    if brushed is not None:
        pngs, regions = brushed
        for index, png in enumerate(pngs):
            name = f"mask-{hashlib.sha256(png).hexdigest()}.png"
            mask_files[name] = png
            masks.append(graph.add(str(MASK_BASE + index), "LoadImageMask",
                                   f"人物 {index + 1} 画笔选区", image=name, channel="red"))
    samples = regional(FIRST_SAMPLER, latent, scene.base.denoise, seed, "")
    if scene.base.upscale > 1:
        decoded = graph.add(FIRST_DECODE, "VAEDecode", samples=samples, vae=vae)
        scale = scene.base.upscale
        if scene.base.upscale_model:
            graph.add(UPSCALE_LOADER, "UpscaleModelLoader", "AI 放大模型",
                      model_name=scene.base.upscale_model)
            decoded = graph.add(UPSCALE_WITH_MODEL, "ImageUpscaleWithModel",
                                upscale_model=[UPSCALE_LOADER, 0], image=decoded)
            scale /= 4  # the model enlarges 4x; scale down to the target
        graph.add(UPSCALE, "ImageScaleBy", image=decoded,
                  upscale_method=scene.repaint.upscale_method, scale_by=_round(scale))
        upscaled = graph.add(ENCODE, "VAEEncode", pixels=[UPSCALE, 0], vae=vae)
        if lock_upscale and not lock_first:
            # Lines of the first pass's result: keep its new details, only stop drift.
            graph.add(CANNY, "Canny", "第一遍结果线稿", image=[UPSCALE, 0],
                      low_threshold=_round(structure.low),
                      high_threshold=_round(structure.high))
        samples = regional(str(REPAINT_SAMPLER_BASE), upscaled, scene.base.upscale_denoise,
                           repaint_seed(seed, 0), "u")
    final = graph.add(DECODE, "VAEDecode", samples=samples, vae=vae)
    if inpaint:
        if scene.hand_detail.enabled:
            final = hand_detail(graph, scene, seed, final, model, clip, vae)
        final = inpaint_composite(graph, scene, seed, image, final, clip, vae, parts, regions)
    else:
        if scene.face_detail.enabled:
            final = face_detail(graph, scene, seed, final, clip, vae, parts, regions, masks)
        if scene.hand_detail.enabled:
            final = hand_detail(graph, scene, seed, final, model, clip, vae)
    graph.add(SAVE, "SaveImage", filename_prefix="nai_scene/final", images=final)
    return CompiledScene(graph=graph.nodes, pose_png=None, pose_sha256=None,
                         outputs={SAVE: "final"}, seed_node=FIRST_SAMPLER,
                         loras=list(dict.fromkeys(loras)), warnings=warnings,
                         base_sha256=base_sha256, masks=mask_files)



def _soft_mask_png(png: bytes, width: int, height: int, feather: float) -> bytes:
    """Feather a binary brush mask PNG for Anima sequential LLLite inpainting."""
    radius = max(4.0, round(max(feather, 0.015) * min(width, height)))
    with Image.open(io.BytesIO(png)) as raw:
        blurred = raw.convert("L").filter(ImageFilter.GaussianBlur(radius=radius))
    out = io.BytesIO()
    blurred.save(out, "PNG")
    return out.getvalue()


def _anima_load(graph: _Graph, scene: ComfyScene) -> tuple[list, list, list, list, list[str]]:
    """Load Anima UNet + Qwen3 CLIP + Qwen VAE and optional global style LoRA (model-only)."""
    unet = graph.add(CKPT, "UNETLoader", "Anima 底模",
                     unet_name=scene.sampler.checkpoint, weight_dtype="default")
    clip = graph.add(ANIMA_CLIP_NODE, "CLIPLoader", "Qwen3 文本编码",
                     clip_name=ANIMA_CLIP, type="qwen_image", device="default")
    vae = graph.add(ANIMA_VAE_NODE, "VAELoader", "Qwen VAE", vae_name=ANIMA_VAE)
    loras: list[str] = []
    model = unet
    if scene.style.lora:
        model = graph.add(STYLE, "LoraLoaderModelOnly", "画风 LoRA",
                          model=model, lora_name=scene.style.lora,
                          strength_model=_round(scene.style.strength))
        loras.append(scene.style.lora)
    return model, clip, vae, unet, loras


def _anima_figure_negative_lora(
    scene: ComfyScene, figure: ComfySceneFigure, preset: CharacterPreset | None,
) -> tuple[str | None, float]:
    """Precedence: figure override ('' disables) -> preset default -> scene default."""
    if figure.negative_lora == "":
        return None, 0.0
    if figure.negative_lora is not None:
        strength = figure.negative_strength if figure.negative_strength is not None else -1.0
        return figure.negative_lora, strength
    if preset is not None and preset.anima_negative_lora:
        strength = (figure.negative_strength if figure.negative_strength is not None
                    else preset.anima_negative_strength)
        return preset.anima_negative_lora, strength
    if scene.style.negative_lora:
        strength = (figure.negative_strength if figure.negative_strength is not None
                    else scene.style.negative_strength)
        return scene.style.negative_lora, strength
    return None, 0.0


def _anima_figure_model(graph: _Graph, scene: ComfyScene, base_model: list, index: int,
                        preset: CharacterPreset | None,
                        loras: list[str]) -> list:
    """Chain a figure's Anima LoRA (and optional negative style-strip LoRA) onto ``base_model``."""
    figure = scene.figures[index]
    lora_name, strength = _figure_lora(figure, preset, True)
    if not lora_name:
        return base_model
    m = graph.add(str(1001 + index), "LoraLoaderModelOnly", f"角色 LoRA {index + 1}",
                  model=base_model, lora_name=lora_name, strength_model=_round(strength))
    loras.append(lora_name)
    neg_lora, neg_strength = _anima_figure_negative_lora(scene, figure, preset)
    if neg_lora and abs(neg_strength) > 1e-6:
        m = graph.add(f"{1001 + index}g", "LoraLoaderModelOnly", f"去画风负权 {index + 1}",
                      model=m, lora_name=neg_lora, strength_model=_round(neg_strength))
        loras.append(neg_lora)
    return m


def _anima_canny_inverted(graph: _Graph, canny_id: str, inv_id: str, title: str,
                          image: list, low: float, high: float) -> list:
    """Inverted Canny lines (black lines on white background) required by Anima LLLite."""
    c = graph.add(canny_id, "Canny", title, image=image,
                  low_threshold=_round(low), high_threshold=_round(high))
    return graph.add(inv_id, "ImageInvert", image=c)


def _anima_lllite_apply(graph: _Graph, node_id: str, model: list, patch: list, image: list,
                        strength: float, end: float, mask: list | None = None) -> list:
    inputs: dict[str, Any] = {
        "model": model, "model_patch": patch, "image": image,
        "strength": _round(strength), "start_percent": 0.0, "end_percent": _round(end),
    }
    if mask is not None:
        inputs["mask"] = mask
    return graph.add(node_id, "AnimaLLLiteApply", **inputs)


def _anima_patch_name(structure: ComfySceneStructure) -> str:
    if structure.model == DEFAULT_CANNY_CONTROLNET:
        return ANIMA_LLLITE_ANY
    return structure.model


def _anima_upscale_params(structure: ComfySceneStructure) -> tuple[float, float]:
    up_strength = structure.upscale_strength if structure.upscale_strength is not None else 0.45
    up_end = structure.upscale_end if structure.upscale_end is not None else 0.65
    return up_strength, up_end


def _anima_box_mask(graph: _Graph, canvas: ComfySceneCanvas, zero: list,
                    region: ComfySceneRegion, node_id: str) -> list:
    """Core ComfyUI pixel mask for a box region (avoids ComfyUI-ppm LatentToMaskBB)."""
    x, y, w, h, _edges = box_mask_pixels(canvas, region, 0.0)
    box = graph.add(f"{node_id}b", "SolidMask", value=1.0, width=w, height=h)
    return graph.add(node_id, "MaskComposite", destination=zero, source=box,
                     x=x, y=y, operation="add")


def _anima_scale_mask(graph: _Graph, mask: list, size_id: str, prefix: str) -> list:
    """Resize a base-canvas mask to match an upscaled image's GetImageSize node."""
    pic = graph.add(f"{prefix}a", "MaskToImage", mask=mask)
    scaled = graph.add(f"{prefix}b", "ImageScale", image=pic, upscale_method="bilinear",
                       width=[size_id, 0], height=[size_id, 1], crop="disabled")
    return graph.add(f"{prefix}c", "ImageToMask", image=scaled, channel="red")


def _anima_box_soft_mask(graph: _Graph, canvas: ComfySceneCanvas, zero: list,
                         region: ComfySceneRegion, feather: float, node_base: int) -> list:
    x, y, w, h, edges = box_mask_pixels(canvas, region, feather)
    mask = graph.add(str(node_base), "SolidMask", value=1.0, width=w, height=h)
    if any(edges):
        left, top, right, bottom = edges
        mask = graph.add(str(node_base + 1), "FeatherMask", mask=mask,
                         left=left, top=top, right=right, bottom=bottom)
    return graph.add(str(node_base + 2), "MaskComposite", destination=zero,
                     source=mask, x=x, y=y, operation="add")


def compile_anima_base_scene(scene: ComfyScene, presets: dict[str, CharacterPreset], seed: int,
                             base_sha256: str) -> CompiledScene:
    """Anima v1.0 base repaint: 4_lightlock (RegionalSampler) or 5_seq_inpaint (LLLite inpaint)."""
    assert scene.base is not None
    graph = _Graph()
    warnings: list[str] = []
    figures = scene.figures
    if not figures:
        raise SceneError("comfy_scene_figures_required", "Add at least one figure")
    resolved = [_preset_for(figure, presets) for figure in figures]
    inpaint = scene.base.inpaint
    seq_inpaint = inpaint or scene.base.repaint_mode == "seq_inpaint"
    active = [index for index, figure in enumerate(figures) if figure.repaint or not inpaint]
    if not active:
        raise SceneError("comfy_scene_inpaint_figures", "Tick at least one figure to repaint")
    if inpaint and any(figures[index].region is None and not figures[index].mask
                       for index in active):
        raise SceneError("comfy_scene_inpaint_region",
                         "Each repainted figure needs its own region box")

    style_model, clip, vae, _unet, loras = _anima_load(graph, scene)
    image = graph.add(BASE_IMAGE, "LoadImage",
                      "NovelAI 底图" if scene.base.comfy_image_id is None else "精修底图",
                      image=f"base-{base_sha256}.png")
    base_text_clean = ", ".join(split_tags(scene.base_prompt.replace(_POSITIONS, "")))
    single_sampler = scene.sampler.name or "er_sde"
    reg_sampler = "euler"
    scheduler = scene.sampler.scheduler or "simple"

    parts: list[tuple[list, list, str, str]] = []
    for index in active:
        fmodel = _anima_figure_model(graph, scene, style_model, index, resolved[index], loras)
        positive, negative = figure_detail_texts(scene, presets, index)
        parts.append((fmodel, clip, positive, negative))

    every_region = base_regions(figures)
    regions = [every_region[index] for index in active]
    brushed = brush_masks(scene, every_region) if any(figures[i].mask for i in active) else None
    masks: list[list] = []
    soft_masks: list[list] = []
    mask_files: dict[str, bytes] = {}
    if brushed is not None:
        all_pngs, all_boxes = brushed
        regions = [all_boxes[index] for index in active]
        for rank, index in enumerate(active):
            png = all_pngs[index]
            name = f"mask-{hashlib.sha256(png).hexdigest()}.png"
            mask_files[name] = png
            masks.append(graph.add(str(MASK_BASE + rank), "LoadImageMask",
                                   f"人物 {rank + 1} 画笔选区", image=name, channel="red"))
            if seq_inpaint:
                soft_png = _soft_mask_png(png, scene.canvas.w, scene.canvas.h, scene.base.feather)
                sname = f"mask-{hashlib.sha256(soft_png).hexdigest()}.png"
                mask_files[sname] = soft_png
                soft_masks.append(graph.add(f"{MASK_BASE + rank}s", "LoadImageMask",
                                            f"人物 {rank + 1} 羽化选区", image=sname,
                                            channel="red"))

    region_masks: list[list] = list(masks)
    if not region_masks and len(parts) > 1:
        zero_reg = graph.add("2099", "SolidMask", value=0.0,
                             width=scene.canvas.w, height=scene.canvas.h)
        region_masks = [
            _anima_box_mask(graph, scene.canvas, zero_reg, regions[rank], f"21{rank:02d}m")
            for rank in range(len(parts))
        ]

    structure = scene.structure
    lock_first = structure.enabled and structure.passes == "both" and not seq_inpaint
    lock_upscale = structure.enabled and scene.base.upscale > 1
    patch_node: list | None = None

    def ensure_patch() -> list:
        nonlocal patch_node
        if patch_node is None:
            patch_node = graph.add(CN_CANNY, "ModelPatchLoader", "Anima LLLite 线稿补丁",
                                   name=_anima_patch_name(structure))
        return patch_node

    def regional_anima(node_id: str, samples: list, denoise: float, node_seed: int,
                       suffix: str, lock_img: list | None, lock_strength: float,
                       lock_end: float, base_only_steps: int) -> list:
        def maybe_lock(nid: str, m: list) -> list:
            if lock_img is None:
                return m
            return _anima_lllite_apply(graph, nid, m, ensure_patch(), lock_img,
                                       lock_strength, lock_end)

        if len(parts) == 1:
            fmodel, fclip, pos, neg = parts[0]
            m1 = maybe_lock(f"1102{suffix}", fmodel)
            return graph.add(node_id, "KSampler", seed=node_seed, steps=scene.sampler.steps,
                             cfg=_round(scene.sampler.cfg), sampler_name=single_sampler,
                             scheduler=scheduler, denoise=_round(denoise), model=m1,
                             positive=_text(graph, f"1101{suffix}", fclip, pos),
                             negative=_text(graph, f"1151{suffix}", clip, neg),
                             latent_image=samples)
        sm = maybe_lock(f"2002{suffix}", style_model)
        bp = _text(graph, f"{BASE_TEXT}{suffix}", clip,
                   _join(scene.style.trigger, scene.quality, base_text_clean))
        bn = _text(graph, f"{NEGATIVE_TEXT}{suffix}", clip, scene.negative)
        pipe = graph.add(f"2000{suffix}", "ToBasicPipe", model=sm, clip=clip, vae=vae,
                         positive=bp, negative=bn)
        provider = graph.add(f"2001{suffix}", "KSamplerAdvancedProvider",
                             cfg=_round(scene.sampler.cfg), sampler_name=reg_sampler,
                             scheduler=scheduler, sigma_factor=1.0, basic_pipe=pipe)
        combined: dict[str, Any] = {}
        for rank, (fmodel, fclip, pos, neg) in enumerate(parts):
            b = 2100 + 10 * rank
            fm = maybe_lock(f"{b + 7}{suffix}", fmodel)
            fp = _text(graph, f"{b + 1}{suffix}", fclip, pos)
            fn = _text(graph, f"{b + 2}{suffix}", clip, neg)
            fpipe = graph.add(f"{b + 3}{suffix}", "ToBasicPipe", model=fm, clip=clip, vae=vae,
                              positive=fp, negative=fn)
            fprov = graph.add(f"{b + 4}{suffix}", "KSamplerAdvancedProvider",
                              cfg=_round(scene.sampler.cfg), sampler_name=reg_sampler,
                              scheduler=scheduler, sigma_factor=1.0, basic_pipe=fpipe)
            mask = region_masks[rank]
            combined[f"regional_prompts{rank + 1}"] = graph.add(
                f"{b + 6}{suffix}", "RegionalPrompt", mask=mask,
                advanced_sampler=fprov, variation_seed=0, variation_strength=0.0,
                variation_method="linear")
        rprompts = graph.add(f"2200{suffix}", "CombineRegionalPrompts", **combined)
        return graph.add(node_id, "RegionalSampler", seed=node_seed, seed_2nd=0,
                         seed_2nd_mode="ignore", steps=scene.sampler.steps,
                         base_only_steps=base_only_steps, denoise=_round(denoise),
                         samples=samples, base_sampler=provider, regional_prompts=rprompts,
                         overlap_factor=10, restore_latent=True,
                         additional_mode="ratio between", additional_sampler="AUTO",
                         additional_sigma_ratio=0.3)

    if seq_inpaint:
        inpaint_patch = graph.add(ANIMA_INPAINT_PATCH, "ModelPatchLoader",
                                  "Anima 局部重绘补丁", name=ANIMA_LLLITE_INPAINT)
        if not soft_masks:
            zero = graph.add(INPAINT_ZERO, "SolidMask", value=0.0,
                             width=scene.canvas.w, height=scene.canvas.h)
            soft_masks = [
                _anima_box_soft_mask(graph, scene.canvas, zero, regions[rank],
                                     scene.base.feather, INPAINT_BASE + 10 * rank)
                for rank in range(len(parts))
            ]
        if inpaint:
            cur = image
        else:
            lat0 = graph.add(BASE_ENCODE, "VAEEncode", pixels=image, vae=vae)
            bp0 = _text(graph, BASE_TEXT, clip,
                        _join(scene.style.trigger, scene.quality, base_text_clean))
            bn0 = _text(graph, NEGATIVE_TEXT, clip, scene.negative)
            s0 = graph.add(FIRST_SAMPLER, "KSampler", seed=seed, steps=scene.sampler.steps,
                           cfg=_round(scene.sampler.cfg), sampler_name=single_sampler,
                           scheduler=scheduler, denoise=_round(min(0.40, scene.base.denoise)),
                           model=style_model, positive=bp0, negative=bn0, latent_image=lat0)
            cur = graph.add("22", "VAEDecode", samples=s0, vae=vae)
        for rank, (fmodel, fclip, pos, neg) in enumerate(parts):
            b = SEQ_INPAINT_SAMPLER_BASE + 10 * rank
            lat_i = graph.add(f"{b}e", "VAEEncode", pixels=cur, vae=vae)
            lat_m = graph.add(f"{b}m", "SetLatentNoiseMask", samples=lat_i,
                              mask=soft_masks[rank])
            im_i = _anima_lllite_apply(graph, f"{b}l", fmodel, inpaint_patch, cur,
                                       1.0, 1.0, mask=soft_masks[rank])
            fp = _text(graph, f"{b}p", fclip, pos)
            fn = _text(graph, f"{b}n", clip, neg)
            sampler_id = FIRST_SAMPLER if (inpaint and rank == 0) else str(b)
            s_seed = seed if sampler_id == FIRST_SAMPLER else repaint_seed(seed, 20 + rank)
            si = graph.add(sampler_id, "KSampler", f"逐人重绘 {rank + 1}", seed=s_seed,
                           steps=scene.sampler.steps, cfg=_round(scene.sampler.cfg),
                           sampler_name=single_sampler, scheduler=scheduler,
                           denoise=_round(scene.base.denoise), model=im_i,
                           positive=fp, negative=fn, latent_image=lat_m)
            rep_i = graph.add(f"{b}d", "VAEDecode", samples=si, vae=vae)
            cur = graph.add(f"{b}c", "ImageCompositeMasked", f"贴回人物 {rank + 1}",
                            destination=cur, source=rep_i, x=0, y=0,
                            resize_source=False, mask=soft_masks[rank])
        pass1_image = cur
    else:
        lat0 = graph.add(BASE_ENCODE, "VAEEncode", pixels=image, vae=vae)
        lock1 = (
            _anima_canny_inverted(graph, CANNY, f"{CANNY}i", "底图线稿", image,
                                  structure.low, structure.high)
            if lock_first else None
        )
        samples = regional_anima(FIRST_SAMPLER, lat0, scene.base.denoise, seed, "",
                                 lock1, structure.strength, structure.end, 4)
        pass1_image = graph.add(FIRST_DECODE if scene.base.upscale > 1 else DECODE,
                                "VAEDecode", samples=samples, vae=vae)

    outputs: dict[str, Literal["final", "first_pass"]] = {SAVE: "final"}
    if scene.base.upscale > 1:
        if scene.keep_first_pass:
            graph.add(FIRST_SAVE, "SaveImage", "第一遍（放大前）",
                      filename_prefix="nai_scene/first", images=pass1_image)
            outputs[FIRST_SAVE] = "first_pass"
        decoded = pass1_image
        scale = scene.base.upscale
        if scene.base.upscale_model:
            graph.add(UPSCALE_LOADER, "UpscaleModelLoader", "AI 放大模型",
                      model_name=scene.base.upscale_model)
            decoded = graph.add(UPSCALE_WITH_MODEL, "ImageUpscaleWithModel",
                                upscale_model=[UPSCALE_LOADER, 0], image=decoded)
            scale /= 4
        scaled = graph.add(UPSCALE, "ImageScaleBy", image=decoded,
                           upscale_method=scene.repaint.upscale_method, scale_by=_round(scale))
        upscaled = graph.add(ENCODE, "VAEEncode", pixels=scaled, vae=vae)
        up_strength, up_end = _anima_upscale_params(structure)
        lock2 = (
            _anima_canny_inverted(graph, f"{CANNY}u", f"{CANNY}ui", "放大遍线稿", scaled,
                                  structure.low, structure.high)
            if lock_upscale else None
        )
        s2 = regional_anima(str(REPAINT_SAMPLER_BASE), upscaled, scene.base.upscale_denoise,
                            repaint_seed(seed, 0), "u", lock2, up_strength, up_end, 2)
        final = graph.add(DECODE, "VAEDecode", samples=s2, vae=vae)
    else:
        final = pass1_image

    if inpaint:
        # Run detailers before final masked paste so untouched areas remain pixel-identical.
        if scene.face_detail.enabled:
            final = face_detail(graph, scene, seed, final, clip, vae, parts, regions,
                                masks or None, force_region_filter=True)
        if scene.hand_detail.enabled:
            final = hand_detail(graph, scene, seed, final, style_model, clip, vae)
        if scene.base.upscale > 1:
            dest = graph.add(INPAINT_BASE_SCALE, "ImageScaleBy", "原图放大（贴回用）",
                             image=image, upscale_method=scene.repaint.upscale_method,
                             scale_by=_round(scene.base.upscale))
            graph.add("4002", "GetImageSize", image=dest)
            for rank, smask in enumerate(soft_masks):
                scaled_mask = _anima_scale_mask(graph, smask, "4002", f"4005_{rank}")
                dest = graph.add(f"{INPAINT_BASE + 10 * rank}u", "ImageCompositeMasked",
                                 f"放大贴回人物 {rank + 1}", destination=dest, source=final,
                                 x=0, y=0, resize_source=False, mask=scaled_mask)
            final = dest
        elif scene.face_detail.enabled or scene.hand_detail.enabled:
            dest = image
            for rank, smask in enumerate(soft_masks):
                dest = graph.add(f"{INPAINT_BASE + 10 * rank}f", "ImageCompositeMasked",
                                 f"精修贴回人物 {rank + 1}", destination=dest, source=final,
                                 x=0, y=0, resize_source=False, mask=smask)
            final = dest
    else:
        if scene.face_detail.enabled:
            final = face_detail(graph, scene, seed, final, clip, vae, parts, regions,
                                masks or None)
        if scene.hand_detail.enabled:
            final = hand_detail(graph, scene, seed, final, style_model, clip, vae)
    graph.add(SAVE, "SaveImage", filename_prefix="nai_scene/final", images=final)
    return CompiledScene(graph=graph.nodes, pose_png=None, pose_sha256=None,
                         outputs=outputs, seed_node=FIRST_SAMPLER,
                         loras=list(dict.fromkeys(loras)), warnings=warnings,
                         base_sha256=base_sha256, masks=mask_files)


def compile_anima_scene(scene: ComfyScene, presets: dict[str, CharacterPreset],
                        seed: int = 0,
                        pose3d_sha256: str | None = None) -> CompiledScene:
    """Anima v1.0 single/zero-figure txt2img (+ optional 3D pose LLLite & 1.5x upscale)."""
    figures = scene.figures
    pose3d = scene.pose3d if (scene.pose3d is not None and scene.pose3d.enabled) else None
    if any(figure.mask for figure in figures):
        raise SceneError("comfy_scene_mask_without_base",
                         "Brush regions require a base picture")
    if len(figures) > 1:
        if pose3d is not None:
            raise SceneError("comfy_scene_pose3d_single_only",
                             "3D 姿势控制目前仅支持单人直出，请保留 1 个人物或关闭 3D 姿势")
        raise SceneError("comfy_scene_anima_base_required",
                         "Anima 多人作图需要底图（请上传底图、从图库选图，"
                         "或开启 NovelAI 自动底图）")
    if pose3d is not None and pose3d_sha256 is None:
        raise SceneError("comfy_scene_pose3d_unavailable",
                         "3D 姿势渲染图不可用，请重新渲染姿势")
    graph = _Graph()
    warnings: list[str] = []
    resolved = [_preset_for(figure, presets) for figure in figures]
    style_model, clip, vae, _unet, loras = _anima_load(graph, scene)
    model = (_anima_figure_model(graph, scene, style_model, 0, resolved[0], loras)
             if figures else style_model)
    sample_model = model
    if pose3d is not None and pose3d_sha256 is not None:
        pose_img = graph.add(POSE_IMAGE, "LoadImage", "3D 姿势图",
                             image=f"{pose3d_sha256}.png")
        sample_model = graph.add(
            CN_APPLY, "AnimaLLLiteApply_sdscripts", "Anima 3D 姿势控制",
            model=model,
            lllite_name=pose3d.model,
            image=pose_img,
            strength=_round(pose3d.strength),
            start_percent=_round(pose3d.start),
            end_percent=_round(pose3d.end),
            preserve_wrapper=True,
        )
    latent = graph.add(LATENT, "EmptyLatentImage", "画布",
                       width=scene.canvas.w, height=scene.canvas.h, batch_size=1)
    if figures:
        positive_text, negative_text = figure_detail_texts(scene, presets, 0)
    else:
        positive_text = base_text(scene, presets)
        negative_text = scene.negative
    single_sampler = scene.sampler.name or "er_sde"
    scheduler = scene.sampler.scheduler or "simple"
    samples = graph.add(FIRST_SAMPLER, "KSampler", seed=seed, steps=scene.sampler.steps,
                        cfg=_round(scene.sampler.cfg), sampler_name=single_sampler,
                        scheduler=scheduler, denoise=1.0, model=sample_model,
                        positive=_text(graph, BASE_TEXT, clip, positive_text),
                        negative=_text(graph, NEGATIVE_TEXT, clip, negative_text),
                        latent_image=latent)
    outputs = {SAVE: "final"}
    if scene.repaint.mode != "off" and scene.repaint.scale > 1:
        first_img = graph.add(FIRST_DECODE, "VAEDecode", samples=samples, vae=vae)
        if scene.keep_first_pass:
            graph.add(FIRST_SAVE, "SaveImage", "第一遍（放大前）",
                      filename_prefix="nai_scene/first", images=first_img)
            outputs[FIRST_SAVE] = "first_pass"
        graph.add(UPSCALE_LOADER, "UpscaleModelLoader", "AI 放大模型",
                  model_name=DEFAULT_UPSCALE_MODEL)
        up = graph.add(UPSCALE_WITH_MODEL, "ImageUpscaleWithModel",
                       upscale_model=[UPSCALE_LOADER, 0], image=first_img)
        scaled = graph.add(UPSCALE, "ImageScaleBy", image=up,
                           upscale_method=scene.repaint.upscale_method,
                           scale_by=_round(scene.repaint.scale / 4.0))
        upscaled = graph.add(ENCODE, "VAEEncode", pixels=scaled, vae=vae)
        r_model = model
        if scene.structure.enabled:
            patch = graph.add(CN_CANNY, "ModelPatchLoader", "Anima LLLite 线稿补丁",
                              name=_anima_patch_name(scene.structure))
            ulock = _anima_canny_inverted(graph, f"{CANNY}u", f"{CANNY}ui", "放大遍线稿",
                                          scaled, scene.structure.low, scene.structure.high)
            up_strength, up_end = _anima_upscale_params(scene.structure)
            r_model = _anima_lllite_apply(graph, "1102u", model, patch, ulock,
                                          up_strength, up_end)
        r_denoise = scene.repaint.passes[0] if scene.repaint.passes else 0.35
        samples = graph.add(str(REPAINT_SAMPLER_BASE), "KSampler",
                            seed=repaint_seed(seed, 0), steps=scene.repaint.steps,
                            cfg=_round(scene.sampler.cfg), sampler_name=single_sampler,
                            scheduler=scheduler, denoise=_round(r_denoise), model=r_model,
                            positive=_text(graph, REPAINT_TEXT, clip, positive_text),
                            negative=_text(graph, REPAINT_NEGATIVE, clip, negative_text),
                            latent_image=upscaled)
    final = graph.add(DECODE, "VAEDecode", samples=samples, vae=vae)
    if scene.face_detail.enabled and figures:
        final = face_detail(graph, scene, seed, final, clip, vae,
                            [(model, clip, positive_text, negative_text)], [None])
    if scene.hand_detail.enabled:
        final = hand_detail(graph, scene, seed, final, style_model, clip, vae)
    graph.add(SAVE, "SaveImage", filename_prefix="nai_scene/final", images=final)
    return CompiledScene(graph=graph.nodes, pose_png=None,
                         pose_sha256=pose3d_sha256 if pose3d is not None else None,
                         outputs=outputs, seed_node=FIRST_SAMPLER,
                         loras=list(dict.fromkeys(loras)), warnings=warnings)


def compile_scene(scene: ComfyScene, presets: dict[str, CharacterPreset],
                  seed: int = 0, base_sha256: str | None = None,
                  pose3d_sha256: str | None = None) -> CompiledScene:
    pose3d_on = scene.pose3d is not None and scene.pose3d.enabled
    if is_anima_checkpoint(scene.sampler.checkpoint):
        if scene.base is not None:
            if pose3d_on:
                raise SceneError("comfy_scene_pose3d_no_base",
                                 "3D 姿势控制仅用于无底图单人直出，请先移除底图")
            if base_sha256 is None:
                raise SceneError("comfy_scene_base_unavailable",
                                 "The base image is unavailable")
            return compile_anima_base_scene(scene, presets, seed, base_sha256)
        return compile_anima_scene(scene, presets, seed, pose3d_sha256=pose3d_sha256)
    if pose3d_on:
        raise SceneError("comfy_scene_pose3d_anima_only", "3D 姿势控制仅支持 Anima 模型")
    if scene.base is not None:
        if base_sha256 is None:
            raise SceneError("comfy_scene_base_unavailable", "The base image is unavailable")
        return compile_base_scene(scene, presets, seed, base_sha256)
    graph = _Graph()
    warnings: list[str] = []
    figures = scene.figures
    if any(figure.mask for figure in figures):
        warnings.append("画笔选区只用于 NovelAI 底图重绘，按骨架作图时忽略")
    resolved = [_preset_for(figure, presets) for figure in figures]
    regions = [figure_region(figure) for figure in figures]
    if len(figures) > 1 and any(region is None for region in regions):
        raise SceneError("comfy_scene_region_missing",
                         "Each figure needs a region box or visible joints")
    count = len(figures)

    graph.add(CKPT, "CheckpointLoaderSimple", "底模",
                           ckpt_name=scene.sampler.checkpoint)
    model, clip, vae = [CKPT, 0], [CKPT, 1], [CKPT, 2]
    if scene.style.lora:
        graph.add(STYLE, "LoraLoader", "画风 LoRA", lora_name=scene.style.lora,
                  strength_model=_round(scene.style.strength),
                  strength_clip=_round(scene.style.strength), model=model, clip=clip)
        model, clip = [STYLE, 0], [STYLE, 1]

    lora_figures: list[tuple[int, CharacterPreset | None, str, float]] = []
    for index, (figure, preset) in enumerate(zip(figures, resolved, strict=True)):
        lora_name, strength = _figure_lora(figure, preset, False)
        if lora_name:
            lora_figures.append((index, preset, lora_name, strength))
    for index, _preset, lora_name, strength in lora_figures:
        model = graph.add(str(1001 + index), "LoraLoaderModelOnly", lora_name=lora_name,
                          strength_model=_round(strength), model=model)
    if len(lora_figures) > 2:
        warnings.append("超过 2 个角色 LoRA 尚未实测，效果可能不稳定")

    graph.add(LATENT, "EmptyLatentImage", width=scene.canvas.w, height=scene.canvas.h,
              batch_size=1)
    latent = [LATENT, 0]
    use_negpip = count > 0
    style_clip = clip
    if use_negpip:
        graph.add(NEGPIP, "CLIPNegPip", "NegPiP（允许负权重）", model=model, clip=clip)
        model, clip = [NEGPIP, 0], [NEGPIP, 1]
    # Figure i's own prompts: style clip + its LoRA's text encoder ({1001+i}c) + NegPiP
    # ({1001+i}n); figures without a LoRA use the shared clip.
    figure_clips = [clip] * count
    for index, _preset, lora_name, strength in lora_figures:
        figure_clips[index] = _figure_clip(graph, str(1001 + index), lora_name, strength,
                                           style_clip, negpip=use_negpip)

    texts = [figure_text(scene, presets, index) for index in range(count)]
    scene_text = base_text(scene, presets)
    if count == 1:
        # Single figure: one merged prompt, no regional coupling.
        preset = resolved[0]
        trigger = preset.trigger if preset and _figure_lora(figures[0], preset, False)[0] else ""
        negatives = negpip_negatives(scene, presets, 0)
        base = ", ".join(split_tags(scene.base_prompt.replace(_POSITIONS, "")))
        main_text = _join(trigger, scene.style.trigger, scene.quality, figures[0].prompt, base,
                          negatives)
        repaint_text = _join(scene.style.trigger, scene.quality, figures[0].prompt, base)
    else:
        main_text = scene_text
        repaint_text = scene_text
    # One figure: the merged prompt is that figure's own prompt (no other figure to bleed into).
    positive = _text(graph, BASE_TEXT, figure_clips[0] if count == 1 else clip, main_text,
                     "整体构图")
    negative = _text(graph, NEGATIVE_TEXT, clip, scene.negative, "负向")
    sampler_model = model
    if count > 1:
        couple: dict[str, Any] = {"model": model, "base_cond": positive}
        couple["base_mask"] = _mask(graph, BASE_MASK, latent, None, scene.coupling.base,
                                    "整体区域")
        for index in range(count):
            couple[f"cond_{index + 1}"] = _text(graph, str(1101 + index), figure_clips[index],
                                                texts[index])
            couple[f"mask_{index + 1}"] = _mask(graph, str(1201 + index), latent, regions[index],
                                                scene.coupling.region)
        sampler_model = graph.add(COUPLE, "AttentionCouplePPM", "Attention Couple", **couple)

    pose_png = pose_sha = None
    first_positive, first_negative = positive, negative
    if count > 0:
        pose_png = render_pose(scene.canvas, [figure.joints for figure in figures])
        pose_sha = hashlib.sha256(pose_png).hexdigest()
        graph.add(CN_LOADER, "ControlNetLoader", control_net_name=scene.controlnet.model)
        graph.add(POSE_IMAGE, "LoadImage", "骨架", image=f"{pose_sha}.png")
        graph.add(CN_APPLY, "ControlNetApplyAdvanced", positive=positive, negative=negative,
                  control_net=[CN_LOADER, 0], image=[POSE_IMAGE, 0],
                  strength=_round(scene.controlnet.strength),
                  start_percent=_round(scene.controlnet.start),
                  end_percent=_round(scene.controlnet.end), vae=vae)
        first_positive, first_negative = [CN_APPLY, 0], [CN_APPLY, 1]

    first = _sampler(graph, FIRST_SAMPLER, scene, seed=seed, steps=scene.sampler.steps,
                     denoise=1.0, model=sampler_model, positive=first_positive,
                     negative=first_negative, latent=latent)
    outputs = {SAVE: "final"}
    mode = scene.repaint.mode
    if mode == "regional" and not lora_figures and count < 2:
        mode = "t4"  # nothing regional to keep
    if mode == "off":
        final_samples = first
    else:
        decoded = graph.add(FIRST_DECODE, "VAEDecode", samples=first, vae=vae)
        if scene.keep_first_pass:
            graph.add(FIRST_SAVE, "SaveImage", "第一遍", filename_prefix="nai_scene/first_pass",
                      images=decoded)
            outputs[FIRST_SAVE] = "first_pass"
        graph.add(UPSCALE, "ImageScaleBy", image=decoded,
                  upscale_method=scene.repaint.upscale_method,
                  scale_by=_round(scene.repaint.scale))
        upscaled = graph.add(ENCODE, "VAEEncode", pixels=[UPSCALE, 0], vae=vae)
        if scene.style.lora:
            graph.add(REPAINT_STYLE, "LoraLoader", lora_name=scene.style.lora,
                      strength_model=_round(scene.style.strength),
                      strength_clip=_round(scene.style.strength), model=[CKPT, 0], clip=[CKPT, 1])
            r_model, r_clip = [REPAINT_STYLE, 0], [REPAINT_STYLE, 1]
        else:
            r_model, r_clip = [CKPT, 0], [CKPT, 1]
        if mode == "t4":
            character_scale = scene.repaint.character_lora_scale
            triggers: list[str] = []
            kept = [(index, preset, lora_name, strength * character_scale)
                    for index, preset, lora_name, strength in lora_figures
                    if strength * character_scale > 0] if character_scale > 0 else []
            for index, preset, lora_name, strength in kept:
                r_model = graph.add(str(REPAINT_LORA_BASE + index), "LoraLoader",
                                    "重绘角色 LoRA", lora_name=lora_name,
                                    strength_model=_round(strength),
                                    strength_clip=_round(strength), model=r_model, clip=r_clip)
                r_clip = [r_model[0], 1]
                if preset and preset.trigger:
                    triggers.append(preset.trigger)
            if len(kept) > 1:
                warnings.append("T4 重绘时多个角色 LoRA 作用于整张图，可能串特征；"
                                "多人建议用区域重绘")
            r_positive = _text(graph, REPAINT_TEXT, r_clip, _join(*triggers, repaint_text))
            r_negative = _text(graph, REPAINT_NEGATIVE, r_clip, scene.negative)
        else:
            for index, _preset, lora_name, strength in lora_figures:
                r_model = graph.add(str(1301 + index), "LoraLoaderModelOnly",
                                    lora_name=lora_name,
                                    strength_model=_round(
                                        strength * scene.repaint.regional_lora_scale),
                                    model=r_model)
            graph.add(R_NEGPIP, "CLIPNegPip", model=r_model, clip=r_clip)
            # Figure i's repaint prompts: repaint clip + its LoRA's text encoder at the full
            # figure strength ({1301+i}c, NegPiP {1301+i}n); regional_lora_scale only
            # scales the model half.
            r_figure_clips = [[R_NEGPIP, 1]] * count
            for index, _preset, lora_name, strength in lora_figures:
                r_figure_clips[index] = _figure_clip(graph, str(1301 + index),
                                                     lora_name, strength, r_clip,
                                                     negpip=True)
            r_model, r_clip = [R_NEGPIP, 0], [R_NEGPIP, 1]
            r_positive = _text(graph, R_TEXT, r_figure_clips[0] if count == 1 else r_clip,
                               main_text)
            r_negative = _text(graph, R_NEGATIVE, r_clip, scene.negative)
            if count > 1:
                couple = {"model": r_model, "base_cond": r_positive,
                          "base_mask": _mask(graph, R_BASE_MASK, upscaled, None,
                                             scene.coupling.base)}
                for index in range(count):
                    couple[f"cond_{index + 1}"] = _text(graph, str(1401 + index),
                                                        r_figure_clips[index], texts[index])
                    couple[f"mask_{index + 1}"] = _mask(graph, str(1501 + index), upscaled,
                                                        regions[index], scene.coupling.region)
                r_model = graph.add(R_COUPLE, "AttentionCouplePPM", **couple)
        samples = upscaled
        for number, denoise in enumerate(scene.repaint.passes):
            samples = _sampler(graph, str(REPAINT_SAMPLER_BASE + number), scene,
                               seed=repaint_seed(seed, number),
                               steps=scene.repaint.steps, denoise=denoise, model=r_model,
                               positive=r_positive, negative=r_negative, latent=samples)
        final_samples = samples
    final = graph.add(DECODE, "VAEDecode", samples=final_samples, vae=vae)
    # Detailers use the style model (no NegPiP / coupling).
    detail_model = [STYLE, 0] if scene.style.lora else [CKPT, 0]
    detail_clip = [STYLE, 1] if scene.style.lora else [CKPT, 1]
    if scene.face_detail.enabled:
        # Each figure's own character LoRA on the style model.
        detail_figures = []
        for index, figure in enumerate(figures):
            preset, figure_model, figure_clip = resolved[index], detail_model, detail_clip
            lora_name, strength = _figure_lora(figure, preset, False)
            if lora_name:
                figure_model = graph.add(str(FACE_BASE + 10 * index + 5), "LoraLoaderModelOnly",
                                         lora_name=lora_name,
                                         strength_model=_round(strength), model=detail_model)
                # The first pass's text-encoder LoRA sits on the same style clip (no NegPiP).
                figure_clip = [str(1001 + index) + "c", 1]
            detail_figures.append((figure_model, figure_clip,
                                   *figure_detail_texts(scene, presets, index)))
        if detail_figures:
            final = face_detail(graph, scene, seed, final, detail_clip, vae, detail_figures,
                                regions)
    if scene.hand_detail.enabled:
        final = hand_detail(graph, scene, seed, final, detail_model, detail_clip, vae)
    graph.add(SAVE, "SaveImage", filename_prefix="nai_scene/final", images=final)
    loras = [name for name in [scene.style.lora, *(name for _i, _p, name, _s in lora_figures)]
             if name]
    return CompiledScene(graph=graph.nodes, pose_png=pose_png, pose_sha256=pose_sha,
                         outputs=outputs, seed_node=FIRST_SAMPLER,
                         loras=list(dict.fromkeys(loras)), warnings=warnings)
