# Testing

Release: 0.5.1

Tests collected: 358

Last full run: 2026-12-11, Python 3.13.18, PostgreSQL 16.15, Linux sandbox (see "Evidence" below).
This file is the only place that states the test count. `python scripts/check_docs.py` (run by CI) fails when the number here differs from what pytest collects.

## Run everything
```
export INCIVRA_TEST_DATABASE_URL='postgresql+psycopg://USER:PASS@127.0.0.1:5432/DBNAME'   # a throwaway PostgreSQL 16 database
pip install -r requirements.lock
ruff check . && ruff format --check .
pytest -q                          # the suite truncates tables: never point it at real data
pip-audit -r requirements.lock
python scripts/check_docs.py       # documentation matches the code
```
`USER` needs no special rights for the suite. The database-role tests create and drop a role named `incivra_app_test`, so `USER` must be allowed to create roles (a superuser or a role with CREATEROLE).

## What is covered
| Folder | Covers |
|---|---|
| `tests/unit` | URL policy, state machine, error classification, settings (including database settings given in pieces), worker metric lines and the liveness endpoint |
| `tests/integration` | API and validation, check engine against a local server, incident lifecycle, leasing under concurrency, worker end to end, worker metrics, SIGTERM shutdown in a real subprocess, retention, migrations, the unprivileged database role (what it can and cannot do) |
| `tests/security` | DNS-pinned transport, security headers, CSRF and host checks |
| `tests/infra` | Terraform wiring checked without Terraform (every module input exists, every output used exists, nothing generated into state), the plan guard rules |

## Beyond pytest
| Check | Command | What it proves |
|---|---|---|
| Release rehearsal | `OWNER_URL=postgresql://owner:pw@host:5432/postgres bash scripts/rehearse_release.sh` | Migrate as owner, run worker and API as the unprivileged role, liveness, metric line, clean SIGTERM, the role cannot change the schema |
| Workflow syntax and security | `actionlint` and `zizmor --offline .` | Workflow files are valid and free of script injection and over-broad permissions |
| Shell scripts | `shellcheck infra/scripts/*.sh scripts/*.sh` | No common shell mistakes |
| Terraform policy | `checkov -d infra --framework terraform --skip-check "$(tr -d ' \n' < infra/checkov-skips.txt)"` | No unexplained policy violations |
| Terraform format and validate | `terraform fmt -check -recursive infra`; `terraform validate` per stack | Run by CI on every change; also passed locally on 2026-12-12 |

## Evidence of the last run (2026-12-11)
- pytest: all tests passed (count above), ruff clean, `check_docs.py` clean.
- Release rehearsal: passed against PostgreSQL 16.15.
- actionlint, zizmor, shellcheck: no findings. Checkov: 431 passed, 0 failed.
- Not run, and not claimed: Docker image build, `terraform validate/plan/apply`, anything on AWS, a load test of this release (the load test in `docs/LOAD_TEST.md` is from v0.4.0).

## Evidence added since (2026-12-12 to 2026-12-17)
- 2026-12-12: image built and the Compose stack ran locally; `terraform validate` passed for the three stacks.
- CI: the `image` job builds the image and scans it with Trivy (HIGH and CRITICAL fail the job); `test` and `image` are required checks on `main`.
- 2026-12-17: dev planned, applied and smoke-tested on AWS by the pipeline, then destroyed (`docs/evidence/2026-12-17-first-dev-deploy.md`).
- Still not run: a load test of this release, a load test on AWS, a restore drill, a rollback drill, anything in prod.

Load test procedure and results: `docs/LOAD_TEST.md`.
