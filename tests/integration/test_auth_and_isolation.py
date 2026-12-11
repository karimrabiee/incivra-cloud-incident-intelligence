"""Authentication, sessions, throttling and cross-user isolation (IDOR) tests."""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core.time import utcnow
from app.models import CheckResult, Incident, Monitor, User, UserSession
from tests.conftest import PASSWORD, make_user

NEW = {"name": "Example", "url": "https://example.com/health", "interval_seconds": 60}

PROTECTED = [
    ("GET", "/api/monitors"),
    ("POST", "/api/monitors"),
    ("GET", f"/api/monitors/{uuid.uuid4()}"),
    ("PATCH", f"/api/monitors/{uuid.uuid4()}"),
    ("DELETE", f"/api/monitors/{uuid.uuid4()}"),
    ("GET", f"/api/monitors/{uuid.uuid4()}/checks"),
    ("GET", f"/api/monitors/{uuid.uuid4()}/stats"),
    ("GET", "/api/incidents"),
    ("GET", "/api/stats/overview"),
    ("GET", "/api/auth/me"),
    ("GET", "/ui/overview"),
    ("GET", f"/ui/monitors/{uuid.uuid4()}"),
]


def test_every_protected_endpoint_refuses_anonymous(anon_client: TestClient) -> None:
    for method, path in PROTECTED:
        response = anon_client.request(method, path, json={} if method != "GET" else None)
        assert response.status_code == 401, (method, path, response.status_code)


