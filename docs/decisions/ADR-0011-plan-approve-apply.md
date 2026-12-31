# ADR-0011: Plan, then approval, then apply of the saved plan

Status: accepted (2026-12-11). Supersedes ADR-0010.

**Problem.** In 0.5.0 one job did everything. The GitHub Environment "production" asked for approval before the job started, so reviewers approved before any plan existed. A `${{ inputs.image_tag }}` pasted into a shell script allowed script injection after AWS credentials were obtained.

**Decision.** `deploy.yml` has three jobs:
1. `ci` (skipped for a rollback).
2. `plan`: no Environment, so no waiting. Signs in with the **read-only plan role**, runs `terraform plan -out`, then `infra/scripts/plan_guard.py` and writes the report and the full plan to the run summary. Production uses `--strict`.
3. `apply`: has the Environment, so it **starts only after the required reviewers approve, who read the real plan**. It checks the plan file's SHA-256, builds the image, runs `terraform apply tfplan` (the saved plan, nothing recomputed), then checks the rollout and smoke-tests.

**Security rules in the workflow.** Anything typed by a person or set as a repository variable is read from an environment variable inside scripts, never pasted with `${{ }}`. `image_tag` must be a 40-character lower-case commit SHA. Checked with zizmor and actionlint (`workflow-lint.yml`).

**Migration.** A saved plan cannot be applied in two halves, so the migration is a `terraform_data` resource with a `local-exec` step (`modules/app`) that runs the ECS task and waits for it. The API and worker services depend on it: a failed migration stops the apply before any new code starts. It re-runs whenever the migration task definition changes (every image). Rollback sets `run_migrations=false`: an old image does not know a newer schema, so migrations must stay backward compatible with the previous release.

**First deployment.** The image repository must exist before the image can be pushed. When it does not, the plan is limited to the registry module and the run says so; run the workflow again to deploy.

**Plan guard.** Blocks in production: deleting or replacing anything except task definitions and the migration step; opening non-web ports to the internet; a public or unencrypted database; a database parameter group that does not force TLS; losing deletion protection; `Action: *` or administrator policies; plain-HTTP listener; key rotation off. Security-relevant changes (IAM, security groups, keys, listeners, WAF, database, secrets) are always listed first. Rules and tests: `infra/scripts/plan_guard.py`, `tests/infra/test_plan_guard.py`.

**Plan roles.** Trust only workflows on `main` (and pull requests for dev). Pull requests never get a production role: they run the workflow file from their own branch.

**Not covered.** Automatic reversal of migrations; blue/green or canary traffic shifting; the guard cannot judge every IAM or network change, so the human reading the ATTENTION list remains the control.
