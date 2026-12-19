# Review record

Release: 0.5.1

Both reviews were read-only reads by separate reviewers that were given the code and no conclusions. Nothing was executed against AWS and no `terraform validate` was possible (no Terraform binary or provider registry access in the authoring environment). Static evidence: all 50+ files parse, a cross-reference script found no undefined variable, local, module argument or output, and Checkov passes except for the explained skips in `WELL_ARCHITECTED.md`.

## Review 1: security and Terraform correctness
Found and fixed: pipeline could escalate to administrator through wildcard role names (now exact names, permissions boundary, deny on boundary changes); dev role reached prod and the state bucket (resources scoped per environment, KMS by tag); PR plans would fail reading secrets (read access added); every user would appear to come from the load balancer's address, breaking login throttling (API now trusts forwarded headers only from the load-balancer subnets, verified locally: a forged address is ignored); WAF log delivery policy; target group name collision on replacement; ALB `/health` blocked by the host allow-list (found earlier, fixed in the app with a test).

## Review 2: reliability, operations, cost, pipeline
Found and fixed: KMS alias creation would be denied; a rolled-back deployment looked like a success; production applied without showing a plan (saved plan, deletion guard, summary); an outage with zero healthy targets raised no alarm (added healthy-count and load-balancer 5xx alarms, NAT port alarm); first-deploy registry URL lookup; lock collisions (timeouts, read-only plan role with `-lock=false`); weak smoke test (now also `/health/ready`, resolves the real domain); no fast rollback (`image_tag` input); database connection budget (dev worker concurrency 8, alarms per instance size); final-snapshot name collision (timestamp); apply role could change other environments (explicit deny, documented as weaker than separate accounts).

Accepted and documented, not fixed: no hang detection for the worker in dev; no egress canary; same AWS account for both environments; broad region-scoped EC2/ECS/RDS rights for the deploy role; Terraform-generated database password in state (ADR-0009); `job_workflow_ref` pin is optional because support for that claim as a condition key must be verified in the target account.

## Review 3: external engineering review of 0.5.0 and the hardening that followed (2026-12-11)
Findings and what was done: see "What changed in 0.5.1" in `docs/PRODUCTION_READINESS.md` and ADR-0011, 0012, 0013.

Verified this time, by running tools: pytest on PostgreSQL 16 (all passed before and after); a full release rehearsal; Checkov (431 passed, 0 failed, including a trust-policy rewrite it caught); actionlint and shellcheck; zizmor, which reported the script injection in 0.5.0 and reports none now; Terraform wiring tests (they found an unused variable in the first draft).

Still not possible in the authoring environment: Terraform binary (so no `validate`, `plan`, lock files), Docker registry (no image build), AWS.

## Still unverified (needs a real run)
`terraform validate` and `plan` (including the ephemeral and write-only secret arguments, which need Terraform 1.11 and AWS provider 6.x); the RDS-managed secret permissions; the migration `local-exec` step; every IAM permission the deploy role actually needs (expect to add a few on first run); WAF logging; migration task networking; the whole GitHub Actions flow; restore from backup; behaviour under load in AWS.

## Review 4: first real deployment of dev (2026-12-17)
Full record: `docs/evidence/2026-12-17-first-dev-deploy.md`. Before the apply, the review board asked for an immutable OIDC subject, a KMS retag deny and validated GitHub IDs in the bootstrap (PRs #21, #23).

Verified by running on AWS: `terraform plan` and `apply` through the pipeline (OIDC, read-only plan role, approval, saved plan); the ephemeral and write-only secret arguments; the RDS-managed secret permissions, after two fixes (PRs #25, #27); the migration `local-exec` step and its task networking (exit code 0); the GitHub Actions flow from tests to smoke test; ECS, the load balancer, RDS and the alarms reaching the OK state; `destroy` (98 resources) and a check that nothing billable was left.

Found only on AWS and fixed: `secretsmanager:GetRandomPassword` missing for the CI roles; NAT gateway IDs used as `for_each` keys; `kms:DescribeKey` on the AWS managed Secrets Manager key, found with CloudTrail.

Found and still open: the RDS log group is not owned by Terraform; the parameter group shows a change on every plan (KNOWN_ISSUES 24, 25). Update 2026-12-19: both are fixed in code (issue #34), not yet proven on AWS.

Still unverified: anything in prod (TLS on a real domain, Multi-AZ, WAF and its logging); alarm delivery by email; rollback; restore from backup; behaviour under load on AWS.
