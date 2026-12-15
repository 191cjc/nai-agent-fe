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
        "Preserve asymmetric outfit details (such as single-leg stockings, shoulder drapes, "
        "slits, arm bands and ornaments) on their exact anatomical left/right side without "
        "swapping or auto-symmetrizing.",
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
        "Background: follow the requested scene if specified; otherwise use a clean plain, "
        "soft neutral or varied simple everyday background rather than repeatedly inventing "
        "ornate thematic architecture, temples, palaces, waterfalls, floating petals or "
        "dramatic light beams to match the outfit."
    )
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
    instruction = purpose.instruction.strip()
    notes = purpose.design_notes.strip()
    source_count = len(purpose.source_references)
    has_front = purpose.front_reference is not None
    has_base = purpose.base_reference is not None
    total_images = source_count + int(has_front) + int(has_base)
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

    lines: list[str] = []
    if has_base:
        lines.append(
            f"TASK: Perform a localized revision of the last attached image (image {total_images}, "
            "the selected base version) to produce one clean, unshaded, flat-color anime "
            f"character design sheet showing exactly one full-body {purpose.view} view on a "
            "solid pure-white background. Keep every part of the base version that is already "
            "accurate (face, hair, proportions, pose and all unchanged outfit parts), and modify "
            "ONLY the specific errors or requested changes while consulting the earlier source "
            "reference(s) for exact garment shapes, cutouts, trims and local base colours."
        )
    else:
        lines.append(
            "TASK: Accurately reproduce this exact character and their complete outfit as a "
            "clean, unshaded, flat-color anime character design sheet with crisp uniform lineart "
            f"and pure flat local base colours, showing exactly one full-body {purpose.view} view "
            "as an orthographic character reference on a solid pure-white background. Treat the "
            "attached references as an exact garment blueprint — preserve EVERY outfit piece, "
            "cut, silhouette, layer, asymmetry, pattern and true local base colour while "
            "converting ONLY the pose, camera angle and rendering into a clean orthographic sheet."
        )
    if instruction:
        lines.append(
            "HIGHEST PRIORITY USER REVISION INSTRUCTION (MUST FOLLOW OVER ANY CONFLICTING IMAGE "
            "DETAIL — where this modifies, adds or removes any clothing, hair, accessory, colour "
            "or structural detail compared to the source or base images, obey this strictly): "
            f"{instruction}"
        )
    if notes:
        lines.append(
            "CONFIRMED SHARED DESIGN NOTES (AUTHORITATIVE STRUCTURAL SPEC — follow these exact "
            "garment layers, lengths, exclusions and anatomical left/right placements over any "
            f"ambiguity in the references): {notes}"
        )

    if source_count == 1:
        lines.append(
            "ATTACHED IMAGES — Attached image 1 is the original character design reference "
            "(extract exact identity, facial features, proportions, hair, eyes, garment "
            "construction, patterns and true local base colours; exclude background scenery, "
            "furniture, props and VFX)."
        )
    else:
        lines.append(
            f"ATTACHED IMAGES — Attached images 1 to {source_count} are the original character "
            "design references of the same character (combine visible outfit details across them "
            "and use closer or clearer views to resolve bodice cuts, sleeves, trims and "
            "accessories; exclude background scenery, furniture, props and VFX)."
        )
    if has_front:
        front_idx = source_count + 1
        if is_side:
            lines.append(
                f"Attached image {front_idx} is the confirmed front view — treat it as the "
                "PRIMARY visual anchor for proportions, garment construction, sleeve/hem lengths, "
                "colours and anatomical attachment sides, using the original reference(s) only to "
                "supplement fine patterns and side/rear details not visible from the front. "
                "Rotate the ENTIRE character 90 degrees into the requested pure side profile "
                "with arms hanging straight down at the sides; do not copy the front view's "
                "open A-pose arms, floating hands or front-facing torso and legs."
            )
        else:
            lines.append(
                f"Attached image {front_idx} is the confirmed front view — treat it as the "
                "PRIMARY visual anchor for proportions, garment construction, sleeve/hem lengths, "
                "colours and anatomical attachment sides, using the original reference(s) only to "
                "supplement fine patterns and rear/side details not visible from the front. "
                "Rotate this same design to the requested view; do not copy its front-facing "
                "pose or camera."
            )
    if has_base:
        preceding = (
            "the original character design references and the confirmed front view"
            if has_front else "the original character design references"
        )
        lines.append(
            f"The last attached image is the selected base version to correct (image "
            f"{total_images}); the preceding images are {preceding}. Preserve all "
            "already-accurate regions of the base version (face, hair, proportions and unchanged "
            "outfit sections) rather than redesigning them. Correct any pose or view errors in "
            f"the base to match the required {pose_label} and exact view below, and flatten away "
            "any shadows, shading, gradients, painterly rendering, colored lighting or ground "
            "shadow present in the base."
        )

    lines.extend([
        "OUTFIT FIDELITY (CRITICAL — ZERO REDESIGN): Faithfully reproduce every garment piece "
        "from top to bottom exactly as designed in the reference(s): headwear, collar/neckline, "
        "bodice cut and bare-skin cutouts, shoulder/sleeve construction, capes/cloaks/ribbons, "
        "waist/hip ornaments, inner shorts/skirt, outer panels/train, legwear/stockings and "
        "footwear. Do NOT simplify, genericize or replace ornate garments with plain anime "
        "defaults.",
        "PRESERVE ASYMMETRY (DO NOT AUTO-SYMMETRIZE): Left and right always mean the character's "
        "anatomical left and right, not the viewer's. The symmetric standing A-pose applies ONLY "
        "to body posture — NEVER symmetrize asymmetric clothing, sleeves, draped fabric, "
        "hemlines, stockings, thigh rings, arm markings or accessories. If one leg is bare and "
        "the other wears a stocking or boot, keep that exact leg bare and the other clothed on "
        "its true anatomical side. Keep each asymmetric feature attached to the same anatomical "
        "side and body part when rotating the view. Never mirror, swap sides, duplicate or "
        "relocate an accessory to make it visible; do not invent a matching counterpart.",
        "SLEEVES, CAPES & BARE SKIN: Keep capes, cloaks, hanging shawls and detached or wide "
        "hanging sleeves structurally separate from the arms — NEVER merge a rear cape or "
        "floating sleeve into fitted full-length arm sleeves. Keep every bare shoulder, bare "
        "arm, bare midriff, bare back or bare leg exposed exactly as in the reference(s); do NOT "
        "invent extra sleeves, high collars, inner shirts or stockings to cover bare skin.",
        "SEPARATE CLOTHING FROM SCENERY & PROPS: Strictly exclude thrones, chairs, sofas, "
        "curtains, chessboards, floors, weapons, glowing magic fire, drifting petals, "
        "sparkles, floating butterflies/creatures or light effects from the source "
        "illustration — NEVER absorb furniture, cushions or background colours into "
        "cape linings, skirts or garment panels, and NEVER attach floating creatures, "
        "petals or light particles onto hair, horns, antlers, headwear or clothing unless "
        "explicitly requested in the design notes. Keep worn accessories; if a handheld "
        f"prop would change the {pose_label} or hide the body, omit it or place it beside "
        "the character instead of reproducing the reference action.",
        "HAIR & DRAPE UNDER NATURAL GRAVITY: Unless the confirmed design notes or "
        "revision instruction explicitly ask for floating or windblown hair/fabric, draw "
        "long hair, ribbons and loose garment hems hanging naturally downward under "
        "gravity rather than freezing dramatic splash-art windblown/radiating hair spread "
        "or anti-gravity fabric flares from the source illustration.",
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
        f"VIEW ANGLE: {direction}",
        f"POSE & FRAMING: {pose_instruction}",
        "Use an eye-level orthographic camera, with no three-quarter view, perspective "
        "distortion, body twist or action pose. Keep the character centred with consistent "
        "anatomical proportions. Fit the entire head, hands and feet inside the frame with "
        "clear margins; do not crop them. No turnaround sheet, multiple panels, text, watermark, "
        "signature or extra characters.",
        "RENDERING & FLAT COLOURING: Use the references for character identity and outfit design "
        "only. Do NOT replicate the source images' rendering style, painterly brushwork, "
        "gradients, shading, lighting, cast shadows, ambient occlusion, rim light, glow effects "
        "or colored ambient tint, and do not copy their pose, gesture, expression, gaze, camera "
        "angle or composition. Use completely flat, unshaded albedo-style colouring (zero "
        "shading, zero shadows, zero directional highlights, zero ambient occlusion) under "
        "uniform neutral white light so every base colour, pattern and outfit seam reads cleanly "
        "without any dark patches. Do not draw cast shadows, shading, gradients or ground shadow "
        "on the face, hair, skin, clothing or floor so shadows can never be mistaken for "
        "markings, patterns or extra colours. Flat colouring removes directional light and cast "
        "shadows ONLY — keep every crisp seam line, garment layer boundary, cutout edge, "
        "metallic trim outline, lace/emblem motif and opaque-vs-sheer colour distinction clearly "
        "drawn. Use a solid pure-white plain background with no gradients or vignette.",
    ])

    checks = [
        "FINAL MANDATORY CHECK: Before rendering, verify every requirement below:",
        "- Outfit fidelity: Every garment piece, cutout, trim, emblem, bare-skin exposure, "
        "cape/sleeve separation and anatomical left/right asymmetry matches the authoritative "
        "reference(s) with zero simplification, zero auto-symmetrization and zero background "
        "furniture/VFX bleed into clothing.",
        "- Natural gravity & clean silhouette: Long hair, ribbons and loose hems hang "
        "naturally downward under gravity (unless explicitly requested otherwise), with no "
        "floating creatures, butterflies, petals or background particles attached to the "
        "character.",
    ]
    if has_base:
        checks.append(
            "- Localized edit: Preserve every already-accurate part of the base version while "
            "fixing only the requested areas."
        )
    if is_side:
        checks.append(
            "- Side profile pose: Entire body faces strictly sideways with the near arm hanging "
            "straight down beside the thigh; no T-pose/A-pose and no floating or extra hands."
        )
    if instruction:
        checks.append(f"- Requested correction: {instruction}")
        checks.append(
            "Apply requested appearance corrections while preserving the required "
            f"{pose_label}, exact view and full-body framing above. Corrections must also "
            "preserve the shared anatomical attachment sides, occlusion rules, confirmed garment "
            "construction and flat unshaded character-sheet colouring above."
        )
    if notes:
        checks.append(f"- Confirmed shared design notes: {notes}")
    if notes or instruction:
        checks.append(
            "Where the confirmed design notes or requested correction explicitly modify, add "
            "or remove details compared to the source or base images, follow the user's "
            "explicit instruction over the reference images."
        )
    lines.append("\n".join(checks))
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
