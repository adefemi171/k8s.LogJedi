"""Tests for auth middleware (S2/S14) and body size limit (S12)."""

import pytest
from fastapi.testclient import TestClient

import config
import main
import services.analyzer as analyzer

AUTH_VALUE = "Bearer test-secret-token"


@pytest.fixture
def auth_client(monkeypatch):
    """Client against an app created with auth enforced."""
    monkeypatch.setattr(config, "LLM_SERVICE_AUTH_HEADER", AUTH_VALUE)
    return TestClient(main.create_app())


@pytest.fixture
def open_client(monkeypatch):
    """Client against the default open app."""
    monkeypatch.setattr(config, "LLM_SERVICE_AUTH_HEADER", "")
    return TestClient(main.app)


def test_auth_missing_header_401(auth_client):
    r = auth_client.get("/analyses")
    assert r.status_code == 401
    assert r.json() == {"detail": "unauthorized"}


def test_auth_wrong_header_401(auth_client):
    r = auth_client.get("/analyses", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    assert r.json() == {"detail": "unauthorized"}


def test_auth_correct_header_200(auth_client):
    r = auth_client.get("/analyses", headers={"Authorization": AUTH_VALUE})
    assert r.status_code == 200


def test_auth_health_and_ready_exempt(auth_client):
    assert auth_client.get("/health").status_code == 200
    assert auth_client.get("/ready").status_code == 200


def test_auth_protects_analyze_and_docs(auth_client):
    r = auth_client.post("/analyze", json={"resource_kind": "Pod"})
    assert r.status_code == 401
    assert auth_client.get("/openapi.json").status_code == 401
    assert auth_client.get("/docs").status_code == 401


def test_auth_docs_disabled_when_auth_set(auth_client):
    """Interactive docs are removed entirely when auth is configured (S14)."""
    r = auth_client.get("/docs", headers={"Authorization": AUTH_VALUE})
    assert r.status_code == 404
    r = auth_client.get("/redoc", headers={"Authorization": AUTH_VALUE})
    assert r.status_code == 404


def test_docs_enabled_when_auth_unset(open_client):
    assert open_client.get("/docs").status_code == 200


def test_no_auth_required_when_unset(open_client):
    assert open_client.get("/analyses").status_code == 200


def test_body_size_limit_413(open_client, monkeypatch):
    monkeypatch.setattr(config, "MAX_REQUEST_BODY_BYTES", 100)
    body = {"resource_kind": "Pod", "recent_logs": ["x" * 500]}
    r = open_client.post("/analyze", json=body)
    assert r.status_code == 413


def test_body_within_limit_ok(open_client, monkeypatch):
    monkeypatch.setattr(config, "MAX_REQUEST_BODY_BYTES", 5_000_000)
    monkeypatch.setattr(analyzer, "LLM_PROVIDER", "mock")
    r = open_client.post("/analyze", json={"resource_kind": "Pod", "resource_name": "p"})
    assert r.status_code == 200


def test_cors_headers_when_origins_configured(monkeypatch):
    monkeypatch.setattr(config, "LLM_SERVICE_AUTH_HEADER", "")
    monkeypatch.setattr(config, "CORS_ALLOW_ORIGINS", ["http://localhost:5173"])
    client = TestClient(main.create_app())
    r = client.options(
        "/analyses",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"
