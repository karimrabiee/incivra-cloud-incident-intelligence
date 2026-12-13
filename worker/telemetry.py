"""How the worker proves it is working, without calling any AWS API.

1. Liveness: a tiny HTTP endpoint on 127.0.0.1 that answers 200 only while the main loop is
   still turning. The ECS container health check calls it, and ECS replaces a task that stops
   answering. This catches a worker that is running but stuck.
2. Metrics: once a minute the worker prints one JSON line in CloudWatch "Embedded Metric
   Format". CloudWatch turns that log line into metrics by itself, so the task needs no AWS
   permissions and the application stays free of AWS code. Alarms (Terraform, observability
   module) watch those metrics.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

logger = logging.getLogger("worker.telemetry")

NAMESPACE = "Incivra/Worker"
DIMENSION = "Deployment"  # for example "incivra-prod"

# metric name -> CloudWatch unit
METRIC_UNITS = {
    "LoopAlive": "Count",
    "DatabaseUp": "Count",
    "SchedulerLagSeconds": "Seconds",
    "SecondsSinceLastCheck": "Seconds",
    "ChecksRecorded": "Count",
    "CheckCrashes": "Count",
    "ChecksInFlight": "Count",
}


class Liveness:
    """Remembers when the main loop last made progress."""

    def __init__(self) -> None:
        self._last = time.monotonic()

    def touch(self) -> None:
        self._last = time.monotonic()

    def age(self) -> float:
        return time.monotonic() - self._last


def serve_liveness(liveness: Liveness, *, port: int, max_age: float) -> ThreadingHTTPServer | None:
    """Start the endpoint in a background thread. Returns None when disabled or port is taken."""
    if port == 0:
        return None

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            healthy = self.path == "/livez" and liveness.age() <= max_age
            self.send_response(200 if healthy else 503)
            self.end_headers()
            self.wfile.write(b"ok" if healthy else b"stalled")

        def log_message(self, format: str, *args: object) -> None:
            return  # health checks every 30 s would drown the real logs

    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        logger.warning("liveness port %s is busy; the endpoint is disabled", port)
        return None
    threading.Thread(target=server.serve_forever, name="liveness", daemon=True).start()
    return server


def metric_line(deployment: str, values: dict[str, float], *, now_ms: int | None = None) -> str:
    """One CloudWatch Embedded Metric Format line (a single JSON object, no prefix)."""
    unknown = set(values) - set(METRIC_UNITS)
    if unknown:
        raise ValueError(f"unknown metrics: {sorted(unknown)}")
    document = {
        "_aws": {
            "Timestamp": now_ms if now_ms is not None else int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": NAMESPACE,
                    "Dimensions": [[DIMENSION]],
                    "Metrics": [{"Name": name, "Unit": METRIC_UNITS[name]} for name in values],
                }
            ],
        },
        DIMENSION: deployment,
        **values,
    }
    return json.dumps(document, separators=(",", ":"))


def emit(deployment: str, values: dict[str, float]) -> None:
    # Straight to stdout, bypassing the logger: CloudWatch only parses a line that is pure JSON.
    sys.stdout.write(metric_line(deployment, values) + "\n")
    sys.stdout.flush()
