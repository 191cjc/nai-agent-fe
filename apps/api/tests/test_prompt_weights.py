"""Shared NovelAI weight-stripping parity with apps/web/src/prompt-weights.ts."""

import json
from pathlib import Path

import pytest

from novelai_api.prompt_weights import strip_prompt_weights

pytestmark = [pytest.mark.unit, pytest.mark.contract]

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "web" / "src" / "test-fixtures" / "prompt-weights-cases.json"
)
CASES = [
    (item["source"], item["expected"])
    for item in json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
]


@pytest.mark.parametrize(("source", "expected"), CASES)
def test_strip_prompt_weights(source: str, expected: str) -> None:
    assert strip_prompt_weights(source) == expected
