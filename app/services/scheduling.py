"""Database-driven scheduling: safe with any number of worker processes.

Workers never keep a schedule in memory. Each poll *leases* due monitors with
``FOR UPDATE SKIP LOCKED``: two workers polling at the same moment get disjoint
sets of rows, so a monitor is never checked twice in the same cycle.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.models import Monitor


@dataclass(frozen=True)
class LeasedCheck:
    monitor_id: uuid.UUID
    url: str
    lease_token: uuid.UUID


def lease_due_monitors(session: Session, *, limit: int, lease_seconds: int) -> list[LeasedCheck]:
    """Claim up to ``limit`` due monitors and push their next_check_at forward."""
    if limit <= 0:
        return []
    now = utcnow()
    with session.begin():
        rows = session.execute(
            select(Monitor.id, Monitor.url, Monitor.interval_seconds)
            .where(
                Monitor.enabled.is_(True),
                Monitor.next_check_at <= now,
                or_(Monitor.lease_expires_at.is_(None), Monitor.lease_expires_at < now),
            )
            .order_by(Monitor.next_check_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        leased = []
        for row in rows:
            token = uuid.uuid4()
            session.execute(
                update(Monitor)
                .where(Monitor.id == row.id)
                .values(
                    lease_expires_at=now + timedelta(seconds=lease_seconds),
                    lease_token=token,
                    next_check_at=now + timedelta(seconds=row.interval_seconds),
                )
            )
            leased.append(LeasedCheck(row.id, row.url, token))
    return leased


def release_leases(session: Session, leases: list[LeasedCheck]) -> None:
    """Hand unfinished checks back so another worker can run them immediately.

    Matching on the token means a lease that already finished (or was replaced)
    in the meantime is left alone.
    """
    if not leases:
        return
    with session.begin():
        session.execute(
            update(Monitor)
            .where(Monitor.lease_token.in_([lease.lease_token for lease in leases]))
            .values(lease_expires_at=None, lease_token=None, next_check_at=utcnow())
        )
