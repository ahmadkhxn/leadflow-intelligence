"""Security layer tests: headers, limits, rate limiting and production guards."""
import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from tests.conftest import register


def test_security_headers_on_api_and_error_responses(client):
    live = client.get("/health/live")
    assert live.headers["X-Content-Type-Options"] == "nosniff"
    assert live.headers["X-Frame-Options"] == "DENY"
    assert live.headers["Referrer-Policy"] == "no-referrer"
    assert "camera=()" in live.headers["Permissions-Policy"]
    assert live.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert live.headers["Cache-Control"] == "no-store"
    assert live.headers["X-Request-ID"]

    # Error responses keep the same headers.
    denied = client.get("/api/v1/leads")
    assert denied.status_code == 401
    assert denied.headers["X-Content-Type-Options"] == "nosniff"
    assert denied.headers["Cache-Control"] == "no-store"
    assert denied.json()["error"]["code"] == "unauthorized"

    # Development mode does not send HSTS.
    assert "Strict-Transport-Security" not in live.headers


def test_general_api_rate_limit(client):
    settings = get_settings()
    settings.api_rate_limit_per_minute = 3
    try:
        codes = [client.get("/api/v1/auth/me").status_code for _ in range(4)]
        assert codes == [401, 401, 401, 429]
        limited = client.get("/api/v1/auth/me")
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert "Retry-After" in limited.headers
        # Health checks are not rate limited.
        assert client.get("/health/live").status_code == 200
    finally:
        settings.api_rate_limit_per_minute = 600


def test_proxy_header_is_used_only_when_trusted(client):
    settings = get_settings()
    settings.api_rate_limit_per_minute = 1
    settings.trust_proxy_headers = True
    try:
        first = client.get("/api/v1/auth/me", headers={"X-Forwarded-For": "203.0.113.9"})
        second = client.get("/api/v1/auth/me", headers={"X-Forwarded-For": "203.0.113.9"})
        other = client.get("/api/v1/auth/me", headers={"X-Forwarded-For": "203.0.113.10"})
        assert first.status_code == 401
        assert second.status_code == 429
        assert other.status_code == 401
    finally:
        settings.api_rate_limit_per_minute = 600
        settings.trust_proxy_headers = False


def test_oversized_request_body_is_rejected(client):
    settings = get_settings()
    settings.max_request_bytes = 1024
    try:
        big = {"email": "big@example.com", "password": "x" * 4000}
        res = client.post("/api/v1/auth/login", json=big)
        assert res.status_code == 413
        assert res.json()["error"]["code"] == "payload_too_large"
    finally:
        settings.max_request_bytes = 1024 * 1024


def test_allowed_hosts_rejects_unknown_host():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    # Same middleware and settings the main app adds when ALLOWED_HOSTS is set.
    host_app = FastAPI()
    host_app.add_middleware(TrustedHostMiddleware, allowed_hosts=["api.leadflow.example"])

    @host_app.get("/ping")
    def ping() -> dict:
        return {"ok": True}

    with TestClient(host_app) as host_client:
        assert host_client.get("/ping").status_code == 400
        assert host_client.get("/ping", headers={"Host": "api.leadflow.example"}).status_code == 200


def _production_settings(**overrides) -> Settings:
    base = {
        "environment": "production",
        "secret_key": "K9f2Lm7Qp4Rs8Tv6Wx1Yz3Ab5Cd0Ef2Gh4Jk6Mn8Pq0",
        "cors_origins": "https://app.leadflow.example",
        "allowed_hosts": "api.leadflow.example",
        "database_url": "postgresql+psycopg2://leadflow:Str0ngPass@db:5432/leadflow",
        "debug": False,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def test_safe_production_configuration_is_accepted():
    settings = _production_settings()
    assert settings.environment == "production"
    assert settings.cors_origins_list == ["https://app.leadflow.example"]
    assert settings.allowed_hosts_list == ["api.leadflow.example"]


@pytest.mark.parametrize(
    "override",
    [
        {"cors_origins": "*"},
        {"cors_origins": "http://app.leadflow.example"},
        {"cors_origins": ""},
        {"allowed_hosts": ""},
        {"allowed_hosts": "*"},
        {"debug": True},
        {"secret_key": "a" * 40},
        {"database_url": "postgresql+psycopg2://leadflow:leadflow@db:5432/leadflow"},
    ],
)
def test_unsafe_production_configuration_is_refused(override):
    with pytest.raises(ValidationError) as exc:
        _production_settings(**override)
    assert "Unsafe production configuration" in str(exc.value)


def test_login_unknown_email_returns_same_error_as_wrong_password(client):
    auth = register(client)
    unknown = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "WrongPass123!"})
    wrong = client.post("/api/v1/auth/login", json={"email": auth["email"], "password": "WrongPass123!"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]
