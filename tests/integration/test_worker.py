"""Worker behaviour: end-to-end monitoring, multiple replicas, shutdown, retention."""

import os
import signal
import subprocess
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.core.time import utcnow
from app.models import CheckResult, Incident, Monitor, WorkerHeartbeat
from worker.runner import Worker

ROOT = Path(__file__).resolve().parents[2]


def _add(sessions, url: str, interval: int = 10) -> uuid.UUID:
    with sessions() as s, s.begin():
        m = Monitor(
            name=url,
            url=url,
            interval_seconds=interval,
            enabled=True,
            status="PENDING",
            consecutive_failures=0,
            next_check_at=utcnow(),
        )
        s.add(m)
        s.flush()
        return m.id


def _drain(worker: Worker, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while worker.in_flight and time.monotonic() < deadline:
        time.sleep(0.05)


def _make_due(sessions) -> None:
    with sessions() as s, s.begin():
        s.execute(text("UPDATE monitors SET next_check_at = now()"))


def test_end_to_end_outage_and_recovery(target, lab_settings, sessions) -> None:
    target.state.toggle_status = 200
    mid = _add(sessions, target.url("/toggle"))
    worker = Worker(lab_settings, sessions)
    try:
        worker.tick()
        _drain(worker)
        with sessions() as s:
            assert s.get(Monitor, mid).status == "UP"

        target.state.toggle_status = 503
        for expected in ["FAILING", "DOWN", "DOWN"]:
            _make_due(sessions)
            worker.tick()
            _drain(worker)
            with sessions() as s:
                assert s.get(Monitor, mid).status == expected

        target.state.toggle_status = 200
        _make_due(sessions)
        worker.tick()
        _drain(worker)
        with sessions() as s:
            assert s.get(Monitor, mid).status == "UP"
            incidents = s.scalars(select(Incident)).all()
            assert len(incidents) == 1
            assert incidents[0].resolution == "recovered"
            assert incidents[0].failed_checks_count == 3
            assert s.scalar(select(func.count()).select_from(CheckResult)) == 5
            assert s.scalar(select(func.count()).select_from(WorkerHeartbeat)) == 1
    finally:
        worker.stop_event.set()
        worker.shutdown()


def test_two_workers_never_check_twice_in_one_cycle(target, lab_settings, sessions) -> None:
    ids = [_add(sessions, target.url(f"/ok?n={i}"), interval=3600) for i in range(20)]
    a = Worker(lab_settings, sessions)
    b = Worker(lab_settings, sessions)
    try:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda w: w.tick(), [a, b, a, b]))
        _drain(a)
        _drain(b)
        with sessions() as s:
            per_monitor = dict(
                s.execute(
                    select(CheckResult.monitor_id, func.count()).group_by(CheckResult.monitor_id)
                ).all()
            )
        assert set(per_monitor) == set(ids)
        assert set(per_monitor.values()) == {1}
    finally:
        for w in (a, b):
            w.stop_event.set()
            w.shutdown()


def test_worker_survives_database_errors(lab_settings, sessions, monkeypatch) -> None:
    worker = Worker(lab_settings.model_copy(update={"worker_poll_seconds": 0.01}), sessions)
    calls = {"n": 0}

    def failing_tick() -> int:
        calls["n"] += 1
        if calls["n"] >= 3:
            worker.stop_event.set()
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(worker, "tick", failing_tick)
    worker.run()  # must return normally instead of crashing
    assert calls["n"] == 3


def test_check_crash_does_not_kill_worker(lab_settings, sessions, target) -> None:
    def broken_check(*_a, **_k):
        raise RuntimeError("unexpected")

    _add(sessions, target.url("/ok"))
    worker = Worker(lab_settings, sessions, check_fn=broken_check)
    worker.tick()
    _drain(worker)
    assert not worker.in_flight
    worker.stop_event.set()
    worker.shutdown()


def test_retention_deletes_only_old_rows(lab_settings, sessions) -> None:
    mid = _add(sessions, "https://example.com")
    now = utcnow()
    with sessions() as s, s.begin():
        for days in [1, 29, 36, 45, 90]:
            s.add(
                CheckResult(
                    monitor_id=mid,
                    checked_at=now - timedelta(days=days),
                    is_up=True,
                    status_code=200,
                    response_time_ms=5,
                )
            )
    worker = Worker(lab_settings.model_copy(update={"retention_batch_size": 100}), sessions)
    assert worker.purge_old_results() == 3
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(CheckResult)) == 2


