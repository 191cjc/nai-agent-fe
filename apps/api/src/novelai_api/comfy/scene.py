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

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .loras import FILE_NAME as LORA_FILE_NAME

QUALITY = "masterpiece, best quality, newest, absurdres, highres"
DEFAULT_NEGATIVE = (
    "worst quality, old, early, low quality, lowres, signature, username, bad id, bad hands, "
    "mutated hands, extra arms, extra legs, fused bodies, multiple views"
)
DEFAULT_CHECKPOINT = "NoobAI-XL-v1.1.safetensors"
DEFAULT_CONTROLNET = "noob_openpose_pre.safetensors"
DEFAULT_STYLE_LORA = "aoqistyle.safetensors"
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
_GROUP_TAG = re.compile(
    r"^(?:\d+\+?(?:girl|boy|other)s?|multiple (?:girls|boys|others)|side-by-side|solo)$"
)
_POSITIONS = "{positions}"

# Fixed node ids. Figure i (1-based) uses 1000+i (LoRA), 1100+i (prompt), 1200+i (mask),
# and 1300/1400/1500+i for the regional repaint copies, so any figure count fits.
CKPT, LATENT, BASE_TEXT, NEGATIVE_TEXT, FIRST_SAMPLER, DECODE, SAVE = (
    "4", "5", "6", "7", "3", "8", "9")
STYLE, NEGPIP, BASE_MASK, COUPLE = "11", "14", "40", "50"
REPAINT_STYLE, REPAINT_TEXT, REPAINT_NEGATIVE = "60", "61", "62"
FIRST_DECODE, FIRST_SAVE, UPSCALE, ENCODE = "80", "81", "82", "83"
REPAINT_SAMPLER_BASE = 88
REPAINT_LORA_BASE = 1601  # T4 repaint character LoRA of figure i (0-based): 1601 + i
R_NEGPIP, R_TEXT, R_NEGATIVE, R_BASE_MASK, R_COUPLE = "110", "111", "112", "113", "114"
CN_LOADER, POSE_IMAGE, CN_APPLY = "140", "141", "142"
BASE_IMAGE, BASE_ENCODE = "20", "21"
# Face detailer: detector 300, SEGS 301; the i-th face from the left (0-based) uses
# 3000 + 10 * i + 1 (filter), +2/+3 (texts), +4 (detailer); skeleton scenes add figure i's
# own character LoRA as 3000 + 10 * i + 5.
FACE_DETECTOR, FACE_SEGS, FACE_BASE = "300", "301", 3000
FACE_MODEL = "bbox/face_yolov8m.pt"
# Inpaint composite: empty canvas mask 4000, scaled base 4001; repainted figure i (0-based
# among the ticked ones) uses 4010 + 10 * i (+0 box, +1 feather, +2 placed mask, +3 paste).
INPAINT_ZERO, INPAINT_BASE_SCALE, INPAINT_BASE = "4000", "4001", 4010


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

    @field_validator("lora")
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
    lora_strength: float | None = Field(None, ge=-4, le=4)  # null = preset default
    prompt: str = Field("", max_length=MAX_TEXT)
    extra_negative: str = Field("", max_length=MAX_TEXT)
    repaint: bool = True  # inpaint bases: false = keep this figure exactly as in the base

    @field_validator("joints")
    @classmethod
    def check_joints(cls, value: list[Joint]) -> list[Joint]:
        return validate_joints(value)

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


