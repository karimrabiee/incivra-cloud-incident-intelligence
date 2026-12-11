"""Create and maintain the unprivileged database role the API and worker connect as.

Why two roles
-------------
The role that owns the tables (on AWS: the RDS master user, whose password RDS itself creates and
rotates in Secrets Manager) can change the schema. The API and the worker only read and write rows,
so they connect as ``app_db_user`` which can do exactly that and nothing else. A SQL injection or a
stolen task credential therefore cannot drop tables, create roles or touch other databases.

The one-off migration task runs :func:`provision_app_role` after ``alembic upgrade head``. It is
idempotent: running it again re-syncs the password (this is how a password rotation is applied) and
re-grants on tables that new migrations created.
"""

from __future__ import annotations

import logging
import re

from psycopg import sql
from sqlalchemy import create_engine, pool

logger = logging.getLogger(__name__)

# Lower-case identifiers only: no quoting surprises, and it cannot name the owner by accident.
ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
MIN_PASSWORD_LENGTH = 24


class ProvisioningError(ValueError):
    pass


def validate(role: str, password: str, owner: str | None = None) -> None:
    if not ROLE_NAME.fullmatch(role):
        raise ProvisioningError("app_db_user must match [a-z_][a-z0-9_]{0,62}")
    if role == owner or role.startswith("pg_") or role in {"postgres", "rdsadmin", "rds_superuser"}:
        raise ProvisioningError("app_db_user must not be the owner or a reserved role")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ProvisioningError(
            f"app_db_password must be at least {MIN_PASSWORD_LENGTH} characters"
        )


def provision_app_role(owner_url: str, *, role: str, password: str) -> None:
    """Connect as the owner and make ``role`` a login role with row-level access only."""
    engine = create_engine(owner_url, poolclass=pool.NullPool)
    try:
        with engine.begin() as conn:
            raw = conn.connection.dbapi_connection  # the psycopg connection, same transaction
            assert raw is not None
            owner = raw.execute("SELECT current_user").fetchone()[0]
            database = raw.execute("SELECT current_database()").fetchone()[0]
            validate(role, password, owner)

            ident = sql.Identifier(role)
            db = sql.Identifier(database)
            owner_ident = sql.Identifier(owner)
            exists = raw.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()

            attrs = sql.SQL("LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS")
            verb = "ALTER" if exists else "CREATE"
            # DDL cannot take bind parameters: the password is escaped client side by psycopg.
            raw.execute(
                sql.SQL("{} ROLE {} WITH {} PASSWORD {}").format(
                    sql.SQL(verb), ident, attrs, sql.Literal(password)
                )
            )

            statements = [
                "REVOKE ALL ON DATABASE {db} FROM PUBLIC",
                "GRANT CONNECT ON DATABASE {db} TO {role}",
                "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
                "GRANT USAGE ON SCHEMA public TO {role}",
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}",
                "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}",
                # Tables and sequences created by future migrations are covered automatically.
                "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}",
                "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
                "GRANT USAGE, SELECT ON SEQUENCES TO {role}",
            ]
            for statement in statements:
                raw.execute(sql.SQL(statement).format(db=db, role=ident, owner=owner_ident))
            # Migration bookkeeping is not the application's business.
            has_version_table = raw.execute("SELECT to_regclass('public.alembic_version')")
            if has_version_table.fetchone()[0]:
                raw.execute(sql.SQL("REVOKE ALL ON TABLE alembic_version FROM {}").format(ident))
        logger.info("database role ready role=%s created=%s", role, not exists)
    finally:
        engine.dispose()
