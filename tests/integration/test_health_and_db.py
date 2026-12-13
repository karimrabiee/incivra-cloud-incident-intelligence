import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.time import utcnow
from app.db.session import get_db
from app.models import Incident, Monitor
from tests.conftest import TEST_DB_URL, alembic_config


def test_liveness(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_readiness_ok(client: TestClient) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"


def test_readiness_fails_when_database_unreachable(client: TestClient) -> None:
    # A real connection attempt to a port where nothing listens.
    dead = create_engine(
        "postgresql+psycopg://x:y@127.0.0.1:1/none", connect_args={"connect_timeout": 1}
    )
    dead_sessions = sessionmaker(bind=dead)

    def broken_db():
        session = dead_sessions()
        try:
            yield session
        finally:
            session.close()

    client.app.dependency_overrides[get_db] = broken_db
    try:
        response = client.get("/health/ready")
    finally:
        client.app.dependency_overrides.clear()
    assert response.status_code == 503
    assert "y@" not in response.text  # no connection details leak


def test_migrations_round_trip() -> None:
    from alembic import command

    cfg = alembic_config()
    command.downgrade(cfg, "base")
    engine = create_engine(TEST_DB_URL)
    assert "monitors" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    tables = set(inspect(engine).get_table_names())
    assert {"monitors", "check_results", "incidents", "worker_heartbeats"} <= tables
    engine.dispose()


def test_models_match_migrations() -> None:
    """Fails if someone changes a model without writing a migration."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db.base import Base

    engine = create_engine(TEST_DB_URL)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    engine.dispose()
    assert diff == []


def _monitor(session) -> Monitor:
    m = Monitor(
        name="m",
        url="https://example.com",
        interval_seconds=60,
        enabled=True,
        status="PENDING",
        consecutive_failures=0,
        next_check_at=utcnow(),
    )
    session.add(m)
    session.flush()
    return m


def test_database_refuses_second_open_incident(sessions) -> None:
    with sessions() as s, s.begin():
        m = _monitor(s)
        s.add(
            Incident(
                monitor_id=m.id, started_at=utcnow(), first_error_kind="dns", failed_checks_count=2
            )
        )
    with (
        pytest.raises(IntegrityError, match="uq_incidents_one_open_per_monitor"),
        sessions() as s,
        s.begin(),
    ):
        s.add(
            Incident(
                monitor_id=m.id, started_at=utcnow(), first_error_kind="dns", failed_checks_count=2
            )
        )


def test_check_constraints(sessions) -> None:
    bad_rows = [
        "INSERT INTO monitors (id,name,url,interval_seconds,enabled,status,consecutive_failures)"
        " VALUES (:id,'x','ftp://x',60,true,'PENDING',0)",
        "INSERT INTO monitors (id,name,url,interval_seconds,enabled,status,consecutive_failures)"
        " VALUES (:id,'x','http://x',60,false,'UP',0)",
        "INSERT INTO monitors (id,name,url,interval_seconds,enabled,status,consecutive_failures)"
        " VALUES (:id,'x','http://x',60,true,'BROKEN',0)",
    ]
    for sql in bad_rows:
        with pytest.raises(IntegrityError), sessions() as s, s.begin():
            s.execute(text(sql), {"id": uuid.uuid4()})


def test_liveness_ignores_host_header_but_everything_else_enforces_it(anon_client) -> None:
    """Load balancers probe by IP; the host allow-list must not break /health."""
    bad = {"Host": "10.0.3.7:8000"}
    assert anon_client.get("/health", headers=bad).status_code == 200
    assert anon_client.get("/health/ready", headers=bad).status_code == 400
    assert anon_client.get("/login", headers=bad).status_code == 400
