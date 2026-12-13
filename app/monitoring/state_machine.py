"""Monitor state transitions as a pure function (see docs/architecture.md, 'Incident lifecycle').

    PENDING/UP/FAILING --success--> UP
    PENDING/UP/FAILING --failure, count < threshold--> FAILING
    PENDING/UP/FAILING --failure, count >= threshold--> DOWN   (open incident)
    DOWN --failure--> DOWN                                     (same incident, count + 1)
    DOWN --success--> UP                                       (resolve incident)

PAUSED never reaches this function: results for disabled monitors are discarded.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.enums import MonitorStatus


@dataclass(frozen=True)
class Transition:
    status: MonitorStatus
    consecutive_failures: int
    open_incident: bool = False
    resolve_incident: bool = False
    extend_incident: bool = False


def next_state(
    current: MonitorStatus, consecutive_failures: int, is_up: bool, threshold: int
) -> Transition:
    if threshold < 1:
        raise ValueError("threshold must be >= 1")
    if current is MonitorStatus.PAUSED:
        raise ValueError("paused monitors do not take check results")

    if is_up:
        return Transition(MonitorStatus.UP, 0, resolve_incident=current is MonitorStatus.DOWN)

    failures = consecutive_failures + 1
    if current is MonitorStatus.DOWN:
        return Transition(MonitorStatus.DOWN, failures, extend_incident=True)
    if failures >= threshold:
        return Transition(MonitorStatus.DOWN, failures, open_incident=True)
    return Transition(MonitorStatus.FAILING, failures)
