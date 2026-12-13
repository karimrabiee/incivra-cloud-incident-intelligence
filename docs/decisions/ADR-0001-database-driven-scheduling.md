# ADR-0001: Database-driven scheduling with leases

- Status: Accepted
- Date: 2026-12-07

## Context

Monitors must be checked on their interval by a background process. The design
should allow more than one worker process later (for availability or to add
capacity) without changing the code, and a crashed worker must not leave
monitors unchecked.

## Options

| Option | For | Against |
|---|---|---|
| In-memory scheduler (APScheduler) in one worker | Simple | Only one worker can run; state is lost on restart; a second replica double-checks everything |
| Message queue (Redis/RabbitMQ/SQS) + scheduler | Scales far | Two more moving parts, plus a separate scheduler that is itself a single point of failure |
| **PostgreSQL as the schedule: `next_check_at` + `FOR UPDATE SKIP LOCKED` leases** | No new infrastructure; any number of workers; crash recovery through lease expiry | Polling load on the database; not designed for tens of thousands of checks per second |

## Decision

Store `next_check_at`, `lease_expires_at` and `lease_token` on each monitor.
Each poll claims up to the number of free threads with
`SELECT … FOR UPDATE SKIP LOCKED`, sets a 30 s lease and moves `next_check_at`
forward in the same transaction.

## Consequences

- Several workers get disjoint monitors (tested: 8 concurrent pollers, 40 monitors, no duplicates).
- A killed worker's monitors are picked up after the lease expires (tested).
- The schedule is anchored to the lease time, so a check that is late does not
  cause a burst of catch-up checks.
- The load is one small indexed query per worker every 2 s, which is fine at the
  MVP limit of 200 monitors. Beyond a few thousand checks per minute this
  should be re-evaluated (queue or partitioning).
