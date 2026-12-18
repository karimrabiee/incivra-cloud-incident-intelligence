# INCIVRA infrastructure (Terraform)

Release: 0.5.1

Status: **statically checked (Checkov, wiring tests), reviewed four times; dev applied once by the pipeline on 2026-12-17 and destroyed the same day; prod never applied.** See `docs/infrastructure/REVIEWS.md` for what was and was not verified, and `docs/evidence/2026-12-17-first-dev-deploy.md` for the deployment. Needs Terraform 1.11 or newer.

## Layout

```
infra/
  bootstrap/            run once by an administrator: state bucket + GitHub OIDC roles
  environments/
    dev/                thin wrapper: values for development
    prod/               thin wrapper: values for production
  modules/
    platform/           composes everything below for one environment
    kms/ network/ registry/ database/ app/ observability/ waf/   one concern each
    github-oidc/        CI roles (used by bootstrap only)
  scripts/run-migration.sh   run by Terraform during apply (migration task)
  scripts/plan_guard.py      checks a plan against hard rules (used by the pipeline)
  scripts/update-locks.sh    creates the provider lock files you must commit
  checkov-skips.txt          policy checks skipped on purpose (reasons: docs/infrastructure/WELL_ARCHITECTED.md)
```

## How the pieces connect

```
 internet ──> ALB (public subnets) ──> API tasks (private subnets) ──> RDS PostgreSQL (database subnets)
                 │  WAF (prod)              │                              ▲
                 │                          └── worker tasks ──────────────┘   (both read secrets via KMS)
                 └─ access logs (S3)        └── outbound: NAT gateway ──> monitored websites
 ECR image ──> ECS task definitions (api, worker, migrate)         CloudWatch alarms ──> SNS ──> email
 GitHub Actions ──(OIDC, no stored keys)──> plan role (PRs) / deploy role (approved environment)
```

`environments/*` only choose values; `modules/platform` wires the modules together; each module has `variables.tf` (documented inputs), `main.tf` and `outputs.tf`.

## Setup order (details in `docs/infrastructure/RUNBOOK.md`)

0. The three `.terraform.lock.hcl` files are committed. Run `infra/scripts/update-locks.sh` only when you change the provider version, then commit the result.
1. `bootstrap/` (administrator, local state): creates the state bucket and the CI roles.
2. Set the GitHub repository variables and the two Environments listed in the runbook.
3. Run the **Deploy** workflow by hand (dev or production: plan, approval if the Environment requires it, apply). The automatic dev deploy on push to `main` is turned off until the AWS setup is finished.

## Local commands

```
terraform fmt -recursive infra
cd infra/environments/dev
cp backend.hcl.example backend.hcl   # fill in bootstrap outputs
terraform init -backend-config=backend.hcl
terraform plan -var image_tag=<40-character git sha>
```
