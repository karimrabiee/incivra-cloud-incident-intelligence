"""Run one HTTP check and turn whatever happens into a CheckOutcome.

The response body is never read: only the status line and headers. httpcore
caps the header block (about 100 KiB), so a hostile server cannot make a check
download a large payload.

Response time = from the start of the check until the response headers arrive,
so it includes DNS, TCP connect and TLS handshake.
"""

from __future__ import annotations

import logging
import ssl
import time
from dataclasses import dataclass
from datetime import datetime

import httpx

from app.core.logging import redact_url
from app.core.time import utcnow
from app.models.enums import ErrorKind
from app.monitoring.classifier import classify_exception, classify_status
from app.monitoring.safe_transport import Resolver, build_client, system_resolver
from app.monitoring.url_policy import URLPolicy, URLPolicyError, validate_monitor_url

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CheckOutcome:
    checked_at: datetime
    is_up: bool
    status_code: int | None
    response_time_ms: int | None
    error_kind: ErrorKind | None
    error_detail: str | None


def run_check(
    url: str,
    *,
    policy: URLPolicy,
    timeout_seconds: float,
    resolver: Resolver = system_resolver,
    ssl_context: ssl.SSLContext | None = None,
) -> CheckOutcome:
    checked_at = utcnow()
    try:
        # Re-validate: the policy may have changed since the URL was stored.
        validate_monitor_url(url, policy)
    except URLPolicyError as exc:
        return CheckOutcome(checked_at, False, None, None, ErrorKind.BLOCKED, str(exc))

    try:
        httpx.URL(url)
    except (httpx.InvalidURL, UnicodeError, ValueError):
        return CheckOutcome(checked_at, False, None, None, ErrorKind.PROTOCOL, "URL is not valid")

    client, _backend = build_client(
        policy=policy, timeout_seconds=timeout_seconds, resolver=resolver, ssl_context=ssl_context
    )
    started = time.perf_counter()
    try:
        with client, client.stream("GET", url) as response:
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            status = response.status_code
            # Leaving the block closes the connection without reading the body.
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError) as exc:
        kind, detail = classify_exception(exc)
        logger.info("check failed url=%s kind=%s", redact_url(url), kind.value)
        return CheckOutcome(checked_at, False, None, None, kind, detail)

    verdict = classify_status(status)
    return CheckOutcome(
        checked_at=checked_at,
        is_up=verdict.is_up,
        status_code=status,
        response_time_ms=elapsed_ms,
        error_kind=verdict.error_kind,
        error_detail=verdict.detail,
    )
