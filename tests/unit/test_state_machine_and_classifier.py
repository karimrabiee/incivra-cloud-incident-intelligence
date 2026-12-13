import ssl

import httpx
import pytest

from app.models.enums import ErrorKind, MonitorStatus
from app.monitoring.classifier import classify_exception, classify_status
from app.monitoring.safe_transport import DestinationBlockedError, DNSResolutionError
from app.monitoring.state_machine import next_state
from app.services.stats import uptime_percent

S = MonitorStatus


# --- status classification -----------------------------------------------------
@pytest.mark.parametrize("code", [200, 201, 204, 299, 301, 302, 304, 307, 308, 399])
def test_2xx_and_3xx_are_up(code: int) -> None:
    verdict = classify_status(code)
    assert verdict.is_up and verdict.error_kind is None


@pytest.mark.parametrize("code", [100, 400, 401, 403, 404, 429, 500, 502, 503, 599])
def test_other_codes_are_down(code: int) -> None:
    verdict = classify_status(code)
    assert not verdict.is_up
    assert verdict.error_kind is ErrorKind.HTTP_STATUS
    assert verdict.detail == f"HTTP {code}"


def _wrapped(inner: BaseException, outer: type[httpx.HTTPError]) -> httpx.HTTPError:
    try:
        raise outer("wrapped") from inner
    except httpx.HTTPError as exc:
        return exc


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (_wrapped(DestinationBlockedError("x"), httpx.ConnectError), ErrorKind.BLOCKED),
        (_wrapped(DNSResolutionError("x"), httpx.ConnectError), ErrorKind.DNS),
        (httpx.ConnectTimeout("t"), ErrorKind.TIMEOUT),
        (httpx.ReadTimeout("t"), ErrorKind.TIMEOUT),
        (httpx.ConnectError("refused"), ErrorKind.CONNECT),
        (_wrapped(ssl.SSLError(1, "bad"), httpx.ConnectError), ErrorKind.TLS),
        (httpx.RemoteProtocolError("bad"), ErrorKind.PROTOCOL),
        (httpx.ReadError("reset"), ErrorKind.CONNECT),
    ],
)
def test_exception_classification(exc: BaseException, kind: ErrorKind) -> None:
    got, detail = classify_exception(exc)
    assert got is kind
    assert detail and len(detail) <= 300


def test_blocked_detail_does_not_leak_resolved_ip() -> None:
    _, detail = classify_exception(
        _wrapped(DestinationBlockedError("10.0.0.5"), httpx.ConnectError)
    )
    assert "10.0.0.5" not in detail


# --- state machine -------------------------------------------------------------
def test_first_failure_goes_failing_not_down() -> None:
    t = next_state(S.UP, 0, False, threshold=2)
    assert (t.status, t.consecutive_failures, t.open_incident) == (S.FAILING, 1, False)


def test_threshold_failure_opens_incident() -> None:
    t = next_state(S.FAILING, 1, False, threshold=2)
    assert (t.status, t.consecutive_failures, t.open_incident) == (S.DOWN, 2, True)


def test_threshold_one_skips_failing() -> None:
    t = next_state(S.PENDING, 0, False, threshold=1)
    assert t.status is S.DOWN and t.open_incident


def test_continued_failure_extends_never_reopens() -> None:
    t = next_state(S.DOWN, 5, False, threshold=2)
    assert t.status is S.DOWN and t.extend_incident and not t.open_incident


def test_recovery_from_down_resolves() -> None:
    t = next_state(S.DOWN, 3, True, threshold=2)
    assert (t.status, t.consecutive_failures, t.resolve_incident) == (S.UP, 0, True)


@pytest.mark.parametrize("start", [S.PENDING, S.UP, S.FAILING])
def test_success_without_incident_resolves_nothing(start: MonitorStatus) -> None:
    t = next_state(start, 1, True, threshold=2)
    assert t.status is S.UP and not t.resolve_incident


def test_paused_rejects_results() -> None:
    with pytest.raises(ValueError, match="paused"):
        next_state(S.PAUSED, 0, True, threshold=2)


def test_long_sequence_opens_exactly_one_incident() -> None:
    status, failures, opened, resolved = S.PENDING, 0, 0, 0
    for is_up in [True, False, False, False, False, True, False, True, False, False, True]:
        t = next_state(status, failures, is_up, threshold=2)
        status, failures = t.status, t.consecutive_failures
        opened += t.open_incident
        resolved += t.resolve_incident
    assert (opened, resolved) == (2, 2)


# --- uptime ----------------------------------------------------------------
@pytest.mark.parametrize(
    ("up", "total", "expected"),
    [(0, 0, None), (10, 10, 100.0), (0, 5, 0.0), (1439, 1440, 99.93), (2, 3, 66.67)],
)
def test_uptime_percent(up: int, total: int, expected: float | None) -> None:
    assert uptime_percent(up, total) == expected
