from tests.conftest import PASSWORD

API = "/api/v1"


async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}
    assert "X-Request-ID" in r.headers


async def test_request_id_is_echoed(client):
    r = await client.get("/health", headers={"X-Request-ID": "abc123"})
    assert r.headers["X-Request-ID"] == "abc123"


async def test_register_login_me(client, user_factory):
    u = await user_factory("alice")
    r = await client.get(f"{API}/users/me", headers=u.headers)
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == u.email
    assert "hashed_password" not in body


async def test_register_normalizes_email_and_rejects_duplicates(client):
    payload = {"email": "Bob@Example.com", "password": PASSWORD, "full_name": "Bob"}
    r = await client.post(f"{API}/auth/register", json=payload)
    assert r.status_code == 201
    assert r.json()["email"] == "bob@example.com"
    r = await client.post(f"{API}/auth/register", json={**payload, "email": "bob@example.com"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


async def test_register_validation_error_shape(client):
    r = await client.post(
        f"{API}/auth/register", json={"email": "nope", "password": "short", "full_name": ""}
    )
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert {tuple(d["loc"])[-1] for d in err["details"]} >= {"email", "password", "full_name"}


async def test_login_failure_is_generic(client, user_factory):
    u = await user_factory("carol")
    wrong_pw = await client.post(f"{API}/auth/login", json={"email": u.email, "password": "x"})
    no_user = await client.post(
        f"{API}/auth/login", json={"email": "ghost@example.com", "password": "x"}
    )
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()  # no account enumeration


async def test_protected_route_requires_token(client):
    r = await client.get(f"{API}/users/me")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"
    r = await client.get(f"{API}/users/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


async def test_refresh_rotates_and_old_token_is_single_use(client, user_factory):
    u = await user_factory("dave")
    r = await client.post(f"{API}/auth/refresh", json={"refresh_token": u.refresh_token})
    assert r.status_code == 200
    new = r.json()
    assert new["refresh_token"] != u.refresh_token

    # Replaying the old token fails AND revokes the whole token family (theft detection).
    r = await client.post(f"{API}/auth/refresh", json={"refresh_token": u.refresh_token})
    assert r.status_code == 401
    r = await client.post(f"{API}/auth/refresh", json={"refresh_token": new["refresh_token"]})
    assert r.status_code == 401


async def test_refresh_with_unknown_token(client):
    r = await client.post(f"{API}/auth/refresh", json={"refresh_token": "does-not-exist"})
    assert r.status_code == 401


async def test_logout_revokes_refresh_token(client, user_factory):
    u = await user_factory("erin")
    r = await client.post(
        f"{API}/auth/logout", json={"refresh_token": u.refresh_token}, headers=u.headers
    )
    assert r.status_code == 204
    r = await client.post(f"{API}/auth/refresh", json={"refresh_token": u.refresh_token})
    assert r.status_code == 401


async def test_update_profile_and_password(client, user_factory):
    u = await user_factory("frank")
    r = await client.patch(f"{API}/users/me", json={"full_name": "Frank Q"}, headers=u.headers)
    assert r.status_code == 200 and r.json()["full_name"] == "Frank Q"

    r = await client.patch(
        f"{API}/users/me", json={"new_password": "newpass123"}, headers=u.headers
    )
    assert r.status_code == 422  # current_password required

    r = await client.patch(
        f"{API}/users/me",
        json={"current_password": "wrong-one", "new_password": "newpass123"},
        headers=u.headers,
    )
    assert r.status_code == 400

    r = await client.patch(
        f"{API}/users/me",
        json={"current_password": PASSWORD, "new_password": "newpass123"},
        headers=u.headers,
    )
    assert r.status_code == 200
    # Password change revokes existing refresh tokens.
    r = await client.post(f"{API}/auth/refresh", json={"refresh_token": u.refresh_token})
    assert r.status_code == 401
    r = await client.post(f"{API}/auth/login", json={"email": u.email, "password": "newpass123"})
    assert r.status_code == 200


async def test_unknown_route_uses_error_shape(client):
    r = await client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_json_log_formatter_includes_request_id_and_extras():
    import json
    import logging

    from app.core.logging import JsonFormatter, request_id_ctx

    token = request_id_ctx.set("rid-1")
    try:
        record = logging.LogRecord("teamflow", logging.INFO, __file__, 1, "hello", None, None)
        record.path = "/x"
        out = json.loads(JsonFormatter().format(record))
    finally:
        request_id_ctx.reset(token)
    assert out["msg"] == "hello" and out["request_id"] == "rid-1" and out["path"] == "/x"
