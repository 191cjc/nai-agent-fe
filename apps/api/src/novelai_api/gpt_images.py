"""Character dataset groups rendered by the relay's GPT image model (independent of NovelAI)."""

import base64
import binascii
import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from ._http_response import (
    InvalidResponseBody,
    ResponseDeadlineExceeded,
    check_deadline,
    read_bounded_body,
)
from .generations import (
    MAX_IMAGE_BYTES,
    GeneratedImage,
    GenerationRequest,
    ProviderFailure,
    VibeTokens,
)
from .prompt_comments import compile_prompt_comments
from .prompt_weights import strip_prompt_weights

logger = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 96 * 1024 * 1024
CONNECT_TIMEOUT = 20.0
POLICY_WORDS = re.compile(r"safety|moderation|content[ _-]?policy|policy", re.IGNORECASE)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def gpt_prompt(parameters: GenerationRequest) -> str:
    """Deterministic English instruction around the frozen traits, item and style (no weights)."""
    item = parameters.experiment.item.prompt.strip() if (
        parameters.experiment is not None and parameters.experiment.item is not None
    ) else ""
    positive = parameters.positive_prompt.strip()
    traits = positive[:-len(item)].rstrip(", ") if item and positive.endswith(item) else positive
    style = (
        compile_prompt_comments(parameters.style_prompt)
        if parameters.prompt_comments else parameters.style_prompt
    ).strip()
    # GPT reads plain text: NovelAI weights would be noise, negative groups the opposite intent.
    traits, item, style = (strip_prompt_weights(text) for text in (traits, item, style))
    reference = parameters.reference
    key, avoid = (
        strip_prompt_weights(text).strip() if text else ""
        for text in (
            (reference.key_traits, reference.avoid_traits) if reference else (None, None)
        )
    )
    lines = [
        "Use the attached reference image(s) only to identify the same character.",
        "Preserve the character identity, facial features, hair, eyes, outfit, accessories "
        "and weapon design and colours.",
        "Create a new image following the requested scene and pose. Pose, limb placement, "
        "expression, gaze, camera angle and framing must follow the scene and pose "
        "instructions, independently of the references.",
        f"Character: {traits}",
    ]
    if key:
        lines.append(f"Key identity features (must be clearly visible and exact): {key}")
    if avoid:
        lines.append(f"Do not draw: {avoid}")
    if item:
        lines.append(f"Scene and pose: {item}")
    if style:
        lines.append(f"Art style: {style}")
    lines.append(
        "Keep facial features, linework and outfit edges crisp and clear, with natural "
        "lighting that fits the requested scene and art style."
    )
    lines.append(
        "Draw one character in one view only. No turnaround sheet, panels, text, watermark "
        "or signature."
    )
    return "\n".join(lines)


_SIDE_VIEWS = frozenset({"left", "right", "side"})


