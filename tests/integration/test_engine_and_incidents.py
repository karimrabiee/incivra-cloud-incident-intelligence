"""The monitoring engine against a controlled local HTTP server (no public internet)."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.time import utcnow
from app.models import CheckResult, ErrorKind, Incident, Monitor, User
from app.monitoring.checker import CheckOutcome, run_check
from app.services.monitors import url_policy
from app.services.recording import record_outcome
from app.services.scheduling import lease_due_monitors


def _check(url: str, lab_settings, timeout: float = 5.0) -> CheckOutcome:
    return run_check(url, policy=url_policy(lab_settings), timeout_seconds=timeout)


def test_http_200_is_up(target, lab_settings) -> None:
    out = _check(target.url("/ok"), lab_settings)
    assert (out.is_up, out.status_code, out.error_kind) == (True, 200, None)
    assert out.response_time_ms is not None and out.response_time_ms >= 0


@pytest.mark.parametrize(("path", "code"), [("/notfound", 404), ("/error", 500)])
def test_http_errors_are_down(target, lab_settings, path: str, code: int) -> None:
    out = _check(target.url(path), lab_settings)
    assert (out.is_up, out.status_code, out.error_kind) == (False, code, ErrorKind.HTTP_STATUS)


def test_connection_refused(lab_settings, closed_port: int) -> None:
    out = _check(f"http://127.0.0.1:{closed_port}/", lab_settings)
    assert (out.is_up, out.error_kind) == (False, ErrorKind.CONNECT)


def test_dns_failure(lab_settings) -> None:
    out = _check("http://does-not-exist.invalid/", lab_settings)
    assert (out.is_up, out.error_kind) == (False, ErrorKind.DNS)


@pytest.mark.slow
def test_timeout_is_bounded(target, lab_settings) -> None:
    import time

    started = time.monotonic()
    out = _check(target.url("/slow"), lab_settings, timeout=1.5)
    elapsed = time.monotonic() - started
    assert (out.is_up, out.error_kind) == (False, ErrorKind.TIMEOUT)
    assert elapsed < 3.0


@pytest.mark.slow
def test_dripping_headers_hit_the_total_deadline(target, lab_settings) -> None:
    """Each read gets a byte well within the timeout; the whole check must still stop."""
    import time

    started = time.monotonic()
    out = _check(target.url("/drip"), lab_settings, timeout=1.5)
    elapsed = time.monotonic() - started
    assert (out.is_up, out.error_kind) == (False, ErrorKind.TIMEOUT)
    assert elapsed < 3.0


def test_redirect_not_followed(target, lab_settings) -> None:
    hits = target.state.hits
    out = _check(target.url("/redirect-internal"), lab_settings)
    assert (out.is_up, out.status_code) == (True, 302)
    assert target.state.hits == hits + 1  # only the first hop was requested


def test_large_body_is_not_downloaded(target, lab_settings) -> None:
    import time

    started = time.monotonic()
    out = _check(target.url("/big"), lab_settings)
    assert out.is_up and out.status_code == 200
    assert time.monotonic() - started < 2.0  # 50 MiB was announced, none was read


# --- recording + incident lifecycle --------------------------------------------
def _add_monitor(sessions, url: str = "https://example.com") -> uuid.UUID:
    with sessions() as s, s.begin():
        owner = s.scalar(select(User.id).where(User.username == "owner"))
        if owner is None:
            owner = User(username="owner", password_hash="x")
            s.add(owner)
            s.flush()
            owner = owner.id
        m = Monitor(
            owner_id=owner,
            name="svc",
            url=url,
            interval_seconds=60,
            enabled=True,
            status="PENDING",
            consecutive_failures=0,
            next_check_at=utcnow(),
        )
        s.add(m)
        s.flush()
        return m.id


def _outcome(ok: bool, at=None) -> CheckOutcome:
    return CheckOutcome(
        checked_at=at or utcnow(),
        is_up=ok,
        status_code=200 if ok else 503,
        response_time_ms=42 if ok else 17,
        error_kind=None if ok else ErrorKind.HTTP_STATUS,
        error_detail=None if ok else "HTTP 503",
    )


def _lease(sessions, monitor_id) -> uuid.UUID:
    """Make the monitor due, lease it like a worker would, return the lease token."""
    with sessions() as s, s.begin():
        m = s.get(Monitor, monitor_id)
        m.next_check_at = utcnow() - timedelta(seconds=1)
        m.lease_expires_at = m.lease_token = None
    with sessions() as s:
        leased = lease_due_monitors(s, limit=100, lease_seconds=30)
    return next(x.lease_token for x in leased if x.monitor_id == monitor_id)


def _record(sessions, monitor_id, ok: bool, at=None) -> bool:
    token = _lease(sessions, monitor_id)
    with sessions() as s:
        return record_outcome(s, monitor_id, _outcome(ok, at), lease_token=token, threshold=2)


def _state(sessions, monitor_id):
    with sessions() as s:
        m = s.get(Monitor, monitor_id)
        incidents = s.scalars(select(Incident).where(Incident.monitor_id == monitor_id)).all()
        return m.status, m.consecutive_failures, incidents


def test_incident_lifecycle(sessions) -> None:
    mid = _add_monitor(sessions)
    t0 = utcnow() - timedelta(minutes=5)

    _record(sessions, mid, True, t0)
    assert _state(sessions, mid)[0] == "UP"

    _record(sessions, mid, False, t0 + timedelta(minutes=1))
    status, failures, incidents = _state(sessions, mid)
    assert (status, failures, len(incidents)) == ("FAILING", 1, 0)

    _record(sessions, mid, False, t0 + timedelta(minutes=2))
    status, failures, incidents = _state(sessions, mid)
    assert (status, failures, len(incidents)) == ("DOWN", 2, 1)
    # The incident starts at the FIRST failure of the streak.
    assert incidents[0].started_at == t0 + timedelta(minutes=1)
    assert incidents[0].first_error_kind == "http_status"

    for i in range(10):
        _record(sessions, mid, False, t0 + timedelta(minutes=3, seconds=i))
    status, failures, incidents = _state(sessions, mid)
    assert (status, len(incidents), incidents[0].failed_checks_count) == ("DOWN", 1, 12)

    _record(sessions, mid, True, t0 + timedelta(minutes=4))
    status, failures, incidents = _state(sessions, mid)
    assert (status, failures) == ("UP", 0)
    assert incidents[0].resolution == "recovered"
    assert incidents[0].resolved_at == t0 + timedelta(minutes=4)


def test_result_without_matching_lease_is_discarded(sessions) -> None:
    mid = _add_monitor(sessions)
    with sessions() as s:
        assert (
            record_outcome(s, mid, _outcome(True), lease_token=uuid.uuid4(), threshold=2) is False
        )
        assert s.scalar(select(func.count()).select_from(CheckResult)) == 0


def test_result_for_deleted_monitor_is_discarded(sessions) -> None:
    with sessions() as s:
        assert (
            record_outcome(s, uuid.uuid4(), _outcome(True), lease_token=uuid.uuid4(), threshold=2)
            is False
        )


def test_old_url_result_cannot_land_on_new_url(sessions, settings) -> None:
    """Regression (independent review, finding 1).

    Check A of the old URL is in flight; the user changes the URL; another poll
    leases check B for the new URL; A finishes late. A must be discarded and B
    accepted, otherwise the old URL's failure is attributed to the new one.
    """
    from app.schemas.monitor import MonitorUpdate
    from app.services.monitors import update_monitor

    mid = _add_monitor(sessions, "https://old.example.com/")
    token_a = _lease(sessions, mid)
    with sessions() as s:
        owner = s.scalar(select(Monitor.owner_id).where(Monitor.id == mid))
        s.rollback()
        update_monitor(
            s, mid, MonitorUpdate(url="https://new.example.com/"), settings, owner_id=owner
        )
    with sessions() as s:
        token_b = lease_due_monitors(s, limit=10, lease_seconds=30)[0].lease_token
    assert token_a != token_b
    with sessions() as s:
        assert record_outcome(s, mid, _outcome(False), lease_token=token_a, threshold=1) is False
    with sessions() as s:
        assert record_outcome(s, mid, _outcome(True), lease_token=token_b, threshold=1) is True
    status, failures, incidents = _state(sessions, mid)
    assert (status, failures, incidents) == ("UP", 0, [])


def test_release_leases_leaves_finished_checks_alone(sessions) -> None:
    """Regression (finding 7): shutdown must not reschedule a check that already finished."""
    from app.services.scheduling import LeasedCheck, release_leases

    mid = _add_monitor(sessions)
    token = _lease(sessions, mid)
    with sessions() as s:
        record_outcome(s, mid, _outcome(True), lease_token=token, threshold=2)
    with sessions() as s:
        before = s.get(Monitor, mid).next_check_at
    with sessions() as s:
        release_leases(s, [LeasedCheck(mid, "https://example.com", token)])
    with sessions() as s:
        assert s.get(Monitor, mid).next_check_at == before


def test_lease_respects_schedule(sessions) -> None:
    due = _add_monitor(sessions)
    later = _add_monitor(sessions)
    with sessions() as s, s.begin():
        s.get(Monitor, later).next_check_at = utcnow() + timedelta(minutes=5)
    with sessions() as s:
        leased = lease_due_monitors(s, limit=10, lease_seconds=30)
    assert [x.monitor_id for x in leased] == [due]
    with sessions() as s:  # already leased: not handed out again
        assert lease_due_monitors(s, limit=10, lease_seconds=30) == []


def test_concurrent_leasing_never_duplicates(sessions) -> None:
    """Many pollers at once (as with several worker replicas) get disjoint monitors."""
    from concurrent.futures import ThreadPoolExecutor

    ids = {_add_monitor(sessions) for _ in range(40)}

    def poll(_: int) -> list[uuid.UUID]:
        with sessions() as s:
            return [x.monitor_id for x in lease_due_monitors(s, limit=7, lease_seconds=30)]

    with ThreadPoolExecutor(max_workers=8) as pool:
        batches = list(pool.map(poll, range(8)))
    leased = [mid for batch in batches for mid in batch]
    assert len(leased) == len(set(leased)) == 40
    assert set(leased) == ids


def test_unparseable_url_is_recorded_not_raised(lab_settings) -> None:
    """Regression (finding 2): an invalid stored URL produces a DOWN result, not a crash."""
    out = _check("http://xn--zz.example/", lab_settings)
    assert out.is_up is False and out.error_kind is not None
