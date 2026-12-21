# Known issues and limitations

Severity: **Blocking** (must be fixed before any shared deployment), **Medium**,
**Low**.

| # | Severity | Issue | Impact | Planned fix |
|---|---|---|---|---|
| 1 | Resolved in 0.2.0 | Authentication and per-user authorization (ADR-0007) | - | Remaining gaps: no MFA, no password-reset flow |
| 2 | Medium | Uptime is sample-based | An outage shorter than the interval can be missed entirely; uptime is the share of checks, not of time | Document only for MVP; time-weighted uptime is a possible later feature |
| 3 | Resolved in 0.2.0 | Configuration versions: statistics use only results of the current URL | Results recorded before migration 0003 are all version 1 even if the URL had been edited earlier | - |
| 4 | Resolved in 0.2.0 | Retention now defaults to 35 days and cannot be set below 31 | - | - |
| 5 | Mitigated in 0.4.0 | DNS lookups share a 64-thread pool | Coalescing of identical in-flight lookups and a saturation guard (48/64) stop one tenant starving others; checks are skipped (not marked DOWN-by-DNS silently) while saturated. A flood of many *distinct* slow names can still delay lookups | Async resolver if abuse is observed |
| 6 | Low | A lease can expire while a check is still running if the process is paused (e.g. stopped by a debugger or heavy swapping) | Another worker may run the same check; the late one is discarded by the lease token, so data stays correct but one request is duplicated | Acceptable; the lease is validated to be at least timeout + 10 s |
| 7 | Low | Explicit HTTP proxies are not supported | Monitoring through a corporate proxy is impossible; proxy variables are ignored on purpose (SSRF) | Allow-listed egress proxy as a deliberate feature |
| 8 | Low | A DNS answer with any non-public address blocks the check | A public site with a misconfigured extra private record shows as Blocked | Deliberate (ADR-0003) |
| 9 | Low | The pinned transport depends on a private httpx attribute (`HTTPTransport._pool`) | An httpx upgrade could break the hook | Versions pinned; `test_hook_is_installed` fails loudly; review on every upgrade |
| 10 | Low | Test-only warning: Starlette deprecates its httpx-based TestClient in favour of `httpx2` | None at runtime; one warning in the test output | Move the tests to the new client when it is stable |
| 11 | Low | Not tested on PostgreSQL other than 16, or on macOS or Windows | Unknown | Test matrix in CI at the next stage |
| 13 | Resolved in 0.4.0 | `GET /metrics` (Prometheus text, Bearer token, off unless `INCIVRA_METRICS_TOKEN` set) | - | Alert rules are suggestions only; not exercised against a real Prometheus |
| 14 | Resolved in 0.4.0 | Resolved incidents purged after `INCIVRA_INCIDENT_RETENTION_DAYS` (365); `/api/incidents?before=` keyset pagination | - | The dashboard lists only the newest incidents |
| 12 | Partly resolved | One 100 s local load run (see `docs/LOAD_TEST.md`) | No soak test (hours), no multi-worker run, no cloud run; worker memory rose 137 to 172 MB during the 100 s run and was not observed to plateau | Soak test before sizing a deployment |
| 15 | Medium | No MFA, no password reset or change UI, no audit log | Compromised passwords are not mitigated beyond Argon2id and login throttling | Add before opening registration |
| 16 | Medium | Dev was deployed once by the pipeline on 2026-12-17 (`docs/evidence/2026-12-17-first-dev-deploy.md`): plan, approved apply, migration, health checks and the application all worked, then the stack was destroyed. Prod has never been deployed | TLS on a real domain, rollback, restore and alarm delivery are unproven | Prod drill day: deploy, rollback drill, restore drill, alarm test, destroy |
| 17 | Low | Request metrics are per API process and reset on restart | Counters need `rate()` and sum across instances | Acceptable |
| 18 | Resolved in 0.5.1 | Provider lock files (`.terraform.lock.hcl`) are committed for the three stacks | The `h1` checksum covers linux_amd64 only; other platforms run a normal `terraform init` once (`docs/TROUBLESHOOTING.md`, entry 2) | - |
| 19 | Resolved | Every third-party GitHub Action is pinned to a full commit SHA (latest release of its current major, checked with `git ls-remote`); `.github/zizmor.yml` requires hash pins for all publishers and `workflow-lint.yml` runs on every pull request (issue #36) | - | Dependabot proposes updates as pull requests |
| 20 | Resolved | The deploy role's permissions for RDS-managed secrets were tested on the first dev deploy. Two missing permissions were found and added (PRs #25 and #27) | - | - |
| 21 | Low | The migration runs as a `local-exec` step inside `terraform apply` | Needs `bash` and the AWS CLI on the runner (GitHub-hosted runners have both); an apply from a laptop needs them too | See ADR-0011 for why |
| 22 | Low | Rolling back to an older image skips the migration, so the database may be newer than the code | Safe only if migrations stay backward compatible with the previous release (add columns, never drop in the same release) | Rule documented in the runbook |
| 23 | Low | Dev is deployed by hand only: the push trigger on `main` is removed until AWS is set up (issue #2) | A merge to `main` does not update dev | Add the trigger back when the steps in the `deploy.yml` header are done |
| 24 | Low | Fixed in code, not yet proven on AWS (issue #34): RDS created the log group `/aws/rds/instance/<name>/postgresql` itself, so it had no retention period and `destroy` left it behind. Terraform now declares the log groups with retention and the KMS key | A group with the same name that is not in the state stops the next apply with `ResourceAlreadyExistsException`. Recovery: confirm nothing uses it, then delete it, or import it if its logs matter | On the next dev deployment, check retention and key, and that recent log events arrive in the `postgresql` group (an empty `upgrade` group is normal). After the destroy, check that no group is left, and again a few minutes later |
| 25 | Low | Fixed in code, not yet proven on AWS (issue #34): the database parameter group showed a change on every plan because `rds.force_ssl` did not set `apply_method`. It now matches what AWS returns (`pending-reboot`) | Until it is proven, the plan may still show the change | On the next dev deployment, run a second plan and expect no changes |