def test_html_pages_redirect_to_login(anon_client: TestClient) -> None:
    for path in ("/", f"/monitors/{uuid.uuid4()}"):
        response = anon_client.get(path, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/login"
    assert anon_client.get("/login").status_code == 200


def test_health_stays_public(anon_client: TestClient) -> None:
    assert anon_client.get("/health").status_code == 200
    assert anon_client.get("/health/ready").status_code == 200


def test_openapi_docs_disabled_by_default(anon_client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert anon_client.get(path).status_code == 404


def test_login_sets_hardened_cookie(anon_client: TestClient) -> None:
    make_user("carol")
    response = anon_client.post("/api/auth/login", json={"username": "Carol", "password": PASSWORD})
    assert response.status_code == 200 and response.json() == {"username": "carol"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert anon_client.get("/api/auth/me").json() == {"username": "carol"}


def test_cookie_is_secure_by_default(monkeypatch) -> None:
    from app.core.config import Settings

    monkeypatch.delenv("INCIVRA_SESSION_COOKIE_SECURE")

    assert Settings(
        database_url="postgresql+psycopg://u:p@h/d", _env_file=None
    ).session_cookie_secure


def test_invalid_credentials_are_indistinguishable(anon_client: TestClient) -> None:
    make_user("dave")
    wrong_pw = anon_client.post("/api/auth/login", json={"username": "dave", "password": "x" * 14})
    no_user = anon_client.post("/api/auth/login", json={"username": "nobody", "password": "x" * 14})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()
    assert "set-cookie" not in wrong_pw.headers


def test_logout_revokes_session_server_side(client: TestClient) -> None:
    stolen = client.cookies.get("ivr_session")
    assert client.post("/api/auth/logout", json={}).status_code == 204
    assert client.get("/api/monitors").status_code == 401
    replay = TestClient(client.app)
    replay.cookies.set("ivr_session", stolen)
    assert replay.get("/api/monitors").status_code == 401


def test_session_token_is_stored_hashed(client: TestClient, sessions) -> None:
    token = client.cookies.get("ivr_session")
    with sessions() as s:
        hashes = s.scalars(select(UserSession.token_hash)).all()
    assert hashes and token not in hashes and all(len(h) == 64 for h in hashes)


def test_expired_and_idle_sessions_are_rejected(client: TestClient, sessions) -> None:
    with sessions() as s, s.begin():
        s.execute(update(UserSession).values(expires_at=utcnow() - timedelta(seconds=1)))
    assert client.get("/api/monitors").status_code == 401
    # A fresh login works again; then make it idle for longer than the idle limit.
    client.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
    assert client.get("/api/monitors").status_code == 200
    with sessions() as s, s.begin():
        s.execute(update(UserSession).values(last_seen_at=utcnow() - timedelta(days=2)))
    assert client.get("/api/monitors").status_code == 401


def test_deactivated_user_loses_access(client: TestClient, sessions) -> None:
    with sessions() as s, s.begin():
        s.execute(update(User).values(is_active=False))
    assert client.get("/api/monitors").status_code == 401


def test_login_lockout_after_repeated_failures(anon_client: TestClient, settings) -> None:
    make_user("erin")
    for _ in range(settings.login_max_failures):
        r = anon_client.post("/api/auth/login", json={"username": "erin", "password": "bad" * 5})
        assert r.status_code == 401
    # Even the correct password is refused while locked.
    r = anon_client.post("/api/auth/login", json={"username": "erin", "password": PASSWORD})
    assert r.status_code == 429


def test_lockout_applies_to_unknown_usernames_too(anon_client: TestClient, settings) -> None:
    for _ in range(settings.login_max_failures):
        anon_client.post("/api/auth/login", json={"username": "ghost", "password": "bad" * 5})
    r = anon_client.post("/api/auth/login", json={"username": "ghost", "password": "bad" * 5})
    assert r.status_code == 429


def test_registration_disabled_by_default(anon_client: TestClient) -> None:
    r = anon_client.post("/api/auth/register", json={"username": "newbie", "password": PASSWORD})
    assert r.status_code == 403


def test_registration_when_enabled_enforces_password_policy(monkeypatch) -> None:
    from app.core.config import get_settings
    from app.main import create_app

    monkeypatch.setattr(get_settings(), "registration_enabled", True)
    with TestClient(create_app()) as c:
        short = c.post("/api/auth/register", json={"username": "newbie", "password": "short"})
        assert short.status_code == 422
        ok = c.post("/api/auth/register", json={"username": "newbie", "password": PASSWORD})
        assert ok.status_code == 201 and c.get("/api/auth/me").status_code == 200
        dup = c.post("/api/auth/register", json={"username": "NEWBIE", "password": PASSWORD})
        assert dup.status_code == 422


def test_password_is_hashed_with_argon2id(client: TestClient, sessions) -> None:
    with sessions() as s:
        stored = s.scalar(select(User.password_hash).where(User.username == "alice"))
    assert stored.startswith("$argon2id$") and PASSWORD not in stored


def test_login_csrf_and_content_type_protection(anon_client: TestClient) -> None:
    make_user("frank")
    body = {"username": "frank", "password": PASSWORD}
    cross = anon_client.post(
        "/api/auth/login", json=body, headers={"Origin": "https://evil.example"}
    )
    assert cross.status_code == 403
    form = anon_client.post("/api/auth/login", data=body)
    assert form.status_code == 415


# --- cross-user isolation ----------------------------------------------------------
def _create(c: TestClient, **kw) -> dict:
    r = c.post("/api/monitors", json={**NEW, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_users_cannot_see_each_others_monitors(
    client: TestClient, other_client: TestClient
) -> None:
    mine = _create(client, name="alice-only")
    assert other_client.get("/api/monitors").json() == []
    assert client.get("/api/monitors").json()[0]["id"] == mine["id"]


def test_direct_object_reference_is_404_for_every_operation(
    client: TestClient, other_client: TestClient
) -> None:
    mine = _create(client)
    mid = mine["id"]
    assert other_client.get(f"/api/monitors/{mid}").status_code == 404
    assert other_client.patch(f"/api/monitors/{mid}", json={"name": "pwned"}).status_code == 404
    assert other_client.patch(f"/api/monitors/{mid}", json={"enabled": False}).status_code == 404
    assert other_client.get(f"/api/monitors/{mid}/checks").status_code == 404
    assert other_client.get(f"/api/monitors/{mid}/stats").status_code == 404
    assert other_client.delete(f"/api/monitors/{mid}").status_code == 404
    assert other_client.get(f"/monitors/{mid}").status_code == 404
    assert other_client.get(f"/ui/monitors/{mid}").status_code == 404
    # Nothing changed for the owner.
    untouched = client.get(f"/api/monitors/{mid}").json()
    assert untouched["name"] == "Example" and untouched["enabled"] is True


def test_incidents_and_overview_are_scoped(
    client: TestClient, other_client: TestClient, sessions
) -> None:
    mine = _create(client)
    with sessions() as s, s.begin():
        s.add(
            Incident(
                monitor_id=uuid.UUID(mine["id"]),
                started_at=utcnow() - timedelta(minutes=3),
                first_error_kind="timeout",
                failed_checks_count=2,
            )
        )
    assert len(client.get("/api/incidents").json()) == 1
    assert other_client.get("/api/incidents").json() == []
    assert other_client.get(f"/api/incidents?monitor_id={mine['id']}").json() == []
    assert client.get("/api/stats/overview").json()["open_incidents"] == 1
    theirs = other_client.get("/api/stats/overview").json()
    assert theirs["open_incidents"] == 0 and theirs["total_monitors"] == 0


def test_legacy_unowned_monitors_are_invisible(client: TestClient, sessions) -> None:
    with sessions() as s, s.begin():
        s.add(
            Monitor(
                name="legacy",
                url="https://legacy.example.com",
                interval_seconds=60,
                status="PENDING",
                next_check_at=utcnow(),
            )
        )
    assert client.get("/api/monitors").json() == []


def test_per_user_monitor_quota(client: TestClient, other_client: TestClient, monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_monitors_per_user", 2)
    _create(client, name="a")
    _create(client, name="b")
    assert client.post("/api/monitors", json={**NEW, "name": "c"}).status_code == 409
    assert other_client.post("/api/monitors", json={**NEW, "name": "x"}).status_code == 201


def test_deleting_monitor_removes_its_data(client: TestClient, sessions) -> None:
    mine = _create(client)
    assert client.delete(f"/api/monitors/{mine['id']}").status_code == 204
    with sessions() as s:
        assert s.scalar(select(CheckResult.id).limit(1)) is None


def test_request_body_size_limit(client: TestClient) -> None:
    huge = {**NEW, "name": "a" * 40_000}
    assert client.post("/api/monitors", json=huge).status_code == 413


def test_csrf_still_blocks_cross_origin_writes_when_signed_in(client: TestClient) -> None:
    r = client.post("/api/monitors", json=NEW, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
