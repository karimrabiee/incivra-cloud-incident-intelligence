# ADR-0013: How the worker proves it is working

Status: accepted (2026-12-11)

**Problem.** An ECS task in state RUNNING does not mean checks are executed: the loop can be stuck, the database unreachable, or work late.

**Decision.** Four signals, none needing AWS code in the application or a task role:
1. **Liveness.** The worker answers `GET /livez` on 127.0.0.1:8081 only while its main loop turned in the last 120 s. The ECS container health check calls it, so ECS replaces a stuck task. A database outage does not fail it (replacing tasks would not help).
2. **Metrics.** Once a minute the worker prints one JSON line in CloudWatch Embedded Metric Format (namespace `Incivra/Worker`): `LoopAlive`, `DatabaseUp`, `SchedulerLagSeconds`, `SecondsSinceLastCheck`, `ChecksRecorded`, `CheckCrashes`, `ChecksInFlight`. CloudWatch Logs turns them into metrics.
3. **Alarms** (`modules/observability`): worker silent (no report, 3 of 5 min), database down, scheduler lag over 120 s, no check for 10 min while a monitor with interval of 5 min or less exists, crash bursts. The existing task-count alarm stays (Container Insights, optional).
4. **Task failure events.** An EventBridge rule sends `TaskFailedToStart` and `EssentialContainerExited` stops to the alert topic.

`GET /metrics` has the same numbers for Prometheus (`incivra_seconds_since_last_check` is new).

**Cost.** About seven custom metrics per environment, in the order of a few dollars per month, plus a few log lines. See `COST_AND_CLEANUP.md`.

**Limits.** Alarms were never exercised on AWS. `SecondsSinceLastCheck` ignores installations whose monitors all run slower than every 5 minutes.
