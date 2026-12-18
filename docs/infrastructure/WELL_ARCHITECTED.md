# AWS Well-Architected review (six pillars)

Evidence levels: **Designed** (in code, reviewed by reading) · **Statically checked** (parsed, cross-referenced, Checkov) · **AWS tested** (dev deployed once on 2026-12-17: the pipeline, network, ECS, RDS and health checks worked; see `docs/evidence/2026-12-17-first-dev-deploy.md`). Alarm delivery, WAF, rollback and restore are not AWS tested yet.

## 1. Operational excellence
- Everything is Terraform; environments differ only by values (`environments/dev|prod`).
- Deploy pipeline (ADR-0011): CI, read-only plan with a guard, human approval of the real plan, apply of that exact saved plan, migration before new code, rollout check, smoke test; rollback by redeploying an older SHA.
- Alarms to SNS, structured logs in CloudWatch, `/metrics` for Prometheus, runbook in `RUNBOOK.md`.
- Worker health (ADR-0013): liveness check that makes ECS replace a stuck task, metrics and five alarms. Gap: no egress canary (a dead NAT shows as DOWN monitors, see the NAT alarm); alarms never exercised on AWS.

## 2. Security
- Three subnet tiers; database has no internet route; tasks accept traffic only from the load balancer; outbound limited to the monitor ports, DNS and the database.
- KMS customer key for database, secrets, logs, topic; RDS TLS enforced (`rds.force_ssl`, `sslmode=require`); S3 buckets private, TLS-only.
- Tasks: non-root, read-only root filesystem, all capabilities dropped, no task role (the app calls no AWS API).
- CI: GitHub OIDC, no stored keys; plan role read-only (main, and pull requests for dev only); deploy role limited to one GitHub Environment, name-scoped resources, a permissions boundary on every role it creates, explicit denies on boundary changes and other environments.
- WAF (prod): managed rule groups, per-IP rate limit, logging with credentials redacted.
- Application layer (earlier stages): SSRF-safe transport, Argon2id, sessions, CSRF, ownership isolation.
- Database: the owner password is created and rotated by RDS; the application connects as a row-access-only role whose password never enters Terraform state (ADR-0012).
- Gaps: same AWS account for dev and prod (use separate accounts for stronger isolation); no GuardDuty/Security Hub/CloudTrail configuration (account-level, outside this stack); EC2/ECS/RDS permissions of the deploy role are region-scoped, not tag-scoped.

## 3. Reliability
- Two availability zones; API runs at least 2 tasks in prod and autoscales on CPU; ECS circuit breaker rolls back failed releases and the pipeline fails when that happens.
- RDS Multi-AZ, 14-day backups, deletion protection and final snapshot (prod); storage autoscaling.
- Worker is safe to run in several copies (database leasing); graceful 30 s stop.
- NAT gateway per zone in prod (dev shares one).
- Gaps: no restore drill, no cross-region recovery, no load test in AWS, no game-day.

## 4. Performance efficiency
- Fargate sized small and scaled by target tracking; ARM not used (image is amd64).
- One worker handled 50 checks/s locally (`docs/LOAD_TEST.md`); the numbers come from a laptop-class sandbox, not from AWS.
- S3 gateway endpoint keeps image pulls off the NAT gateway.
- Gap: no performance test on the deployed stack.

## 5. Cost optimisation
- Dev is deliberately small (single NAT, micro database, no WAF, no Container Insights) and is destroyable in one command.
- Log retention, ECR lifecycle rules and ALB log expiry bound storage growth.
- Biggest costs: NAT gateways, load balancer, Fargate, Multi-AZ database (`COST_AND_CLEANUP.md`).

## 6. Sustainability
- Right-sized Fargate tasks that scale in when idle; no idle EC2; storage lifecycle rules; dev environment can be switched off. Region choice (eu-central-1) is a variable.

## Checkov skips (CI)
Skipped on purpose, each a conscious trade-off: 1-year log retention (cost; 90 days prod), S3 access logs/event notifications/replication/versioning on the load balancer log bucket, ALB logs cannot use KMS, RDS Performance Insights/enhanced monitoring/IAM auth (small instance; password auth over TLS), secret rotation of the application role (a version number, ADR-0012), Container Insights/Multi-AZ/deletion protection/HTTPS/TLS policy (set by environment, dev is intentionally relaxed; prod enforces them by precondition), port 80 open (redirect to HTTPS), no WAF in dev, wildcard IAM on region-scoped services (documented above), pinned availability zone data source (filtered by opt-in status instead).
