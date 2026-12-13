# ADR-0005: Lease token to reject stale check results

- Status: Accepted
- Date: 2026-12-08
- Origin: independent code review, finding 1 (high)

## Context

The first implementation accepted a result if the monitor still existed and was
enabled. The review found a race:

1. The worker leases check A for `https://old.example.com`.
2. The user changes the URL to `https://new.example.com`. This clears the lease and makes the monitor due.
3. Another poll leases check B for the new URL.
4. A finishes late with a failure and is recorded against the new URL, which can open a false incident.

The same problem exists for pause/resume and for a lease that expired and was
taken by another worker.

## Decision

Each lease gets a random UUID (`monitors.lease_token`). The worker carries it
with the check. `record_outcome` locks the monitor row and records the result
only if the token still matches, then clears it. Any change that invalidates
in-flight checks (URL change, pause, resume) clears the token. A CHECK
constraint keeps `lease_token` and `lease_expires_at` set or null together.
Shutdown releases only leases whose token the worker still holds.

## Consequences

- A stale result is discarded and logged (`discarding stale result`) at info level. That check simply doesn't count.
- Covered by `test_old_url_result_cannot_land_on_new_url`, `test_result_without_matching_lease_is_discarded` and `test_release_leases_leaves_finished_checks_alone`.
- Migration `0002` adds the column and clears existing leases, so a mixed fleet of old and new workers should not run across the upgrade: stop workers, migrate, start new workers.
