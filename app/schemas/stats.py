from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class UptimeWindow(BaseModel):
    window: str  # "24h", "7d", "30d"
    checks: int
    successful: int
    uptime_percent: float | None  # None when there are no checks in the window


class ResponsePoint(BaseModel):
    hour: datetime
    checks: int
    median_ms: float | None
    p95_ms: float | None


class MonitorStats(BaseModel):
    uptime: list[UptimeWindow]
    response_24h: list[ResponsePoint]


class Overview(BaseModel):
    total_monitors: int
    operational: int  # status UP
    failing: int
    down: int
    paused: int
    pending: int
    open_incidents: int
    uptime_24h: UptimeWindow
    median_response_ms_24h: float | None
    worker_last_seen_at: datetime | None
    worker_online: bool
