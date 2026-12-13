# Database design

PostgreSQL. Every timestamp is `timestamptz` and every connection is opened with
`timezone=UTC`, so values come back in UTC regardless of the server setting.
Schema changes go through Alembic only (`migrations/versions/`). The test
`test_models_match_migrations` fails if the models and the migrations drift
apart.

## Entity relationships

```mermaid
erDiagram
    monitors ||--o{ check_results : "has (ON DELETE CASCADE)"
    monitors ||--o{ incidents : "has (ON DELETE CASCADE)"
    worker_heartbeats

    monitors {
        uuid id PK
        varchar(100) name
        varchar(2048) url
        int interval_seconds
        bool enabled
        varchar(16) status
        int consecutive_failures
        timestamptz next_check_at
        timestamptz lease_expires_at
        uuid lease_token
        timestamptz last_checked_at
        timestamptz created_at
        timestamptz updated_at
    }
    check_results {
        uuid id PK
        uuid monitor_id FK
        timestamptz checked_at
        bool is_up
        smallint status_code
        int response_time_ms
        varchar(16) error_kind
        varchar(300) error_detail
    }
    incidents {
        uuid id PK
        uuid monitor_id FK
        timestamptz started_at
        timestamptz resolved_at
        varchar(16) resolution
        varchar(16) first_error_kind
        varchar(300) first_error_detail
        int failed_checks_count
    }
    worker_heartbeats {
        varchar(64) worker_id PK
        varchar(255) hostname
        timestamptz started_at
        timestamptz last_seen_at
    }
```

## Constraints

The database enforces the invariants itself, so a bug in application code
cannot write an impossible state.

| Table | Constraint | Rule |
|---|---|---|
| monitors | `name_not_blank` | Name is not empty after trimming |
| monitors | `url_http_scheme` | URL starts with `http://` or `https://` |
| monitors | `interval_range` | 10 s to 7 days (the API applies the tighter 30 s to 24 h) |
| monitors | `status_valid` | One of the five statuses |
| monitors | `disabled_means_paused` | `enabled OR status = 'PAUSED'` |
| monitors | `lease_complete` | `lease_token` and `lease_expires_at` are both set or both null |
| check_results | `error_matches_result` | Up results have no error kind; down results always have one |
| check_results | `status_code_range` | 100 to 599 when present |
| incidents | `resolution_iff_resolved` | `resolved_at` and `resolution` are both set or both null |
| incidents | `resolved_after_start` | `resolved_at >= started_at` |
| incidents | `uq_incidents_one_open_per_monitor` | Partial unique index: one open incident per monitor |

## Indexes and the queries they serve

| Index | Query |
|---|---|
| `ix_monitors_due (next_check_at) WHERE enabled` | Scheduler: due monitors (small, hot, partial) |
| `ix_check_results_monitor_time (monitor_id, checked_at)` | History pages, pulse strip, uptime windows, latest check per monitor (LATERAL) |
| `ix_check_results_checked_at (checked_at)` | Retention deletes by age |
| `ix_incidents_monitor_started (monitor_id, started_at)` | Per-monitor incident list; makes `ON DELETE CASCADE` fast |
| `ix_incidents_started_at (started_at)` | Recent incidents across monitors |

## Sizing

At the defaults (200 monitors, 60 s interval, 35-day retention) the table holds
about 200 × 1440 × 30 ≈ 8.6 million check results. Each row is under 100 bytes
plus index entries, so a few GB at the limit. This is an estimate from the
schema, not a measurement. Shorter intervals scale it linearly.

## Migrations

| Revision | Change |
|---|---|
| `0001` initial schema | All four tables, constraints and indexes |
| `0002` lease token | Adds `monitors.lease_token`, clears existing leases, adds `lease_complete`. Downgrade removes both |

Run `alembic upgrade head` before starting new API or worker versions.
`alembic downgrade -1` reverses the last revision.
