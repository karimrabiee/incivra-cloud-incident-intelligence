# ADR-0007: Session-based authentication, per-user ownership, configuration versions

- Status: Accepted
- Date: 2026-12-09
- Supersedes: ADR-0006

## Decision

- **Users and sessions in PostgreSQL** (`users`, `user_sessions`, `auth_throttle`); no new infrastructure. Opaque random cookie token, stored as SHA-256, `HttpOnly`, `SameSite=Strict`, `Secure` by default. Chosen over JWT because sessions must be revocable (logout, password change, deactivation).
- **Argon2id via `argon2-cffi`** (one new, mature dependency). The standard library offers only scrypt with awkward memory limits; PBKDF2 is weaker.
- **Ownership:** `monitors.owner_id`; incidents and results inherit it through the monitor. Foreign ids answer `404`. Pre-existing monitors keep `owner_id NULL` (invisible) until `python -m app.cli claim-monitors`; the column stays nullable so the migration is non-destructive.
- **Invite-only by default** (CLI creates users): an open registration form on a service that makes outbound requests is an abuse vector. Open registration is a setting, bounded by per-user quotas.
- **Configuration versions:** `monitors.config_version` rises when the URL changes; every result stores the version it ran under; `monitor_revisions` records the URL per version. Statistics only use the current version; raw history stays and is labelled.
- **Retention** must exceed the 30-day statistics window (default 35, minimum 31).

## Consequences

- Downgrading migration 0003 drops ownership, users and versions (data rows survive).
- Behind a reverse proxy, uvicorn needs `--proxy-headers` so the per-IP throttle sees client addresses.
- No MFA or password-reset flow yet (see `KNOWN_ISSUES.md`).