class ComfySceneBase(BaseModel):
    """The img2img base: a stored NovelAI result or a ComfyUI gallery image (refining)."""

    model_config = ConfigDict(extra="forbid")
    generation_id: uuid.UUID | None = None
    image_index: int = Field(0, ge=0, le=7)
    # Refining: a ComfyUI gallery image of this owner; source_run_id only links back to it.
    comfy_image_id: uuid.UUID | None = None
    source_run_id: uuid.UUID | None = None
    denoise: float = Field(0.65, ge=0.05, le=1)
    # 1 = no second pass; otherwise upscale by this factor and repaint at upscale_denoise
    upscale: float = Field(1.5, ge=1, le=2)
    upscale_denoise: float = Field(0.4, ge=0.05, le=1)
    # faces = re-split the figure regions between the faces detected on the base image
    # (left to right) when their count matches; position = keep the regions as sent.
    regions: Literal["faces", "position"] = "faces"
    # Inpaint: only figures with ``repaint`` are redrawn, inside their region boxes; the
    # result is composited back onto the base so everything outside stays identical.
    inpaint: bool = False
    feather: float = Field(0.03, ge=0, le=0.2)  # mask edge, fraction of the shorter side

    @model_validator(mode="after")
    def _one_source(self) -> ComfySceneBase:
        if (self.generation_id is None) == (self.comfy_image_id is None):
            raise ValueError("Base needs exactly one of generation_id or comfy_image_id")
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
    denoise: float = Field(0.65, ge=0.05, le=1)
    upscale: float = Field(1.5, ge=1, le=2)
    upscale_denoise: float = Field(0.4, ge=0.05, le=1)
    regions: Literal["faces", "position"] = "faces"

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
    cross_negatives: bool = False
    repaint: ComfySceneRepaint = Field(default_factory=ComfySceneRepaint)
    base: ComfySceneBase | None = None  # set = repaint this NovelAI image instead of drawing
    face_detail: ComfySceneFaceDetail = Field(default_factory=ComfySceneFaceDetail)
    novelai: ComfySceneNovelAi | None = None  # set (without base) = full-auto NovelAI base
    keep_first_pass: bool = False
    seeds: ComfySceneSeeds = Field(default_factory=ComfySceneSeeds)
    count: int = Field(1, ge=1, le=500)

    @field_validator("quality", "base_prompt", "negative")
    @classmethod
    def check_text(cls, value: str) -> str:
        return _clean_text(value)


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


def _negative_tag(tag: str) -> str:
    tag = tag.strip()
    weighted = _WEIGHTED.match(tag)
    if weighted:
        if float(weighted.group(2)) < 0:
            return tag  # already a negative weight chosen by the author
        # A positively weighted feature (e.g. "(center part:1.4)") must be negated, not kept.
        return f"({weighted.group(1).strip()}:-1.0)"
    if tag.startswith("(") and tag.endswith(")"):
        return f"({tag[1:-1].strip()}:-1.0)"  # bare emphasis "(tag)"
    return f"({tag}:-1.0)"


def _dedupe(tags: list[str], exclude: set[str]) -> list[str]:
    seen = set(exclude)
    result = []
    for tag in tags:
        key = _norm(tag)
        if key and key not in seen:
            seen.add(key)
            result.append(tag)
    return result


def figure_negatives(scene: ComfyScene, presets: dict[str, CharacterPreset],
                     index: int) -> list[str]:
    """Negative tags for one figure: preset negatives, extra negatives, cross-negatives.

    Cross-negatives are other figures' preset feature tags minus this figure's own tags,
    so tags shared by both characters (e.g. ``very long hair``) are never negated.
    """
    figure = scene.figures[index]
    preset = presets.get(str(figure.character_preset)) if figure.character_preset else None
    own_tags = split_tags(figure.prompt) + (split_tags(preset.positive) if preset else [])
    own = {_norm(tag) for tag in own_tags}
    tags = (split_tags(preset.negative) if preset else []) + split_tags(figure.extra_negative)
    if scene.cross_negatives:
        for other_index, other in enumerate(scene.figures):
            if other_index == index or other.character_preset is None:
                continue
            other_preset = presets.get(str(other.character_preset))
            if other_preset is not None:
                tags.extend(split_tags(other_preset.positive))
    return _dedupe(tags, own)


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
    for source in ((preset.positive if preset else ""), figure.prompt):
        for tag in split_tags(source):
            if _HAIR.match(_norm(tag)):
                return _norm(tag)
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


def figure_text(scene: ComfyScene, presets: dict[str, CharacterPreset], index: int) -> str:
    """Regional prompt: trigger (only with a LoRA), quality, figure prompt, NegPiP negatives."""
    figure = scene.figures[index]
    preset = _preset_for(figure, presets)
    trigger = preset.trigger if preset and preset.lora_name else ""
    negatives = ", ".join(_negative_tag(tag) for tag in figure_negatives(scene, presets, index))
    return _join(trigger, scene.quality, figure.prompt, negatives)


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


