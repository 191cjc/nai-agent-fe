"""Character dataset groups rendered by Gemini image models through the operator's relay.

The relay (nginx on the operator's Tokyo host) injects the Google API key; this server
only holds a bearer token for the relay. Requests use the official Gemini REST shape.
"""

import base64
import binascii
import io
import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx
from PIL import Image, UnidentifiedImageError

from ._http_response import (
    InvalidResponseBody,
    ResponseDeadlineExceeded,
    check_deadline,
    read_bounded_body,
)
from .generations import (
    GEMINI_IMAGE_SIZES,
    MAX_IMAGE_BYTES,
    GeneratedImage,
    GenerationRequest,
    ProviderFailure,
    VibeTokens,
)
from .gpt_images import gpt_prompt

logger = logging.getLogger(__name__)

# The image part carries a large thoughtSignature (~1.4 MB response for a 250 KB JPEG).
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
CONNECT_TIMEOUT = 20.0
MAX_SIDE = 4096
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
POLICY_WORDS = re.compile(r"safety|moderation|content[ _-]?policy|policy|prohibited", re.I)
# Every Gemini 429 says "exceeded your current quota"; only a zero limit (image models on
# a project without billing, verified 2026-12-09) means more calls cannot succeed.
NO_QUOTA = re.compile(r"\blimit:\s*0\b", re.I)
# Candidate/prompt block reasons that mean the content was refused, not a broken reply.
POLICY_REASONS = frozenset({
    "SAFETY", "IMAGE_SAFETY", "PROHIBITED_CONTENT", "IMAGE_PROHIBITED_CONTENT",
    "BLOCKLIST", "SPII",
})
# All supported canvases are Gemini's 1K sizes (GEMINI_IMAGE_SIZES).
IMAGE_SIZE = "1K"


def _safe_enum(value: Any) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "", str(value))[:64] if value is not None else ""
    return cleaned or "none"


def _png(data: bytes) -> bytes:
    """Gemini answers JPEG; the result store, thumbnails and exports are PNG-only."""
    if data.startswith(PNG_SIGNATURE) and len(data) <= MAX_IMAGE_BYTES:
        return data
    if not data.startswith((PNG_SIGNATURE, JPEG_SIGNATURE)):
        raise ProviderFailure("invalid_result")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if max(image.size) > MAX_SIDE:
                raise ProviderFailure("invalid_result")
            image.load()
            converted = image.convert("RGB")
        output = io.BytesIO()
        converted.save(output, format="PNG", optimize=False, compress_level=6)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise ProviderFailure("invalid_result") from error
    encoded = output.getvalue()
    if len(encoded) > MAX_IMAGE_BYTES:
        raise ProviderFailure("invalid_result")
    return encoded



_SIDE_VIEWS = frozenset({"left", "right", "side"})

_GEMINI_VIEW_TASK_SUMMARY = {
    "front": (
        "strict orthographic FRONT view facing directly toward the camera, in a neutral "
        "standing A-pose"
    ),
    "left": (
        "strict 90-degree orthographic LEFT SIDE PROFILE facing image-left (←), showing the "
        "character's anatomical LEFT side, with the near arm hanging straight down at the side"
    ),
    "right": (
        "strict 90-degree orthographic RIGHT SIDE PROFILE facing image-right (→), showing the "
        "character's anatomical RIGHT side, with the near arm hanging straight down at the side"
    ),
    "side": (
        "strict 90-degree orthographic SIDE PROFILE facing image-left (←), showing the "
        "character's anatomical LEFT side, with the near arm hanging straight down at the side"
    ),
    "back": (
        "strict 180-degree orthographic BACK view facing directly away from the camera, in a "
        "neutral standing A-pose"
    ),
}

