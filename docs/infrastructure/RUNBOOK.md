# Infrastructure runbook

Release: 0.5.1

Dev was deployed once, on 2026-12-17, and destroyed the same day ([evidence](../evidence/2026-12-17-first-dev-deploy.md)). Prod has never been deployed, and rollback, database restore and alarm delivery are still unproven. Section H lists what to check if a first deployment fails.

## A. One-time setup (administrator)
1. Requirements: an AWS account and an administrator profile, **Terraform 1.11 or newer**, a GitHub repository for this code.
2. `infra/scripts/update-locks.sh`, then commit the three `.terraform.lock.hcl` files.
3. In GitHub create two Environments **before** the bootstrap apply, because the deploy roles trust them by name and a workflow that names a missing Environment creates it without protection: `dev` (**required reviewers**; deployment branches: main only) and `production` (**required reviewers**; deployment branches: main only). Turn on branch protection for `main` with required reviews and code owners (edit `.github/CODEOWNERS`).
4. Bootstrap. The trust policies use GitHub's immutable OIDC subject (`repo:OWNER@OWNER_ID/REPO@REPO_ID:...`); get the two numeric IDs with `gh api repos/OWNER/REPO --jq '.owner.id, .id'`. Then, from `infra/bootstrap`: `terraform init`, `terraform plan -out=bootstrap.tfplan -var github_owner=<owner> -var github_repository=<repo> -var github_owner_id=<id> -var github_repository_id=<id>` (add `-var create_oidc_provider=false` if the account already has a GitHub OIDC provider), read the plan, then `terraform apply bootstrap.tfplan`. Keep a copy of the local state file outside git. Cost: about $1 per month (the KMS key).
5. Repository variables (Settings, Secrets and variables, Actions, Variables). All are repository-level:

| Variable | Value |
|---|---|
| `AWS_REGION`, `TFSTATE_BUCKET`, `TFSTATE_KMS_KEY_ARN` | bootstrap outputs |
| `AWS_PLAN_ROLE_ARN_DEV`, `AWS_PLAN_ROLE_ARN_PROD` | bootstrap outputs (read-only plan roles) |
| `AWS_DEPLOY_ROLE_ARN_DEV`, `AWS_DEPLOY_ROLE_ARN_PROD` | bootstrap outputs (used only after approval) |
| `ALERT_EMAILS_DEV`, `ALERT_EMAILS_PROD` | optional, JSON on one line: `["ops@example.com"]`. Each address must confirm the SNS subscription email |
| `CERTIFICATE_ARN_PROD`, `DOMAIN_NAME_PROD` | production only: ACM certificate (same region, DNS-validated) and host name |

The workflow validates these before using them and names the missing one.

## B. First deployment (dev)
Costs money (see `COST_AND_CLEANUP.md`); approve it first.
1. Run **Deploy** by hand, environment `dev`, from `main`. A merge to `main` does not deploy: the automatic dev deploy is turned off until the AWS setup is finished.
2. **First run only creates the image repository** (the plan says so). Run **Deploy** again.
3. Second run: plan, apply (builds the image, creates everything, runs the migration, waits for the rollout, smoke-tests). Expect about 15-25 minutes (RDS).
4. Create the first user: ECS console, "Run new task", family `incivra-dev-api`, private subnets and the tasks security group from the stack outputs, command override `python,-m,app.cli,create-user,--username,YOU`, environment override `INCIVRA_NEW_PASSWORD`. Delete the task definition override afterwards. (The task already has the database settings.)
5. Open `http://<load balancer DNS name>` (dev is HTTP only). Production: point your domain at the load balancer and use HTTPS.
6. When done testing, destroy dev (section G).

## C. Normal release
Merge to `main`, then run **Deploy**, environment `dev`, by hand. Production: run **Deploy**, environment `production`, from `main`. Open the run: the **plan** job writes its report to the summary (BLOCKED, ATTENTION, all changes). When the plan job finishes, the reviewers get the approval request. **Read the ATTENTION list and the plan before approving.** After approval the exact saved plan is applied. The run fails by itself when a rule is broken, the plan changed after review, the migration fails, a rollout does not complete, or the smoke test fails.

If a rule blocks a change you really need (for example replacing a resource), change the rule or the allow-list in `infra/scripts/plan_guard.py` in a reviewed pull request; do not bypass the pipeline.

## D. Rollback
Run **Deploy** with `image_tag` set to the full 40-character SHA of a previous release (it must be in the registry). Tests are skipped and the migration is **not** run. This is safe only while every migration stays compatible with the previous release: add columns and tables first, remove them in a later release. If a migration itself was bad, restore from the automated backup (point in time) into a new instance and cut over; practise this before you need it.

## E. When an alarm fires
| Alarm | First checks |
|---|---|
| `worker-silent` | No metric from any worker for 3 minutes. ECS service events and `/incivra-<env>/worker` logs; a stuck task is replaced by its health check after about 2 minutes, so a lasting alarm means crash loops or no database |
| `worker-database-down` | RDS status and its alarms; security group between tasks and database; the worker recovers by itself |
| `scheduler-lag` | Checks are late. Worker CPU and memory alarms, database CPU and connections; add workers (`worker_count`) or lower `worker_concurrency` if the database is the limit |
| `no-recent-checks` | Worker reports but nothing completes: NAT port alarm, DNS, a crash burst (`check-crashes`), or the worker logs |
| `check-crashes` | A bug, not a down site: search worker logs for `check crashed` |
| `ecs-task-failed` (email text "ECS task stopped") | Stopped-task reason in the ECS console (image pull, secret access, out of memory) |
| `worker-not-running` | Prod only (Container Insights): no worker task exists |
| `healthy-targets-low`, `alb-own-5xx`, `unhealthy-targets` | ECS service events and `/incivra-<env>/api` logs; was there a deployment? roll back |
| `alb-5xx`, `alb-latency-p95` | API logs; database CPU and connections |
| `nat-port-errors` | Outbound checks fail in bulk; fewer concurrent checks or one NAT per zone |
| `db-cpu`, `db-connections`, `db-free-storage` | Slow statements (logged above 1 s); lower worker concurrency; bigger instance or storage |

## F. Reading `/metrics`
Token: Secrets Manager secret `incivra-<env>/metrics-token`. `curl -H "Authorization: Bearer <token>" https://<host>/metrics`. Rotate by raising `metrics_token_version` in the `app` module call and deploying.

## G. Destroy
See `COST_AND_CLEANUP.md`.

## H. First-run checks that could not be done without AWS
If the first deploy fails, look here first:
- `terraform init` says the lock file is missing or inconsistent: run `infra/scripts/update-locks.sh` and commit.
- `terraform validate` rejects `ephemeral` or `secret_string_wo`: Terraform older than 1.11 or AWS provider older than 6.0.
- `AssumeRoleWithWebIdentity` denied: workflow not run from `main`, Environment name differs from the bootstrap value (`dev`, `production`), or wrong `github_owner_id` / `github_repository_id` (compare with `gh api repos/OWNER/REPO/actions/oidc/customization/sub`).
- AccessDenied naming a service or an `rds!db-` secret: add the action to the deploy policy in `modules/github-oidc` and re-apply the bootstrap stack (KNOWN_ISSUES 20).
- Migration step fails: its last log lines are printed in the run; the CloudWatch group is `/incivra-<env>/migrate`.
- WAF log delivery permission error, an ECS task that cannot start (read the stopped-task reason), `terraform fmt` differences.
