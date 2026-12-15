"""Only temporary SQLite files and in-process HTTP; no paid providers or network."""

import os
import sqlite3
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from novelai_api.admin import main as admin_main
from novelai_api.app import create_app
from novelai_api.auth import create_token, list_tokens, revoke_token
from novelai_api.config import Settings
from novelai_api.db import Database
from novelai_api.security import SESSION_COOKIE, SESSION_LIFETIME_SECONDS, digest_secret

pytestmark = pytest.mark.security


@pytest.fixture
def client(database: Database) -> TestClient:
    with TestClient(
        create_app(Settings(database.path, "https://testserver"), database),
        base_url="https://testserver",
    ) as test_client:
        yield test_client


def login(client: TestClient, token: str):
    return client.post(
        "/api/auth/session", json={"token": token}, headers={"Origin": "https://testserver"}
    )


def test_admin_issues_only_hash_and_never_lists_token(database: Database) -> None:
    token_id, secret = create_token(database, "alice")
    metadata = list_tokens(database)
    assert len(metadata) == 1
    assert metadata[0]["id"] == token_id
    assert secret not in repr(metadata)
    with database.connect() as connection:
        digest = connection.execute("SELECT token_digest FROM access_tokens").fetchone()[0]
        assert digest == digest_secret(secret)
        assert secret not in "\n".join(connection.iterdump())


def test_token_exchange_cookie_reload_and_logout(client: TestClient, database: Database) -> None:
    _token_id, token = create_token(database, "alice")
    response = login(client, token)
    assert response.status_code == 200
    assert response.json()["label"] == "alice"
    cookie = response.headers["set-cookie"]
    assert SESSION_COOKIE in cookie
    assert "httponly" in cookie.lower()
    assert "secure" in cookie.lower()
    assert "samesite=lax" in cookie.lower()
    assert f"Max-Age={SESSION_LIFETIME_SECONDS}" in cookie
    assert "Cache-Control" in response.headers
    assert client.get("/api/auth/session").status_code == 200

    old_session = client.cookies.get(SESSION_COOKIE)
    response = client.delete("/api/auth/session", headers={"Origin": "https://testserver"})
    assert response.status_code == 204
    assert client.get("/api/auth/session").status_code == 401
    client.cookies.set(SESSION_COOKIE, old_session)
    assert client.get("/api/auth/session").status_code == 401


def test_restart_keeps_session_but_revoke_disables_it(database: Database) -> None:
    token_id, token = create_token(database, "alice")
    settings = Settings(database.path, "https://testserver")
    with TestClient(create_app(settings, database), base_url="https://testserver") as first:
        assert login(first, token).status_code == 200
        session = first.cookies.get(SESSION_COOKIE)
    assert session
    with TestClient(
        create_app(settings, Database(database.path)), base_url="https://testserver"
    ) as restarted:
        restarted.cookies.set(SESSION_COOKIE, session)
        assert restarted.get("/api/auth/session").status_code == 200
        assert revoke_token(database, token_id)
        assert restarted.get("/api/auth/session").status_code == 401
        assert login(restarted, token).status_code == 401
        assert not revoke_token(database, token_id)


def test_two_users_and_invalid_login(client: TestClient, database: Database) -> None:
    _alice_id, alice_token = create_token(database, "alice")
    _bob_id, bob_token = create_token(database, "bob")
    assert login(client, "wrong").json() == {
        "code": "invalid_token",
        "message": "Invalid access token",
        "retryable": False,
    }
    assert login(client, alice_token).json()["label"] == "alice"
    alice_session = client.cookies.get(SESSION_COOKIE)
    assert login(client, bob_token).json()["label"] == "bob"
    assert client.get("/api/auth/session").json()["label"] == "bob"
    client.cookies.set(SESSION_COOKIE, alice_session)
    assert client.get("/api/auth/session").json()["label"] == "alice"


def test_invalid_origin_rejected_before_token_lookup(
    client: TestClient, database: Database
) -> None:
    _token_id, token = create_token(database, "alice")
    assert client.post("/api/auth/session", json={"token": token}).status_code == 403
    assert login(client, token).status_code == 200
    assert client.delete(
        "/api/auth/session", headers={"Origin": "https://attacker.example"}
    ).status_code == 403
    assert client.get("/api/auth/session").status_code == 200