_GEMINI_VIEW_DIRECTIONS = {
    "front": (
        "Strict front view: head, torso, pelvis, legs and feet face directly toward the camera."
    ),
    "left": (
        "Strict 90-degree left side profile facing image-left (nose, gaze, chest, hips, knees "
        "and toes all point straight toward the left edge of the image). Show the character's "
        "anatomical LEFT side facing the camera: features on the RIGHT half of the confirmed "
        "front view appear on the NEAR side facing the camera; features on the left half of "
        "the front view are on the far side and naturally occluded."
    ),
    "right": (
        "Strict 90-degree right side profile facing image-right (nose, gaze, chest, hips, knees "
        "and toes all point straight toward the right edge of the image). Show the character's "
        "anatomical RIGHT side facing the camera: features on the LEFT half of the confirmed "
        "front view appear on the NEAR side facing the camera; features on the right half of "
        "the front view are on the far side and naturally occluded."
    ),
    "side": (
        "Strict 90-degree side profile facing image-left (nose, gaze, chest, hips, knees and "
        "toes all point straight toward the left edge of the image), showing the character's "
        "anatomical LEFT side facing the camera."
    ),
    "back": (
        "Strict 180-degree back view: head, torso, pelvis, legs and feet face directly away "
        "from the camera, with no head turn or looking over the shoulder. Keep anatomical "
        "sides consistent: details on the right half of the front view (anatomical left) "
        "appear on the LEFT half of the back view, and details on the left half of the front "
        "view (anatomical right) appear on the RIGHT half of the back view."
    ),
}


def _image_part(data: bytes) -> dict[str, Any]:
    return {
        "inlineData": {
            "mimeType": "image/png" if data.startswith(PNG_SIGNATURE) else "image/jpeg",
            "data": base64.b64encode(data).decode("ascii"),
        }
    }


