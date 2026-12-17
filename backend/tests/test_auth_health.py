"""Health, auth, refresh rotation, validation envelope, rate limiting."""
from tests.conftest import register, unique_email


def test_health_live_and_ready(client):
    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"] == "up"


def test_register_login_me_and_errors(client):
    email = unique_email("alice")
    reg = register(client, email=email)
    assert reg["user"]["email"] == email

    # Duplicate email
    dup = client.post("/api/v1/auth/register", json={"email": email, "password": "StrongPass123!"})
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "email_taken"

    # Wrong password
    bad = client.post("/api/v1/auth/login", json={"email": email, "password": "WrongPass123!"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "invalid_credentials"

    # Login works and is case-insensitive on email
    ok = client.post("/api/v1/auth/login", json={"email": email.upper(), "password": "StrongPass123!"})
    assert ok.status_code == 200
    token = ok.json()["tokens"]["access_token"]

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["sender_company"] == "TestCo"

    # Missing / bad token
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401

    # Profile update
    upd = client.patch("/api/v1/auth/me", headers=reg["headers"], json={"sender_title": "Head of Growth"})
    assert upd.status_code == 200
    assert upd.json()["sender_title"] == "Head of Growth"


def test_validation_error_envelope(client):
    res = client.post("/api/v1/auth/register", json={"email": "not-an-email", "password": "short"})
    assert res.status_code == 422
    body = res.json()
    assert body["error"]["code"] == "validation_error"
    assert isinstance(body["error"]["details"], list)
    assert "request_id" in body


def test_refresh_rotation_and_logout(client):
    session = register(client)
    first_refresh = session["refresh_token"]

    rotated = client.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
    assert rotated.status_code == 200
    new_refresh = rotated.json()["tokens"]["refresh_token"]
    assert new_refresh != first_refresh

    # Old refresh token is revoked after rotation
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "invalid_refresh_token"

    # Logout revokes the new token
    out = client.post("/api/v1/auth/logout", json={"refresh_token": new_refresh})
    assert out.status_code == 204
    after = client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh})
    assert after.status_code == 401


def test_auth_rate_limit(client):
    from app.core.config import get_settings

    settings = get_settings()
    settings.auth_rate_limit_per_minute = 3
    try:
        email = unique_email("rl")
        register(client, email=email)
        codes = []
        # register consumed 1 of 3 in this window; use login key which is separate per email
        for _ in range(5):
            r = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPass123!"})
            codes.append(r.status_code)
        assert 429 in codes
        limited = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPass123!"})
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert "Retry-After" in limited.headers
    finally:
        settings.auth_rate_limit_per_minute = 1000
