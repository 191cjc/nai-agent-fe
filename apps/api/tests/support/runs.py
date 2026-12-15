"""Shared fake providers and request builders for durable style/dataset run tests."""

import threading
import time
from uuid import uuid4

import pytest

from novelai_api.dataset_plan import DatasetRunCreate
from novelai_api.generations import GeneratedImage, ProviderFailure
from novelai_api.style_experiments import RunCreate, StyleExperimentService
from support.core import INPUT, NATIVE_INPUT, PNG, png

ITEMS = [
    {"id": "portrait-1", "prompt": "1girl, portrait, smile"},
    {"id": "full-body-2", "prompt": "1boy, full body, standing, street"},
    {"id": "scenery-3", "prompt": "no humans, scenery, mountain, sunset"},
]


class ScriptedProvider:
    def __init__(self, outcomes=(), *, gate=None):
        self.outcomes = list(outcomes)
        self.gate = gate
        self.started = threading.Event()
        self.calls = []
        self.threads = set()

    def generate(self, parameters):
        index = len(self.calls)
        self.calls.append(parameters)
        self.threads.add(threading.current_thread().name)
        self.started.set()
        if self.gate is not None and index == 0:
            assert self.gate.wait(timeout=4)
        outcome = self.outcomes[index] if index < len(self.outcomes) else None
        if outcome == "invalid_result":
            return [GeneratedImage(b"invalid", "image/png")] * parameters.sample_count
        if outcome is not None:
            raise ProviderFailure(outcome)
        return [GeneratedImage(PNG, "image/png")] * parameters.sample_count


class ReferenceProvider:
    """Records exactly what a reference-capable provider receives."""

    def __init__(self):
        self.calls = []

    def generate(self, parameters):
        raise AssertionError("reference groups must use generate_with_request")

    def generate_with_request(self, parameters, record_request, *, references=(), vibe_tokens=None):
        self.calls.append((parameters, list(references)))
        record_request({"prompt": parameters.base_prompt, "references": len(references)})
        return [GeneratedImage(png(), "image/png")] * parameters.sample_count


def request(*, run_id=None, seed=None, maximum: str = "1.0", **changes) -> RunCreate:
    parameters = {
        **NATIVE_INPUT, "positive_prompt": "scene", "style_prompt": "artist:fixture",
        "seed": seed, **changes,
    }
    return RunCreate.model_validate({
        "id": str(run_id or uuid4()), "parameters": parameters,
        "ranges": [{"tag_index": 0, "min": "0.8", "max": maximum, "step": "0.1"}],
    })


def dataset(*, run_id=None, seed=None, items=ITEMS, **changes) -> DatasetRunCreate:
    parameters = {
        **INPUT, "positive_prompt": "", "style_prompt": "artist:fixture, watercolor",
        "seed": seed, **changes,
    }
    return DatasetRunCreate.model_validate({
        "id": str(run_id or uuid4()), "parameters": parameters, "items": items,
    })


def character_run(reference_ids, *, mode="vibe", items=None, styles=None, seed=10, **changes):
    parameters = {
        **INPUT, "model": "nai-diffusion-4-5-full", "positive_prompt": "",
        "style_prompt": (styles or ["watercolor"])[0], "seed": seed, "sample_count": 1, **changes,
    }
    character = {
        "traits": "1girl, solo, silver hair, red eyes", "mode": mode,
        "reference_ids": [str(value) for value in reference_ids],
    }
    if mode == "img2img":
        character.update(strength=0.55, noise=0.1)
    return DatasetRunCreate.model_validate({
        "id": str(uuid4()), "parameters": parameters, "styles": styles,
        "items": items or [
            {"id": "smile", "prompt": "portrait, smile"},
            {"id": "run", "prompt": "full body, running"},
            {"id": "sit", "prompt": "sitting, cafe"},
        ],
        "character": character,
    })


def pump(service: StyleExperimentService, user: str, run_id: str, *, terminal: bool = True):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        service.tick()
        state = service.store.get(user, run_id)
        reached = (
            state.status in ("completed", "stopped") if terminal
            else state.current_job_id is not None
        )
        if reached:
            return state
        time.sleep(0.005)
    pytest.fail("Fake durable run did not reach expected state")
