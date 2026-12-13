"""CloudWatch metric lines and the liveness endpoint."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from worker import telemetry


def test_metric_line_is_valid_embedded_metric_format() -> None:
    line = telemetry.metric_line(
        "incivra-prod", {"LoopAlive": 1, "SchedulerLagSeconds": 12.5}, now_ms=1_700_000_000_000
    )
    assert "\n" not in line  # one line = one log event
    doc = json.loads(line)
    directive = doc["_aws"]["CloudWatchMetrics"][0]
    assert doc["_aws"]["Timestamp"] == 1_700_000_000_000
    assert directive["Namespace"] == "Incivra/Worker"
    assert directive["Dimensions"] == [["Deployment"]]
    assert directive["Metrics"] == [
        {"Name": "LoopAlive", "Unit": "Count"},
        {"Name": "SchedulerLagSeconds", "Unit": "Seconds"},
    ]
    # Every declared metric has a value, and the dimension value is a top-level member.
    assert doc["Deployment"] == "incivra-prod"
    assert doc["LoopAlive"] == 1
    assert doc["SchedulerLagSeconds"] == 12.5


def test_unknown_metric_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown"):
        telemetry.metric_line("x", {"Nope": 1})


def test_emit_prints_nothing_but_the_json(capsys: pytest.CaptureFixture[str]) -> None:
    telemetry.emit("incivra-dev", {"LoopAlive": 1})
    out = capsys.readouterr().out
    assert out.endswith("\n")
    assert json.loads(out)["Deployment"] == "incivra-dev"


def _get(port: int, path: str = "/livez") -> int:
    try:
        return urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2).status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_liveness_is_200_while_the_loop_turns_and_503_when_it_stalls() -> None:
    liveness = telemetry.Liveness()
    server = telemetry.serve_liveness(liveness, port=18081, max_age=0.3)
    assert server is not None
    try:
        assert _get(18081) == 200
        assert _get(18081, "/other") == 503  # only /livez is a health endpoint
        import time

        time.sleep(0.5)
        assert _get(18081) == 503  # nobody called touch(): the worker is stuck
        liveness.touch()
        assert _get(18081) == 200
    finally:
        server.shutdown()
        server.server_close()


def test_port_zero_disables_the_endpoint() -> None:
    assert telemetry.serve_liveness(telemetry.Liveness(), port=0, max_age=1) is None


def test_a_busy_port_does_not_crash_the_worker() -> None:
    first = telemetry.serve_liveness(telemetry.Liveness(), port=18082, max_age=1)
    assert first is not None
    try:
        assert telemetry.serve_liveness(telemetry.Liveness(), port=18082, max_age=1) is None
    finally:
        first.shutdown()
        first.server_close()
