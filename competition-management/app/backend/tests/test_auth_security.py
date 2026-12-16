"""令牌与登录安全：refresh 轮换、登出吊销、登录限流、密码强度。"""

from __future__ import annotations

from app.core.config import settings
from app.routers.auth import clear_login_failures


async def test_refresh_token_rotation_and_reuse_rejected(client, captain_headers):
    login = await client.post(
        "/api/auth/login", json={"email": "captain@test.edu", "password": "Passw0rd!"}
    )
    assert login.status_code == 200
    data = login.json()
    assert data["refresh_token"]
    old_refresh = data["refresh_token"]

    refreshed = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert refreshed.status_code == 200, refreshed.text
    new_data = refreshed.json()
    assert new_data["access_token"] != data["access_token"]
    assert new_data["refresh_token"] and new_data["refresh_token"] != old_refresh

    me = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {new_data['access_token']}"}
    )
    assert me.status_code == 200

    reused = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert reused.status_code == 401

    again = await client.post(
        "/api/auth/refresh", json={"refresh_token": new_data["refresh_token"]}
    )
    assert again.status_code == 200


async def test_logout_revokes_access_and_refresh_tokens(client):
    login = await client.post(
        "/api/auth/login", json={"email": "captain@test.edu", "password": "Passw0rd!"}
    )
    data = login.json()
    access = data["access_token"]
    refresh = data["refresh_token"]
    headers = {"Authorization": f"Bearer {access}"}

    out = await client.post(
        "/api/auth/logout", json={"refresh_token": refresh}, headers=headers
    )
    assert out.status_code == 200, out.text
    assert out.json()["revoked"] is True
    assert out.json()["access_token_revoked"] is True
    assert out.json()["refresh_tokens_revoked"] == 1

    me = await client.get("/api/auth/me", headers=headers)
    assert me.status_code == 401

    refresh_attempt = await client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert refresh_attempt.status_code == 401

    logs = await client.get(
        "/api/audit", params={"action": "LOGOUT"}, headers=await _admin_headers(client)
    )
    assert len(logs.json()) >= 1


async def _admin_headers(client):
    resp = await client.post(
        "/api/auth/login", json={"email": "admin@test.edu", "password": "Passw0rd!"}
    )
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def test_login_rate_limit_locks_then_clears(client, admin_headers, monkeypatch):
    email = "lock-test@test.edu"
    created = await client.post(
        "/api/users",
        json={
            "email": email,
            "name": "限流测试用户",
            "password": "StrongPass1!",
            "role": "TEACHER",
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    clear_login_failures(email)
    monkeypatch.setattr(settings, "login_max_failures", 3)
    monkeypatch.setattr(settings, "login_lock_minutes", 5)

    for _ in range(3):
        resp = await client.post(
            "/api/auth/login", json={"email": email, "password": "WrongPass1!"}
        )
        assert resp.status_code == 401

    locked = await client.post(
        "/api/auth/login", json={"email": email, "password": "StrongPass1!"}
    )
    assert locked.status_code == 429
    assert locked.headers.get("Retry-After")

    clear_login_failures(email)
    ok = await client.post(
        "/api/auth/login", json={"email": email, "password": "StrongPass1!"}
    )
    assert ok.status_code == 200


async def test_password_strength_policy(client, admin_headers, captain_headers):
    weak_register = await client.post(
        "/api/auth/register",
        json={
            "email": "weak@test.edu",
            "password": "passwordonly",
            "name": "弱密码",
        },
    )
    assert weak_register.status_code == 422

    weak_admin_create = await client.post(
        "/api/users",
        json={
            "email": "weak2@test.edu",
            "name": "弱密码",
            "password": "abc12345",
            "role": "TEACHER",
        },
        headers=admin_headers,
    )
    assert weak_admin_create.status_code == 422

    weak_change = await client.post(
        "/api/users/me/password",
        json={"old_password": "Passw0rd!", "new_password": "alllowercase"},
        headers=captain_headers,
    )
    assert weak_change.status_code == 422
