"""Browser-facing protections of the unauthenticated dashboard."""

from fastapi.testclient import TestClient

BODY = {"name": "x", "url": "https://example.com"}


def test_security_headers(client: TestClient) -> None:
    headers = client.get("/health").headers
    csp = headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "unsafe-inline" not in csp
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"


def test_api_responses_not_cached(client: TestClient) -> None:
    assert client.get("/api/monitors").headers["cache-control"] == "no-store"


def test_cross_origin_write_refused(client: TestClient) -> None:
    response = client.post("/api/monitors", json=BODY, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_cross_site_fetch_metadata_refused(client: TestClient) -> None:
    response = client.delete(
        "/api/monitors/00000000-0000-0000-0000-000000000000",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert response.status_code == 403


def test_null_origin_refused(client: TestClient) -> None:
    response = client.post("/api/monitors", json=BODY, headers={"Origin": "null"})
    assert response.status_code == 403


def test_html_form_content_type_refused(client: TestClient) -> None:
    response = client.post(
        "/api/monitors",
        content="name=x&url=https://example.com",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 415


def test_same_origin_write_allowed(client: TestClient) -> None:
    response = client.post("/api/monitors", json=BODY, headers={"Origin": "http://testserver"})
    assert response.status_code == 201


def test_unknown_host_header_refused(client: TestClient) -> None:
    """Protects against DNS rebinding of the dashboard itself.

    Only the constant liveness probe /health is exempt (load balancers probe by IP); every
    route that returns data must refuse an unknown Host, even for a signed-in client.
    """
    evil = {"Host": "attacker.example"}
    for path in ("/", "/login", "/api/monitors", "/api/incidents", "/health/ready", "/metrics"):
        assert client.get(path, headers=evil).status_code == 400, path


def test_internal_errors_are_generic(client: TestClient, monkeypatch) -> None:
    from app.services import monitors

    def boom(*_args, **_kwargs):
        raise RuntimeError("secret internal detail: password=hunter2")

    monkeypatch.setattr(monitors, "list_monitors", boom)
    safe_client = TestClient(client.app, raise_server_exceptions=False)
    safe_client.cookies.update(client.cookies)
    response = safe_client.get("/api/monitors")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "hunter2" not in response.text
    # The 500 handler runs outside the middleware stack; headers must still be there.
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-frame-options"] == "DENY"


def test_html_is_escaped(client: TestClient) -> None:
    created = client.post(
        "/api/monitors", json={"name": "<script>alert(1)</script>", "url": "https://example.com"}
    ).json()
    page = client.get(f"/monitors/{created['id']}").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