def gemini_preparation_parts(
    parameters: GenerationRequest, references: Sequence[bytes],
) -> tuple[list[dict[str, Any]], str]:
    """Gemini-native interleaved parts for character view preparation.

    Front-loads the task and user instructions/design notes (explicitly overriding
    conflicting reference details), labels each attached image inline, keeps core rules
    concise and positive, and repeats user requirements at the end for recency focus.
    """
    purpose = parameters.preparation
    if purpose is None:
        raise ValueError("Preparation metadata is required")
    instruction = purpose.instruction.strip()
    notes = purpose.design_notes.strip()
    source_count = len(purpose.source_references)
    has_front = purpose.front_reference is not None
    has_base = purpose.base_reference is not None
    is_side = purpose.view in _SIDE_VIEWS
    task_view = _GEMINI_VIEW_TASK_SUMMARY[purpose.view]
    pose_brief = (
        "strict 90-degree side profile with arms hanging straight down at the sides"
        if is_side else "standing A-pose"
    )

    lead_lines = [
        (
            f"TASK: Edit the BASE VERSION image below into one clean, flat-color, completely "
            f"unshaded anime character design sheet showing a full-body {task_view}, on a "
            "solid pure-white background. Replace any shading, shadows, gradients or painterly "
            "rendering with crisp uniform lineart and pure flat local base colors."
            if has_base
            else (
                f"TASK: Create one brand-new, clean, flat-color, completely unshaded anime "
                f"character design sheet showing a full-body {task_view}, on a solid pure-white "
                "background. Take only the character's design, proportions and true local base "
                "colors from the references; completely discard the references' art/rendering "
                "style, brushwork, shading, shadows, lighting, pose, camera angle, expression "
                "and background."
            )
        ),
    ]
    if instruction:
        lead_lines.append(
            "HIGHEST PRIORITY USER REVISION INSTRUCTION (MUST FOLLOW — if this instruction "
            "changes, adds, or removes any clothing, hair, weapon, accessory, color or "
            "structural detail compared to the reference or base images, OBEY THIS "
            f"INSTRUCTION and override the images): {instruction}"
        )
    if notes:
        lead_lines.append(
            "CONFIRMED CHARACTER DESIGN NOTES (MUST FOLLOW — use these exact structural "
            "details and anatomical left/right placements, overriding any ambiguity or "
            f"conflict in the reference images): {notes}"
        )

    parts: list[dict[str, Any]] = [{"text": "\n\n".join(lead_lines)}]
    text_log = ["\n\n".join(lead_lines)]

    index = 0
    for source_idx in range(1, source_count + 1):
        label = (
            f"Source reference {source_idx} (character identity, proportions, outfit/hair "
            "design and true base colors ONLY — ignore its rendering/art style, brushwork, "
            "shading, shadows, pose, camera angle and background):"
        )
        parts.append({"text": label})
        parts.append(_image_part(references[index]))
        text_log.append(label)
        index += 1

    if has_front:
        if is_side:
            facing = "image-right (→)" if purpose.view == "right" else "image-left (←)"
            side_map = (
                "LEFT half of this front view = NEAR side facing camera"
                if purpose.view == "right"
                else "RIGHT half of this front view = NEAR side facing camera"
            )
            label = (
                "Confirmed FRONT view anchor (use ONLY for character proportions, outfit/hair "
                f"design and anatomical left/right attachment layout — {side_map}; rotate the "
                "ENTIRE head, torso, hips, legs and feet 90 degrees into a strict side profile "
                f"facing {facing} with the near arm hanging straight down at the side; do NOT "
                "copy the front view's open A-pose arms, floating hands or front-facing legs):"
            )
        else:
            label = (
                "Confirmed FRONT view anchor (keep identical proportions, anatomical left/right "
                f"attachment sides and garment construction; rotate to {purpose.view} view in a "
                "standing A-pose, placing details from the right half of this front view on the "
                "LEFT half of the back view):"
            )
        parts.append({"text": label})
        parts.append(_image_part(references[index]))
        text_log.append(label)
        index += 1

    if has_base:
        label = (
            "BASE VERSION TO REVISE (apply the HIGHEST PRIORITY USER REVISION INSTRUCTION "
            f"above directly to this image while ensuring the exact view, {pose_brief}, "
            "crisp uniform lineart and flat completely unshaded coloring on pure white):"
        )
        parts.append({"text": label})
        parts.append(_image_part(references[index]))
        text_log.append(label)
        index += 1

    tail_lines = [
        f"VIEW ANGLE: {_GEMINI_VIEW_DIRECTIONS[purpose.view]}",
        (
            "POSE & FRAMING: Neutral upright standing 90-degree side profile — head, neck, "
            "torso, pelvis, straight legs and planted feet all aligned strictly sideways "
            "(zero chest/hip twist, zero front-facing legs; feet standing together in pure "
            "profile pointing in the facing direction). Neutral expression, eye-level "
            "orthographic camera, centered full body with entire head, hands and feet inside "
            "clear margins. Single character, single view only, no turnaround grid, text or "
            "watermark."
            if is_side else
            "POSE & FRAMING: Neutral standing A-pose — head and torso upright, both arms "
            "straight and angled downward away from the torso at roughly 30 to 45 degrees "
            "(arms and relaxed open empty hands clearly separated from hips and thighs, palms "
            "facing inward, straight relaxed fingers), straight legs, planted feet, neutral "
            "expression, eye-level orthographic camera, centered full body with entire head, "
            "hands and feet inside clear margins. Single character, single view only, no "
            "turnaround grid, text or watermark."
        ),
    ]
    if is_side:
        tail_lines.append(
            "SIDE PROFILE ARMS & HANDS (CRITICAL): The near-side arm hangs straight and "
            "relaxed naturally down along the side of the body, with the empty relaxed hand "
            "resting beside the outer thigh (palm facing inward toward the leg, fingers "
            "pointing straight down). The far-side arm hangs straight down behind the torso "
            "and is naturally occluded. NEVER draw a T-pose or A-pose in side view; NEVER "
            "raise or extend either arm forward in front of the chest, backward behind the "
            "back, or horizontally outward; NEVER draw floating, detached or extra hands or "
            "cuffs anywhere in the frame."
        )
    tail_lines.extend([
        "ANATOMY & GARMENTS: Left and right always mean the character's anatomical left "
        "and right. Keep asymmetric features on their true anatomical side with natural "
        "occlusion; preserve consistent front/back garment hems, openings and layers. "
        "Keep worn accessories and keep hands empty unless the user instruction explicitly "
        "specifies otherwise.",
        "STYLE, LIGHTING & BACKGROUND: Clean anime production character-sheet style with "
        "crisp uniform thin lineart and pure flat local base colors (albedo-style flat fill, "
        "completely unshaded). Zero shadows, zero shading, zero directional highlights, zero "
        "ambient occlusion, and zero floor shadow — clean shadow-free skin, hair, clothing "
        "and a solid pure-white background.",
    ])
    if is_side or instruction or notes:
        checks = ["FINAL MANDATORY CHECK: Before rendering, verify every requirement below:"]
        if is_side:
            facing_dir = (
                "image-right (→) with anatomical RIGHT side near camera"
                if purpose.view == "right"
                else "image-left (←) with anatomical LEFT side near camera"
            )
            checks.append(
                f"- Facing & anatomy: Entire body (nose, chest, hips, legs, toes) faces strictly "
                f"{facing_dir}."
            )
            checks.append(
                "- Arms & hands: Near arm hangs straight down naturally beside the thigh; NO "
                "arms extended forward or backward, NO T-pose, NO floating or detached hands."
            )
        if instruction:
            checks.append(f"- Revision instruction: {instruction}")
        if notes:
            checks.append(f"- Confirmed design notes: {notes}")
        tail_lines.append("\n".join(checks))

    tail = "\n".join(tail_lines)
    parts.append({"text": tail})
    text_log.append(tail)
    return parts, "\n\n".join(text_log)


