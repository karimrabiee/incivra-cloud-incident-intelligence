# ADR-0012: Two database users, no password in Terraform state

Status: accepted (2026-12-11). Supersedes ADR-0009.

**Problem.** In 0.5.0 Terraform generated the master password (`random_password`), so it sat in the state and in the connection string, and the application ran as the master user.

**Decision.**
- **Owner (`incivra`)**: RDS creates and rotates its password in Secrets Manager (`manage_master_user_password`, encrypted with the environment key). Only the one-off migration task reads it.
- **Application role (`incivra_app`)**: row access only (select, insert, update, delete, sequences). The migration task creates or updates it (`python -m app.cli migrate`, `app/db/provisioning.py`), is idempotent, and re-applies grants after every migration. Its password comes from an **ephemeral** `aws_secretsmanager_random_password` written to Secrets Manager through a **write-only** argument (`secret_string_wo`, Terraform 1.11+), so Terraform never sees or stores it. The `/metrics` token is generated the same way.
- The application takes host, user and password as separate settings and builds the URL itself with proper escaping, so passwords with special characters work.
- Rotation: the owner secret rotates by itself and is only read per migration. For the application role raise `app_password_version`, then deploy: the migration task applies the new password before new tasks start.

**Why not IAM database authentication.** It removes the password entirely but makes the application call AWS APIs, add boto3 and refresh tokens. Worth revisiting; not needed to meet the goal.

**Consequences.** A SQL injection or stolen task credential cannot change the schema, create roles or read migration state (tested against a real database). The plan role still needs to read secret values to refresh state; production plans therefore run from `main` only (ADR-0011). Needs Terraform 1.11 and AWS provider 6.x; not verified against a live account (KNOWN_ISSUES 20).
