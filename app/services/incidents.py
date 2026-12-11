"""Incident persistence. Callers own the transaction."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CheckResult, Incident, IncidentResolution


def get_open_incident(session: Session, monitor_id: uuid.UUID) -> Incident | None:
    return session.scalar(
        select(Incident).where(Incident.monitor_id == monitor_id, Incident.resolved_at.is_(None))
    )


def streak_started_at(session: Session, monitor_id: uuid.UUID, failures: int) -> datetime:
    """Time of the first failed check in the current failure streak.

    The incident starts when the outage was first observed, not when the
    threshold happened to be crossed.
    """
    times = session.scalars(
        select(CheckResult.checked_at)
        .where(CheckResult.monitor_id == monitor_id)
        .order_by(CheckResult.checked_at.desc())
        .limit(failures)
    ).all()
    return min(times)


def open_incident(
    session: Session,
    monitor_id: uuid.UUID,
    *,
    started_at: datetime,
    error_kind: str,
    error_detail: str | None,
    failed_checks: int,
) -> Incident:
    incident = Incident(
        monitor_id=monitor_id,
        started_at=started_at,
        first_error_kind=error_kind,
        first_error_detail=error_detail,
        failed_checks_count=failed_checks,
    )
    session.add(incident)
    return incident


def resolve_open_incident(
    session: Session,
    monitor_id: uuid.UUID,
    *,
    at: datetime,
    resolution: IncidentResolution,
) -> Incident | None:
    incident = get_open_incident(session, monitor_id)
    if incident is not None:
        incident.resolved_at = max(at, incident.started_at)
        incident.resolution = resolution.value
    return incident