def test_validation_does_not_echo_token(client: TestClient) -> None:
    token = "private-token-example"
    response = client.post(
        "/api/auth/session", json={"token": token * 100}, headers={"Origin": "https://testserver"}
    )
    assert response.status_code == 422
    assert token not in response.text
    assert response.json()["code"] == "validation_error"


def test_login_limiter_rejects_sixth_attempt(client: TestClient) -> None:
    for _attempt in range(5):
        assert login(client, "invalid").status_code == 401
    assert login(client, "invalid").status_code == 429


def test_expired_session_returns_401(client: TestClient, database: Database) -> None:
    _token_id, token = create_token(database, "alice")
    assert login(client, token).status_code == 200
    with database.connect(write=True) as connection:
        connection.execute("UPDATE browser_sessions SET expires_at = ?", (int(time.time()) - 1,))
    assert client.get("/api/auth/session").status_code == 401


def test_migration_is_idempotent_and_readiness_requires_it(tmp_path: Path) -> None:
    database = Database(tmp_path / "workspace.sqlite3")
    with TestClient(
        create_app(Settings(database.path, "https://testserver"), database),
        base_url="https://testserver",
    ) as client:
        assert client.get("/api/health/live").status_code == 200
        assert client.get("/api/health/ready").status_code == 503
        assert not database.path.exists()
        database.migrate()
        database.migrate()
        assert client.get("/api/health/ready").status_code == 200
        with database.connect(write=True) as connection:
            connection.execute("PRAGMA user_version = 99")
        assert client.get("/api/health/ready").status_code == 503
        with pytest.raises(RuntimeError, match="Unsupported SQLite schema version"):
            database.migrate()


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions")
@pytest.mark.allow_subprocess
def test_new_database_and_directories_are_private_with_permissive_umask(tmp_path: Path) -> None:
    existing = tmp_path / "existing"
    existing.mkdir(mode=0o755)
    existing.chmod(0o755)
    path = existing / "data" / "nested" / "workspace.sqlite3"
    initial_backup = existing / "initial-snapshot.sqlite3"
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sys; from pathlib import Path; "
            "from novelai_api.db import Database; os.umask(0); "
            "database = Database(Path(sys.argv[1])); database.migrate(); "
            "database.backup(Path(sys.argv[2]))",
            str(path),
            str(initial_backup),
        ],
        check=True,
    )
    assert stat.S_IMODE(existing.stat().st_mode) == 0o755
    assert stat.S_IMODE(path.parent.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(initial_backup.stat().st_mode) == 0o600

    database = Database(path)
    with sqlite3.connect(path) as connection:
        connection.execute("INSERT INTO users VALUES ('alice', 'alice', 1)")
        connection.commit()
        for suffix in ("-wal", "-shm"):
            assert stat.S_IMODE(Path(f"{path}{suffix}").stat().st_mode) == 0o600
        target = existing / "snapshot.sqlite3"
        database.backup(target)
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        with sqlite3.connect(target) as snapshot:
            assert snapshot.execute("SELECT label FROM users").fetchone()[0] == "alice"


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions")
def test_v1_migration_restricts_existing_files_and_preserves_auth(tmp_path: Path) -> None:
    directory = tmp_path / "existing"
    directory.mkdir()
    directory.chmod(0o755)
    path = directory / "workspace.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            files("novelai_api").joinpath("migrations", "0001_auth.sql").read_text()
        )
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("INSERT INTO users VALUES ('alice', 'alice', 1)")
        connection.execute(
            "INSERT INTO access_tokens VALUES ('token', 'alice', 'private-digest', 1, NULL)"
        )
        connection.execute(
            "INSERT INTO browser_sessions VALUES "
            "('session', 'alice', 'token', 'session-digest', 1, 9999999999, NULL)"
        )
        connection.commit()
        for file_path in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
            file_path.chmod(0o777)

        database = Database(path)
        database.migrate()
        database.migrate()
        assert stat.S_IMODE(directory.stat().st_mode) == 0o755
        for file_path in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
            assert stat.S_IMODE(file_path.stat().st_mode) == 0o600
        with database.connect() as migrated:
            assert migrated.execute("PRAGMA user_version").fetchone()[0] == 34
            assert migrated.execute("SELECT token_digest FROM access_tokens").fetchone()[0] == (
                "private-digest"
            )
            session_digest = migrated.execute(
                "SELECT session_digest FROM browser_sessions"
            ).fetchone()[0]
            assert session_digest == "session-digest"
            assert migrated.execute("SELECT label FROM users").fetchone()[0] == "alice"


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink behavior")
def test_backup_rejects_dangling_symlink(database: Database, tmp_path: Path) -> None:
    target = tmp_path / "unexpected.sqlite3"
    link = tmp_path / "backup.sqlite3"
    link.symlink_to(target)

    with pytest.raises(FileExistsError):
        database.backup(link)

    assert link.is_symlink()
    assert not target.exists()


