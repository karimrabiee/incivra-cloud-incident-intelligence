# Architecture

## Components

```mermaid
flowchart LR
    B[Browser] -- "HTML pages, /ui fragments, JSON API" --> API
    subgraph API["API process (uvicorn + FastAPI)"]
      MW["Middleware: TrustedHost → CSRF → security headers"] --> R[Routes]
      R --> S[Services]
    end
    S -- "SQLAlchemy / Psycopg 3" --> DB[(PostgreSQL)]
    subgraph W["Worker process (python -m worker), 1..n replicas"]
      L[Loop thread: lease, heartbeat, retention] --> P[Thread pool: checks]
      P --> T[SSRF-safe transport]
    end
    L -- "lease due monitors / record results" --> DB
    T -- "HTTP(S) to validated IPs only" --> X[Monitored sites]
```

| Component | Responsibility | Never does |
|---|---|---|
| API | Monitor CRUD, validation, statistics, HTML rendering | Outbound HTTP requests |
| Worker | Leasing due checks, running them, recording results, incidents, heartbeat, retention | Serve HTTP |
| PostgreSQL | The only shared state: schedule, leases, results, incidents | — |

Both processes share the same code base (`app/`) and settings. There is no
message broker, cache or in-memory schedule: the database is the source of
truth, so several worker replicas can run without coordination (ADR-0001).

## Code layers

```
routes (app/api, app/web)   HTTP in/out, status codes, templates
   │
services (app/services)      transactions, business rules, queries
   │
monitoring (app/monitoring)  pure logic: URL policy, transport, checker, classifier, state machine
   │
models (app/models)          tables, constraints
```

`app/monitoring/state_machine.py` and `classifier.py` have no I/O, so they are
unit-tested exhaustively. Services own transactions, and routes never write SQL.

## Startup sequence

**API.** `create_app()` loads settings and fails if `INCIVRA_DATABASE_URL`
is missing or malformed. It then configures logging, installs middleware,
mounts static files and routes. The database engine is created lazily on first
use and disposed on shutdown.

**Worker.** `python -m worker` loads settings and builds its own engine, with
`pool_size = max(db_pool_size, worker_concurrency + 2)` so every check thread
plus the loop thread can hold a connection. It installs SIGTERM/SIGINT handlers,
writes a first heartbeat and enters the loop. If the database is unreachable,
the loop backs off exponentially (capped) and keeps retrying rather than
exiting.

## Monitoring workflow

```mermaid
sequenceDiagram
    participant L as Worker loop
    participant DB as PostgreSQL
    participant P as Check thread
    participant T as Target
    L->>DB: SELECT … WHERE enabled AND next_check_at <= now()<br/>AND (lease_expires_at IS NULL OR < now())<br/>FOR UPDATE SKIP LOCKED LIMIT free_slots
    L->>DB: SET lease_token, lease_expires_at = now()+30s,<br/>next_check_at = now()+interval
    L->>P: submit(monitor_id, url, lease_token)
    P->>P: validate URL syntax and policy
    P->>T: resolve once → all IPs public? → connect to that IP<br/>(TLS verified against host name, 5 s total deadline, no redirects, no body)
    T-->>P: status line + headers, or an error
    P->>DB: BEGIN, then SELECT monitor FOR UPDATE
    alt lease_token still matches
        P->>DB: INSERT check_result, apply state machine,<br/>open/update/resolve incident, clear lease, COMMIT
    else token changed (URL edited, paused, lease expired and re-leased)
        P->>DB: ROLLBACK, result discarded
    end
```

Key properties:

- **No double checks.** `SKIP LOCKED` hands disjoint rows to concurrent pollers
  (tested with 8 parallel pollers over 40 monitors).
- **No stale results.** Every lease gets a fresh UUID. Editing the URL, pausing
  or resuming clears it, so a check that was in flight for the old
  configuration is discarded when it returns (ADR-0005).
- **Crash safety.** If a worker dies, its leases expire after
  `worker_lease_seconds` and another worker picks the monitors up. On a clean
  SIGTERM, the worker stops leasing, waits up to 20 s, then releases only the
  leases whose token it still holds.
- **Bounded checks.** The 5 s deadline covers DNS, connect, TLS and reading the
  headers together, not each step separately.

### Check classification

| Outcome | `is_up` | `error_kind` |
|---|---|---|
| Status 200–399 (redirects are not followed, so 3xx counts as up) | true | — |
| Status 400–599 | false | `http_status` |
| Name does not resolve | false | `dns` |
| Connection refused or unreachable | false | `connect` |
| Deadline exceeded at any stage | false | `timeout` |
| Certificate or handshake failure | false | `tls` |
| Resolved to a non-public address, or the URL fails policy | false | `blocked` |
| Malformed response or URL | false | `protocol` |

## Incident lifecycle

```mermaid
stateDiagram-v2
    [*] --> PENDING: created
    PENDING --> UP: success
    PENDING --> FAILING: failure (below threshold)
    UP --> FAILING: failure
    FAILING --> UP: success
    FAILING --> DOWN: failures reach threshold / open incident
    PENDING --> DOWN: threshold = 1
    UP --> DOWN: threshold = 1
    DOWN --> DOWN: failure / failed_checks_count += 1
    DOWN --> UP: success / resolve incident (recovered)
    PENDING --> PAUSED: paused
    UP --> PAUSED: paused
    FAILING --> PAUSED: paused
    DOWN --> PAUSED: paused / resolve incident (paused)
    PAUSED --> PENDING: resumed
```

- The incident's `started_at` is the time of the **first** failure of the
  streak, not the check that crossed the threshold. That is when the outage
  began, as far as the samples show.
- Changing the URL resolves any open incident with `url_changed` and resets the
  monitor to `PENDING`, because results for the new address say nothing about
  the old one.
- A partial unique index guarantees at most one open incident per monitor, even
  if application code had a race.

## Uptime and response-time statistics

```
uptime % = count(is_up) / count(*) × 100    for checks with checked_at in [now − window, now]
```

- Windows: 24 h, 7 d, 30 d. If there are no rows, the result is `null` and the UI shows "No data".
- Response-time median and p95 use `percentile_cont` over checks that received
  an HTTP response (including 4xx/5xx). Checks that timed out or failed to
  connect have no response time and are left out.
- Results older than `retention_days` (35, minimum 31) are deleted in batches of 5000, so the
  30-day window is the longest that is meaningful.

Known limitations of these numbers are listed in
[KNOWN_ISSUES.md](project/KNOWN_ISSUES.md).

## Dashboard rendering

Pages are rendered on the server with Jinja2. Charts are SVG generated in
Python (`app/web/charts.py`), so the page needs no chart library and works with
a strict Content-Security-Policy. `app/static/js/app.js` re-fetches the
`/ui/overview` or `/ui/monitors/{id}` fragment every 15 s and swaps it in with
`DOMParser`/`replaceChildren`, never `innerHTML` with strings. Form dialogs post
JSON to the API (ADR-0004).