def figure_detail_texts(scene: ComfyScene, presets: dict[str, CharacterPreset],
                        index: int) -> tuple[str, str]:
    """One figure's own prompt (img2img / face detailer): LoRA trigger first."""
    figure = scene.figures[index]
    preset = _preset_for(figure, presets)
    trigger = preset.trigger if preset is not None and preset.lora_name else ""
    base = ", ".join(split_tags(scene.base_prompt.replace(_POSITIONS, "")))
    positive = _join(trigger, scene.style.trigger, scene.quality, figure.prompt, base)
    negative = _join(scene.negative, *figure_negatives(scene, presets, index))
    return positive, negative


def face_detail(graph: _Graph, scene: ComfyScene, seed: int, image: list, clip: list,
                vae: list, figures: list[tuple[list, str, str]],
                regions: list[ComfySceneRegion | None]) -> list:
    """Detect faces once, then re-draw them left to right with the matching figure.

    ``figures`` holds (model, positive, negative) per figure; faces are sorted by their
    left edge and paired with the figures sorted by region centre. A single figure
    re-draws every detected face.
    """
    segs = _face_segs(graph, scene, image)
    order = sorted(range(len(figures)),
                   key=lambda i: (regions[i].x + regions[i].w / 2) if regions[i] else 0.5)
    for rank, index in enumerate(order):
        b = FACE_BASE + 10 * rank
        figure_segs = segs
        if len(figures) > 1:
            figure_segs = graph.add(str(b + 1), "ImpactSEGSOrderedFilter", segs=segs,
                                    target="x1", order=False, take_start=rank, take_count=1)
        image = _detailer(graph, scene, seed, rank, f"脸部细化 {index + 1}", image,
                          figure_segs, clip, vae, figures[index])
    return image


def _face_segs(graph: _Graph, scene: ComfyScene, image: list) -> list:
    graph.add(FACE_DETECTOR, "UltralyticsDetectorProvider", "人脸检测", model_name=FACE_MODEL)
    return graph.add(FACE_SEGS, "BboxDetectorSEGS", bbox_detector=[FACE_DETECTOR, 0],
                     image=image, threshold=_round(scene.face_detail.threshold), dilation=10,
                     crop_factor=3.0, drop_size=10, labels="all")


def _detailer(graph: _Graph, scene: ComfyScene, seed: int, rank: int, title: str,
              image: list, segs: list, clip: list, vae: list,
              part: tuple[list, str, str]) -> list:
    """Face detailer ``rank`` (node 3000 + 10 * rank + 4; texts +2/+3)."""
    settings = scene.face_detail
    figure_model, positive, negative = part
    b = FACE_BASE + 10 * rank
    return graph.add(
        str(b + 4), "DetailerForEach", title, image=image,
        segs=segs, model=figure_model, clip=clip, vae=vae, guide_size=512,
        guide_size_for=True, max_size=1024, seed=face_seed(seed, rank),
        steps=settings.steps, cfg=_round(scene.sampler.cfg),
        sampler_name=scene.sampler.name, scheduler=scene.sampler.scheduler,
        positive=_text(graph, str(b + 2), clip, positive),
        negative=_text(graph, str(b + 3), clip, negative),
        denoise=_round(settings.denoise), feather=5, noise_mask=True, force_inpaint=True,
        wildcard="", cycle=1)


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
                      parts: list[tuple[list, str, str]],
                      regions: list[ComfySceneRegion]) -> list:
    """Paste each repainted figure back onto the base through its feathered box mask.

    With face detail, every detected face is re-drawn once per repainted figure with that
    figure's LoRA; only the faces inside its own box survive the composite, so faces of
    figures that are kept (or of other figures) never change.
    """
    assert scene.base is not None
    canvas = scene.canvas
    destination = base_image
    if scene.base.upscale > 1:
        destination = graph.add(INPAINT_BASE_SCALE, "ImageScaleBy", "原图放大（贴回用）",
                                image=base_image, upscale_method=scene.repaint.upscale_method,
                                scale_by=_round(scene.base.upscale))
    segs = _face_segs(graph, scene, repainted) if scene.face_detail.enabled else None
    zero = graph.add(INPAINT_ZERO, "SolidMask", value=0.0, width=canvas.w, height=canvas.h)
    for rank, (part, region) in enumerate(zip(parts, regions, strict=True)):
        source = repainted
        if segs is not None:
            source = _detailer(graph, scene, seed, rank, f"脸部细化 {rank + 1}", repainted,
                               segs, clip, vae, part)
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


