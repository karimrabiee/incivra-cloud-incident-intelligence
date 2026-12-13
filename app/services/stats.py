"""Statistics computed from real check results only. Nothing here is estimated.

Uptime formula (documented in docs/architecture.md):

    uptime % = successful checks / total checks * 100   over the window

It is sample-based: an outage shorter than the check interval may fall between
two checks and never be seen. A window with no checks reports None ("no data"),
never 100 % or 0 %.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Integer, func, select, text
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.models import CheckResult, Incident, Monitor, MonitorStatus, WorkerHeartbeat
from app.schemas.stats import MonitorStats, Overview, ResponsePoint, UptimeWindow

WINDOWS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
PULSE_LENGTH = 60
SEVERITY = {"DOWN": 0, "FAILING": 1, "PENDING": 2, "UP": 3, "PAUSED": 4}


def uptime_percent(successful: int, total: int) -> float | None:
    if total <= 0:
        return None
    return round(successful * 100.0 / total, 2)


def _window(label: str, successful: int, total: int) -> UptimeWindow:
    return UptimeWindow(
        window=label,
        checks=total,
        successful=successful,
        uptime_percent=uptime_percent(successful, total),
    )


def _counts(
    session: Session, since: datetime, *, owner_id: uuid.UUID, monitor_id: uuid.UUID | None = None
) -> tuple[int, int]:
    """Up/total checks since ``since``, only from each monitor's CURRENT configuration."""
    query = (
        select(
            func.count().filter(CheckResult.is_up.is_(True)).cast(Integer),
            func.count().cast(Integer),
        )
        .select_from(CheckResult)
        .join(
            Monitor,
            (Monitor.id == CheckResult.monitor_id)
            & (Monitor.config_version == CheckResult.config_version),
        )
        .where(CheckResult.checked_at >= since, Monitor.owner_id == owner_id)
    )
    if monitor_id is not None:
        query = query.where(CheckResult.monitor_id == monitor_id)
    up, total = session.execute(query).one()
    return int(up or 0), int(total or 0)


def monitor_stats(session: Session, monitor_id: uuid.UUID, owner_id: uuid.UUID) -> MonitorStats:
    now = utcnow()
    windows = [
        _window(label, *_counts(session, now - span, owner_id=owner_id, monitor_id=monitor_id))
        for label, span in WINDOWS.items()
    ]
    hour = func.date_trunc("hour", CheckResult.checked_at).label("hour")
    rows = session.execute(
        select(
            hour,
            func.count().label("checks"),
            func.percentile_cont(0.5).within_group(CheckResult.response_time_ms).label("median"),
            func.percentile_cont(0.95).within_group(CheckResult.response_time_ms).label("p95"),
        )
        .join(
            Monitor,
            (Monitor.id == CheckResult.monitor_id)
            & (Monitor.config_version == CheckResult.config_version),
        )
        .where(
            CheckResult.monitor_id == monitor_id,
            Monitor.owner_id == owner_id,
            CheckResult.checked_at >= now - timedelta(hours=24),
        )
        .group_by(hour)
        .order_by(hour)
    ).all()
    points = [
        ResponsePoint(
            hour=row.hour,
            checks=row.checks,
            median_ms=None if row.median is None else round(row.median, 1),
            p95_ms=None if row.p95 is None else round(row.p95, 1),
        )
        for row in rows
    ]
    return MonitorStats(uptime=windows, response_24h=points)


def worker_last_seen(session: Session) -> datetime | None:
    return session.scalar(select(func.max(WorkerHeartbeat.last_seen_at)))


def worker_stale_after(heartbeat_seconds: float) -> timedelta:
    """Three missed heartbeats (at least 30 s) before the worker counts as offline."""
    return timedelta(seconds=max(30.0, 3 * heartbeat_seconds))


def overview(session: Session, *, owner_id: uuid.UUID, heartbeat_seconds: float = 10.0) -> Overview:
    now = utcnow()
    by_status = dict(
        session.execute(
            select(Monitor.status, func.count())
            .where(Monitor.owner_id == owner_id)
            .group_by(Monitor.status)
        ).all()
    )
    open_incidents = (
        session.scalar(
            select(func.count())
            .select_from(Incident)
            .join(Monitor, Monitor.id == Incident.monitor_id)
            .where(Incident.resolved_at.is_(None), Monitor.owner_id == owner_id)
        )
        or 0
    )
    since = now - timedelta(hours=24)
    median = session.scalar(
        select(func.percentile_cont(0.5).within_group(CheckResult.response_time_ms))
        .select_from(CheckResult)
        .join(
            Monitor,
            (Monitor.id == CheckResult.monitor_id)
            & (Monitor.config_version == CheckResult.config_version),
        )
        .where(
            CheckResult.checked_at >= since,
            CheckResult.response_time_ms.is_not(None),
            Monitor.owner_id == owner_id,
        )
    )
    last_seen = worker_last_seen(session)
    return Overview(
        total_monitors=sum(by_status.values()),
        operational=by_status.get(MonitorStatus.UP.value, 0),
        failing=by_status.get(MonitorStatus.FAILING.value, 0),
        down=by_status.get(MonitorStatus.DOWN.value, 0),
        paused=by_status.get(MonitorStatus.PAUSED.value, 0),
        pending=by_status.get(MonitorStatus.PENDING.value, 0),
        open_incidents=int(open_incidents),
        uptime_24h=_window("24h", *_counts(session, since, owner_id=owner_id)),
        median_response_ms_24h=None if median is None else round(median, 1),
        worker_last_seen_at=last_seen,
        worker_online=last_seen is not None
        and now - last_seen <= worker_stale_after(heartbeat_seconds),
    )


