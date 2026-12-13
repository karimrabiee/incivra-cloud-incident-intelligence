"""Two numbers that say whether monitoring is actually happening.

Used by GET /metrics and by the worker, which publishes them to CloudWatch. Both are cheap
index lookups. They answer "is work being done?", which "is the process running?" cannot.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models import Monitor

# Only monitors checked at least this often make silence suspicious: a monitor that runs
# once a day is allowed to be quiet for hours.
FREQUENT_INTERVAL_SECONDS = 300


def scheduler_lag_seconds(session: Session, now: datetime) -> float:
    """Age of the most overdue check that nobody is running. 0 when nothing is overdue."""
    overdue = session.scalar(
        select(func.max(now - Monitor.next_check_at)).where(
            Monitor.enabled.is_(True),
            Monitor.next_check_at < now,
            (Monitor.lease_expires_at.is_(None)) | (Monitor.lease_expires_at < now),
        )
    )
    return max(0.0, overdue.total_seconds()) if overdue is not None else 0.0


def seconds_since_last_check(session: Session, now: datetime) -> float:
    """Seconds since any monitor was last checked; 0 when no frequent monitor exists.

    This is the "worker alive but producing nothing" signal.
    """
    has_frequent = session.scalar(
        select(
            exists().where(
                Monitor.enabled.is_(True), Monitor.interval_seconds <= FREQUENT_INTERVAL_SECONDS
            )
        )
    )
    if not has_frequent:
        return 0.0
    newest = session.scalar(
        select(func.max(Monitor.last_checked_at)).where(
            Monitor.enabled.is_(True), Monitor.interval_seconds <= FREQUENT_INTERVAL_SECONDS
        )
    )
    if newest is None:
        # Monitors exist but none has ever been checked: count from the oldest one's creation.
        newest = session.scalar(
            select(func.min(Monitor.created_at)).where(
                Monitor.enabled.is_(True), Monitor.interval_seconds <= FREQUENT_INTERVAL_SECONDS
            )
        )
    return max(0.0, (now - newest).total_seconds()) if newest else 0.0
