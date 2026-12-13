"""Offline contract for the opt-in retention retry action."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_generations import login

from novelai_api.app import create_app
from novelai_api.config import Settings
from novelai_api.db import Database


def test_retention_requires_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("NAI_COMFY_LORA_RETENTION", raising=False)
    assert not Settings.from_env().comfy_lora_retention
    for value in ("0", "1"):
        monkeypatch.setenv("NAI_COMFY_LORA_RETENTION", value)
        assert Settings.from_env().comfy_lora_retention == (value == "1")
    monkeypatch.setenv("NAI_COMFY_LORA_RETENTION", "true")
    with pytest.raises(ValueError, match="NAI_COMFY_LORA_RETENTION"):
        Settings.from_env()


@pytest.mark.parametrize("enabled", [False, True])
def test_retention_retry_rejects_unmanaged_jobs_and_foreign_callers(tmp_path, enabled):
    database = Database(tmp_path / "synthetic.sqlite3")
    database.migrate()
    settings = Settings(database.path, "https://testserver", comfy_lora_retention=enabled)
    origin = {"Origin": settings.public_origin}
    training_id = str(uuid4())
    path = f"/api/comfy/trainings/{training_id}/retention/retry"
    with TestClient(create_app(settings, database), base_url=settings.public_origin) as client:
        training = client.app.state.comfy_training
        assert (training._retention is not None) == enabled
        assert client.post(path, headers=origin).status_code == 401
        _, owner, _ = login(client, database, "owner")
        with database.connect(write=True) as connection:
            connection.execute(
                "INSERT INTO comfy_trainings (id, user_id, server_id, kind, trigger, output_name, "
                "params_json, image_count, status, created_at, updated_at) "
                "VALUES (?, ?, ?, 'style', 'sample', 'sample', '{}', 1, 'failed', 1, 1)",
                (training_id, owner, str(uuid4())),
            )
        assert client.post(path).status_code == 403
        rejected = client.post(path, headers=origin)
        assert rejected.status_code == 409
        assert rejected.json()["code"] == "comfy_training_retention_unavailable"
        login(client, database, "other")
        assert client.post(path, headers=origin).status_code == 404
        assert not training._tasks and not (tmp_path / "lora-retention").exists()
