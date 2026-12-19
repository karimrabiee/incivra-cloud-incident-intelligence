# Project status

Release: 0.5.1

Last updated: 2026-12-18

## Summary

INCIVRA is implemented, tested and statically checked end to end: application, worker,
container image, Terraform and the deployment pipeline. The dev environment was deployed to AWS
once by the pipeline (2026-12-17), verified and destroyed the same day. **Prod has never been
deployed.** Production readiness is not declared.

| Level | State | Evidence |
|---|---|---|
| Designed | Done | `docs/architecture.md`; ADR-0001 to ADR-0013 |
| Implemented | Done | Application, worker, Dockerfile, Terraform, GitHub Actions |
| Locally tested | Done | pytest suite (count: `TESTING.md`) on PostgreSQL 16; release rehearsal script with real processes |
| Statically checked | Done | ruff, Checkov (431 passed), actionlint, zizmor, shellcheck, Terraform wiring tests |
| Container image built | Done | Built locally on 2026-12-12; CI builds it and scans it with Trivy on every change |
| Terraform validated | Done | `terraform validate` passed for the three stacks on 2026-12-12 (AWS provider 6.75.0); dev planned and applied on AWS |
| AWS tested | Dev only | One deployment, about three hours, then destroyed (`docs/evidence/2026-12-17-first-dev-deploy.md`); prod never deployed |
| Security validated | Partly | Automated SSRF, web, auth and pipeline checks; three internal reviews (`docs/infrastructure/REVIEWS.md`); no penetration test |
| Load tested | Locally, once | v0.4.0, 100 s; not repeated for this release |
| Production readiness reviewed | Partly | `docs/PRODUCTION_READINESS.md`: **not declared production ready** |

## Phases

| Phase | Scope | State |
|---|---|---|
| 0-7 | Design, skeleton, API, check engine, worker, dashboard, tests, documentation | Done (v0.1.0 to v0.4.0) |
| 8 | Docker, CI, Terraform, deploy pipeline | Written and reviewed (v0.5.0) |
| 9 | Hardening review (this release): script injection fix, plan before approval, no passwords in state, unprivileged database role, worker monitoring, lock files, documentation | Done in code (v0.5.1) |
| 10 | First real deployment to dev | Done 2026-12-17: four defects found and fixed (PRs #25, #27), destroyed the same day |
| 11 | Prod drill: TLS on a real domain, rollback drill, restore drill, alarm test, destroy | **Not started: needs a domain, your approval and a cost check** |

## Next actions (in order)
1. Pin GitHub Actions by commit SHA (19). On the next dev deployment, prove the drift fixes: a second plan with no changes, database logs arriving in the encrypted log group, and no RDS log group left after the destroy (24, 25).
2. Record the same-account decision for dev and prod as an ADR.
3. Get a domain and point it at the load balancer; ACM issues the certificate (DNS validation).
4. Prod drill day: deploy, rollback drill, restore drill, alarm test, destroy. Record the evidence.
