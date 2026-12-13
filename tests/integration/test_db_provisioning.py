"""The unprivileged application role: what it can do, what it cannot, and that it is idempotent."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.db.provisioning import ProvisioningError, provision_app_role, validate

ROLE = "incivra_app_test"
# Characters that break naive URL and SQL string building.
PASSWORD = "p@ss'w\"o%rd\\;:/?#& and-more-than-24-characters"


def _owner_url() -> str:
    return os.environ["INCIVRA_TEST_DATABASE_URL"]


def _as_role(password: str = PASSWORD, role: str = ROLE):
    url = make_url(_owner_url()).set(username=role, password=password)
    return create_engine(url)


@pytest.fixture
def provisioned() -> Iterator[None]:
    provision_app_role(_owner_url(), role=ROLE, password=PASSWORD)
    yield
    owner = create_engine(_owner_url(), isolation_level="AUTOCOMMIT")
    with owner.connect() as conn:
        conn.execute(text("DROP TABLE IF EXISTS zz_future_table"))
        conn.execute(text(f"DROP OWNED BY {ROLE}"))
        conn.execute(text(f"DROP ROLE IF EXISTS {ROLE}"))
    owner.dispose()


def test_role_can_read_and_write_rows(provisioned: None) -> None:
    engine = _as_role()
    with engine.begin() as conn:
        conn.execute(text("SELECT count(*) FROM monitors"))
        worker_id = uuid.uuid4().hex[:16]
        conn.execute(
            text(
                "INSERT INTO worker_heartbeats (worker_id, hostname, started_at, last_seen_at) "
                "VALUES (:w, 'h', now(), now())"
            ),
            {"w": worker_id},
        )
        conn.execute(text("DELETE FROM worker_heartbeats WHERE worker_id = :w"), {"w": worker_id})
    engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE zz_denied (id int)",
        "DROP TABLE monitors",
        "ALTER TABLE monitors ADD COLUMN zz int",
        "TRUNCATE monitors",
        "CREATE ROLE zz_denied_role",
        "SELECT version_num FROM alembic_version",
    ],
)
def test_role_cannot_change_the_schema_or_read_migration_state(
    provisioned: None, statement: str
) -> None:
    engine = _as_role()
    with pytest.raises((ProgrammingError, DBAPIError)), engine.begin() as conn:
        conn.execute(text(statement))
    engine.dispose()


def test_role_is_not_a_superuser_and_cannot_create_things(provisioned: None) -> None:
    owner = create_engine(_owner_url())
    with owner.connect() as conn:
        row = conn.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
                "FROM pg_roles WHERE rolname = :r"
            ),
            {"r": ROLE},
        ).one()
    owner.dispose()
    assert tuple(row) == (False, False, False, False, False)


def test_tables_created_by_later_migrations_are_covered(provisioned: None) -> None:
    owner = create_engine(_owner_url(), isolation_level="AUTOCOMMIT")
    with owner.connect() as conn:
        conn.execute(text("CREATE TABLE zz_future_table (id serial PRIMARY KEY, v int)"))
    engine = _as_role()
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO zz_future_table (v) VALUES (1)"))  # sequence usage too
        assert conn.execute(text("SELECT count(*) FROM zz_future_table")).scalar_one() == 1
    engine.dispose()
    owner.dispose()


def test_running_again_rotates_the_password(provisioned: None) -> None:
    new_password = "a-completely-different-password-0123456789"
    provision_app_role(_owner_url(), role=ROLE, password=new_password)
    engine = _as_role(new_password)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    engine.dispose()
    with pytest.raises(DBAPIError), _as_role(PASSWORD).connect():
        pass


@pytest.mark.parametrize(
    ("role", "password"),
    [
        ("Incivra", PASSWORD),  # upper case
        ("a-b", PASSWORD),  # hyphen
        ("x; DROP ROLE y", PASSWORD),  # injection attempt
        ("postgres", PASSWORD),  # reserved
        ("pg_monitor", PASSWORD),  # reserved prefix
        (ROLE, "too-short"),
    ],
)
def test_unsafe_role_or_password_is_refused_before_anything_changes(
    role: str, password: str
) -> None:
    with pytest.raises(ProvisioningError):
        validate(role, password)


def test_the_owner_cannot_be_the_application_role() -> None:
    owner = make_url(_owner_url()).username
    assert owner is not None
    with pytest.raises(ProvisioningError):
        provision_app_role(_owner_url(), role=owner, password=PASSWORD)


def test_cli_migrate_runs_migrations_and_provisions_the_role(provisioned: None) -> None:
    env = {
        **os.environ,
        "INCIVRA_APP_DB_USER": ROLE,
        "INCIVRA_APP_DB_PASSWORD": "cli-created-password-0123456789-abcdef",
    }
    result = subprocess.run(
        [sys.executable, "-m", "app.cli", "migrate"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "cli-created-password" not in result.stdout + result.stderr
    engine = _as_role("cli-created-password-0123456789-abcdef")
    with engine.connect() as conn:
        conn.execute(text("SELECT count(*) FROM monitors"))
    engine.dispose()


def test_cli_migrate_refuses_half_configured_role() -> None:
    env = {k: v for k, v in os.environ.items() if k != "INCIVRA_APP_DB_PASSWORD"}
    env["INCIVRA_APP_DB_USER"] = ROLE
    result = subprocess.run(
        [sys.executable, "-m", "app.cli", "migrate"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 1
    assert "both" in result.stderr