def preparation_prompt(parameters: GenerationRequest) -> str:
    purpose = parameters.preparation
    if purpose is None:
        raise ValueError("Preparation metadata is required")
    is_side = purpose.view in _SIDE_VIEWS
    direction = {
        "front": (
            "Strict front view: head, torso, pelvis, legs and feet face directly toward "
            "the camera."
        ),
        "left": (
            "Strict 90-degree left side profile facing image-left (nose, gaze, chest, hips, "
            "knees and toes all point straight toward the left edge of the image). Show the "
            "character's anatomical LEFT side facing the camera — features on the RIGHT half "
            "of the confirmed front view are on the NEAR side facing the camera, while features "
            "on the left half of the front view are on the far side and naturally occluded."
        ),
        "right": (
            "Strict 90-degree right side profile facing image-right (nose, gaze, chest, hips, "
            "knees and toes all point straight toward the right edge of the image). Show the "
            "character's anatomical RIGHT side facing the camera — features on the LEFT half "
            "of the confirmed front view are on the NEAR side facing the camera, while features "
            "on the right half of the front view are on the far side and naturally occluded."
        ),
        "side": (
            "Strict 90-degree side profile facing image-left (nose, gaze, chest, hips, knees "
            "and toes all point straight toward the left edge of the image), showing the "
            "character's anatomical LEFT side facing the camera."
        ),
        "back": (
            "Strict 180-degree back view: head, torso, pelvis, legs and feet face directly "
            "away from the camera. Do not turn the head or look over the shoulder. Keep "
            "anatomical sides consistent: details on the right half of the front view "
            "(the character's anatomical left) appear on the LEFT half of the back view, "
            "and details on the left half of the front view (the character's anatomical "
            "right) appear on the RIGHT half of the back view."
        ),
    }[purpose.view]
    pose_label = (
        "upright standing side-profile pose with arms hanging straight down at the sides"
        if is_side else "standing A-pose"
    )
    pose_instruction = (
        "Use a neutral upright standing side-profile pose: head, neck, torso, pelvis, straight "
        "legs and planted feet all aligned strictly sideways at 90 degrees (zero torso twist "
        "and zero front-facing legs; feet stand together in pure profile pointing in the facing "
        "direction). The near-side arm hangs straight and relaxed naturally down along the side "
        "of the body, with the relaxed empty hand resting beside the outer thigh (palm facing "
        "inward toward the leg, fingers pointing straight down). The far-side arm hangs "
        "straight down on the opposite side of the torso and is naturally occluded behind the "
        "body. Never use a T-pose or A-pose in side view; never extend either arm forward in "
        "front of the chest, backward behind the back, or horizontally outward; never draw "
        "floating, detached or extra hands or cuffs anywhere in the frame. Use a neutral "
        "expression and keep the head aligned with the body."
        if is_side else
        "Use a neutral standing A-pose: body and head upright, both arms straight and angled "
        "downward away from the torso at roughly 30 to 45 degrees so the arms and relaxed open "
        "empty hands stay clearly separated from the hips and thighs (palms facing inward, "
        "fingers straight and relaxed), legs straight and feet planted naturally side by side. "
        "Use a neutral expression and keep the head aligned with the body."
    )
    lines = [
        "Render this character as a clean, unshaded, flat-color anime character design sheet "
        "with crisp uniform lineart and pure flat local base colours.",
        f"Draw exactly one full-body {purpose.view} view as an orthographic character reference.",
        direction,
        pose_instruction,
        "Preserve only the character's identity, facial features, proportions, hair, eyes, "
        "outfit construction, accessories, patterns and exact base (local) colours from the "
        "attached source images.",
        "Use the references for character identity and design only. Do NOT replicate the source "
        "images' rendering style, painterly brushwork, gradients, shading, lighting, cast "
        "shadows, ambient occlusion, rim light, glow effects or colored ambient tint, and do "
        "not copy their pose, gesture, expression, gaze, camera angle or composition.",
        "Left and right always mean the character's anatomical left and right, not the "
        "viewer's. Keep each asymmetric feature attached to the same anatomical side and "
        "body part when rotating the view. Never mirror, swap sides, duplicate or relocate "
        "an accessory to make it visible; do not invent a matching counterpart.",
        "Respect occlusion: far-side accessories may be partly or completely hidden by the "
        "head, hair, body or clothing. Do not turn the body or move a hidden decoration to "
        "the near side. A band may wrap around a limb, but its front-facing ornament must "
        "not be copied onto the rear of that limb.",
        "Preserve garment construction: attachment points, front/back hem lengths, layers, "
        "openings and the silhouette seen from each side. Keep any established long rear "
        "hem or train behind the body and preserve its coverage in back view. Do not "
        "repeat a front opening on the back, turn a rear train into side-only panels, "
        "or invent symmetry or unseen garment details unsupported by the references "
        "and confirmed design notes.",
        "Use an eye-level orthographic camera, with no three-quarter view, perspective "
        "distortion, body twist or action pose.",
        "Keep the character centred with consistent anatomical proportions. Fit the entire "
        "head, hands and feet inside the frame with clear margins; do not crop them.",
        "Use completely flat, unshaded albedo-style colouring (zero shading, zero shadows, "
        "zero directional highlights, zero ambient occlusion) under uniform neutral white light "
        "so every base colour, pattern and outfit seam reads cleanly without any dark patches. "
        "Do not draw cast shadows, shading, gradients or ground shadow on the face, hair, skin, "
        "clothing or floor so shadows can never be mistaken for markings, patterns or extra "
        "colours. Use a solid pure-white plain background with no gradients or vignette.",
        f"Keep worn accessories. If a handheld prop would change the {pose_label} or hide the "
        "body, place it beside the character instead of reproducing the reference action.",
        "No turnaround sheet, multiple panels, text, watermark, signature or extra characters.",
    ]
    if purpose.front_reference is not None:
        if is_side:
            lines.append(
                f"Attached image {len(purpose.source_references) + 1} is the confirmed front "
                "view. Use it together with the original references to keep identity, "
                "proportions, anatomical attachment sides and garment construction consistent. "
                "Rotate the ENTIRE character 90 degrees into the requested pure side profile "
                "with arms hanging straight down at the sides; do not copy the front view's "
                "open A-pose arms, floating hands or front-facing torso and legs."
            )
        else:
            lines.append(
                f"Attached image {len(purpose.source_references) + 1} is the confirmed front "
                "view. Use it together with the original references to keep identity, "
                "proportions, anatomical attachment sides and garment construction consistent. "
                "Rotate this same design to the requested view; do not copy its front-facing "
                "pose or camera."
            )
    if purpose.design_notes:
        lines.append(f"Confirmed shared design notes: {purpose.design_notes}")
    if purpose.base_reference is not None:
        lines.append(
            "The last attached image is the selected base version to correct; "
            "the preceding images are the original character design references "
            "and the confirmed front view when provided above. "
            "Correct any pose or view errors in the base to match the required "
            f"{pose_label} and exact view above, and flatten away any shadows, "
            "shading, gradients, painterly rendering, colored lighting or ground "
            "shadow present in the base."
        )
    if purpose.instruction.strip():
        lines.append(f"Requested correction: {purpose.instruction.strip()}")
        lines.append(
            "Apply requested appearance corrections while preserving the required "
            f"{pose_label}, exact view and full-body framing above."
        )
        lines.append("Corrections must also preserve the shared anatomical attachment sides, "
                     "occlusion rules, confirmed garment construction and flat unshaded "
                     "character-sheet colouring above.")
    if purpose.design_notes or purpose.instruction.strip():
        lines.append(
            "Where the confirmed design notes or requested correction explicitly modify, add "
            "or remove details compared to the source or base images, follow the user's "
            "explicit instruction over the reference images."
        )
    return "\n".join(lines)


