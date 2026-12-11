# ADR-0002: Synchronous SQLAlchemy and a thread pool for checks

- Status: Accepted
- Date: 2026-12-07

## Context

FastAPI supports async. The worker's job is I/O-bound (HTTP checks). The
project is also a learning base for a junior engineer, and the SSRF-safe
transport hooks into the HTTP library's network layer.

## Options

- **Async everywhere** (asyncpg/async SQLAlchemy, `httpx.AsyncClient`): highest concurrency per process, but async database sessions, cancellation and an async network backend make the most security-sensitive code harder to get right and to test.
- **Sync SQLAlchemy + sync routes + a bounded `ThreadPoolExecutor` for checks**: simpler, easy to reason about, enough for hundreds of monitors.

## Decision

Synchronous code throughout. FastAPI runs sync routes in its threadpool. The
worker runs checks in a pool of `worker_concurrency` threads (default 10), and
each thread opens its own database session to record the result.

## Consequences

- With the defaults, one worker handles about 10 checks every 5 s in the worst
  case (all timing out), about 120 per minute. That covers 200 monitors at
  2-minute intervals even if all of them time out, and many more when they
  respond quickly. More capacity means more threads or more worker replicas
  (ADR-0001).
- The worker's connection pool is sized to `worker_concurrency + 2`.
- A move to async later would touch the transport, checker and worker, but not
  the database schema or the API contract.
