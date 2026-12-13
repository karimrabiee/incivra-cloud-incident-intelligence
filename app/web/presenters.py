"""Turn numbers into the plain sentences the dashboard shows. Pure functions, unit-tested."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.schemas.stats import Overview


@dataclass(frozen=True)
class Headline:
    text: str
    tone: str  # up | failing | down | idle | empty
    note: str | None = None


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def fleet_headline(o: Overview) -> Headline:
    if o.total_monitors == 0:
        return Headline("No monitors yet", "empty", "Add a website or API to start checking it.")
    active = o.total_monitors - o.paused
    if active == 0:
        return Headline("All monitors are paused", "idle", "Resume a monitor to check it again.")
    if o.down:
        verb = _plural(o.down, "is", "are")
        return Headline(f"{o.down} of {active} monitors {verb} down", "down")
    if o.failing:
        verb = _plural(o.failing, "is", "are")
        return Headline(
            f"{o.failing} of {active} monitors {verb} failing",
            "failing",
            "Not an incident yet. One more failed check opens one.",
        )
    if o.pending == active:
        return Headline(f"Waiting for the first {_plural(active, 'check', 'checks')}", "idle")
    if o.pending:
        return Headline(
            f"{o.operational} of {active} monitors are up",
            "up",
            f"{o.pending} waiting for a first check.",
        )
    return Headline(f"{'The monitor is' if active == 1 else f'All {active} monitors are'} up", "up")


def monitor_headline(name: str, status: str) -> Headline:
    sentences = {
        "UP": (f"{name} is up", "up"),
        "DOWN": (f"{name} is down", "down"),
        "FAILING": (f"{name} is failing", "failing"),
        "PAUSED": (f"{name} is paused", "idle"),
        "PENDING": (f"{name} is waiting for its first check", "idle"),
    }
    text, tone = sentences.get(status, (name, "idle"))
    return Headline(text, tone)


def ago(moment: datetime | None, now: datetime) -> str:
    if moment is None:
        return "never"
    seconds = int((now - moment).total_seconds())
    if seconds < 5:
        return "just now"
    if seconds < 60:
        return f"{seconds} s ago"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86_400:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86_400} d ago"


def duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} s"
    minutes, _ = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h"


def interval(seconds: int) -> str:
    if seconds % 3600 == 0:
        return f"every {seconds // 3600} h"
    if seconds % 60 == 0:
        return f"every {seconds // 60} min"
    return f"every {seconds} s"


def percent(value: float | None) -> str:
    if value is None:
        return "No data"
    if value == 100:
        return "100%"
    return f"{value:.2f}%"


def ms(value: float | int | None) -> str:
    return "No data" if value is None else f"{round(value):,} ms"


ERROR_WORDS = {
    "dns": "Host name not found",
    "connect": "Connection refused",
    "timeout": "Timed out",
    "tls": "TLS certificate problem",
    "blocked": "Blocked: not a public address",
    "http_status": "Bad HTTP status",
    "protocol": "Invalid response",
}


def failure_text(kind: str | None, detail: str | None) -> str:
    """One plain description of a failure, without repeating the same words twice."""
    if kind == "http_status" and detail:
        return detail  # "HTTP 503" already says it all
    if kind == "tls" and detail:
        return detail  # carries the certificate reason
    return ERROR_WORDS.get(kind or "", kind or "Failed")


RESOLUTION_WORDS = {
    "recovered": "Recovered",
    "paused": "Closed when paused",
    "url_changed": "Closed when the URL changed",
}
