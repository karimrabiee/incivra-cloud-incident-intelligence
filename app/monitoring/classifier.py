"""Pure functions: HTTP status or exception -> UP/DOWN + reason. No I/O, easy to test."""

from __future__ import annotations

import ssl
from dataclasses import dataclass

import httpx

from app.models.enums import ErrorKind
from app.monitoring.safe_transport import DestinationBlockedError, DNSResolutionError

MAX_DETAIL = 300


@dataclass(frozen=True)
class StatusVerdict:
    is_up: bool
    error_kind: ErrorKind | None
    detail: str | None


def classify_status(status_code: int) -> StatusVerdict:
    """2xx and 3xx are UP (redirects are not followed); everything else is DOWN."""
    if 200 <= status_code < 400:
        return StatusVerdict(True, None, None)
    return StatusVerdict(False, ErrorKind.HTTP_STATUS, f"HTTP {status_code}")


def _chain(exc: BaseException) -> list[BaseException]:
    seen: list[BaseException] = []
    current: BaseException | None = exc
    while current is not None and current not in seen:
        seen.append(current)
        current = current.__cause__ or current.__context__
    return seen


def classify_exception(exc: BaseException) -> tuple[ErrorKind, str]:
    """Map a failed request to an error kind and a short message safe to display."""
    chain = _chain(exc)
    if any(isinstance(e, DestinationBlockedError) for e in chain):
        return ErrorKind.BLOCKED, "destination resolves to a non-public address"
    if any(isinstance(e, DNSResolutionError) for e in chain):
        return ErrorKind.DNS, "host name could not be resolved"
    if any(isinstance(e, httpx.TimeoutException) for e in chain):
        return ErrorKind.TIMEOUT, "no response within the timeout"
    for e in chain:
        if isinstance(e, ssl.SSLCertVerificationError):
            reason = (e.verify_message or "certificate verification failed")[:120]
            return ErrorKind.TLS, f"TLS certificate error: {reason}"
        if isinstance(e, ssl.SSLError):
            reason = getattr(e, "reason", None) or "handshake failed"
            return ErrorKind.TLS, f"TLS error: {str(reason)[:120]}"
    if any(isinstance(e, httpx.ConnectError) for e in chain):
        return ErrorKind.CONNECT, "connection refused or unreachable"
    if any(isinstance(e, httpx.ProtocolError) for e in chain):
        return ErrorKind.PROTOCOL, "invalid or oversized HTTP response"
    if any(isinstance(e, httpx.NetworkError) for e in chain):
        return ErrorKind.CONNECT, "connection lost during the request"
    return ErrorKind.PROTOCOL, f"request failed ({type(exc).__name__})"[:MAX_DETAIL]
