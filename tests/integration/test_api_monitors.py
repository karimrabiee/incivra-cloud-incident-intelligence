import uuid

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.time import utcnow
from app.models import CheckResult, Incident, Monitor

NEW = {"name": "Example", "url": "https://example.com/health", "interval_seconds": 60}


def _create(client: TestClient, **overrides: object) -> dict:
    response = client.post("/api/monitors", json={**NEW, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def test_create_and_get(client: TestClient) -> None:
    created = _create(client)
    assert created["status"] == "PENDING"
    assert created["enabled"] is True
    assert created["last_checked_at"] is None
    uuid.UUID(created["id"])
    fetched = client.get(f"/api/monitors/{created['id']}").json()
    assert fetched == created


def test_create_defaults_interval_to_60(client: TestClient) -> None:
    body = {"name": "Default", "url": "https://example.com"}
    assert client.post("/api/monitors", json=body).json()["interval_seconds"] == 60


def test_create_disabled_is_paused(client: TestClient) -> None:
    assert _create(client, enabled=False)["status"] == "PAUSED"


def test_list_sorted_by_name(client: TestClient) -> None:
    _create(client, name="zeta")
    _create(client, name="alpha")
    names = [m["name"] for m in client.get("/api/monitors").json()]
    assert names == ["alpha", "zeta"]


def test_name_is_trimmed_and_collapsed(client: TestClient) -> None:
    assert _create(client, name="  My   API  ")["name"] == "My API"


def test_validation_errors(client: TestClient) -> None:
    cases = [
        ({"url": "ftp://example.com"}, "url"),
        ({"url": "http://127.0.0.1"}, "url"),
        ({"url": "http://169.254.169.254/"}, "url"),
        ({"interval_seconds": 5}, "interval_seconds"),
        ({"interval_seconds": 999_999}, "interval_seconds"),
        ({"name": "   "}, "name"),
        ({"name": "x" * 101}, "name"),
    ]
    for override, field in cases:
        response = client.post("/api/monitors", json={**NEW, **override})
        assert response.status_code == 422, override
        assert field in response.text


def test_unknown_fields_rejected(client: TestClient) -> None:
    response = client.post("/api/monitors", json={**NEW, "status": "UP"})
    assert response.status_code == 422


def test_missing_record_is_404(client: TestClient) -> None:
    missing = uuid.uuid4()
    assert client.get(f"/api/monitors/{missing}").status_code == 404
    assert client.patch(f"/api/monitors/{missing}", json={"name": "x"}).status_code == 404
    assert client.delete(f"/api/monitors/{missing}").status_code == 404
    assert client.get(f"/api/monitors/{missing}/checks").status_code == 404
    assert client.get("/api/monitors/not-a-uuid").status_code == 422


def test_update_name_and_interval(client: TestClient) -> None:
    created = _create(client)
    updated = client.patch(
        f"/api/monitors/{created['id']}", json={"name": "Renamed", "interval_seconds": 120}
    ).json()
    assert (updated["name"], updated["interval_seconds"]) == ("Renamed", 120)
    assert updated["url"] == created["url"]


def test_update_rejects_null_and_bad_url(client: TestClient) -> None:
    created = _create(client)
    assert client.patch(f"/api/monitors/{created['id']}", json={"name": None}).status_code == 422
    bad = client.patch(f"/api/monitors/{created['id']}", json={"url": "http://localhost"})
    assert bad.status_code == 422


def _seed_outage(sessions, monitor_id: str) -> None:
    with sessions() as s, s.begin():
        m = s.get(Monitor, uuid.UUID(monitor_id))
        m.status, m.consecutive_failures = "DOWN", 2
        s.add(
            CheckResult(
                monitor_id=m.id,
                checked_at=utcnow(),
                is_up=False,
                error_kind="connect",
                error_detail="refused",
            )
        )
        s.add(
            Incident(
                monitor_id=m.id,
                started_at=utcnow(),
                first_error_kind="connect",
                failed_checks_count=2,
            )
        )


def test_disable_and_enable(client: TestClient, sessions) -> None:
    created = _create(client)
    _seed_outage(sessions, created["id"])
    paused = client.patch(f"/api/monitors/{created['id']}", json={"enabled": False}).json()
    assert (paused["enabled"], paused["status"]) == (False, "PAUSED")
    incidents = client.get("/api/incidents").json()
    assert incidents[0]["resolution"] == "paused" and incidents[0]["resolved_at"]

    resumed = client.patch(f"/api/monitors/{created['id']}", json={"enabled": True}).json()
    assert (resumed["enabled"], resumed["status"], resumed["consecutive_failures"]) == (
        True,
        "PENDING",
        0,
    )


def test_url_change_resolves_incident_and_resets(client: TestClient, sessions) -> None:
    created = _create(client)
    _seed_outage(sessions, created["id"])
    updated = client.patch(
        f"/api/monitors/{created['id']}", json={"url": "https://example.org/"}
    ).json()
    assert updated["status"] == "PENDING"
    assert client.get("/api/incidents?state=open").json() == []
    assert client.get("/api/incidents").json()[0]["resolution"] == "url_changed"


def test_delete_cascades(client: TestClient, sessions) -> None:
    created = _create(client)
    _seed_outage(sessions, created["id"])
    assert client.delete(f"/api/monitors/{created['id']}").status_code == 204
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(CheckResult)) == 0
        assert s.scalar(select(func.count()).select_from(Incident)) == 0


def test_monitor_limit(client: TestClient, settings, monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_monitors", 2)
    _create(client)
    _create(client)
    assert client.post("/api/monitors", json=NEW).status_code == 409


def test_checks_pagination(client: TestClient, sessions) -> None:
    from datetime import timedelta

    created = _create(client)
    base = utcnow()
    with sessions() as s, s.begin():
        for i in range(5):
            s.add(
                CheckResult(
                    monitor_id=uuid.UUID(created["id"]),
                    checked_at=base - timedelta(minutes=i),
                    is_up=True,
                    status_code=200,
                    response_time_ms=10 + i,
                )
            )
    page1 = client.get(f"/api/monitors/{created['id']}/checks?limit=2").json()
    assert [c["response_time_ms"] for c in page1["items"]] == [10, 11]
    page2 = client.get(
        f"/api/monitors/{created['id']}/checks",
        params={"limit": 2, "before": page1["next_before"]},
    ).json()
    assert [c["response_time_ms"] for c in page2["items"]] == [12, 13]
    assert client.get(f"/api/monitors/{created['id']}/checks?limit=500").status_code == 422


def test_stats_with_and_without_data(client: TestClient, sessions) -> None:
    created = _create(client)
    empty = client.get(f"/api/monitors/{created['id']}/stats").json()
    assert all(w["uptime_percent"] is None for w in empty["uptime"])
    with sessions() as s, s.begin():
        mid = uuid.UUID(created["id"])
        for ok in [True, True, True, False]:
            s.add(
                CheckResult(
                    monitor_id=mid,
                    checked_at=utcnow(),
                    is_up=ok,
                    status_code=200 if ok else None,
                    response_time_ms=100 if ok else None,
                    error_kind=None if ok else "timeout",
                )
            )
    stats = client.get(f"/api/monitors/{created['id']}/stats").json()
    day = next(w for w in stats["uptime"] if w["window"] == "24h")
    assert (day["checks"], day["successful"], day["uptime_percent"]) == (4, 3, 75.0)
    assert stats["response_24h"][0]["median_ms"] == 100.0

    overview = client.get("/api/stats/overview").json()
    assert overview["total_monitors"] == 1
    assert overview["uptime_24h"]["uptime_percent"] == 75.0
    assert overview["worker_online"] is False
