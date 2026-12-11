# Local load test (v0.4.0)

Status: **locally load tested once**. Not a soak test, not a cloud test. Numbers describe this sandbox only.

## Environment
- 2 vCPU, 8 GB RAM Linux container; PostgreSQL 16.15 on the same host; Python 3.13.18.
- One API process (`uvicorn`), one worker (`INCIVRA_WORKER_CONCURRENCY=50`), load generator and target HTTP server all on the same 2 CPUs (so API latency is pessimistic).
- Target: local Python threaded server, 5-40 ms response time, 5% HTTP 500.
- Monitors: 1500, interval 30 s, inserted directly into the database (the 50-per-user quota is bypassed on purpose). Required `INCIVRA_ALLOW_PRIVATE_TARGETS=true`, a lab-only setting.
- API load: 10 signed-in clients looping over `/api/monitors`, `/api/incidents`, `/ui/overview`, `/health/ready` every 0.5 s.
- Duration: 100 s.

## Results
| Measure | Before fix | After fix |
|---|---|---|
| Checks recorded / expected | 2453 / 5000 | 5222 / 5000 (initial burst included) |
| Max scheduler lag | 35 s | 1.3 s |
| API 5xx or exceptions | 0 | 0 |
| API latency p50 / p95 / p99 | 178 / 590 / 774 ms | 268 / 907 / 1229 ms |
| Worker CPU (max) / memory | 20% / 163 MB | 43% / 172 MB |
| API CPU (max) / memory | 85% / 227 MB | 78% / 248 MB |

Bottleneck found: the worker waited a full poll interval after each batch (cap = 50 / 2 s = 25 checks/s). Fixed in `worker/runner.py` (`BUSY_POLL_SECONDS`).

## Limits of this evidence
- API latency is dominated by the heavy overview page with 1500 monitors on a shared 2-CPU box; a realistic user owns far fewer (quota 50).
- Worker memory rose from 137 MB to 172 MB over 100 s; not observed to plateau. A soak test is required.
- Single worker only; lease contention between workers not load tested.
- Reproduce: start PostgreSQL, set the variables above, run API and `python -m worker`, insert monitors, observe `/metrics` (`incivra_scheduler_lag_seconds`).
