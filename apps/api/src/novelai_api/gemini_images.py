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
from .gpt_images import gpt_prompt, preparation_prompt

logger = logging.getLogger(__name__)

# The image part carries a large thoughtSignature (~1.4 MB response for a 250 KB JPEG).
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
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
        prompt = preparation_prompt(parameters) if preparation else gpt_prompt(parameters)
        image_size = IMAGE_SIZE
        parts: list[dict[str, Any]] = [
            {"inlineData": {
                "mimeType": "image/png" if data.startswith(PNG_SIGNATURE) else "image/jpeg",
                "data": base64.b64encode(data).decode("ascii"),
            }}
            for data in references
        ]
        parts.append({"text": prompt})
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": aspect, "imageSize": image_size},
            },
        }
        # Recorded before the first paid call; images only as digests, never the token.
        record_request({
            "provider": "gemini-image", "model": self.model, "prompt": prompt,
            "aspect_ratio": aspect, "image_size": image_size,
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
                transport=self.transport, timeout=httpx.Timeout(self.timeout, connect=10.0),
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
        except httpx.ConnectError as exception:
            # Nothing reached the relay: a definite, unpaid failure.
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
            raise ProviderFailure("content_policy")
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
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
        if candidate.get("finishReason") in POLICY_REASONS:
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
