"""Persist one check outcome: result row + monitor state + incident, in ONE transaction."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from app.models import CheckResult, IncidentResolution, Monitor, MonitorStatus
from app.monitoring.checker import CheckOutcome
from app.monitoring.state_machine import next_state
from app.services import incidents

logger = logging.getLogger(__name__)


def record_outcome(
    session: Session,
    monitor_id: uuid.UUID,
    outcome: CheckOutcome,
    *,
    lease_token: uuid.UUID,
    threshold: int,
) -> bool:
    """Store an outcome. Returns False when it was discarded.

    The monitor row is locked (SELECT ... FOR UPDATE), so two results for the same
    monitor are applied one after the other, never interleaved.

    A result is discarded unless the monitor still carries the lease token this
    check was started with. The token changes or disappears when, while the
    request was in flight, the monitor was deleted, disabled, re-enabled, had its
    URL changed, or its lease expired and another worker took it over.
    """
    with session.begin():
        monitor = session.get(Monitor, monitor_id, with_for_update=True)
        if monitor is None or not monitor.enabled or monitor.lease_token != lease_token:
            logger.info("discarding stale result monitor_id=%s", monitor_id)
            return False

        session.add(
            CheckResult(
                monitor_id=monitor.id,
                config_version=monitor.config_version,
                checked_at=outcome.checked_at,
                is_up=outcome.is_up,
                status_code=outcome.status_code,
                response_time_ms=outcome.response_time_ms,
                error_kind=outcome.error_kind.value if outcome.error_kind else None,
                error_detail=outcome.error_detail,
            )
        )
        session.flush()

        transition = next_state(
            MonitorStatus(monitor.status), monitor.consecutive_failures, outcome.is_up, threshold
        )
        if transition.open_incident:
            assert outcome.error_kind is not None
            incidents.open_incident(
                session,
                monitor.id,
                started_at=incidents.streak_started_at(
                    session, monitor.id, transition.consecutive_failures
                ),
                error_kind=outcome.error_kind.value,
                error_detail=outcome.error_detail,
                failed_checks=transition.consecutive_failures,
            )
            logger.warning("incident opened monitor_id=%s", monitor.id)
        elif transition.extend_incident:
            open_one = incidents.get_open_incident(session, monitor.id)
            if open_one is not None:
                open_one.failed_checks_count += 1
        elif transition.resolve_incident:
            incidents.resolve_open_incident(
                session, monitor.id, at=outcome.checked_at, resolution=IncidentResolution.RECOVERED
            )
            logger.info("incident resolved monitor_id=%s", monitor.id)

        monitor.status = transition.status.value
        monitor.consecutive_failures = transition.consecutive_failures
        monitor.last_checked_at = outcome.checked_at
        monitor.lease_expires_at = None
        monitor.lease_token = None
    return True
