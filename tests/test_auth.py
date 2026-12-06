"""Auth: register, login, token validation."""

from __future__ import annotations

import jwt

from app.core.config import settings


def _register(client, email="new@example.com", password="password123"):
    return client.post("/api/v1/auth/register", json={"email": email, "password": password})


def test_register_returns_bearer_token(client):
    response = _register(client)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 12 * 3600
    assert body["access_token"]

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "new@example.com"


def test_register_normalises_email(client):
    response = _register(client, email="MiXeD@Example.COM")
    assert response.status_code == 201
    me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {response.json()['access_token']}"},
    )
    assert me.json()["email"] == "mixed@example.com"


def test_register_duplicate_email_conflict(client):
    assert _register(client).status_code == 201
    duplicate = _register(client)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "conflict"


def test_register_rejects_short_password(client):
    response = _register(client, password="short")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_register_rejects_invalid_email(client):
    response = _register(client, email="not-an-email")
    assert response.status_code == 422


def test_login_success_and_failure(client, user_a):
    ok = client.post(
        "/api/v1/auth/login",
        json={"email": user_a["email"], "password": user_a["password"]},
    )
    assert ok.status_code == 200
    assert ok.json()["access_token"]

    bad = client.post(
        "/api/v1/auth/login",
        json={"email": user_a["email"], "password": "wrong-password"},
    )
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "unauthenticated"


def test_login_unknown_email_is_401(client):
    response = client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": "password123"}
    )
    assert response.status_code == 401


def test_me_requires_token(client):
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


def test_me_rejects_garbage_token(client):
    response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401


def test_me_rejects_expired_token(client):
    token = jwt.encode(
        {"sub": "someone", "token_type": "access", "exp": 1},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_me_rejects_wrong_token_type(client, user_a):
    token = jwt.encode(
        {"sub": user_a["id"], "token_type": "refresh", "exp": 4_000_000_000},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_error_envelope_contains_request_id(client):
    response = client.get("/api/v1/auth/me")
    body = response.json()
    assert set(body["error"]) == {"code", "message", "request_id"}
    assert response.headers["x-request-id"] == body["error"]["request_id"]


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert "version" in body
