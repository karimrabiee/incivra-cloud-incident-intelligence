# ADR-0010: Deployment pipeline order

Status: **superseded by ADR-0011** (2026-12-11). Kept as history: it describes 0.5.0, where production was approved before the plan existed.

**Decision.** One workflow (`deploy.yml`): CI, ensure registry, build and push an immutable tag (the commit SHA), register the migration task for that image, saved plan with a guard, migrate, apply the saved plan, check the rollout, smoke test.

**Why this order.** The database schema must be ready before new code starts (migrations are additive, so old code keeps working). A migration task needs the new image, so its task definition is registered with a targeted apply, the only targeted applies in the pipeline. The saved plan is created after them so it is not stale. The guard fails production if anything other than a task definition would be deleted or replaced. `wait_for_steady_state` and a `rolloutState` check make a circuit-breaker rollback fail the run instead of looking green.

**First deployment.** The network does not exist when migration would run; the pipeline detects that and migrates after the apply (the worker tolerates the missing tables meanwhile).

**Not covered.** Automatic reversal of migrations; blue/green traffic shifting; canary releases.
