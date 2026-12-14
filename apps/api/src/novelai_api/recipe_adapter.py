"""Target adapters bridging unified prompt recipes to NovelAI Studio and ComfyUI.

Pure functions only: no I/O, no provider calls. Keeps NovelAI weight syntax safe when
translated to ComfyUI (Anima / SDXL) and provides consistent shape/canvas resolution.
"""

from __future__ import annotations

import math
import re
from typing import Literal

from .prompt_weights import strip_prompt_weights
from .recipe_style import StyleEdits, split_style_tags

WeightPolicy = Literal["preserve", "strip", "soft_sd"]
ShapeKind = Literal["portrait", "square", "landscape"]

_NAI_NUMERIC = re.compile(r"^([+-]?(?:\d+(?:\.\d+)?|\.\d+))::([\s\S]*?)(?:::)?$")
_UNESCAPED_PAREN = re.compile(r"(?<!\\)([()])")

_SHAPE_TIERS: tuple[tuple[int, dict[ShapeKind, tuple[int, int]]], ...] = (
    (460_000, {"portrait": (512, 768), "square": (640, 640), "landscape": (768, 512)}),
    (1_200_000, {"portrait": (832, 1216), "square": (1024, 1024), "landscape": (1216, 832)}),
    (10**12, {"portrait": (1024, 1536), "square": (1472, 1472), "landscape": (1536, 1024)}),
)


def default_comfy_weight_policy(checkpoint: str) -> WeightPolicy:
    """Anima prefers plain Danbooru tags; SDXL tolerates gentle (tag:w) emphasis."""
    return "strip" if checkpoint.strip().lower().startswith("anima") else "soft_sd"


def _escape_sd_parens(text: str) -> str:
    return _UNESCAPED_PAREN.sub(r"\\\1", text)


def _soft_sd_weight(weight: float) -> float:
    """Compress NovelAI weights (e.g. 3::, 6::) into a safe SDXL range (0.75..1.30)."""
    if weight > 1.0:
        return round(min(1.30, 1.0 + 0.14 * math.log2(weight) + 0.06), 2)
    return round(max(0.75, 1.0 - 0.12 * abs(math.log2(weight))), 2)


def _extract_nai_weight(tag: str) -> tuple[str, float | None]:
    raw = tag.strip()
    if not raw:
        return "", None
    match = _NAI_NUMERIC.match(raw)
    if match:
        weight = float(match.group(1))
        body = strip_prompt_weights(match.group(2))
        return body, weight
    # Count matching outer {} or [] emphasis wrappers.
    braces = 0
    while len(raw) >= 2 and raw[0] == "{" and raw[-1] == "}":
        braces += 1
        raw = raw[1:-1].strip()
    if braces:
        return strip_prompt_weights(raw), round(1.05**braces, 4)
    brackets = 0
    while len(raw) >= 2 and raw[0] == "[" and raw[-1] == "]":
        brackets += 1
        raw = raw[1:-1].strip()
    if brackets:
        return strip_prompt_weights(raw), round(0.95**brackets, 4)
    return raw, None


def convert_tag_for_comfy(tag: str, policy: WeightPolicy) -> str:
    """Translate one NovelAI-formatted recipe tag into a ComfyUI-compatible tag."""
    raw = tag.strip()
    if not raw:
        return ""
    if policy == "preserve":
        return raw
    if policy == "strip":
        return strip_prompt_weights(raw)
    body, weight = _extract_nai_weight(raw)
    if not body:
        return ""
    if weight is None:
        return body
    if weight <= 0:
        return ""
    if abs(weight - 1.0) < 0.005:
        return body
    scaled = _soft_sd_weight(weight)
    if abs(scaled - 1.0) < 0.005:
        return body
    return f"({_escape_sd_parens(body)}:{scaled:g})"


def convert_prompt_for_comfy(text: str, policy: WeightPolicy) -> str:
    """Translate a comma-separated prompt string for ComfyUI."""
    if not text.strip():
        return ""
    if policy == "preserve":
        return text.strip()
    if policy == "strip":
        return strip_prompt_weights(text)
    out: list[str] = []
    for piece in split_style_tags(text):
        converted = convert_tag_for_comfy(piece, policy)
        if converted:
            out.append(converted)
    return ", ".join(out)


def convert_edits_for_comfy(
    edits: StyleEdits | dict[str, list[str]] | None, policy: WeightPolicy,
) -> StyleEdits | None:
    if edits is None:
        return None
    normalized = edits if isinstance(edits, StyleEdits) else StyleEdits.model_validate(edits)
    added = [
        converted
        for tag in normalized.add
        if (converted := convert_tag_for_comfy(tag, policy))
    ]
    if not added and not normalized.remove:
        return None
    return StyleEdits(add=added, remove=list(normalized.remove))


def shape_canvas_for_tier(
    width: int, height: int, shape: ShapeKind | None,
) -> tuple[int, int]:
    """Map a recipe shape hint to (width, height) in the same resolution tier."""
    if shape is None:
        return width, height
    area = max(1, width * height)
    for ceiling, mapping in _SHAPE_TIERS:
        if area <= ceiling:
            return mapping[shape]
    return _SHAPE_TIERS[-1][1][shape]