@pytest.mark.slow
def test_sigterm_graceful_shutdown(target, sessions) -> None:
    """Run the real entry point, send SIGTERM mid-check, expect a clean, fast exit."""
    _add(sessions, target.url("/slow"))
    env = {
        **os.environ,
        "INCIVRA_ALLOW_PRIVATE_TARGETS": "true",
        "INCIVRA_ALLOWED_PORTS": f"80,443,{target.port}",
        "INCIVRA_WORKER_POLL_SECONDS": "0.2",
        "INCIVRA_LOG_LEVEL": "INFO",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "worker"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    time.sleep(1.5)  # leased and waiting on /slow
    started = time.monotonic()
    proc.send_signal(signal.SIGTERM)
    output, _ = proc.communicate(timeout=25)
    elapsed = time.monotonic() - started
    assert proc.returncode == 0, output
    assert "signal received signal=SIGTERM" in output
    assert "worker stopped" in output
    assert elapsed < 21
    with sessions() as s:  # the in-flight check finished (timeout) and its lease is gone
        assert (
            s.scalar(
                select(func.count())
                .select_from(Monitor)
                .where(Monitor.lease_expires_at.is_not(None))
            )
            == 0
        )


# --- worker telemetry ---------------------------------------------------------------------


def _metric_values(capsys) -> dict:
    import json

    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert lines, "no metric line was printed"
    return json.loads(lines[-1])


def test_worker_publishes_metrics_when_a_deployment_name_is_set(
    lab_settings, sessions, capsys
) -> None:
    settings = lab_settings.model_copy(
        update={"metrics_deployment": "incivra-test", "worker_health_port": 0}
    )
    worker = Worker(settings, sessions)
    worker.publish_metrics_if_due()
    doc = _metric_values(capsys)
    assert doc["Deployment"] == "incivra-test"
    assert doc["LoopAlive"] == 1
    assert doc["DatabaseUp"] == 1
    assert doc["SchedulerLagSeconds"] == 0
    assert doc["SecondsSinceLastCheck"] == 0  # no frequent monitor exists: silence is fine
    worker.pool.shutdown(wait=False)


def test_no_metrics_are_printed_without_a_deployment_name(lab_settings, sessions, capsys) -> None:
    worker = Worker(lab_settings.model_copy(update={"worker_health_port": 0}), sessions)
    worker.publish_metrics_if_due()
    assert capsys.readouterr().out == ""
    worker.pool.shutdown(wait=False)


def test_metrics_report_database_down_instead_of_staying_silent(
    lab_settings, sessions, capsys, monkeypatch
) -> None:
    from sqlalchemy.exc import OperationalError

    settings = lab_settings.model_copy(update={"metrics_deployment": "incivra-test"})
    worker = Worker(settings, sessions)

    def broken(*_a, **_k):
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr("worker.runner.scheduler_lag_seconds", broken)
    worker.publish_metrics_if_due()
    doc = _metric_values(capsys)
    assert doc["LoopAlive"] == 1 and doc["DatabaseUp"] == 0
    assert "SchedulerLagSeconds" not in doc
    worker.pool.shutdown(wait=False)


def test_silence_is_detected_when_frequent_monitors_stop_being_checked(
    lab_settings, sessions, capsys
) -> None:
    with sessions() as s, s.begin():
        s.add(
            Monitor(
                name="quiet",
                url="http://127.0.0.1/",
                interval_seconds=60,
                last_checked_at=utcnow() - timedelta(minutes=30),
                next_check_at=utcnow() + timedelta(hours=1),
            )
        )
    worker = Worker(
        lab_settings.model_copy(
            update={"metrics_deployment": "incivra-test", "worker_health_port": 0}
        ),
        sessions,
    )
    worker.publish_metrics_if_due()
    doc = _metric_values(capsys)
    assert 1700 < doc["SecondsSinceLastCheck"] < 1900
    worker.pool.shutdown(wait=False)


def test_check_crashes_are_counted(lab_settings, sessions, target, capsys) -> None:
    def broken_check(*_a, **_k):
        raise RuntimeError("boom")

    settings = lab_settings.model_copy(
        update={"metrics_deployment": "incivra-test", "worker_health_port": 0}
    )
    worker = Worker(settings, sessions, check_fn=broken_check)
    _add(sessions, target.url("/toggle"))
    worker.tick()
    _drain(worker)
    worker.publish_metrics_if_due()
    doc = _metric_values(capsys)
    assert doc["CheckCrashes"] == 1
    assert doc["ChecksRecorded"] == 0
    worker.stop_event.set()
    worker.shutdown()