def _supports_thinking_level(model: str) -> bool:
    return model.startswith("gemini-3.1-flash-image")


class GeminiImageProvider:
    """One generateContent call per image (Gemini allows one candidate); never retried.

    A group of n images makes n sequential calls. Any failure fails the whole group, like
    every other provider: no partial groups and no automatic paid retry.
    """

    def __init__(
        self, base_url: str, token: str, model: str, *,
        transport: httpx.BaseTransport | None = None, timeout: float = 600.0,
    ):
        self.url = f"{base_url.rstrip('/')}/v1beta/models/{model}:generateContent"
        self.token = token
        self.model = model
        self.transport = transport
        self.timeout = timeout

    def generate(self, parameters: GenerationRequest) -> Sequence[GeneratedImage]:
        raise ProviderFailure("unsupported_reference_mode")

    def generate_with_request(
        self, parameters: GenerationRequest, record_request: Callable[[dict[str, Any]], None],
        *, references: Sequence[bytes] = (), vibe_tokens: VibeTokens | None = None,
    ) -> Sequence[GeneratedImage]:
        reference = parameters.reference
        preparation = parameters.preparation
        if preparation is not None:
            valid, pinned = preparation.provider == "gemini", preparation.attachments
        else:
            valid = reference is not None and reference.mode == "gemini"
            pinned = reference.images if reference else []
        if not valid or not references or len(references) != len(pinned):
            raise ProviderFailure("reference_unavailable")
        aspect = GEMINI_IMAGE_SIZES.get((parameters.width, parameters.height))
        if aspect is None:
            raise ProviderFailure("invalid_request")
        image_size = IMAGE_SIZE
        thinking_level: str | None = None
        if preparation is not None:
            parts, prompt = gemini_preparation_parts(parameters, references)
            generation_config: dict[str, Any] = {
                "responseModalities": ["TEXT", "IMAGE"]
                if _supports_thinking_level(self.model)
                else ["IMAGE"],
                "imageConfig": {"aspectRatio": aspect, "imageSize": image_size},
            }
            if _supports_thinking_level(self.model):
                thinking_level = "HIGH"
                generation_config["thinkingConfig"] = {"thinkingLevel": thinking_level}
        else:
            prompt = gpt_prompt(parameters)
            parts = [_image_part(data) for data in references]
            parts.append({"text": prompt})
            generation_config = {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": aspect, "imageSize": image_size},
            }
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": generation_config,
        }
        # Recorded before the first paid call; images only as digests, never the token.
        record_request({
            "provider": "gemini-image", "model": self.model, "prompt": prompt,
            "aspect_ratio": aspect, "image_size": image_size,
            **({"thinking_level": thinking_level} if thinking_level else {}),
            "n": parameters.sample_count,
            "images": [
                {"sha256": image.sha256, "byte_size": len(data)}
                for image, data in zip(pinned, references, strict=True)
            ],
        })
        encoded_body = json.dumps(body, separators=(",", ":")).encode()
        return [
            GeneratedImage(data=self._call(encoded_body), mime_type="image/png")
            for _ in range(parameters.sample_count)
        ]

    def _call(self, body: bytes) -> bytes:
        deadline = time.monotonic() + self.timeout
        try:
            with httpx.Client(
                transport=self.transport,
                timeout=httpx.Timeout(self.timeout, connect=CONNECT_TIMEOUT),
                follow_redirects=False,
            ) as client, client.stream(
                "POST", self.url, content=body,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json", "Accept": "application/json",
                },
            ) as response:
                raw = read_bounded_body(
                    response, max_bytes=MAX_RESPONSE_BYTES, deadline=deadline,
                    clock=time.monotonic,
                )
                status = response.status_code
            check_deadline(deadline, time.monotonic)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exception:
            # Nothing reached the relay (TCP/TLS connect failed or timed out): unpaid failure.
            logger.warning("Gemini image connect failed (%s)", type(exception).__name__)
            raise ProviderFailure("provider_unavailable") from exception
        except (
            httpx.TimeoutException, httpx.RequestError, ResponseDeadlineExceeded,
            InvalidResponseBody,
        ) as exception:
            raise ProviderFailure("outcome_unknown") from exception
        try:
            payload = json.loads(raw)
        except (UnicodeError, ValueError) as exception:
            raise ProviderFailure(
                "invalid_result" if status == 200 else "outcome_unknown",
            ) from exception
        if status != 200:
            self._raise_status(status, payload)
        return _png(self._image(payload))

    @staticmethod
    def _image(payload: Any) -> bytes:
        if not isinstance(payload, dict):
            raise ProviderFailure("invalid_result")
        feedback = payload.get("promptFeedback")
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            logger.warning(
                "Gemini image response blocked (blockReason=%s)",
                _safe_enum(feedback.get("blockReason")),
            )
            raise ProviderFailure("content_policy")
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            logger.warning("Gemini image response had no candidates")
            raise ProviderFailure("invalid_result")
        candidate = candidates[0]
        if not isinstance(candidate, dict):
            raise ProviderFailure("invalid_result")
        content = candidate.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        for part in parts if isinstance(parts, list) else ():
            inline = part.get("inlineData") if isinstance(part, dict) else None
            if not isinstance(inline, dict) or part.get("thought"):
                continue
            encoded = inline.get("data")
            if not isinstance(encoded, str) or len(encoded) > (MAX_IMAGE_BYTES + 3) * 4 // 3 + 4:
                raise ProviderFailure("invalid_result")
            try:
                return base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as exception:
                raise ProviderFailure("invalid_result") from exception
        finish_reason = candidate.get("finishReason")
        logger.warning(
            "Gemini image response had no image (finishReason=%s)",
            _safe_enum(finish_reason),
        )
        if finish_reason in POLICY_REASONS:
            raise ProviderFailure("content_policy")
        raise ProviderFailure("invalid_result")

    def _raise_status(self, status: int, payload: Any) -> None:
        error = payload.get("error") if isinstance(payload, dict) else None
        message = ""
        if isinstance(error, dict):
            message = " ".join(
                str(error.get(key)) for key in ("code", "status", "message") if error.get(key)
            )
        # Google's error text never contains the relay token or images; keep a bounded copy.
        logger.warning(
            "Gemini image request failed (HTTP %s): %s", status,
            re.sub(r"[^\x20-\x7e]+", " ", message.replace(self.token, "<token>"))[:300]
            or "(no message)",
        )
        if status in (401, 403):
            raise ProviderFailure("provider_auth_error")
        if status == 429:
            raise ProviderFailure(
                "insufficient_balance" if NO_QUOTA.search(message)
                else "provider_rate_limited",
            )
        if status == 402:
            raise ProviderFailure("insufficient_balance")
        if status == 400 and POLICY_WORDS.search(message):
            raise ProviderFailure("content_policy")
        if 400 <= status < 500:
            raise ProviderFailure("invalid_request")
        raise ProviderFailure("outcome_unknown")
