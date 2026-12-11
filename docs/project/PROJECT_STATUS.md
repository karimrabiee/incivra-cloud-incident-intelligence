# Project status

Release: 0.5.1

Last updated: 2026-12-11

## Summary

INCIVRA is implemented, locally tested and statically checked end to end: application, worker,
container image definition, Terraform and the deployment pipeline. **It has not been deployed to
AWS, the container image has not been built, and Terraform has not been validated by a Terraform
binary.** Production readiness is not declared.

| Level | State | Evidence |
|---|---|---|
| Designed | Done | `docs/architecture.md`; ADR-0001 to ADR-0013 |
| Implemented | Done | Application, worker, Dockerfile, Terraform, GitHub Actions |
| Locally tested | Done | pytest suite (count: `TESTING.md`) on PostgreSQL 16; release rehearsal script with real processes |
| Statically checked | Done | ruff, Checkov (431 passed), actionlint, zizmor, shellcheck, Terraform wiring tests |
| Container image built | No | No registry access where the code was written; CI builds and scans it |
| Terraform validated | No | CI runs `terraform validate`; provider lock files must be generated (`infra/scripts/update-locks.sh`) |
| AWS tested | No | Needs your cost approval |
| Security validated | Partly | Automated SSRF, web, auth and pipeline checks; three internal reviews (`docs/infrastructure/REVIEWS.md`); no penetration test |
| Load tested | Locally, once | v0.4.0, 100 s; not repeated for this release |
| Production readiness reviewed | Partly | `docs/PRODUCTION_READINESS.md`: **not declared production ready** |

## Phases

| Phase | Scope | State |
|---|---|---|
| 0-7 | Design, skeleton, API, check engine, worker, dashboard, tests, documentation | Done (v0.1.0 to v0.4.0) |
| 8 | Docker, CI, Terraform, deploy pipeline | Written and reviewed (v0.5.0) |
| 9 | Hardening review (this release): script injection fix, plan before approval, no passwords in state, unprivileged database role, worker monitoring, lock files, documentation | Done in code (v0.5.1) |
| 10 | First real deployment to dev, restore drill, lock files committed | **Not started: needs your approval and a cost check** |

## Next actions (in order)
1. Run `infra/scripts/update-locks.sh` and commit the three lock files.
2. Push to GitHub, let CI run (image build, scan, `terraform validate`). Fix what it finds.
3. Read `docs/infrastructure/COST_AND_CLEANUP.md`, approve the cost, run the bootstrap stack, configure the GitHub variables and Environments.
4. Deploy dev, verify, destroy dev. Record the evidence in `docs/infrastructure/REVIEWS.md`.
5. Only then consider production, a restore drill and an external review.