def test_backup_failure_closes_snapshot_and_removes_file(
    database: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshots: list[sqlite3.Connection] = []

    class FailingSource:
        def backup(self, snapshot: sqlite3.Connection) -> None:
            snapshots.append(snapshot)
            raise RuntimeError("interrupted backup")

    @contextmanager
    def failing_connect():
        yield FailingSource()

    monkeypatch.setattr(database, "connect", failing_connect)
    destination = tmp_path / "interrupted.sqlite3"
    with pytest.raises(RuntimeError, match="interrupted backup"):
        database.backup(destination)

    assert not destination.exists()
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        snapshots[0].execute("SELECT 1")


def test_admin_command_never_reprints_token(
    database: Database, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("NAI_SQLITE_PATH", str(database.path))
    monkeypatch.setenv("NAI_PUBLIC_ORIGIN", "https://testserver")
    monkeypatch.setattr("sys.argv", ["novelai-admin", "create", "--label", "alice"])
    admin_main()
    printed = capsys.readouterr().out
    token = printed.split("Access token (shown once): ")[1].strip()
    token_id = printed.split("Token ID: ")[1].splitlines()[0]
    monkeypatch.setattr("sys.argv", ["novelai-admin", "list"])
    admin_main()
    assert token not in capsys.readouterr().out
    monkeypatch.setattr("sys.argv", ["novelai-admin", "revoke", token_id])
    admin_main()
    assert token not in capsys.readouterr().out


def test_no_secret_columns_in_users(database: Database) -> None:
    with database.connect() as connection:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(users)")}
    assert "token" not in columns
    assert "session" not in columns


def test_config_rejects_urls_and_origins_with_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NAI_SQLITE_PATH", "sqlite:///workspace.sqlite3")
    with pytest.raises(ValueError, match="file path"):
        Settings.from_env()
    monkeypatch.setenv("NAI_SQLITE_PATH", "./workspace.sqlite3")
    monkeypatch.setenv("NAI_PUBLIC_ORIGIN", "https://example.test/api")
    with pytest.raises(ValueError, match="exact HTTPS origin"):
        Settings.from_env()
    monkeypatch.setenv("NAI_PUBLIC_ORIGIN", "https://example.test")
    monkeypatch.setenv("NAI_DANBOORU_SEARCH_API_URL", "http://search.example/api")
    with pytest.raises(ValueError, match="HTTPS API base URL"):
        Settings.from_env()
    monkeypatch.setenv("NAI_DANBOORU_SEARCH_API_URL", "https://search.example/api")
    monkeypatch.setenv("NAI_NOVELAI_MCP_URL", "http://mcp.example/mcp")
    with pytest.raises(ValueError, match="HTTPS MCP endpoint"):
        Settings.from_env()


@pytest.mark.parametrize("empty", [None, ""])
def test_codex_optional_configuration_keeps_defaults(
    monkeypatch: pytest.MonkeyPatch, empty: str | None
) -> None:
    for name in ("NAI_CODEX_BASE_URL", "NAI_CODEX_MODEL"):
        if empty is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, empty)
    settings = Settings.from_env()
    assert settings.codex_base_url is None
    assert settings.codex_model is None


def test_codex_configuration_preserves_valid_endpoint_and_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    endpoint = "https://advice.example.test:8443/v1/"
    model = "provider/example-model:2026.10"
    monkeypatch.setenv("NAI_CODEX_API_KEY", "configured-test-secret")
    monkeypatch.setenv("NAI_CODEX_BASE_URL", endpoint)
    monkeypatch.setenv("NAI_CODEX_MODEL", model)
    settings = Settings.from_env()
    assert settings.codex_base_url == endpoint
    assert settings.codex_model == model
    assert "configured-test-secret" not in repr(settings)


def test_codex_configuration_accepts_exact_length_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = "https://advice.example.test/"
    endpoint = base + "a" * (2048 - len(base))
    model = "m" * 200
    monkeypatch.setenv("NAI_CODEX_BASE_URL", endpoint)
    monkeypatch.setenv("NAI_CODEX_MODEL", model)
    settings = Settings.from_env()
    assert settings.codex_base_url == endpoint
    assert settings.codex_model == model


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://advice.example.test/v1",
        "//advice.example.test/v1",
        "https:///v1",
        "https://user@advice.example.test/v1",
        "https://:password@advice.example.test/v1",
        "https://@advice.example.test/v1",
        "https://advice.example.test/v1?key=sentinel",
        "https://advice.example.test/v1?",
        "https://advice.example.test/v1#fragment",
        "https://advice.example.test/v1#",
        "https://advice.example.test/v1\\path",
        " https://advice.example.test/v1",
        "https://advice.example.test/v1 ",
        "https://advice.example.test/\tv1",
        "https://advice.example.test/\nv1",
        "https://advice.example.test/v1\x7f",
        "https://advice.example.test/v1\u200b",
        "https://advice.example.test/v1\u00a0",
        "https://advice.example.test:invalid/v1",
        "https://advice.example.test:65536/v1",
        "https://[invalid/v1",
        "https://advice.example.test/" + "a" * 2048,
    ],
)
def test_codex_configuration_rejects_unsafe_endpoint_without_echo(
    monkeypatch: pytest.MonkeyPatch, endpoint: str
) -> None:
    monkeypatch.setenv("NAI_CODEX_BASE_URL", endpoint)
    with pytest.raises(ValueError) as failure:
        Settings.from_env()
    assert str(failure.value) == (
        "NAI_CODEX_BASE_URL must be an HTTPS API base URL of at most 2048 characters"
    )


