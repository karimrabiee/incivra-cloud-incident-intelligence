from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.api.deps import AppSettings, CurrentUser, DbSession
from app.schemas.check import CheckPage, CheckResultRead
from app.schemas.monitor import MonitorCreate, MonitorRead, MonitorUpdate
from app.schemas.stats import MonitorStats
from app.services import monitors as service
from app.services import stats

router = APIRouter(prefix="/api/monitors", tags=["monitors"])


def _validation_error(exc: service.MonitorValidationError) -> HTTPException:
    # Same shape as FastAPI's own 422 errors, so clients handle one format.
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail=[{"loc": ["body", exc.field], "msg": exc.message, "type": "value_error"}],
    )


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Monitor not found")


@router.get("", response_model=list[MonitorRead])
def list_monitors(session: DbSession, user: CurrentUser) -> list[MonitorRead]:
    return [MonitorRead.model_validate(m) for m in service.list_monitors(session, user.id)]


@router.post("", response_model=MonitorRead, status_code=status.HTTP_201_CREATED)
def create_monitor(
    data: MonitorCreate, session: DbSession, settings: AppSettings, user: CurrentUser
) -> MonitorRead:
    try:
        monitor = service.create_monitor(session, data, settings, owner_id=user.id)
    except service.MonitorValidationError as exc:
        raise _validation_error(exc) from exc
    except service.MonitorLimitError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return MonitorRead.model_validate(monitor)


@router.get("/{monitor_id}", response_model=MonitorRead)
def get_monitor(monitor_id: uuid.UUID, session: DbSession, user: CurrentUser) -> MonitorRead:
    try:
        return MonitorRead.model_validate(service.get_monitor(session, monitor_id, user.id))
    except service.MonitorNotFoundError as exc:
        raise _not_found() from exc


@router.patch("/{monitor_id}", response_model=MonitorRead)
def update_monitor(
    monitor_id: uuid.UUID,
    data: MonitorUpdate,
    session: DbSession,
    settings: AppSettings,
    user: CurrentUser,
) -> MonitorRead:
    try:
        monitor = service.update_monitor(session, monitor_id, data, settings, owner_id=user.id)
    except service.MonitorNotFoundError as exc:
        raise _not_found() from exc
    except service.MonitorValidationError as exc:
        raise _validation_error(exc) from exc
    return MonitorRead.model_validate(monitor)


@router.delete("/{monitor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_monitor(monitor_id: uuid.UUID, session: DbSession, user: CurrentUser) -> Response:
    try:
        service.delete_monitor(session, monitor_id, owner_id=user.id)
    except service.MonitorNotFoundError as exc:
        raise _not_found() from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{monitor_id}/checks", response_model=CheckPage)
def list_checks(
    monitor_id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: datetime | None = None,
) -> CheckPage:
    try:
        service.get_monitor(session, monitor_id, user.id)
    except service.MonitorNotFoundError as exc:
        raise _not_found() from exc
    rows = stats.recent_checks(session, monitor_id, limit=limit, before=before)
    return CheckPage(
        items=[CheckResultRead.model_validate(r) for r in rows],
        next_before=rows[-1].checked_at if len(rows) == limit else None,
    )


@router.get("/{monitor_id}/stats", response_model=MonitorStats)
def monitor_stats(monitor_id: uuid.UUID, session: DbSession, user: CurrentUser) -> MonitorStats:
    try:
        service.get_monitor(session, monitor_id, user.id)
    except service.MonitorNotFoundError as exc:
        raise _not_found() from exc
    return stats.monitor_stats(session, monitor_id, user.id)
