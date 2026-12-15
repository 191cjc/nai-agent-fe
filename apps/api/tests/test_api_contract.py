"""Offline regression guard for the browser-visible API contract."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from novelai_api.app import create_app
from novelai_api.auth import create_token
from novelai_api.config import Settings
from novelai_api.db import Database

pytestmark = pytest.mark.contract

SNAPSHOT = Path(__file__).resolve().parents[1] / "contracts" / "openapi.json"


def test_openapi_contract_matches_snapshot_without_database_or_provider_calls(
    tmp_path: Path,
) -> None:
    sqlite_path = tmp_path / "absent.sqlite3"
    settings = Settings(
        sqlite_path=sqlite_path,
        public_origin="https://contract.example",
        tag_search_url="https://tags.example/api",
        tag_search_key="contract-tag-key-sentinel",
        novelai_mcp_url="https://mcp.example/api",
        novelai_mcp_token="contract-mcp-token-sentinel",
    )
    schema = create_app(settings).openapi()
    serialized = json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    assert not sqlite_path.exists()
    assert not (tmp_path / "generation-images").exists()
    assert SNAPSHOT.read_text(encoding="utf-8") == serialized
    assert "contract.example" not in serialized
    assert "mcp.example" not in serialized
    assert "tags.example" not in serialized
    assert "contract-tag-key-sentinel" not in serialized
    assert "contract-mcp-token-sentinel" not in serialized
    assert "NAI_" not in serialized
    assert all(not path.startswith("/api/admin") for path in schema["paths"])

    # The snapshot owns route/field details; these checks retain privacy and error policy.
    documented_errors = {
        (path, method): {
            int(status): response
            for status, response in operation["responses"].items()
            if int(status) >= 400
        }
        for path, methods in schema["paths"].items()
        for method, operation in methods.items()
        if method in {"get", "post", "put", "delete"}
    }
    for responses in documented_errors.values():
        for response in responses.values():
            assert response["content"]["application/json"]["schema"] == {
                "$ref": "#/components/schemas/ApiError"
            }
    retry_after_responses = {
        (path, method, status)
        for (path, method), responses in documented_errors.items()
        for status, response in responses.items()
        if "Retry-After" in response.get("headers", {})
    }
    assert retry_after_responses == {("/api/tags/search", "post", 429)}

    balance_schema = schema["components"]["schemas"]["AccountBalance"]
    assert balance_schema["additionalProperties"] is False
    assert set(balance_schema["properties"]) == {"fixed", "purchased", "total", "fetched_at"}
    assert set(balance_schema["required"]) == set(balance_schema["properties"])
    assert "provider_request" not in schema["components"]["schemas"]["HistoryItem"]["properties"]


def test_documented_errors_match_offline_validation_origin_and_ownership(tmp_path: Path) -> None:
    database = Database(tmp_path / "contract.sqlite3")
    database.migrate()
    settings = Settings(database.path, "https://contract.example")
    with TestClient(create_app(settings, database), base_url=settings.public_origin) as client:
        unauthenticated = client.get("/api/generations/absent")
        forbidden = client.post("/api/auth/session", json={"token": "invalid"})
        _token_id, token = create_token(database, "contract-user")
        login = client.post(
            "/api/auth/session",
            json={"token": token},
            headers={"Origin": settings.public_origin},
        )
        assert login.status_code == 200
        invalid_query = client.get("/api/generations?limit=0")
        invalid_path = client.get("/api/generation-results/absent/images/not-an-int")
        not_owned = client.get("/api/generations/absent")
        forbidden_delete = client.delete("/api/generations/absent")

    for response, status, code, message in (
        (unauthenticated, 401, "unauthenticated", "Authentication required"),
        (forbidden, 403, "forbidden_origin", "Invalid request origin"),
        (invalid_query, 422, "validation_error", "Invalid request"),
        (invalid_path, 422, "validation_error", "Invalid request"),
        (not_owned, 404, "not_found", "Generation not found"),
        (forbidden_delete, 403, "forbidden_origin", "Invalid request origin"),
    ):
        assert response.status_code == status
        assert response.json() == {
            "code": code,
            "message": message,
            "retryable": False,
        }


def test_frontend_api_paths_match_openapi_snapshot() -> None:
    schema = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    spec_patterns = [
        re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$")
        for path in schema["paths"]
    ]
    web_src = Path(__file__).resolve().parents[2] / "web" / "src"
    allowed_prefixes = {"/api/comfy/"}
    unmatched: list[tuple[str, str]] = []
    for filename in ("api.ts", "comfy-api.ts"):
        text = (web_src / filename).read_text(encoding="utf-8")
        for raw in sorted(set(re.findall(r"['\"`](/api/[^'\"`?]+)", text))):
            if raw in allowed_prefixes:
                continue
            normalized = re.sub(r"\$\{[^}]+\}", "PARAM", raw)
            if not any(pattern.match(normalized) for pattern in spec_patterns):
                unmatched.append((filename, raw))
    assert unmatched == [], f"Frontend references unknown API paths: {unmatched}"