@pytest.mark.parametrize(
    "model",
    [
        " ",
        " model",
        "model ",
        "two models",
        "model\n",
        "model\t",
        "m\x7f",
        "m\x85",
        "m\u200b",
        "m\u00a0",
        "m" * 201,
    ],
)
def test_codex_configuration_rejects_invalid_model_without_echo(
    monkeypatch: pytest.MonkeyPatch, model: str
) -> None:
    monkeypatch.setenv("NAI_CODEX_MODEL", model)
    with pytest.raises(ValueError) as failure:
        Settings.from_env()
    assert str(failure.value) == (
        "NAI_CODEX_MODEL must be a nonblank identifier of at most 200 characters "
        "without whitespace or control characters"
    )


@pytest.mark.parametrize(
    ("options", "setting"),
    [
        ({"codex_base_url": " "}, "NAI_CODEX_BASE_URL"),
        ({"codex_base_url": "https://advice.example.test/v1\x00"}, "NAI_CODEX_BASE_URL"),
        ({"codex_model": " "}, "NAI_CODEX_MODEL"),
        ({"codex_model": "model\x00"}, "NAI_CODEX_MODEL"),
    ],
)
def test_codex_direct_settings_validate_optional_provider_configuration(
    tmp_path: Path, options: dict, setting: str
) -> None:
    with pytest.raises(ValueError, match=setting):
        Settings(tmp_path / "not-created.sqlite3", "https://testserver", **options)