@dataclass(frozen=True)
class PulseBeat:
    checked_at: datetime
    is_up: bool
    response_time_ms: int | None
    status_code: int | None
    error_kind: str | None


@dataclass(frozen=True)
class MonitorRow:
    monitor: Monitor
    uptime_24h: float | None
    last_response_ms: int | None
    pulse: list[PulseBeat]  # oldest first


def monitor_rows(session: Session, owner_id: uuid.UUID) -> list[MonitorRow]:
    """Everything the monitors table needs, in three indexed queries."""
    monitors = list(
        session.scalars(
            select(Monitor)
            .where(Monitor.owner_id == owner_id)
            .order_by(Monitor.name, Monitor.created_at)
        )
    )
    if not monitors:
        return []
    since = utcnow() - timedelta(hours=24)
    uptime_rows = session.execute(
        select(
            CheckResult.monitor_id,
            func.count().filter(CheckResult.is_up.is_(True)),
            func.count(),
        )
        .join(
            Monitor,
            (Monitor.id == CheckResult.monitor_id)
            & (Monitor.config_version == CheckResult.config_version),
        )
        .where(CheckResult.checked_at >= since, Monitor.owner_id == owner_id)
        .group_by(CheckResult.monitor_id)
    ).all()
    uptime = {row[0]: uptime_percent(row[1], row[2]) for row in uptime_rows}

    # LATERAL join: the newest N results per monitor, each read through the
    # (monitor_id, checked_at) index instead of scanning the whole table.
    pulse_rows = session.execute(
        text(
            """
            SELECT m.id AS monitor_id, c.checked_at, c.is_up, c.response_time_ms,
                   c.status_code, c.error_kind
            FROM monitors m
            CROSS JOIN LATERAL (
                SELECT checked_at, is_up, response_time_ms, status_code, error_kind
                FROM check_results
                WHERE monitor_id = m.id AND config_version = m.config_version
                ORDER BY checked_at DESC
                LIMIT :n
            ) c
            WHERE m.owner_id = :owner
            """
        ),
        {"n": PULSE_LENGTH, "owner": owner_id},
    ).all()
    pulses: dict[uuid.UUID, list[PulseBeat]] = {}
    for row in pulse_rows:
        pulses.setdefault(row.monitor_id, []).append(
            PulseBeat(
                row.checked_at, row.is_up, row.response_time_ms, row.status_code, row.error_kind
            )
        )
    result = []
    for monitor in monitors:
        beats = sorted(pulses.get(monitor.id, []), key=lambda b: b.checked_at)
        # The latest check's time only: a down monitor must not show an old good value.
        latest = beats[-1].response_time_ms if beats and beats[-1].is_up else None
        result.append(MonitorRow(monitor, uptime.get(monitor.id), latest, beats))
    # Problems first, so the row that needs attention is never below the fold.
    result.sort(key=lambda r: (SEVERITY.get(r.monitor.status, 9), r.monitor.name.lower()))
    return result


def recent_checks(
    session: Session,
    monitor_id: uuid.UUID,
    *,
    limit: int,
    before: datetime | None,
    config_version: int | None = None,
) -> list[CheckResult]:
    """Keyset pagination, newest first: never loads unbounded history."""
    query = select(CheckResult).where(CheckResult.monitor_id == monitor_id)
    if config_version is not None:
        query = query.where(CheckResult.config_version == config_version)
    if before is not None:
        query = query.where(CheckResult.checked_at < before)
    return list(session.scalars(query.order_by(CheckResult.checked_at.desc()).limit(limit)))


def pulse_for(session: Session, monitor_id: uuid.UUID, config_version: int) -> list[PulseBeat]:
    """Caller has already proven ownership of ``monitor_id``."""
    rows = recent_checks(
        session, monitor_id, limit=PULSE_LENGTH, before=None, config_version=config_version
    )
    return [
        PulseBeat(r.checked_at, r.is_up, r.response_time_ms, r.status_code, r.error_kind)
        for r in reversed(rows)
    ]


def list_incidents(
    session: Session,
    *,
    owner_id: uuid.UUID,
    monitor_id: uuid.UUID | None = None,
    only_open: bool | None = None,
    limit: int = 20,
    before: datetime | None = None,
) -> list[tuple[Incident, str]]:
    query = (
        select(Incident, Monitor.name)
        .join(Monitor, Monitor.id == Incident.monitor_id)
        .where(Monitor.owner_id == owner_id)
    )
    if monitor_id is not None:
        query = query.where(Incident.monitor_id == monitor_id)
    if before is not None:
        query = query.where(Incident.started_at < before)
    if only_open is True:
        query = query.where(Incident.resolved_at.is_(None))
    elif only_open is False:
        query = query.where(Incident.resolved_at.is_not(None))
    rows = session.execute(query.order_by(Incident.started_at.desc()).limit(limit)).all()
    return [(row[0], row[1]) for row in rows]


def incident_duration_seconds(incident: Incident, now: datetime | None = None) -> int:
    end = incident.resolved_at or now or utcnow()
    return max(0, int((end - incident.started_at).total_seconds()))