class GptImageProvider:
    """One multipart /images/edits call per group; never retried after sending.

    No ``response_format`` field: gpt-image models always return base64, and the relay
    answers 500 "Upstream gateway error" when it is sent (verified 2026-11-22).
    """

    def __init__(
        self, base_url: str, api_key: str, model: str, *,
        transport: httpx.BaseTransport | None = None, timeout: float = 600.0,
    ):
        self.url = base_url.rstrip("/") + "/images/edits"
        self.api_key = api_key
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
        pinned = preparation.attachments if preparation else reference.images if reference else []
        if (
            (preparation is None and (reference is None or reference.mode != "gpt"))
            or not references or len(references) != len(pinned)
        ):
            raise ProviderFailure("reference_unavailable")
        fields = {
            "model": self.model, "prompt": (preparation_prompt(parameters) if preparation
                                          else gpt_prompt(parameters)),
            "size": f"{parameters.width}x{parameters.height}",
            "n": str(parameters.sample_count),
            **({"quality": preparation.quality} if preparation else
               {"quality": reference.gpt_quality} if reference.gpt_quality else {}),
        }
        files = [
            ("image[]", (
                f"reference-{index}.{'png' if data.startswith(PNG_SIGNATURE) else 'jpg'}",
                data, "image/png" if data.startswith(PNG_SIGNATURE) else "image/jpeg",
            ))
            for index, data in enumerate(references, 1)
        ]
        # Recorded before the paid call; images only as digests, never the key.
        record_request({
            **fields, "provider": "gpt-image",
            "images": [
                {"sha256": image.sha256, "byte_size": len(data)}
                for image, data in zip(pinned, references, strict=True)
            ],
        })
        deadline = time.monotonic() + self.timeout
        try:
            with httpx.Client(
                transport=self.transport,
                timeout=httpx.Timeout(self.timeout, connect=CONNECT_TIMEOUT),
                follow_redirects=False,
            ) as client, client.stream(
                "POST", self.url, data=fields, files=files,
                headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
            ) as response:
                body = read_bounded_body(
                    response, max_bytes=MAX_RESPONSE_BYTES, deadline=deadline,
                    clock=time.monotonic,
                )
                status = response.status_code
            check_deadline(deadline, time.monotonic)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exception:
            # Nothing reached the relay (TCP/TLS connect failed or timed out): unpaid failure.
            logger.warning("GPT image connect failed (%s)", type(exception).__name__)
            raise ProviderFailure("provider_unavailable") from exception
        except (
            httpx.TimeoutException, httpx.RequestError, ResponseDeadlineExceeded,
            InvalidResponseBody,
        ) as exception:
            raise ProviderFailure("outcome_unknown") from exception
        try:
            payload = json.loads(body)
        except (UnicodeError, ValueError) as exception:
            raise ProviderFailure(
                "invalid_result" if status == 200 else "outcome_unknown",
            ) from exception
        if status != 200:
            self._raise_status(status, payload)
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise ProviderFailure("invalid_result")
        images = []
        for item in data:
            encoded = item.get("b64_json") if isinstance(item, dict) else None
            if not isinstance(encoded, str) or len(encoded) > (MAX_IMAGE_BYTES + 3) * 4 // 3 + 4:
                raise ProviderFailure("invalid_result")
            try:
                image = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as exception:
                raise ProviderFailure("invalid_result") from exception
            if not image.startswith(PNG_SIGNATURE):
                raise ProviderFailure("invalid_result")
            images.append(GeneratedImage(data=image, mime_type="image/png"))
        if len(images) != parameters.sample_count:
            raise ProviderFailure("invalid_result")
        return images

    def _raise_status(self, status: int, payload: Any) -> None:
        error = payload.get("error") if isinstance(payload, dict) else None
        message = ""
        if isinstance(error, dict):
            message = " ".join(
                str(error.get(key)) for key in ("code", "type", "message") if error.get(key)
            )
        elif isinstance(payload, dict):
            message = " ".join(
                str(payload.get(key)) for key in ("code", "message") if payload.get(key)
            )
        # The relay's error text never contains the key or images; keep a bounded copy.
        logger.warning(
            "GPT image request failed (HTTP %s): %s", status,
            re.sub(r"[^\x20-\x7e]+", " ", message.replace(self.api_key, "<key>"))[:300]
            or "(no message)",
        )
        if status in (401, 403):
            raise ProviderFailure("provider_auth_error")
        if status == 429:
            raise ProviderFailure("provider_rate_limited")
        if status == 402 or "quota" in message.lower() or "balance" in message.lower():
            raise ProviderFailure("insufficient_balance")
        if status == 400 and POLICY_WORDS.search(message):
            raise ProviderFailure("content_policy")
        if 400 <= status < 500:
            raise ProviderFailure("invalid_request")
        raise ProviderFailure("outcome_unknown")
