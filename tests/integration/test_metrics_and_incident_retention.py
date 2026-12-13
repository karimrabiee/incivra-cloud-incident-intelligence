from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.time import utcnow
from app.main import create_app
from app.models import Incident, Monitor, User
from worker.runner import Worker

TOKEN = "t" * 24


def _metrics_client(token: str | None) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(
        update={"metrics_token": token}
    )
    return TestClient(app)


def test_metrics_disabled_without_token() -> None:
    assert _metrics_client(None).get("/metrics").status_code == 404


def test_metrics_requires_exact_bearer_token() -> None:
    c = _metrics_client(TOKEN)
    assert c.get("/metrics").status_code == 401
    assert c.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_metrics_content_has_no_tenant_data(client: TestClient, sessions) -> None:
    created = client.post(
        "/api/monitors",
        json={
            "name": "SecretName",
            "url": "https://secret-host.example.com/",
            "interval_seconds": 60,
        },
    )
    assert created.status_code == 201, created.text
    body = _metrics_client(TOKEN).get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).text
    assert "incivra_database_up 1" in body
    assert "incivra_monitors{" in body
    assert "incivra_scheduler_lag_seconds" in body
    assert "incivra_http_requests_total" in body or "incivra_http_request_seconds_count" in body
    assert "SecretName" not in body and "secret-host" not in body and "alice" not in body


def _incident(s, monitor_id, started, resolved) -> None:
    s.add(
        Incident(
            monitor_id=monitor_id,
            started_at=started,
            resolved_at=resolved,
            resolution="recovered" if resolved else None,
            first_error_kind="timeout",
            failed_checks_count=3,
        )
    )


def _monitor(s) -> uuid.UUID:
    owner = s.scalar(select(User.id))
    m = Monitor(owner_id=owner, name="m", url="https://example.com/", interval_seconds=60)
    s.add(m)
    s.flush()
    return m.id


def test_incident_retention_only_removes_old_resolved(lab_settings, sessions) -> None:
    from tests.conftest import make_user

    make_user("carol")
    now = utcnow()
    with sessions() as s, s.begin():
        mid = _monitor(s)
        _incident(s, mid, now - timedelta(days=500), now - timedelta(days=499))  # old resolved
        _incident(s, mid, now - timedelta(days=100), now - timedelta(days=99))  # recent resolved
        _incident(s, mid, now - timedelta(days=600), None)  # old but still open: keep
    Worker(lab_settings, sessions).purge_old_results()
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Incident)) == 2


def test_incidents_keyset_pagination(client: TestClient, sessions) -> None:
    now = utcnow().replace(microsecond=0)
    with sessions() as s, s.begin():
        mid = _monitor(s)
        for i in range(5):
            _incident(s, mid, now - timedelta(hours=i + 1), now - timedelta(hours=i))
    first = client.get("/api/incidents", params={"limit": 2}).json()
    assert len(first) == 2
    cursor = first[-1]["started_at"]
    second = client.get("/api/incidents", params={"limit": 10, "before": cursor}).json()
    assert len(second) == 3
    assert {i["id"] for i in first}.isdisjoint({i["id"] for i in second})
