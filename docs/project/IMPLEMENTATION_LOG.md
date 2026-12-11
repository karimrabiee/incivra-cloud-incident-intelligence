# Implementation log

Only results that were actually executed are recorded here. The environment
was a Linux workspace with Python 3.13.18 and PostgreSQL 16.15, installed
natively. No cloud resources were used.

## 2026-12-07: Phases 0 to 5

- Design approved with these defaults: English LTR UI; Python ≥ 3.12; native
  PostgreSQL; INCIVRA replaces the earlier training app.
- **Transport spike** (before building on it): a custom httpcore backend with
  a fake resolver. It verified that the connection goes to the validated IP,
  TLS is verified against the host name (a wrong-name certificate is rejected),
  and private or mixed DNS answers are refused. Result: the approach works and
  became ADR-0003.
- Built the skeleton, models, migration 0001, services, API, worker and UI.
- Issues found and fixed while building:
  - `ssl.SSLError` has no `.reason` on some paths, so the classifier uses `getattr`.
  - Timestamps came back as `+02:00` from the server's time zone. Every
    connection now sets `timezone=UTC`.
  - The test suite hung: a test left a session idle in a transaction, which
    blocked `TRUNCATE`. Fixed the test, and the cleanup fixture now sets a 10 s
    lock timeout so it fails instead of hanging.
  - A template variable shadowed a macro (`pulse`) and was renamed to `beats`.
- UI direction changed after design review: the first palette and ledger
  layout read as generic generated UI (see `docs/ui-design.md`).
- Contrast fixes: dark-mode primary button 2.6:1 → `--on-accent`; secondary
  text 3.88:1 → `#59626f` (5.2:1).
- First full run: 188 passed. `pip-audit`: no known vulnerabilities. Ruff clean.

## 2026-12-08: Phase 6, independent review

An independent reviewer (a separate agent that had not written the code) was
given the code base. Its findings and what was done about them:

| # | Severity | Finding | Fix | Test |
|---|---|---|---|---|
| 1 | High | A late result for an old URL could be recorded against the new URL and open a false incident | Lease token (ADR-0005), migration 0002 | `test_old_url_result_cannot_land_on_new_url`, `test_result_without_matching_lease_is_discarded` |
| 2 | Medium | Some syntactically odd URLs (`xn--zz`, `a..com`, `☃.com`, `1.2.3.4.5`, `host:`) passed validation and then raised in every check | Strict host syntax check in the URL policy; the checker records `protocol` instead of raising | 7 new rejection cases; `test_unparseable_url_is_recorded_not_raised` |
| 3 | Medium | DNS resolution used a small pool that slow names could exhaust | Dedicated resolver pool of 64, bounded by the check deadline | Covered by the transport tests; a residual risk is listed in KNOWN_ISSUES |
| 4 | Low | `fec0::/10` and `192.88.99.0/24` were not blocked | Added | 2 new rejection cases |
| 5 | Low | Uptime mixes history across a URL change; the 30-day window is limited by retention | Documented | KNOWN_ISSUES |
| 6 | Low | Worker offline threshold ignored a custom heartbeat; long purges delayed heartbeats | `max(30 s, 3 × heartbeat)`; heartbeat between purge batches | `test_worker_offline_threshold_scales_with_heartbeat` |
| 7 | Low | Shutdown could reschedule checks that had already finished; monitor limit had a race | Token-based release; advisory lock on create | `test_release_leases_leaves_finished_checks_alone` |
| 8 | Low | Generic 500 responses lacked security headers | Headers added in the exception handler | Asserted in `test_internal_errors_are_generic` |
| 9 | Low | Worker DB pool could be smaller than its thread count | `pool_size = max(db_pool_size, concurrency + 2)` | Review only |

Also added: a config validator so `worker_lease_seconds ≥ check_timeout_seconds + 10`.

While writing the documentation, each security claim was checked against the
tests. Two claims had no test, so tests were added:
- `test_dripping_headers_hit_the_total_deadline`: a server that sends one header byte every 0.4 s is stopped at the 1.5 s total deadline;
- security headers on generic 500 responses.

## Fresh-install walkthrough, 2026-12-08

The README was followed from scratch: a new virtual environment, a new empty
database, and only the documented commands.

- **Found:** `pip install -e ".[dev]"` failed: setuptools refused the flat layout
  (`app`, `worker`, `migrations`). Earlier runs had used a pre-built
  environment, so this was not visible. **Fixed:** added `[build-system]`,
  explicit package discovery (`app*`, `worker*`), package data for templates
  and static files, and an SPDX licence string.
- After the fix: install OK; `alembic upgrade head` ran 0001 → 0002; `/health/ready`
  returned `{"status":"ready","database":"ok"}`; a monitor was created; the
  metadata address was rejected with `422`; the worker came online and recorded
  a real check. That check was `dns` / "host name could not be resolved"
  because this workspace has no public DNS, which is also why no up-result
  from a real public site is claimed anywhere. The dashboard returned `200`.
