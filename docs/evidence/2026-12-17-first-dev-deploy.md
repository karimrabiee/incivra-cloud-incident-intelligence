# Evidence: first deployment of the dev environment (2026-12-17)

The first time INCIVRA ran on AWS. Everything below is copied from real command output taken
while the stack was running. The AWS account ID is replaced by `<account>`. The stack was
destroyed the same day (see the end of this page).

## How it was deployed

| Step | Result |
|---|---|
| Bootstrap (`infra/bootstrap`, local state, admin SSO session) | 25 resources: state bucket (versioned, SSE-KMS, public access blocked), state KMS key, GitHub OIDC provider, plan and deploy roles for dev and prod |
| GitHub repository variables | 5 (region, state bucket, state key, dev plan role, dev deploy role). Nothing for prod |
| GitHub Environments | `dev` and `production`: deployment branch `main` only, required reviewer |
| Deploy run 1 (`Deploy` workflow, manual, `main`) | Registry only: `Plan: 3 to add` (KMS key, ECR repository, lifecycle policy) |
| Deploy run 2 | `Plan: 95 to add, 0 to change, 0 to destroy`. Failed at the database (see below) |
| Deploy run 3 | `Plan: 17 to add, 1 to change, 0 to destroy`, then `Apply complete! Resources: 17 added, 1 changed, 0 destroyed.` |

No AWS access key exists anywhere: every pipeline job signs in with GitHub OIDC
(`Assuming role with OIDC`, `Authenticated as assumedRoleId ...:GitHubActions`).

## Defects found only by running against real AWS

`terraform validate`, tflint, Checkov and 358 tests were green before this day. These still
reached AWS:

| # | Found by | Error | Root cause | Fix |
|---|---|---|---|---|
| 1 | first CI plan | `not authorized to perform: secretsmanager:GetRandomPassword` | ephemeral password resources call it on every plan; the CI roles lacked it | PR #25 |
| 2 | first CI plan | `Invalid for_each argument` on `nat_port_errors` | NAT gateway ids (unknown until apply) used as `for_each` keys | PR #25: key by availability zone |
| 3 | review board, before any apply | (would fail mid-apply) | RDS creates the managed master secret with the caller's permissions | PR #25: `CreateSecret`/`TagResource` on `rds!db-*` |
| 4 | deploy run 2 | `KMSKeyNotAccessibleFault` on `CreateDBInstance` | CloudTrail: `kms:DescribeKey` AccessDenied, invoked by `rds.amazonaws.com`, on `alias/aws/secretsmanager` (an AWS managed key without the `Environment` tag the ABAC policy needs) | PR #27 |

## The running system

ECS (Fargate):

```
|  worker|  ACTIVE |  1 |  1 |  COMPLETED  |  FARGATE  |
|  api   |  ACTIVE |  1 |  1 |  COMPLETED  |  FARGATE  |
```

Load balancer target group: `8000  healthy`

RDS:

```
|  Class         |  db.t4g.micro    |
|  Encrypted     |  True            |
|  Engine        |  postgres-16.13  |
|  ManagedSecret |  active          |
|  MultiAZ       |  False           |
|  Public        |  False           |
|  Status        |  available       |
```

CloudWatch: `18 OK` alarms. One NAT gateway (`available`).

Database migration, run by Terraform as a one-off ECS task (ADR-0011):
`Migration task exit code: 0`

Pipeline checks after the rollout: `api rolloutState=COMPLETED`, `worker rolloutState=COMPLETED`,
`/health ok`, `/health/ready ok`.

## The application doing its job

A test user was created with a one-off ECS task (`python -m app.cli create-user`), because public
registration is off. Then, through the load balancer:

| Action | Response |
|---|---|
| `POST /api/auth/login` | `200` |
| Monitor `https://example.com/` every 30 s | `201`, then `UP`, 2 of 2 checks successful, median 90.5 ms, p95 112.5 ms |
| Monitor `https://does-not-exist.invalid/` | `201`, then `DOWN` after 2 failed checks (the threshold) |
| Monitor `http://169.254.169.254/latest/meta-data/` (the instance metadata address) | `422 "private, loopback and reserved addresses cannot be monitored"` (SSRF protection, ADR-0003) |

Incident opened automatically for the broken host:

```json
{"monitor_name":"broken host","first_error_kind":"dns","first_error_detail":"host name could not be resolved","failed_checks_count":2,"resolved_at":null}
```

Overview: `"total_monitors":2,"operational":1,"down":1,"open_incidents":1,"worker_online":true`

## Screenshots

| | |
|---|---|
| Incidents open and close by themselves; check history | ![incidents](img/02-monitor-incidents-and-history.png) |
| The instance metadata address is refused (SSRF protection) | ![ssrf](img/03-ssrf-metadata-address-refused.png) |
| ECS services, 1/1 running, deployment completed | ![ecs](img/04-ecs-services-running.png) |
| Load balancer target healthy | ![target](img/05-alb-target-healthy.png) |
| Target group summary | ![target group](img/06-alb-target-group-summary.png) |
| RDS available, no internet access | ![rds](img/07-rds-private-encrypted.png) |
| CloudWatch alarms. The red one is the ECS auto scaling scale-in alarm ("CPU is low"): expected at the minimum task count | ![alarms](img/08-cloudwatch-alarms.png) |
| The Deploy run: tests, image, plan, approved apply | ![deploy](img/09-github-deploy-run-success.png) |

## Cost and cleanup

Estimated about $0.17 per hour while running (NAT gateway, load balancer, RDS, two Fargate tasks),
for about three hours. Destroyed the same day from `infra/environments/dev` with a saved destroy
plan: `Plan: 0 to add, 0 to change, 98 to destroy`, then
`Apply complete! Resources: 0 added, 0 changed, 98 destroyed.`

Checked afterwards in eu-central-1: no NAT gateway, Elastic IP, load balancer, RDS instance or
snapshot, ECS cluster, ECR repository, non-default VPC or secret is left; the dev state is empty.
The dev KMS key is pending deletion (7 days). The bootstrap (state bucket, state key, roles) stays.

One leftover: the log group `/aws/rds/instance/incivra-dev/postgresql`. RDS creates it itself when
it exports logs, so Terraform never owned it and `destroy` cannot remove it. Fix: declare the log
group in Terraform with a retention period, so it is created and destroyed with the stack.
