"""HTML pages. Each page has a /ui/... fragment twin that the browser re-fetches
every 15 seconds, so there is exactly one rendering path (Jinja, autoescaped)."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app.api.deps import SESSION_COOKIE, AppSettings, CurrentUser, DbSession
from app.core.time import utcnow
from app.services import auth, stats
from app.services import monitors as monitor_service
from app.web import charts, presenters

router = APIRouter(include_in_schema=False)
HISTORY_PAGE = 20
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")
env = templates.env
env.globals.update(
    ago=presenters.ago,
    duration=presenters.duration,
    interval=presenters.interval,
    percent=presenters.percent,
    ms=presenters.ms,
    error_words=presenters.ERROR_WORDS,
    failure_text=presenters.failure_text,
    resolution_words=presenters.RESOLUTION_WORDS,
    pulse_bars=charts.pulse_bars,
    PULSE_WIDTH=charts.PULSE_WIDTH,
    PULSE_HEIGHT=charts.PULSE_HEIGHT,
)


def _overview_context(session: DbSession, settings: AppSettings, user: CurrentUser) -> dict:
    now = utcnow()
    overview = stats.overview(
        session, owner_id=user.id, heartbeat_seconds=settings.worker_heartbeat_seconds
    )
    return {
        "username": user.username,
        "now": now,
        "overview": overview,
        "headline": presenters.fleet_headline(overview),
        "rows": stats.monitor_rows(session, user.id),
        "incidents": stats.list_incidents(session, owner_id=user.id, limit=8),
        "open_incidents": stats.list_incidents(session, owner_id=user.id, only_open=True, limit=5),
        "settings": settings,
    }


def _detail_context(
    session: DbSession, settings: AppSettings, user: CurrentUser, monitor_id: uuid.UUID
) -> dict | None:
    try:
        monitor = monitor_service.get_monitor(session, monitor_id, user.id)
    except monitor_service.MonitorNotFoundError:
        return None
    now = utcnow()
    monitor_stats = stats.monitor_stats(session, monitor_id, user.id)
    checks = stats.recent_checks(session, monitor_id, limit=HISTORY_PAGE, before=None)
    return {
        "username": user.username,
        "now": now,
        "monitor": monitor,
        "headline": presenters.monitor_headline(monitor.name, monitor.status),
        "uptime": monitor_stats.uptime,
        "chart": charts.response_chart(monitor_stats.response_24h, now),
        "beats": stats.pulse_for(session, monitor_id, monitor.config_version),
        "checks": checks,
        "has_more": len(checks) == HISTORY_PAGE,
        "incidents": stats.list_incidents(
            session, owner_id=user.id, monitor_id=monitor_id, limit=20
        ),
        "worker_online": stats.overview(
            session, owner_id=user.id, heartbeat_seconds=settings.worker_heartbeat_seconds
        ).worker_online,
        "settings": settings,
    }


@router.get("/", response_class=HTMLResponse)
def overview_page(
    request: Request, session: DbSession, settings: AppSettings, user: CurrentUser
) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "overview.html", _overview_context(session, settings, user)
    )


@router.get("/ui/overview", response_class=HTMLResponse)
def overview_fragment(
    request: Request, session: DbSession, settings: AppSettings, user: CurrentUser
) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "partials/overview_body.html", _overview_context(session, settings, user)
    )


@router.get("/monitors/{monitor_id}", response_class=HTMLResponse)
def detail_page(
    request: Request,
    monitor_id: uuid.UUID,
    session: DbSession,
    settings: AppSettings,
    user: CurrentUser,
) -> HTMLResponse:
    context = _detail_context(session, settings, user, monitor_id)
    if context is None:
        return templates.TemplateResponse(request, "not_found.html", {}, status_code=404)
    return templates.TemplateResponse(request, "monitor_detail.html", context)


@router.get("/ui/monitors/{monitor_id}", response_class=HTMLResponse)
def detail_fragment(
    request: Request,
    monitor_id: uuid.UUID,
    session: DbSession,
    settings: AppSettings,
    user: CurrentUser,
) -> HTMLResponse:
    context = _detail_context(session, settings, user, monitor_id)
    if context is None:
        return HTMLResponse("", status_code=404)
    return templates.TemplateResponse(request, "partials/detail_body.html", context)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, session: DbSession, settings: AppSettings) -> Response:
    if auth.user_for_token(session, request.cookies.get(SESSION_COOKIE), settings) is not None:
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(
        request, "login.html", {"registration_enabled": settings.registration_enabled}
    )