- The full suite was run again in the fresh environment: 205 passed.

## Final verification, 2026-12-08

```
$ ruff check . && ruff format --check .
All checks passed!
74 files already formatted

$ pytest
205 passed, 1 warning in 17.46s
  slowest: test_sigterm_graceful_shutdown 5.60s (real subprocess, SIGTERM)

$ pip-audit
No known vulnerabilities found
```

Tests by file: unit/test_url_policy 78, unit/test_state_machine_and_classifier 44,
unit/test_config 8, integration/test_api_monitors 16,
integration/test_engine_and_incidents 17, integration/test_health_and_db 7,
integration/test_worker 6, security/test_ssrf_transport 19,
security/test_http_security 10.

The one warning comes from the test client (Starlette deprecating its httpx-based
TestClient). It does not affect the application; see KNOWN_ISSUES.

Manual checks in a browser (Chromium via Playwright, with generated demo
history): overview, detail page, add-monitor dialog rejecting
`http://169.254.169.254/latest`, a 390 px mobile viewport (no horizontal
scroll), and dark mode. No console errors other than the expected `422` from
the rejected URL. No CSP violations.

## Not done

- No load or soak test. Capacity figures in ADR-0002 are calculated, not measured.
- No test on PostgreSQL versions other than 16, or on macOS or Windows.
- No deployment of any kind.

## 2026-12-09 — v0.2.0: authentication, isolation, data integrity

Audit of v0.1.0 found: no authentication (blocking), results mixed across URL changes, retention equal to the 30-day window, `HTTPS://` URLs accepted then rejected by the DB constraint (HTTP 500), port `:0` bypassing the port allow-list, unbounded request bodies, always-on `/docs`.
Implemented: users/sessions/throttle (migration 0003), per-user ownership on every route, config versions, scheme normalisation and port 0 rejection, 16 KiB body limit, docs off by default, worker survives unexpected loop errors, `no-store` on all dynamic pages.
Found while testing: logout posted without a JSON body was rejected by the CSRF middleware (UI bug), fixed.
Evidence: `pytest` 240 passed (PostgreSQL 16.15, Python 3.13.18); ruff clean; pip-audit: no known vulnerabilities; API + worker + browser sign-in/out smoke-tested locally. Not done: load test, deployment, metrics endpoint, DNS pool isolation.

## 2026-12-09 — v0.4.0: operability and capacity

Added: DNS isolation (`LookupManager`), `GET /metrics`, incident retention, `before` pagination on `/api/incidents`, 12 tests (249 total).
Found by the load test: the worker slept a full poll interval (2 s) after every batch, capping throughput at concurrency/poll = 25 checks/s; with 1500 monitors at 30 s (50 checks/s) it recorded about half the expected checks. Fix: poll again after 0.25 s whenever work was dispatched. Re-run: 5222 checks recorded for 5000 expected, max scheduler lag 1.3 s.
Evidence: `pytest` 249 passed; ruff clean; pip-audit clean. Not done: soak test, multi-worker run, deployment.

## 2026-12-09 — deployment files
Added Dockerfile, .dockerignore, docker-compose.yml, CI workflow, docs/DEPLOYMENT.md. Not built (no registry access in sandbox). Verified instead: runtime-only venv + image file layout runs migrations, API and worker. Tests 249 passed.

## 2026-12-10 - v0.5.0: infrastructure as code
Added Terraform (bootstrap, 9 modules, dev/prod), deploy and infra workflows, migration script, ADR-0008 to 0010, `docs/infrastructure/`. Found and fixed in the app: `/health` was rejected by the host allow-list when probed by IP (would have failed every ALB health check); test added (250 tests).
Two independent reviews found and we fixed: IAM escalation path, cross-environment access, proxy IP handling, missing alarms, pipeline ordering and rollback faults (`REVIEWS.md`).
Evidence: pytest, ruff, pip-audit; Terraform parsed and cross-checked, Checkov. Not done: terraform validate/plan/apply, any AWS run, image build.

## 2026-12-11: release 0.5.1 (hardening after external review of 0.5.0)
- Baseline measured first: 250 tests passed on 0.5.0 (docs claimed 240 and 249).
- Pipeline: script injection fixed; plan, approval, apply split; saved plan checked by hash; plan guard with tests; plan roles restricted; checks for lock files; Dependabot, CODEOWNERS, workflow lint (ADR-0011).
- Database: RDS-managed owner password; unprivileged application role created by `python -m app.cli migrate`; secrets generated without entering state (ADR-0012).
- Worker: liveness endpoint, CloudWatch metric lines, five alarms, task-failure events, `incivra_seconds_since_last_check` (ADR-0013).
- Third-party GitHub Actions for Trivy and Checkov replaced by pinned container and PyPI versions.
- Docs: one release line and one test count, enforced by `scripts/check_docs.py`.
- Evidence and limits: `TESTING.md`, `docs/infrastructure/REVIEWS.md`.
