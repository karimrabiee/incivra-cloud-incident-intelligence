"""Prometheus text exposition. Disabled (404) unless INCIVRA_METRICS_TOKEN is set; aggregate
numbers only, never user names, monitor names or URLs."""

from __future__ import annotations

import hmac
import threading
import time
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import AppSettings, DbSession
from app.core.time import utcnow
from app.models import CheckResult, Incident, Monitor, User, UserSession, WorkerHeartbeat
from app.services.health_stats import scheduler_lag_seconds, seconds_since_last_check

router = APIRouter(tags=["metrics"], include_in_schema=False)

_lock = threading.Lock()
_requests: dict[str, int] = {}
_duration_sum = 0.0
_duration_count = 0


def record_request(status_code: int, seconds: float) -> None:
    global _duration_sum, _duration_count
    klass = f"{status_code // 100}xx"
    with _lock:
        _requests[klass] = _requests.get(klass, 0) + 1
        _duration_sum += seconds
        _duration_count += 1


class RequestMetricsMiddleware:
    """Counts requests by status class and sums latency, per API process."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def capture(message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            record_request(status, time.perf_counter() - started)


def _line(name: str, value: float | int, **labels: str) -> str:
    tag = ",".join(f'{k}="{v}"' for k, v in labels.items())
    return f"{name}{{{tag}}} {value}" if tag else f"{name} {value}"


@router.get("/metrics")
def metrics(request: Request, session: DbSession, settings: AppSettings) -> Response:
    token = settings.metrics_token
    if not token:
        raise HTTPException(404)
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied.encode(), token.encode()):
        raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})

    now = utcnow()
    out: list[str] = []

    def metric(name: str, help_text: str, kind: str, *lines: str) -> None:
        out.extend([f"# HELP {name} {help_text}", f"# TYPE {name} {kind}", *lines])

    try:
        session.execute(text("SET LOCAL statement_timeout = 3000"))
        by_status = dict(
            session.execute(select(Monitor.status, func.count()).group_by(Monitor.status)).all()
        )
        open_incidents = (
            session.scalar(
                select(func.count()).select_from(Incident).where(Incident.resolved_at.is_(None))
            )
            or 0
        )
        users = session.scalar(select(func.count()).select_from(User)) or 0
        sessions_active = (
            session.scalar(
                select(func.count()).select_from(UserSession).where(UserSession.expires_at > now)
            )
            or 0
        )
        recent = dict(
            session.execute(
                select(CheckResult.is_up, func.count())
                .where(CheckResult.checked_at >= now - timedelta(minutes=5))
                .group_by(CheckResult.is_up)
            ).all()
        )
        lag = scheduler_lag_seconds(session, now)
        silence = seconds_since_last_check(session, now)
        newest_beat = session.scalar(select(func.max(WorkerHeartbeat.last_seen_at)))
        alive = (
            session.scalar(
                select(func.count())
                .select_from(WorkerHeartbeat)
                .where(
                    WorkerHeartbeat.last_seen_at
                    > now - timedelta(seconds=settings.worker_heartbeat_seconds * 3)
                )
            )
            or 0
        )
    except SQLAlchemyError:
        out.extend(["# TYPE incivra_database_up gauge", "incivra_database_up 0"])
        return Response(
            "\n".join(out) + "\n", media_type="text/plain; version=0.0.4", status_code=200
        )
    finally:
        session.rollback()

    metric("incivra_database_up", "1 when the database answered.", "gauge", "incivra_database_up 1")
    metric(
        "incivra_monitors",
        "Monitors by status.",
        "gauge",
        *[_line("incivra_monitors", n, status=s.lower()) for s, n in sorted(by_status.items())],
    )
    metric(
        "incivra_incidents_open",
        "Open incidents.",
        "gauge",
        _line("incivra_incidents_open", open_incidents),
    )
    metric(
        "incivra_checks_5m",
        "Checks recorded in the last 5 minutes.",
        "gauge",
        _line("incivra_checks_5m", recent.get(True, 0), result="up"),
        _line("incivra_checks_5m", recent.get(False, 0), result="down"),
    )
    metric(
        "incivra_scheduler_lag_seconds",
        "Age of the most overdue unleased check; alert when it stays above the interval.",
        "gauge",
        _line("incivra_scheduler_lag_seconds", round(lag, 1)),
    )
    metric(
        "incivra_seconds_since_last_check",
        "Seconds since a frequent monitor was last checked (0 if none exists).",
        "gauge",
        _line("incivra_seconds_since_last_check", round(silence, 1)),
    )
    metric(
        "incivra_workers_alive",
        "Workers with a recent heartbeat.",
        "gauge",
        _line("incivra_workers_alive", alive),
    )
    metric(
        "incivra_worker_heartbeat_age_seconds",
        "Seconds since the newest heartbeat (-1 if none).",
        "gauge",
        _line(
            "incivra_worker_heartbeat_age_seconds",
            round((now - newest_beat).total_seconds(), 1) if newest_beat else -1,
        ),
    )
    metric("incivra_users", "Registered users.", "gauge", _line("incivra_users", users))
    metric(
        "incivra_sessions_active",
        "Unexpired sessions.",
        "gauge",
        _line("incivra_sessions_active", sessions_active),
    )
    with _lock:
        reqs, dsum, dcount = dict(_requests), _duration_sum, _duration_count
    metric(
        "incivra_http_requests_total",
        "API requests by status class (this process).",
        "counter",
        *[_line("incivra_http_requests_total", n, code=k) for k, n in sorted(reqs.items())],
    )
    metric(
        "incivra_http_request_seconds_sum",
        "Total request latency.",
        "counter",
        _line("incivra_http_request_seconds_sum", round(dsum, 4)),
    )
    metric(
        "incivra_http_request_seconds_count",
        "Requests measured.",
        "counter",
        _line("incivra_http_request_seconds_count", dcount),
    )
    return Response("\n".join(out) + "\n", media_type="text/plain; version=0.0.4")
