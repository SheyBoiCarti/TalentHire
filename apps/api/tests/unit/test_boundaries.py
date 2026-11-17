from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError

from app import config
from app.errors import AppError
from app.main import create_app


@pytest.fixture
def boundary_client(monkeypatch, tmp_path):
    monkeypatch.setattr(
        config,
        "settings",
        config.Settings(
            app_env="test", documents_root=tmp_path / "documents", secrets_root=tmp_path / "secrets"
        ),
    )
    app = create_app()

    class Payload(BaseModel):
        count: int

    @app.post("/api/v1/test-boundary")
    def payload(value: Payload):
        return value

    @app.get("/api/v1/test-error")
    def error():
        raise AppError("test_error", 409, "Safe message")

    @app.get("/api/v1/test-crash")
    def crash():
        raise RuntimeError("password=secret-value")

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_errors_are_safe_and_validation_omits_raw_input(boundary_client):
    response = boundary_client.get("/api/v1/test-error")
    assert response.status_code == 409
    assert response.json() == {"error": {"code": "test_error", "message": "Safe message"}}
    response = boundary_client.post("/api/v1/test-boundary", json={"count": "secret-value"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert "body.count" in response.json()["error"]["message"]
    assert "secret-value" not in response.text
    response = boundary_client.get("/api/v1/test-crash")
    assert response.status_code == 500
    assert "secret-value" not in response.text
    assert response.json()["error"]["code"] == "internal_error"


@pytest.mark.parametrize(
    "headers",
    [
        {"host": "attacker.example"},
        {"origin": "https://attacker.example"},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-origin"},
        {"sec-fetch-mode": "cors"},
        {
            "host": "api:8000",
            "x-tv-original-host": "localhost:3000",
            "x-tv-original-sec-fetch-site": "same-origin",
        },
        {
            "host": "api:8000",
            "x-tv-original-host": "localhost:3000",
            "x-tv-original-sec-fetch-mode": "cors",
        },
        {"x-tv-original-host": "localhost:3000"},
        {"x-forwarded-host": "localhost:3000"},
        {"host": "api:8000", "x-tv-original-host": "attacker.example"},
        {
            "host": "api:8000",
            "x-tv-original-host": "localhost:3000",
            "x-tv-original-origin": "https://attacker.example",
        },
        {
            "host": "api:8000",
            "x-tv-original-host": "localhost:3000",
            "x-tv-original-sec-fetch-site": "cross-site",
        },
    ],
)
def test_host_origin_and_forwarding_are_rejected(boundary_client, headers):
    response = boundary_client.post("/api/v1/test-boundary", json={"count": 1}, headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "request_forbidden"


def test_internal_proxy_revalidates_original_browser_headers(boundary_client):
    response = boundary_client.post(
        "/api/v1/test-boundary",
        json={"count": 1},
        headers={
            "host": "api:8000",
            "x-tv-original-host": "localhost:3000",
            "x-tv-original-origin": "http://localhost:3000",
            "x-tv-original-sec-fetch-site": "same-origin",
        },
    )
    assert response.status_code == 200


def test_internal_host_only_allowed_for_health(boundary_client):
    assert (
        boundary_client.post(
            "/api/v1/test-boundary", json={"count": 1}, headers={"host": "api:8000"}
        ).status_code
        == 403
    )
    with patch("app.health.check_database", side_effect=OperationalError("secret", {}, None)):
        response = boundary_client.get("/api/v1/health", headers={"host": "api:8000"})
    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "database_unavailable", "message": "Database is not ready"}
    }


def test_body_limits_and_content_type(boundary_client):
    response = boundary_client.post(
        "/api/v1/test-boundary",
        content="x" * (1024 * 1024 + 1),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413
    response = boundary_client.post("/api/v1/test-boundary", content='{"count":1}')
    assert response.status_code == 415
    response = boundary_client.post(
        "/api/v1/test-boundary",
        content=(b"x" * 600000 for _ in range(2)),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"


def test_import_and_openapi_do_not_connect_to_database():
    with (
        patch("sqlalchemy.engine.Engine.connect", side_effect=AssertionError("network on export")),
        patch("app.config.writer_lock", side_effect=AssertionError("lock on export")),
    ):
        assert "/api/v1/health" in create_app().openapi()["paths"]


def test_writer_lock_is_held_only_during_runtime(monkeypatch, tmp_path):
    import fcntl
    import os
    from stat import S_IMODE

    current = config.Settings(
        app_env="test", documents_root=tmp_path / "documents", secrets_root=tmp_path / "secrets"
    )
    monkeypatch.setattr(config, "settings", current)
    with TestClient(create_app()):
        descriptor = os.open(current.documents_root / ".writer.lock", os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            assert S_IMODE(current.documents_root.stat().st_mode) == 0o700
            assert S_IMODE(current.secrets_root.stat().st_mode) == 0o700
        finally:
            os.close(descriptor)
    descriptor = os.open(current.documents_root / ".writer.lock", os.O_RDWR)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(descriptor)


@pytest.mark.parametrize(
    "origin",
    [
        "https://attacker.example",
        "http://localhost:3000/path",
        "http://user:password@localhost:3000",
        "*",
        "http://web:3000",
    ],
)
def test_config_rejects_origins_outside_loopback(origin):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        config.Settings(allowed_origins=origin)


def test_internal_proxy_tolerates_only_node_transport_mode(boundary_client):
    headers = {
        "host": "api:8000",
        "x-tv-original-host": "localhost:3000",
        "sec-fetch-mode": "cors",
    }
    # Native Node fetch generates this mode even for a non-browser CLI request.
    response = boundary_client.post("/api/v1/test-boundary", json={"count": 1}, headers=headers)
    assert response.status_code == 200
    headers.update(
        {
            "x-tv-original-origin": "http://localhost:3000",
            "x-tv-original-sec-fetch-site": "same-origin",
            "x-tv-original-sec-fetch-mode": "cors",
        }
    )
    assert boundary_client.post(
        "/api/v1/test-boundary", json={"count": 1}, headers=headers
    ).status_code == 200
    headers.pop("x-tv-original-origin")
    assert boundary_client.post(
        "/api/v1/test-boundary", json={"count": 1}, headers=headers
    ).status_code == 403


@pytest.mark.parametrize(
    "direct",
    [
        {"sec-fetch-mode": "navigate"},
        {"sec-fetch-mode": "same-origin"},
        {"sec-fetch-mode": ""},
        {"sec-fetch-site": "same-origin"},
        {"sec-fetch-dest": "empty"},
        {"sec-fetch-user": "?1"},
        {"origin": "http://localhost:3000"},
    ],
)
def test_internal_proxy_rejects_other_direct_browser_headers(boundary_client, direct):
    response = boundary_client.post(
        "/api/v1/test-boundary",
        json={"count": 1},
        headers={"host": "api:8000", "x-tv-original-host": "localhost:3000", **direct},
    )
    assert response.status_code == 403
