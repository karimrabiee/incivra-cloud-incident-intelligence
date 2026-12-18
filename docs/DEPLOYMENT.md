# Deployment guide

Status: Compose file and pipeline are written and statically checked. The image has **not been built** where the code was written (no registry access); CI builds and scans it. The same steps were rehearsed with real processes and no Docker: `scripts/rehearse_release.sh` (migrate, worker, API, unprivileged role).

## Option A: single host with Docker Compose
1. `cp .env.example .env`, then set in `.env`:
   - `POSTGRES_PASSWORD` (required, 24+ random characters)
   - `INCIVRA_ALLOWED_HOSTS` = your public host name(s)
   - `INCIVRA_METRICS_TOKEN` (optional, 16+ characters)
   - keep `INCIVRA_SESSION_COOKIE_SECURE` unset (true); serve only over HTTPS.
2. `docker compose up -d --build` (the `migrate` service runs `alembic upgrade head` once, then api and worker start).
3. Create the first user: `docker compose run --rm api python -m app.cli create-user --username YOU`.
4. Put a TLS reverse proxy in front of `127.0.0.1:8000`. Add HSTS there.
5. Check: `curl https://HOST/health/ready`; sign in; add a monitor; confirm a check result appears.

Upgrade: back up the database, `git pull`, `docker compose up -d --build` (migrations run first). Roll back: previous image tag plus restore the backup if a migration was applied (migration 0003 downgrade drops users and ownership).

Backup: `docker compose exec db pg_dump -U incivra incivra > backup.sql`. Practise a restore before relying on it.

## Option B: AWS (dev deployed once by the pipeline on 2026-12-17; prod never deployed; needs your approval and cost review)
Follow `docs/infrastructure/RUNBOOK.md` (setup, deploy, rollback, alarms), `infra/README.md`, `COST_AND_CLEANUP.md` and `WELL_ARCHITECTED.md`. In short: ECS Fargate (API behind an ALB, worker, one-off migration), RDS PostgreSQL 16, ECR, Secrets Manager, CloudWatch alarms to SNS, GitHub Actions through OIDC with plan, approval, apply (ADR-0011).

Main cost drivers: NAT gateway, ALB, Fargate, RDS. None is free-tier guaranteed. Deploy to test, then destroy.

## Scaling and limits
API is stateless. Several workers are safe (database leasing); size PostgreSQL connections for `workers x (concurrency + 2)`. One worker with concurrency 50 handled 50 checks/s locally (`LOAD_TEST.md`).
