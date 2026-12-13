"""Monitor management: business rules for create / update / enable / disable / delete."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time import utcnow
from app.models import IncidentResolution, Monitor, MonitorRevision, MonitorStatus
from app.monitoring.url_policy import URLPolicy, URLPolicyError, validate_monitor_url
from app.schemas.monitor import MonitorCreate, MonitorUpdate
from app.services import incidents


class MonitorNotFoundError(LookupError):
    pass


class MonitorValidationError(ValueError):
    """Business-rule violation; ``field`` names the offending input."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


class MonitorLimitError(ValueError):
    pass


def url_policy(settings: Settings) -> URLPolicy:
    return URLPolicy(
        allowed_ports=frozenset(settings.allowed_ports),
        allow_private=settings.allow_private_targets,
    )


def _check_url(url: str, settings: Settings) -> str:
    try:
        return validate_monitor_url(url, url_policy(settings))
    except URLPolicyError as exc:
        raise MonitorValidationError("url", str(exc)) from exc


def _check_interval(seconds: int, settings: Settings) -> int:
    if not settings.min_interval_seconds <= seconds <= settings.max_interval_seconds:
        raise MonitorValidationError(
            "interval_seconds",
            f"interval must be between {settings.min_interval_seconds} and "
            f"{settings.max_interval_seconds} seconds",
        )
    return seconds


def list_monitors(session: Session, owner_id: uuid.UUID) -> list[Monitor]:
    return list(
        session.scalars(
            select(Monitor)
            .where(Monitor.owner_id == owner_id)
            .order_by(Monitor.name, Monitor.created_at)
        )
    )


def get_monitor(session: Session, monitor_id: uuid.UUID, owner_id: uuid.UUID) -> Monitor:
    """Another user's monitor is reported as not found, never as forbidden."""
    monitor = session.scalar(
        select(Monitor).where(Monitor.id == monitor_id, Monitor.owner_id == owner_id)
    )
    if monitor is None:
        raise MonitorNotFoundError(str(monitor_id))
    return monitor


def create_monitor(
    session: Session, data: MonitorCreate, settings: Settings, *, owner_id: uuid.UUID
) -> Monitor:
    url = _check_url(data.url, settings)
    interval = _check_interval(data.interval_seconds, settings)
    with session.begin():
        # Serialize concurrent creates so the limit cannot be overshot.
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext('incivra.create_monitor'))"))
        count = session.scalar(select(func.count()).select_from(Monitor)) or 0
        if count >= settings.max_monitors:
            raise MonitorLimitError(f"monitor limit reached ({settings.max_monitors})")
        own_count = (
            session.scalar(
                select(func.count()).select_from(Monitor).where(Monitor.owner_id == owner_id)
            )
            or 0
        )
        if own_count >= settings.max_monitors_per_user:
            raise MonitorLimitError(
                f"your monitor limit is reached ({settings.max_monitors_per_user})"
            )
        monitor = Monitor(
            owner_id=owner_id,
            name=data.name,
            url=url,
            interval_seconds=interval,
            enabled=data.enabled,
            status=(MonitorStatus.PENDING if data.enabled else MonitorStatus.PAUSED).value,
            consecutive_failures=0,
            next_check_at=utcnow(),
        )
        session.add(monitor)
        session.flush()
        session.add(MonitorRevision(monitor_id=monitor.id, version=1, url=url))
    return monitor


def update_monitor(
    session: Session,
    monitor_id: uuid.UUID,
    data: MonitorUpdate,
    settings: Settings,
    *,
    owner_id: uuid.UUID,
) -> Monitor:
    changes = data.model_dump(exclude_unset=True)
    for key in ("name", "url", "interval_seconds", "enabled"):
        if key in changes and changes[key] is None:
            raise MonitorValidationError(key, f"{key} cannot be null")
    if "url" in changes:
        changes["url"] = _check_url(changes["url"], settings)
    if "interval_seconds" in changes:
        _check_interval(changes["interval_seconds"], settings)

    with session.begin():
        monitor = session.scalar(
            select(Monitor)
            .where(Monitor.id == monitor_id, Monitor.owner_id == owner_id)
            .with_for_update()
        )
        if monitor is None:
            raise MonitorNotFoundError(str(monitor_id))
        now = utcnow()

        if "name" in changes:
            monitor.name = changes["name"]

        if (
            "interval_seconds" in changes
            and changes["interval_seconds"] != monitor.interval_seconds
        ):
            monitor.interval_seconds = changes["interval_seconds"]
            monitor.next_check_at = min(
                monitor.next_check_at, now + timedelta(seconds=monitor.interval_seconds)
            )

        if "url" in changes and changes["url"] != monitor.url:
            # Old history stays, but the old outage does not belong to the new URL.
            monitor.url = changes["url"]
            # New target = new configuration version: statistics only use results
            # recorded under the current version (see docs/database-design.md).
            monitor.config_version += 1
            session.add(
                MonitorRevision(
                    monitor_id=monitor.id, version=monitor.config_version, url=monitor.url
                )
            )
            incidents.resolve_open_incident(
                session, monitor.id, at=now, resolution=IncidentResolution.URL_CHANGED
            )
            monitor.consecutive_failures = 0
            monitor.lease_expires_at = None  # invalidates any in-flight result
            monitor.lease_token = None
            monitor.next_check_at = now
            if monitor.enabled:
                monitor.status = MonitorStatus.PENDING.value

        if "enabled" in changes and changes["enabled"] != monitor.enabled:
            _set_enabled(session, monitor, changes["enabled"])
    return monitor


def _set_enabled(session: Session, monitor: Monitor, enabled: bool) -> None:
    now = utcnow()
    monitor.enabled = enabled
    monitor.consecutive_failures = 0
    monitor.lease_expires_at = None
    monitor.lease_token = None
    if enabled:
        monitor.status = MonitorStatus.PENDING.value
        monitor.next_check_at = now
    else:
        monitor.status = MonitorStatus.PAUSED.value
        incidents.resolve_open_incident(
            session, monitor.id, at=now, resolution=IncidentResolution.PAUSED
        )


def delete_monitor(session: Session, monitor_id: uuid.UUID, *, owner_id: uuid.UUID) -> None:
    """Delete a monitor; its check results and incidents go with it (ON DELETE CASCADE)."""
    with session.begin():
        monitor = session.scalar(
            select(Monitor)
            .where(Monitor.id == monitor_id, Monitor.owner_id == owner_id)
            .with_for_update()
        )
        if monitor is None:
            raise MonitorNotFoundError(str(monitor_id))
        session.delete(monitor)
