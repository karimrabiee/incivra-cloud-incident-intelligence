"""Statistics must never mix results of different monitored URLs; URL edge cases."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings
from app.core.time import utcnow
from app.models import CheckResult, MonitorRevision
from app.monitoring.url_policy import URLPolicy, URLPolicyError, validate_monitor_url

NEW = {"name": "Example", "url": "https://old.example.com/", "interval_seconds": 60}


def _add_results(sessions, monitor_id: str, version: int, up: bool, n: int) -> None:
    with sessions() as s, s.begin():
        for i in range(n):
            s.add(
                CheckResult(
                    monitor_id=uuid.UUID(monitor_id),
                    config_version=version,
                    checked_at=utcnow() - timedelta(minutes=i + 1),
                    is_up=up,
                    status_code=200 if up else None,
                    response_time_ms=50 if up else None,
                    error_kind=None if up else "timeout",
                )
            )


def test_url_change_bumps_version_and_records_revision(client: TestClient, sessions) -> None:
    m = client.post("/api/monitors", json=NEW).json()
    assert m["config_version"] == 1
    changed = client.patch(f"/api/monitors/{m['id']}", json={"url": "https://new.example.com/"})
    assert changed.json()["config_version"] == 2
    renamed = client.patch(f"/api/monitors/{m['id']}", json={"name": "Renamed"})
    assert renamed.json()["config_version"] == 2  # only the target bumps it
    with sessions() as s:
        revs = s.execute(
            select(MonitorRevision.version, MonitorRevision.url)
            .where(MonitorRevision.monitor_id == uuid.UUID(m["id"]))
            .order_by(MonitorRevision.version)
        ).all()
    assert [tuple(r) for r in revs] == [
        (1, "https://old.example.com/"),
        (2, "https://new.example.com/"),
    ]


def test_stats_ignore_results_from_previous_url(client: TestClient, sessions) -> None:
    m = client.post("/api/monitors", json=NEW).json()
    _add_results(sessions, m["id"], 1, up=False, n=10)  # old URL was down
    client.patch(f"/api/monitors/{m['id']}", json={"url": "https://new.example.com/"})
    _add_results(sessions, m["id"], 2, up=True, n=4)  # new URL is healthy
    stats = client.get(f"/api/monitors/{m['id']}/stats").json()
    day = next(w for w in stats["uptime"] if w["window"] == "24h")
    assert (day["checks"], day["successful"], day["uptime_percent"]) == (4, 4, 100.0)
    overview = client.get("/api/stats/overview").json()["uptime_24h"]
    assert overview["checks"] == 4
    # The raw history stays complete and labelled.
    items = client.get(f"/api/monitors/{m['id']}/checks?limit=50").json()["items"]
    assert len(items) == 14 and {i["config_version"] for i in items} == {1, 2}


def test_no_results_under_new_version_reports_no_data(client: TestClient, sessions) -> None:
    m = client.post("/api/monitors", json=NEW).json()
    _add_results(sessions, m["id"], 1, up=True, n=3)
    client.patch(f"/api/monitors/{m['id']}", json={"url": "https://new.example.com/"})
    day = client.get(f"/api/monitors/{m['id']}/stats").json()["uptime"][0]
    assert day["uptime_percent"] is None  # "No data", never a borrowed 100 %


def test_recorded_results_carry_current_version(client: TestClient, sessions) -> None:
    from app.monitoring.checker import CheckOutcome
    from app.services.recording import record_outcome
    from app.services.scheduling import lease_due_monitors

    m = client.post("/api/monitors", json=NEW).json()
    client.patch(f"/api/monitors/{m['id']}", json={"url": "https://new.example.com/"})
    with sessions() as s:
        lease = lease_due_monitors(s, limit=5, lease_seconds=30)[0]
    outcome = CheckOutcome(utcnow(), True, 200, 10, None, None)
    with sessions() as s:
        assert record_outcome(
            s, lease.monitor_id, outcome, lease_token=lease.lease_token, threshold=2
        )
    with sessions() as s:
        assert s.scalar(select(CheckResult.config_version)) == 2


def test_retention_must_exceed_longest_window() -> None:
    base = {"database_url": "postgresql+psycopg://u:p@h/d", "_env_file": None}
    with pytest.raises(ValueError):
        Settings(retention_days=30, **base)
    assert Settings(**base).retention_days >= 31


@pytest.mark.parametrize(
    "url",
    ["http://example.com:0/", "https://example.com:0", "http://example.com:99999/"],
)
def test_port_zero_and_out_of_range_rejected(url: str) -> None:
    with pytest.raises(URLPolicyError):
        validate_monitor_url(url, URLPolicy())


def test_scheme_is_normalised_so_database_constraint_cannot_fail(client: TestClient) -> None:
    r = client.post("/api/monitors", json={**NEW, "url": "HTTPS://Example.com/Path"})
    assert r.status_code == 201
    assert r.json()["url"] == "https://Example.com/Path"
