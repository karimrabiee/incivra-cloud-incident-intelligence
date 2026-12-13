"""Migration 0003 on a database that already holds pre-authentication data."""

from __future__ import annotations

from alembic import command
from sqlalchemy import text

from app.db.session import get_engine
from tests.conftest import alembic_config


def test_upgrade_keeps_legacy_data_and_round_trips() -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "0002")
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitors (id, name, url, interval_seconds, enabled, status, "
                    "consecutive_failures) VALUES "
                    "('11111111-1111-1111-1111-111111111111', 'legacy', "
                    "'https://legacy.example.com/', 60, true, 'UP', 0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO check_results (id, monitor_id, checked_at, is_up, status_code) "
                    "VALUES ('22222222-2222-2222-2222-222222222222', "
                    "'11111111-1111-1111-1111-111111111111', now(), true, 200)"
                )
            )
        command.upgrade(cfg, "head")
        with get_engine().connect() as conn:
            owner, version = conn.execute(
                text("SELECT owner_id, config_version FROM monitors")
            ).one()
            assert owner is None and version == 1
            assert conn.scalar(text("SELECT config_version FROM check_results")) == 1
            assert conn.scalar(text("SELECT url FROM monitor_revisions WHERE version = 1")) == (
                "https://legacy.example.com/"
            )
        # Downgrade is lossy for ownership only; data rows survive.
        command.downgrade(cfg, "0002")
        with get_engine().connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM monitors")) == 1
            assert conn.scalar(text("SELECT count(*) FROM check_results")) == 1
    finally:
        with get_engine().begin() as conn:
            conn.execute(text("TRUNCATE monitors CASCADE"))
        command.upgrade(cfg, "head")