def face_regions(scene: ComfyScene, faces: list[tuple[float, float, float, float]] | None
                 ) -> tuple[ComfyScene, str | None]:
    """Split the base-scene figure regions halfway between detected faces.

    Faces (pixel boxes) are sorted by centre and paired with the figures sorted by their
    current region centre. Any count mismatch or missing detection keeps the regions as
    sent and explains why.
    """
    count = len(scene.figures)
    if scene.base is None or scene.base.regions != "faces" or scene.base.inpaint or count < 2:
        return scene, None
    if faces is None:
        return scene, "人脸检测不可用，按 NovelAI 人物位置划分重绘区域"
    if len(faces) != count:
        return scene, (f"检测到 {len(faces)} 张脸、{count} 个人物，数量不符，"
                       "按 NovelAI 人物位置划分重绘区域")
    width = scene.canvas.w
    centres = sorted(min(1.0, max(0.0, (box[0] + box[2]) / 2 / width)) for box in faces)
    middles = [round((left + right) / 2, 4)
               for left, right in zip(centres, centres[1:], strict=False)]
    edges = [0.0, *middles, 1.0]
    current = base_regions(scene.figures)
    order = sorted(range(count), key=lambda i: _centre(current[i]))
    figures = list(scene.figures)
    for rank, index in enumerate(order):
        region = ComfySceneRegion(x=edges[rank], y=0, w=round(edges[rank + 1] - edges[rank], 4),
                                  h=1)
        figures[index] = figures[index].model_copy(update={"region": region})
    split = "、".join(f"{edge:.0%}" for edge in edges[1:-1])
    note = f"按检测到的 {count} 张脸划分重绘区域（分界 {split}）"
    return scene.model_copy(update={"figures": figures}), note


