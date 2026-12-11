from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import AppSettings, CurrentUser, DbSession
from app.core.time import utcnow
from app.schemas.incident import IncidentRead
from app.schemas.stats import Overview
from app.services import stats

router = APIRouter(prefix="/api", tags=["incidents", "stats"])


@router.get("/incidents", response_model=list[IncidentRead])
def list_incidents(
    session: DbSession,
    user: CurrentUser,
    state: Literal["open", "resolved", "all"] = "all",
    monitor_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    before: datetime | None = None,
) -> list[IncidentRead]:
    only_open = {"open": True, "resolved": False, "all": None}[state]
    now = utcnow()
    return [
        IncidentRead(
            id=incident.id,
            monitor_id=incident.monitor_id,
            monitor_name=name,
            started_at=incident.started_at,
            resolved_at=incident.resolved_at,
            resolution=incident.resolution,
            first_error_kind=incident.first_error_kind,
            first_error_detail=incident.first_error_detail,
            failed_checks_count=incident.failed_checks_count,
            duration_seconds=stats.incident_duration_seconds(incident, now),
        )
        for incident, name in stats.list_incidents(
            session,
            owner_id=user.id,
            monitor_id=monitor_id,
            only_open=only_open,
            limit=limit,
            before=before,
        )
    ]


@router.get("/stats/overview", response_model=Overview)
def overview(session: DbSession, settings: AppSettings, user: CurrentUser) -> Overview:
    return stats.overview(
        session, owner_id=user.id, heartbeat_seconds=settings.worker_heartbeat_seconds
    )
