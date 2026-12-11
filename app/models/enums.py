from __future__ import annotations

from enum import StrEnum


class MonitorStatus(StrEnum):
    PENDING = "PENDING"  # enabled, not checked since creation / re-enable / URL change
    UP = "UP"
    FAILING = "FAILING"  # failed, but below the incident threshold
    DOWN = "DOWN"  # threshold reached; exactly one open incident exists
    PAUSED = "PAUSED"  # disabled by the user


class ErrorKind(StrEnum):
    DNS = "dns"
    CONNECT = "connect"
    TIMEOUT = "timeout"
    TLS = "tls"
    BLOCKED = "blocked"  # destination refused by the SSRF policy
    HTTP_STATUS = "http_status"
    PROTOCOL = "protocol"  # malformed / oversized HTTP response


class IncidentResolution(StrEnum):
    RECOVERED = "recovered"
    PAUSED = "paused"
    URL_CHANGED = "url_changed"


def sql_in(enum: type[StrEnum]) -> str:
    """Render an enum as a SQL IN list for CHECK constraints."""
    return ", ".join(f"'{member.value}'" for member in enum)