def _centre(region: ComfySceneRegion | None) -> float:
    return region.x + region.w / 2 if region is not None else 0.5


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

    def figure_parts(index: int) -> tuple[list, str, str]:
        figure, preset = figures[index], resolved[index]
        figure_model = model
        if preset is not None and preset.lora_name:
            strength = figure.lora_strength if figure.lora_strength is not None \
                else preset.strength
            figure_model = graph.add(str(1001 + index), "LoraLoaderModelOnly",
                                     lora_name=preset.lora_name,
                                     strength_model=_round(strength), model=model)
            loras.append(preset.lora_name)
        positive, negative = figure_detail_texts(scene, presets, index)
        return figure_model, positive, negative

    def regional(node_id: str, samples: list, denoise: float, node_seed: int,
                 suffix: str) -> list:
        if len(parts) == 1:
            figure_model, positive, negative = parts[0]
            return graph.add(node_id, "KSampler", seed=node_seed, steps=scene.sampler.steps,
                             cfg=_round(scene.sampler.cfg), sampler_name=sampler,
                             scheduler=scene.sampler.scheduler, denoise=_round(denoise),
                             model=figure_model,
                             positive=_text(graph, f"1101{suffix}", clip, positive),
                             negative=_text(graph, f"1151{suffix}", clip, negative),
                             latent_image=samples)
        base_positive = _text(graph, f"{BASE_TEXT}{suffix}", clip,
                              _join(scene.style.trigger, scene.quality, base))
        base_negative = _text(graph, f"{NEGATIVE_TEXT}{suffix}", clip, scene.negative)
        pipe = graph.add(f"2000{suffix}", "ToBasicPipe", model=model, clip=clip, vae=vae,
                         positive=base_positive, negative=base_negative)
        provider = graph.add(f"2001{suffix}", "KSamplerAdvancedProvider",
                             cfg=_round(scene.sampler.cfg), sampler_name=sampler,
                             scheduler=scene.sampler.scheduler, sigma_factor=1.0,
                             basic_pipe=pipe)
        combined: dict[str, Any] = {}
        for index, (figure_model, positive, negative) in enumerate(parts):
            b = 2100 + 10 * index
            figure_pipe = graph.add(
                f"{b + 3}{suffix}", "ToBasicPipe", model=figure_model, clip=clip, vae=vae,
                positive=_text(graph, f"{b + 1}{suffix}", clip, positive),
                negative=_text(graph, f"{b + 2}{suffix}", clip, negative))
            figure_provider = graph.add(
                f"{b + 4}{suffix}", "KSamplerAdvancedProvider", cfg=_round(scene.sampler.cfg),
                sampler_name=sampler, scheduler=scene.sampler.scheduler, sigma_factor=1.0,
                basic_pipe=figure_pipe)
            mask = _mask(graph, f"{b + 5}{suffix}", samples, regions[index], 1.0)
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
    samples = regional(FIRST_SAMPLER, latent, scene.base.denoise, seed, "")
    if scene.base.upscale > 1:
        decoded = graph.add(FIRST_DECODE, "VAEDecode", samples=samples, vae=vae)
        graph.add(UPSCALE, "ImageScaleBy", image=decoded,
                  upscale_method=scene.repaint.upscale_method,
                  scale_by=_round(scene.base.upscale))
        upscaled = graph.add(ENCODE, "VAEEncode", pixels=[UPSCALE, 0], vae=vae)
        samples = regional(str(REPAINT_SAMPLER_BASE), upscaled, scene.base.upscale_denoise,
                           repaint_seed(seed, 0), "u")
    final = graph.add(DECODE, "VAEDecode", samples=samples, vae=vae)
    if inpaint:
        final = inpaint_composite(graph, scene, seed, image, final, clip, vae, parts, regions)
    elif scene.face_detail.enabled:
        final = face_detail(graph, scene, seed, final, clip, vae, parts, regions)
    graph.add(SAVE, "SaveImage", filename_prefix="nai_scene/final", images=final)
    return CompiledScene(graph=graph.nodes, pose_png=None, pose_sha256=None,
                         outputs={SAVE: "final"}, seed_node=FIRST_SAMPLER,
                         loras=list(dict.fromkeys(loras)), warnings=warnings,
                         base_sha256=base_sha256)