def test_add_and_rotate_token_preserve_user_id_and_list_exposes_user_id(
    client: TestClient,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    monkeypatch.setenv("NAI_SQLITE_PATH", str(database.path))
    monkeypatch.setenv("NAI_PUBLIC_ORIGIN", "https://testserver")

    # add-token with zero users must fail
    monkeypatch.setattr("sys.argv", ["novelai-admin", "add-token"])
    with pytest.raises(SystemExit):
        admin_main()
    capsys.readouterr()

    first_id, first_secret = create_token(database, "solo")
    listed = list_tokens(database)
    assert len(listed) == 1
    user_id = listed[0]["user_id"]
    assert user_id and listed[0]["id"] == first_id

    # add-token defaults to the sole user and shares user_id
    monkeypatch.setattr("sys.argv", ["novelai-admin", "add-token"])
    admin_main()
    added_out = capsys.readouterr().out
    second_id = added_out.split("Token ID: ")[1].splitlines()[0]
    second_secret = added_out.split("Access token (shown once): ")[1].strip()
    assert f"User ID: {user_id}" in added_out
    assert second_secret != first_secret

    assert login(client, first_secret).json()["id"] == user_id
    first_session = client.cookies.get(SESSION_COOKIE)
    assert login(client, second_secret).json()["id"] == user_id

    # rotate-token revokes only the target token & its session, preserving user_id
    monkeypatch.setattr("sys.argv", ["novelai-admin", "rotate-token", first_id])
    admin_main()
    rotated_out = capsys.readouterr().out
    third_secret = rotated_out.split("Access token (shown once): ")[1].strip()
    assert f"User ID: {user_id}" in rotated_out

    assert login(client, first_secret).status_code == 401
    assert first_session
    client.cookies.set(SESSION_COOKIE, first_session)
    assert client.get("/api/auth/session").status_code == 401
    assert login(client, third_secret).json()["id"] == user_id
    assert login(client, second_secret).json()["id"] == user_id

    # list CLI includes user_id and never prints any secret
    monkeypatch.setattr("sys.argv", ["novelai-admin", "list"])
    admin_main()
    cli_out = capsys.readouterr().out
    assert all(s not in cli_out for s in (first_secret, second_secret, third_secret))
    parsed = json.loads(cli_out)
    assert len(parsed) == 3
    assert {row["user_id"] for row in parsed} == {user_id}
    assert any(row["id"] == second_id and row["revoked_at"] is None for row in parsed)
    assert any(row["id"] == first_id and row["revoked_at"] is not None for row in parsed)

    # Rotating an already revoked token fails
    monkeypatch.setattr("sys.argv", ["novelai-admin", "rotate-token", first_id])
    with pytest.raises(SystemExit):
        admin_main()
    capsys.readouterr()

    # With two users, add-token requires --user
    create_token(database, "second-user")
    monkeypatch.setattr("sys.argv", ["novelai-admin", "add-token"])
    with pytest.raises(SystemExit):
        admin_main()
    capsys.readouterr()


def test_sliding_session_renewal_and_pruning(client: TestClient, database: Database) -> None:
    from novelai_api.security import SESSION_RENEW_THRESHOLD_SECONDS

    _token_id, token = create_token(database, "alice")
    assert login(client, token).status_code == 200

    # Fresh session does not emit Set-Cookie on GET
    fresh = client.get("/api/auth/session")
    assert fresh.status_code == 200
    assert "set-cookie" not in fresh.headers

    # Push expiry below renewal threshold -> next GET renews cookie & DB row
    near_expiry = int(time.time()) + SESSION_RENEW_THRESHOLD_SECONDS - 600
    with database.connect(write=True) as connection:
        connection.execute("UPDATE browser_sessions SET expires_at = ?", (near_expiry,))
    renewed = client.get("/api/auth/session")
    assert renewed.status_code == 200
    assert "set-cookie" in renewed.headers
    assert f"Max-Age={SESSION_LIFETIME_SECONDS}" in renewed.headers["set-cookie"]
    with database.connect() as connection:
        updated_exp = connection.execute("SELECT expires_at FROM browser_sessions").fetchone()[0]
    assert updated_exp > near_expiry + 3600

    # Logout must not re-set the session cookie even if near expiry
    with database.connect(write=True) as connection:
        connection.execute("UPDATE browser_sessions SET expires_at = ?", (near_expiry,))
    out = client.delete("/api/auth/session", headers={"Origin": "https://testserver"})
    assert out.status_code == 204
    assert f"Max-Age={SESSION_LIFETIME_SECONDS}" not in out.headers.get("set-cookie", "")

    # Expired and old revoked rows are pruned on next login
    old_ts = int(time.time()) - 3 * 24 * 60 * 60
    with database.connect(write=True) as connection:
        connection.execute(
            "UPDATE browser_sessions SET expires_at = ?, revoked_at = ?", (old_ts, old_ts)
        )
    assert login(client, token).status_code == 200
    with database.connect() as connection:
        count = connection.execute("SELECT COUNT(*) FROM browser_sessions").fetchone()[0]
    assert count == 1


def test_sqlite_pragmas_and_session_cache_invalidation(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from novelai_api.auth import current_user, issue_session

    with database.connect() as connection:
        assert connection.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
        assert connection.execute("PRAGMA cache_size").fetchone()[0] == -16000
        assert connection.execute("PRAGMA temp_store").fetchone()[0] == 2  # MEMORY

    token_id, token = create_token(database, "alice")
    issued = issue_session(database, token)
    assert issued is not None
    session, user = issued

    assert current_user(database, session) == user

    # Repeated read hits cache without opening SQLite
    calls = 0
    original_connect = database.connect

    def counting_connect(*, write: bool = False):
        nonlocal calls
        calls += 1
        return original_connect(write=write)

    monkeypatch.setattr(database, "connect", counting_connect)
    assert current_user(database, session) == user
    assert calls == 0

    # Revoking via a separate Database instance invalidates immediately
    assert revoke_token(Database(database.path), token_id)
    assert current_user(database, session) is None
    assert calls >= 1


def test_account_preferences_roundtrip_and_sidecar_backup(
    client: TestClient,
    database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import tarfile

    assert client.get("/api/account/preferences").status_code == 401
    _token_id, token = create_token(database, "alice")
    assert login(client, token).status_code == 200

    empty = client.get("/api/account/preferences")
    assert empty.status_code == 200
    assert empty.headers["cache-control"] == "no-store"
    assert empty.json() == {
        "last_recipe_novelai": None,
        "last_recipe_comfy": None,
        "last_comfy_server_id": None,
    }
    assert not (database.path.parent / "user-preferences").exists()

    # PATCH requires Origin and merges partial updates
    assert client.patch(
        "/api/account/preferences", json={"last_recipe_novelai": "r1"}
    ).status_code == 403
    first = client.patch(
        "/api/account/preferences",
        json={"last_recipe_novelai": "__builtin_character__"},
        headers={"Origin": "https://testserver"},
    )
    assert first.status_code == 200
    assert first.json()["last_recipe_novelai"] == "__builtin_character__"

    second = client.patch(
        "/api/account/preferences",
        json={"last_comfy_server_id": "srv-1"},
        headers={"Origin": "https://testserver"},
    )
    assert second.status_code == 200
    assert second.json() == {
        "last_recipe_novelai": "__builtin_character__",
        "last_recipe_comfy": None,
        "last_comfy_server_id": "srv-1",
    }

    # Explicit null clears one field without touching others; unknown/blank rejected
    cleared = client.patch(
        "/api/account/preferences",
        json={"last_comfy_server_id": None},
        headers={"Origin": "https://testserver"},
    )
    assert cleared.status_code == 200 and cleared.json()["last_comfy_server_id"] is None
    assert client.patch(
        "/api/account/preferences",
        json={"unknown": "x"},
        headers={"Origin": "https://testserver"},
    ).status_code == 422
    assert client.patch(
        "/api/account/preferences",
        json={"last_recipe_comfy": "bad space"},
        headers={"Origin": "https://testserver"},
    ).status_code == 422

    # Included in novelai-admin backup-sidecars
    archive_path = tmp_path / "sidecars.tar.gz"
    monkeypatch.setattr(
        "sys.argv",
        [
            "novelai-admin",
            "backup-sidecars",
            str(archive_path),
            "--state-dir",
            str(database.path.parent),
        ],
    )
    admin_main()
    capsys.readouterr()
    with tarfile.open(archive_path, "r:gz") as archive:
        names = archive.getnames()
    assert any(name.startswith("user-preferences/") and name.endswith(".json") for name in names)
