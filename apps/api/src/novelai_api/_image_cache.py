"""Private browser-cache headers and ETag validation for immutable owner images."""

from __future__ import annotations

import hashlib

from fastapi import Response

PRIVATE_IMAGE_CACHE_CONTROL = "private, max-age=86400"


def _etag(data: bytes, digest: str | None = None) -> str:
    value = digest if digest is not None else hashlib.sha256(data).hexdigest()
    return f'"{value[:32]}"'


def _etag_matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    target = etag.removeprefix("W/")
    for candidate in header.split(","):
        token = candidate.strip()
        if token == "*" or token.removeprefix("W/") == target:
            return True
    return False


def private_image_response(
    data: bytes,
    media_type: str,
    *,
    if_none_match: str | None = None,
    filename: str | None = None,
    digest: str | None = None,
) -> Response:
    """Return a 200 image or 304 Not Modified for verified, immutable owner bytes."""
    etag = _etag(data, digest)
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": PRIVATE_IMAGE_CACHE_CONTROL,
        "ETag": etag,
        "Vary": "Cookie",
    }
    if filename is not None:
        headers["Content-Disposition"] = f'inline; filename="{filename}"'
    if _etag_matches(if_none_match, etag):
        return Response(status_code=304, headers=headers)
    return Response(content=data, media_type=media_type, headers=headers)