def compile_scene(scene: ComfyScene, presets: dict[str, CharacterPreset],
                  seed: int = 0, base_sha256: str | None = None) -> CompiledScene:
    if scene.base is not None:
        if base_sha256 is None:
            raise SceneError("comfy_scene_base_unavailable", "The base image is unavailable")
        return compile_base_scene(scene, presets, seed, base_sha256)
    graph = _Graph()
    warnings: list[str] = []
    figures = scene.figures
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

    lora_figures: list[tuple[int, CharacterPreset, float]] = []
    for index, (figure, preset) in enumerate(zip(figures, resolved, strict=True)):
        if preset is not None and preset.lora_name:
            strength = figure.lora_strength if figure.lora_strength is not None \
                else preset.strength
            lora_figures.append((index, preset, strength))
    for index, preset, strength in lora_figures:
        model = graph.add(str(1001 + index), "LoraLoaderModelOnly", lora_name=preset.lora_name,
                          strength_model=_round(strength), model=model)
    if len(lora_figures) > 2:
        warnings.append("超过 2 个角色 LoRA 尚未实测，效果可能不稳定")

    graph.add(LATENT, "EmptyLatentImage", width=scene.canvas.w, height=scene.canvas.h,
              batch_size=1)
    latent = [LATENT, 0]
    use_negpip = count > 0
    if use_negpip:
        graph.add(NEGPIP, "CLIPNegPip", "NegPiP（允许负权重）", model=model, clip=clip)
        model, clip = [NEGPIP, 0], [NEGPIP, 1]

    texts = [figure_text(scene, presets, index) for index in range(count)]
    scene_text = base_text(scene, presets)
    if count == 1:
        # Single figure: one merged prompt, no regional coupling.
        preset = resolved[0]
        trigger = preset.trigger if preset and preset.lora_name else ""
        negatives = ", ".join(_negative_tag(tag) for tag in figure_negatives(scene, presets, 0))
        base = ", ".join(split_tags(scene.base_prompt.replace(_POSITIONS, "")))
        main_text = _join(trigger, scene.style.trigger, scene.quality, figures[0].prompt, base,
                          negatives)
        repaint_text = _join(scene.style.trigger, scene.quality, figures[0].prompt, base)
    else:
        main_text = scene_text
        repaint_text = scene_text
    positive = _text(graph, BASE_TEXT, clip, main_text, "整体构图")
    negative = _text(graph, NEGATIVE_TEXT, clip, scene.negative, "负向")
    sampler_model = model
    if count > 1:
        couple: dict[str, Any] = {"model": model, "base_cond": positive}
        couple["base_mask"] = _mask(graph, BASE_MASK, latent, None, scene.coupling.base,
                                    "整体区域")
        for index in range(count):
            couple[f"cond_{index + 1}"] = _text(graph, str(1101 + index), clip, texts[index])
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
            kept = [(index, preset, strength * character_scale)
                    for index, preset, strength in lora_figures
                    if strength * character_scale > 0] if character_scale > 0 else []
            for index, preset, strength in kept:
                r_model = graph.add(str(REPAINT_LORA_BASE + index), "LoraLoader",
                                    "重绘角色 LoRA", lora_name=preset.lora_name,
                                    strength_model=_round(strength),
                                    strength_clip=_round(strength), model=r_model, clip=r_clip)
                r_clip = [r_model[0], 1]
                if preset.trigger:
                    triggers.append(preset.trigger)
            if len(kept) > 1:
                warnings.append("T4 重绘时多个角色 LoRA 作用于整张图，可能串特征；"
                                "多人建议用区域重绘")
            r_positive = _text(graph, REPAINT_TEXT, r_clip, _join(*triggers, repaint_text))
            r_negative = _text(graph, REPAINT_NEGATIVE, r_clip, scene.negative)
        else:
            for index, preset, strength in lora_figures:
                r_model = graph.add(str(1301 + index), "LoraLoaderModelOnly",
                                    lora_name=preset.lora_name,
                                    strength_model=_round(
                                        strength * scene.repaint.regional_lora_scale),
                                    model=r_model)
            graph.add(R_NEGPIP, "CLIPNegPip", model=r_model, clip=r_clip)
            r_model, r_clip = [R_NEGPIP, 0], [R_NEGPIP, 1]
            r_positive = _text(graph, R_TEXT, r_clip, main_text)
            r_negative = _text(graph, R_NEGATIVE, r_clip, scene.negative)
            if count > 1:
                couple = {"model": r_model, "base_cond": r_positive,
                          "base_mask": _mask(graph, R_BASE_MASK, upscaled, None,
                                             scene.coupling.base)}
                for index in range(count):
                    couple[f"cond_{index + 1}"] = _text(graph, str(1401 + index), r_clip,
                                                        texts[index])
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
    if scene.face_detail.enabled:
        # Each figure's own character LoRA on the style model (no NegPiP / coupling).
        face_model = [STYLE, 0] if scene.style.lora else [CKPT, 0]
        face_clip = [STYLE, 1] if scene.style.lora else [CKPT, 1]
        detail_figures = []
        for index, figure in enumerate(figures):
            preset, figure_model = resolved[index], face_model
            if preset is not None and preset.lora_name:
                strength = figure.lora_strength if figure.lora_strength is not None \
                    else preset.strength
                figure_model = graph.add(str(FACE_BASE + 10 * index + 5), "LoraLoaderModelOnly",
                                         lora_name=preset.lora_name,
                                         strength_model=_round(strength), model=face_model)
            detail_figures.append((figure_model, *figure_detail_texts(scene, presets, index)))
        if detail_figures:
            final = face_detail(graph, scene, seed, final, face_clip, vae, detail_figures,
                                regions)
    graph.add(SAVE, "SaveImage", filename_prefix="nai_scene/final", images=final)
    loras = [name for name in [scene.style.lora, *(p.lora_name for _i, p, _s in lora_figures)]
             if name]
    return CompiledScene(graph=graph.nodes, pose_png=pose_png, pose_sha256=pose_sha,
                         outputs=outputs, seed_node=FIRST_SAMPLER,
                         loras=list(dict.fromkeys(loras)), warnings=warnings)
