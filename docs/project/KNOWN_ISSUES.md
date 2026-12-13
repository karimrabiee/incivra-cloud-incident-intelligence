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
| 16 | Medium | Dockerfile, Compose, CI, Terraform and deploy pipeline are written, statically checked and reviewed (`docs/infrastructure/REVIEWS.md`). On 2026-12-12 the image was built, the Compose stack ran and `terraform validate` passed, all on one local machine. Nothing has been planned or applied on AWS | A green CI run and a real deployment behind TLS are unproven | Run CI, then deploy dev (needs cost approval) |
| 17 | Low | Request metrics are per API process and reset on restart | Counters need `rate()` and sum across instances | Acceptable |
| 18 | Resolved in 0.5.1 | Provider lock files (`.terraform.lock.hcl`) are committed for the three stacks | The `h1` checksum covers linux_amd64 only; other platforms run a normal `terraform init` once (`docs/TROUBLESHOOTING.md`, entry 2) | - |
| 19 | Medium | GitHub Actions from `actions/*`, `aws-actions/*`, `hashicorp/*` are pinned by major version tag, not commit hash | A moved tag would change what runs | Dependabot updates them; pin to hashes with `pinact` when you have network access (zizmor policy in `.github/zizmor.yml`) |
| 20 | Low | The deploy role's permission for RDS-managed secrets (`rds!db-*`) is based on documentation and could not be tested | The first dev apply may report one more missing permission | Add the action named in the error to the deploy policy in `modules/github-oidc` |
| 21 | Low | The migration runs as a `local-exec` step inside `terraform apply` | Needs `bash` and the AWS CLI on the runner (GitHub-hosted runners have both); an apply from a laptop needs them too | See ADR-0011 for why |
| 22 | Low | Rolling back to an older image skips the migration, so the database may be newer than the code | Safe only if migrations stay backward compatible with the previous release (add columns, never drop in the same release) | Rule documented in the runbook |
| 23 | Low | Dev is deployed by hand only: the push trigger on `main` is removed until AWS is set up (issue #2) | A merge to `main` does not update dev | Add the trigger back when the steps in the `deploy.yml` header are done |
