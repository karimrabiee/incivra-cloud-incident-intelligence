"""Server-side SVG geometry. No chart library, nothing loaded from a CDN.

Templates only place the shapes computed here, so every mark on screen comes
from a real check result.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.schemas.stats import ResponsePoint
from app.services.stats import PULSE_LENGTH, PulseBeat

PULSE_WIDTH = 240
PULSE_HEIGHT = 28
_SLOT = PULSE_WIDTH / PULSE_LENGTH  # 4 px per check
_BAR = 3.0


@dataclass(frozen=True)
class PulseBar:
    x: float
    y: float
    height: float
    kind: str  # "up" or "down"
    label: str


def pulse_bars(beats: list[PulseBeat]) -> list[PulseBar]:
    """Newest check on the right. Height = response time; a failure is a full-height red bar."""
    times = sorted(b.response_time_ms for b in beats if b.is_up and b.response_time_ms is not None)
    # Scale to the 90th percentile so one slow outlier doesn't flatten everything.
    ceiling = max(
        times[int(len(times) * 0.9) - 1] if len(times) >= 10 else (times[-1] if times else 1), 1
    )
    offset = PULSE_LENGTH - len(beats)
    bars = []
    for index, beat in enumerate(beats):
        x = round((offset + index) * _SLOT + (_SLOT - _BAR) / 2, 2)
        stamp = beat.checked_at.strftime("%H:%M:%S UTC")
        if beat.is_up and beat.response_time_ms is not None:
            ratio = min(beat.response_time_ms / ceiling, 1.0)
            height = round(max(4.0, ratio * (PULSE_HEIGHT - 4)), 2)
            label = f"{stamp}: {beat.response_time_ms} ms, HTTP {beat.status_code}"
            bars.append(PulseBar(x, PULSE_HEIGHT - height, height, "up", label))
        else:
            reason = (
                f"HTTP {beat.status_code}" if beat.status_code else (beat.error_kind or "failed")
            )
            bars.append(PulseBar(x, 0, PULSE_HEIGHT, "down", f"{stamp}: down ({reason})"))
    return bars


@dataclass(frozen=True)
class Tick:
    pos: float
    label: str


@dataclass(frozen=True)
class ResponseChart:
    width: int
    height: int
    plot_left: int
    plot_right: int
    plot_top: int
    plot_bottom: int
    median_path: str
    p95_path: str
    y_ticks: list[Tick]
    x_ticks: list[Tick]
    points: int


def _nice_ceiling(value: float) -> float:
    if value <= 0:
        return 100.0
    exponent = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 2.5, 5, 10):
        if step * exponent >= value:
            return step * exponent
    return 10 * exponent


def _path(coords: list[tuple[float, float] | None]) -> str:
    """Polyline with gaps where an hour had no successful check."""
    parts, pen_down = [], False
    for coord in coords:
        if coord is None:
            pen_down = False
            continue
        parts.append(f"{'L' if pen_down else 'M'}{coord[0]:.1f} {coord[1]:.1f}")
        pen_down = True
    return " ".join(parts)


def response_chart(points: list[ResponsePoint], now: datetime) -> ResponseChart | None:
    """Median and p95 response time per hour over the last 24 hours."""
    usable = [p for p in points if p.median_ms is not None]
    if not usable:
        return None
    width, height = 720, 220
    left, right, top, bottom = 56, 700, 16, 188
    end = now.replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=23)
    y_max = _nice_ceiling(max(p.p95_ms or p.median_ms or 0 for p in usable) * 1.1)

    def x_of(hour: datetime) -> float:
        return left + (hour - start).total_seconds() / (23 * 3600) * (right - left)

    def y_of(ms: float) -> float:
        return bottom - ms / y_max * (bottom - top)

    by_hour = {p.hour.replace(minute=0, second=0, microsecond=0): p for p in usable}
    hours = [start + timedelta(hours=i) for i in range(24)]
    median = [
        (x_of(h), y_of(by_hour[h].median_ms)) if h in by_hour else None  # type: ignore[arg-type]
        for h in hours
    ]
    p95 = [
        (x_of(h), y_of(by_hour[h].p95_ms))
        if h in by_hour and by_hour[h].p95_ms is not None
        else None  # type: ignore[arg-type]
        for h in hours
    ]
    y_ticks = [Tick(y_of(y_max * i / 4), f"{y_max * i / 4:g} ms") for i in range(5)]
    x_ticks = [Tick(x_of(h), h.strftime("%H:00")) for h in hours[::6]] + [
        Tick(x_of(hours[-1]), hours[-1].strftime("%H:00"))
    ]
    return ResponseChart(
        width,
        height,
        left,
        right,
        top,
        bottom,
        _path(median),
        _path(p95),
        y_ticks,
        x_ticks,
        len(usable),
    )
