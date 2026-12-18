# INCIVRA

Incident intelligence for websites and HTTP APIs (formerly PulseWatch). You add a URL and an interval;
a background worker checks it, records every result, opens an incident after
consecutive failures and closes it on recovery. A dashboard shows the current
condition of the fleet, the last 60 checks of every monitor, response-time
charts and the incident history.

Release: 0.5.1

The repository holds the whole product: the application (FastAPI API, background worker,
PostgreSQL), a container image, the Terraform for AWS (ECS Fargate, RDS, ALB, KMS, WAF, alarms)
and the GitHub Actions pipeline that tests, plans, asks a human to approve, and deploys it.
The dev environment was deployed to AWS once by this pipeline, verified and destroyed the same
day ([evidence](docs/evidence/2026-12-17-first-dev-deploy.md)). Prod has never been deployed
(see [Status](#status)).

![Overview](docs/screenshots/overview.png)

> Screenshots use **generated demo history** written into a development
> database to show the UI in a realistic state. They are not monitoring
> results from real services. The `example-shop.com` addresses are fictitious.

## Status

Each level means something specific. Nothing is claimed above what the evidence shows.

| Level | State | Evidence |
|---|---|---|
| Designed | Done | `docs/architecture.md`, ADR-0001 to ADR-0013 in `docs/decisions/` |
| Implemented | Done | Application, worker, container image, Terraform, pipeline |
| Locally tested | Done | Automated tests on Python 3.13 and PostgreSQL 16 (count and date in [TESTING.md](TESTING.md)); a full release rehearsal with real processes (`scripts/rehearse_release.sh`) |
| Statically checked | Done | ruff, Checkov on the Terraform, actionlint and zizmor on the workflows, shellcheck on the scripts, Terraform wiring tests |
| Container image built | Done | CI builds it and scans it with Trivy on every change (a required check on `main`) |
| Terraform validated / planned / applied | Dev only | CI runs `terraform validate`; dev planned and applied through the pipeline on 2026-12-17 |
| Deployed to AWS | Dev once; prod **no** | Dev ran for about three hours, then was destroyed ([evidence](docs/evidence/2026-12-17-first-dev-deploy.md)). Costs: `docs/infrastructure/COST_AND_CLEANUP.md` |
| Production readiness | **Not declared** | See [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md) |

## Why it exists

Small teams often find out a site is down from a customer. Hosted monitoring
products exist; this project is a deliberately small, self-hostable one built to
practise doing the hard parts correctly:

- **Safe outbound requests.** Users submit URLs that the server then fetches,
  which is a server-side request forgery (SSRF) risk. INCIVRA validates the
  address it actually connects to, not just the text of the URL.
- **Correct scheduling with several workers.** Workers lease due checks through
  PostgreSQL (`FOR UPDATE SKIP LOCKED` plus a lease token), so two workers
  never check the same monitor at once and a late result can never be applied
  to a changed monitor.
- **Honest numbers.** Every figure on the dashboard comes from stored check
  results. When there is no data, the UI says "No data" instead of 100%.

## Features

- Create, edit, pause, resume and delete monitors (HTTP/HTTPS, ports 80 and 443
  by default, interval 30 s to 24 h, limit of 200 monitors).
- Status model: `PENDING`, `UP`, `FAILING` (one failure), `DOWN` (failure
  threshold reached, default 2), `PAUSED`.
- Incidents open when the threshold is reached, starting at the time of the
  *first* failure in the streak. They close when the monitor recovers, is
  paused, or has its URL changed.
- Uptime for 24 h / 7 d / 30 d, median and 95th-percentile response time, and a
  paginated check history.
- Background worker with concurrency, heartbeats, retention clean-up (35 days)
  and graceful shutdown on SIGTERM.
- Dashboard that refreshes every 15 s, works on mobile, supports dark mode and
  meets WCAG AA contrast.
- Multi-user: password login (Argon2id), server-side sessions, per-user data isolation, login throttling.
- JSON API; OpenAPI docs at `/docs` only when `INCIVRA_ENABLE_DOCS=true`.

## Architecture

```
 Browser ──HTTP──▶ API process (FastAPI, uvicorn)
                     │  monitors CRUD, stats, HTML pages
                     ▼
                 PostgreSQL  ◀── leases due checks / writes results ──  Worker process(es)
                                                                       │ thread pool
                                                                       ▼
                                                           Monitored sites (pinned, SSRF-checked)
```

The API never makes outbound requests. Only the worker does, and every one goes
through `app/monitoring/safe_transport.py`. More detail is in
[docs/architecture.md](docs/architecture.md).

| Concern | Choice |
|---|---|
| Web/API | FastAPI, Jinja2 templates, vanilla JavaScript (no build step) |
| Database | PostgreSQL (tested on 16), SQLAlchemy 2, Psycopg 3, Alembic |
| HTTP checks | httpx with a custom httpcore network backend (DNS pinning) |
| Tests | pytest, trustme (local TLS), a local HTTP target server |
| Quality | ruff (lint + format), pip-audit, Checkov, actionlint, zizmor |
| Infrastructure | Terraform 1.11+, AWS ECS Fargate, RDS PostgreSQL, GitHub Actions with OIDC |

## Repository layout

```
app/
  api/            JSON API routes and dependencies
  core/           settings, logging, security middleware, time helpers
  db/             engine, sessions, naming conventions
  models/         SQLAlchemy models and enums
  monitoring/     URL policy, SSRF-safe transport, checker, classifier, state machine
  services/       monitors CRUD, scheduling (leases), recording, incidents, stats
  web/            HTML pages, presenters, server-rendered SVG charts
  templates/      Jinja2 templates
  static/         CSS, JS, self-hosted font, favicon
migrations/       Alembic migrations
tests/            unit, integration and security tests
worker/           background worker (python -m worker)
infra/            Terraform: bootstrap, environments (dev, prod), modules, scripts
.github/          workflows (ci, deploy, infra, workflow-lint), Terraform init action, Dependabot
scripts/          check_docs.py, rehearse_release.sh
docs/             architecture, security, database, UI, ADRs, infrastructure, project records
```

## Prerequisites

- Python **3.12 or newer** (tested on 3.13)
- PostgreSQL **16** (the version tested). Versions 14+ should work but have not been tested
- A shell on Linux or macOS. Windows should work with WSL, but has not been tested

## Setup

### 1. Create the database

```bash
sudo -u postgres psql <<'SQL'
CREATE ROLE incivra LOGIN PASSWORD 'choose-a-password';
CREATE DATABASE incivra OWNER incivra;
-- Only needed to run the test suite:
CREATE DATABASE incivra_test OWNER incivra;
SQL
```

### 2. Install

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"            # or: pip install -r requirements.lock && pip install -e . --no-deps
```

### 3. Configure

```bash
cp .env.example .env               # then edit INCIVRA_DATABASE_URL
```

The app reads environment variables with the `INCIVRA_` prefix, from the
environment or from `.env`. The only required one is the database URL:

| Variable | Default | Meaning |
|---|---|---|
| `INCIVRA_DATABASE_URL` | *(required, or the parts below)* | `postgresql+psycopg://user:pass@host:5432/db` |
| `INCIVRA_DB_HOST`, `_USER`, `_PASSWORD` (`_PORT`, `_NAME`, `_SSLMODE`) | none | The same thing in pieces, used on AWS so the password can arrive as its own secret. Do not combine with `DATABASE_URL`. Defaults: port 5432, name `incivra`, sslmode `require` |
| `INCIVRA_APP_DB_USER`, `_APP_DB_PASSWORD` | none | Only for `python -m app.cli migrate`: the unprivileged role to create (see ADR-0012) |
| `INCIVRA_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host headers the API answers to (DNS-rebinding guard) |
| `INCIVRA_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `INCIVRA_CHECK_TIMEOUT_SECONDS` | `5` | Total time budget for one check |
| `INCIVRA_FAILURE_THRESHOLD` | `2` | Consecutive failures before `DOWN` and an incident |
| `INCIVRA_MIN_INTERVAL_SECONDS` / `MAX_` | `30` / `86400` | Allowed check intervals |
| `INCIVRA_MAX_MONITORS` | `200` | Hard limit on monitors |
| `INCIVRA_ALLOWED_PORTS` | `80,443` | Ports a monitor URL may use |
| `INCIVRA_ALLOW_PRIVATE_TARGETS` | `false` | **Tests and isolated labs only.** Allows private/loopback targets |
| `INCIVRA_WORKER_CONCURRENCY` | `10` | Checks run in parallel per worker |
| `INCIVRA_WORKER_POLL_SECONDS` | `2` | How often the worker looks for due checks |
| `INCIVRA_WORKER_LEASE_SECONDS` | `30` | Lease length; must be at least timeout + 10 |
| `INCIVRA_WORKER_HEARTBEAT_SECONDS` | `10` | Heartbeat period; offline after `max(30 s, 3 ×)` |
| `INCIVRA_WORKER_SHUTDOWN_GRACE_SECONDS` | `20` | Time allowed for running checks on SIGTERM |
| `INCIVRA_WORKER_HEALTH_PORT` | `8081` | Liveness endpoint on 127.0.0.1 (`/livez`); `0` turns it off |
| `INCIVRA_METRICS_DEPLOYMENT` | unset | Name such as `incivra-prod`. When set, the worker prints a CloudWatch metric line every `INCIVRA_METRICS_EVERY_SECONDS` (60) |
| `INCIVRA_RETENTION_DAYS` | `35` | Check results older than this are deleted (minimum 31, so 30-day uptime is always complete) |
| `INCIVRA_SESSION_COOKIE_SECURE` | `true` | Set `false` only for plain-http local use; keep `true` behind HTTPS |
| `INCIVRA_SESSION_IDLE_SECONDS` / `_MAX_AGE_SECONDS` | `43200` / `604800` | Idle and absolute session lifetime |
| `INCIVRA_REGISTRATION_ENABLED` | `false` | Allow `POST /api/auth/register`; otherwise create users with the CLI |
| `INCIVRA_MAX_MONITORS_PER_USER` | `50` | Per-user monitor quota (global `MAX_MONITORS` still applies) |
| `INCIVRA_LOGIN_MAX_FAILURES` / `_LOCK_SECONDS` | `5` / `900` | Failed logins before a lock, and its length |
| `INCIVRA_ENABLE_DOCS` | `false` | Serve `/docs`, `/redoc`, `/openapi.json` |
| `INCIVRA_MAX_REQUEST_BODY_BYTES` | `16384` | Larger request bodies get `413` |

### 4. Migrate

```bash
alembic upgrade head
```

### 5. Run

Two processes, in two terminals:

```bash
uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
python -m worker
```

Create the first user (run after `alembic upgrade head`), then open <http://127.0.0.1:8000>:

```bash
python -m app.cli create-user --username alice      # prompts for a password (12+ chars)
python -m app.cli set-password --username alice     # also revokes that user's sessions
python -m app.cli claim-monitors --username alice   # only when upgrading from v0.1.0:
                                                    # assigns monitors that had no owner
```

Every API route except `/health`, `/health/ready` and `/api/auth/login` requires a
session. Without HTTPS set `INCIVRA_SESSION_COOKIE_SECURE=false` (local use only).
When serving on another host name, add it to `INCIVRA_ALLOWED_HOSTS`, terminate
TLS in front of the app, and run uvicorn with `--proxy-headers --forwarded-allow-ips`
set to your proxy so the login throttle sees real client addresses.

**Renamed from PulseWatch:** environment variables now start with `INCIVRA_` (was `PULSEWATCH_`), the session cookie is `ivr_session`, and the Python package is `incivra`. Update your `.env` and any scripts; existing sessions end.

**Upgrading from v0.1.0:** stop the worker, run `alembic upgrade head` (migration `0003`
is additive; monitors keep their data and become visible once claimed with the CLI),
start the worker.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness (no database access) |
| GET | `/health/ready` | Readiness: database reachable (2 s timeout) |
| GET | `/api/monitors` | List monitors |
| POST | `/api/monitors` | Create (`name`, `url`, `interval_seconds`, `enabled`) |
| GET | `/api/monitors/{id}` | Get one |
| PATCH | `/api/monitors/{id}` | Partial update |
| DELETE | `/api/monitors/{id}` | Delete with its history |
| GET | `/api/monitors/{id}/checks?limit=50&before=<ts>` | Check history, keyset pagination via `next_before` |
| GET | `/api/monitors/{id}/stats` | Uptime 24 h/7 d/30 d, response-time percentiles |
| GET | `/api/incidents?state=open\|resolved\|all&monitor_id=&limit=` | Incidents |
| GET | `/api/stats/overview` | Fleet summary, including whether a worker is online |

State-changing requests must send `Content-Type: application/json`, and are
refused when the browser reports a cross-site origin.

```bash
curl -s -X POST http://127.0.0.1:8000/api/monitors \
  -H 'Content-Type: application/json' \
  -d '{"name":"Example","url":"https://example.com/","interval_seconds":60}'
```

Validation errors return `422` with the field and a readable message, for example
`"private, loopback and reserved addresses cannot be monitored"`.

## Tests

```bash
export INCIVRA_TEST_DATABASE_URL=postgresql+psycopg://incivra:pass@127.0.0.1:5432/incivra_test
pytest                    # full suite, about 40 s
pytest -m "not slow"      # skip the tests that wait on real timeouts
ruff check . && ruff format --check .
pip-audit
```

The suite migrates the test database itself and truncates it between tests.
**Never point it at a database whose data you want to keep.** No test touches
the public internet: HTTP checks run against a local server started by the
fixtures, and TLS tests use certificates generated by `trustme`.

| Folder | Covers |
|---|---|
| `tests/unit` | URL policy (78 cases), state machine and error classification, settings |
| `tests/integration` | API CRUD and validation, check engine against a local server, incident lifecycle, leasing under concurrency, worker end to end, SIGTERM shutdown in a real subprocess, retention |
| `tests/security` | DNS-pinned transport (private, mixed and rebinding answers; TLS checked against the host name), security headers, CSRF and host checks |
| `tests/infra` | Terraform wiring (no Terraform needed), the plan guard rules, no secrets in state |

## Uptime formula

```
uptime % = successful checks / total checks × 100   over the window
```

It is sample-based: an outage shorter than the interval can fall between two
checks. If there are no checks in the window, the result is `null` ("No data"),
never 100%. Paused periods have no checks, so they don't count either way.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `database_url ... Field required` on start | `INCIVRA_DATABASE_URL` not set and no `.env` in the working directory |
| `database_url must start with postgresql+psycopg://` | Wrong driver prefix; use `postgresql+psycopg://` |
| `400 Invalid host header` | Opened via a name not in `INCIVRA_ALLOWED_HOSTS` |
| `403` on POST/PATCH/DELETE | Cross-site request, or the request came from a page on another origin |
| `415` on POST | Body was not sent as `application/json` |
| Banner "The worker is not running" | Start `python -m worker`; check its log for database errors |
| Every check of a monitor says "Blocked" | The name resolves to a private or reserved address; this is the SSRF guard working |
| `/health/ready` returns 503 | PostgreSQL is down or unreachable; the worker backs off and retries by itself |
| Tests hang at clean-up | Another session holds a lock on the test database; it fails after 10 s with a lock timeout |

## Containers and deployment

`Dockerfile` (one non-root image: API by default, `python -m worker` for the worker, `python -m app.cli migrate` for the one-off migration), `docker-compose.yml` for a single host, and the pipeline in `.github/workflows/`.

**AWS:** `infra/` holds the Terraform. Start with `infra/README.md`, then `docs/infrastructure/RUNBOOK.md`. A release goes plan, then human approval, then apply (ADR-0011). Cost estimates and cleanup are in `docs/infrastructure/COST_AND_CLEANUP.md`; the stack is not cheap to leave running, so deploy it to test and destroy it afterwards.

Facts the deployment relies on:
- Configuration is environment-only (`INCIVRA_*`); passwords arrive as secrets and are never in Terraform state (ADR-0012).
- The migration runs once per release, before the new API and worker start. API and worker connect as an unprivileged database role.
- `/health` is liveness, `/health/ready` is readiness. The worker has no public port: its health is the container check on `127.0.0.1:8081/livez` plus the CloudWatch metrics and alarms (ADR-0013).
- Both processes handle SIGTERM; give the worker a stop timeout of at least `INCIVRA_WORKER_SHUTDOWN_GRACE_SECONDS` + 5 s.
- Set `INCIVRA_ALLOWED_HOSTS` to the public host name; terminate TLS in front.

## Documentation

- [Architecture](docs/architecture.md): components, monitoring workflow, incident lifecycle
- [Database design](docs/database-design.md): tables, indexes, constraints
- [Security](docs/security.md): threat model, controls, residual risks
- [UI design](docs/ui-design.md): visual system and why it looks the way it does
- [Decisions](docs/decisions/): ADR-0001 to ADR-0013
- [Infrastructure](infra/README.md), [runbook](docs/infrastructure/RUNBOOK.md), [cost and cleanup](docs/infrastructure/COST_AND_CLEANUP.md), [Well-Architected review](docs/infrastructure/WELL_ARCHITECTED.md), [review record](docs/infrastructure/REVIEWS.md)
- [Deployment guide](docs/DEPLOYMENT.md), [production readiness](docs/PRODUCTION_READINESS.md), [load test](docs/LOAD_TEST.md)
- [Project status](docs/project/PROJECT_STATUS.md), [implementation log](docs/project/IMPLEMENTATION_LOG.md), [known issues](docs/project/KNOWN_ISSUES.md)

## Licence

Apache License 2.0 (see [LICENSE](LICENSE)). The Bricolage Grotesque and Instrument Sans fonts in `app/static/fonts` are under
the SIL Open Font Licence (`OFL-Bricolage-Grotesque.txt`, `OFL-Instrument-Sans.txt`).

## Operations

- `GET /metrics`: Prometheus text, enabled only when `INCIVRA_METRICS_TOKEN` (16+ chars) is set; send `Authorization: Bearer <token>`. Aggregate numbers only. Includes `incivra_workers_alive`, `incivra_scheduler_lag_seconds` and `incivra_seconds_since_last_check`.
- `INCIVRA_INCIDENT_RETENTION_DAYS` (default 365) purges old resolved incidents; `GET /api/incidents?before=<started_at>` pages through history.
- Readiness status, load-test evidence and runbook: `docs/PRODUCTION_READINESS.md`, `docs/LOAD_TEST.md`, `docs/infrastructure/RUNBOOK.md`. The project is **not declared production ready**.
