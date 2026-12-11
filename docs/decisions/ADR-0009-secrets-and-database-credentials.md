# ADR-0009: Database credentials and secrets

Status: **superseded by ADR-0012** (2026-12-11). Kept as history: it describes 0.5.0.

**Decision.** Terraform generates the database password and stores the full connection string in Secrets Manager (customer key). ECS injects it as `INCIVRA_DATABASE_URL` at task start. The `/metrics` token is generated the same way. The task role is empty; only the execution role can read these two secrets.

**Trade-off.** The password exists in the Terraform state (encrypted with a customer key, versioned bucket, TLS-only, access limited to the CI roles and administrators). RDS-managed master secrets would keep it out of state, but they rotate weekly and the application reads its connection string only at start, so connections would break after each rotation.

**Consequences.** Rotate by changing the generated value (`terraform apply -replace=...random_password.master`) in a maintenance window and redeploying. The application uses the master database user; a separate least-privilege runtime user is a future improvement. The plan role can read the secret values (needed to refresh state) and is therefore limited to pull requests of this repository.
