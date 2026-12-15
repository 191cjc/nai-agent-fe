"""Core synthetic test helpers, constants, and fake image provider."""

import base64
import struct
import threading
import time

import pytest
from fastapi.testclient import TestClient

from novelai_api.app import create_app
from novelai_api.auth import create_token
from novelai_api.config import Settings
from novelai_api.db import Database
from novelai_api.generations import GeneratedImage, GenerationRequest, ResultCache
from novelai_api.security import SESSION_COOKIE

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j"
    "RZkAAAAASUVORK5CYII="
)
PNG_TRAILER = b"\x00\x00\x00\x00IEND\xaeB`\x82"
ORIGIN = {"Origin": "https://testserver"}
INPUT = {
    "positive_prompt": "blue hair",
    "negative_prompt": "blurry",
    "model": "fixture-model",
    "width": 512,
    "height": 512,
    "steps": 28,
    "cfg_scale": 5.0,
    "sampler": "fixture-sampler",
    "sample_count": 2,
    "quality": True,
}
NATIVE_INPUT = {
    **INPUT,
    "model": "nai-diffusion-5-full",
    "style_prompt": " watercolor ",
    "positive_prompt": " garden, 2girls ",
    "character_prompts": [
        {"prompt": " blue hair ", "x": 0.1, "y": 0.9},
        {"prompt": "red hair, glasses", "x": 0.73, "y": 0.27},
    ],
    "seed": 77,
}


def png(width: int = 512, height: int = 768, payload: bytes = b"") -> bytes:
    """Header-valid PNG; the store validates headers only and never decodes pixels."""
    header = struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"
    return (
        b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + header + b"\x00" * 4 + payload
        + PNG_TRAILER
    )


def jpeg(width: int = 640, height: int = 480) -> bytes:
    """Header-valid JPEG fixture for reference-image validation tests."""
    app0 = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", height, width) + b"\x03" + b"\x00" * 9
    return b"\xff\xd8" + app0 + sof + b"\xff\xda\x00\x02" + b"\x00" * 8 + b"\xff\xd9"


class FakeProvider:
    def __init__(self, images=None, *, failure: str | None = None, gate=None):
        self.images = images if images is not None else [
            GeneratedImage(PNG, "image/png"), GeneratedImage(PNG, "image/png")
        ]
        self.failure = failure
        self.gate = gate
        self.started = threading.Event()
        self.calls: list[GenerationRequest] = []

    def generate(self, parameters: GenerationRequest):
        self.calls.append(parameters)
        self.started.set()
        if self.gate is not None:
            assert self.gate.wait(timeout=3)
        if self.failure:
            raise RuntimeError(self.failure)
        return self.images


def client_for(database: Database, provider=None, cache=None) -> TestClient:
    return TestClient(
        create_app(
            Settings(database.path, "https://testserver"),
            database,
            image_provider=provider,
            # Explicit memory injection retains the original cache regressions.
            # Default disk storage is exercised in test_image_retention.py.
            result_cache=cache if cache is not None else ResultCache(),
        ),
        base_url="https://testserver",
    )


def login(client: TestClient, database: Database, label: str):
    token_id, token = create_token(database, label)
    response = client.post("/api/auth/session", json={"token": token}, headers=ORIGIN)
    assert response.status_code == 200
    return token_id, response.json()["id"], client.cookies.get(SESSION_COOKIE)


def owner(database: Database, label: str = "alice") -> str:
    token_id, _token = create_token(database, label)
    with database.connect() as connection:
        return connection.execute(
            "SELECT user_id FROM access_tokens WHERE id = ?", (token_id,),
        ).fetchone()[0]


def wait_finished(client: TestClient, job_id: str) -> dict:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        response = client.get(f"/api/generations/{job_id}")
        if response.json()["status"] in ("succeeded", "failed"):
            return response.json()
        time.sleep(0.01)
    pytest.fail("Fake generation did not complete")
