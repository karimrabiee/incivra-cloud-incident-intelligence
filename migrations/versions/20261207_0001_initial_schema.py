"""initial schema

Reviewed by hand: tables, CHECK constraints, partial indexes (due monitors,
one open incident per monitor) and ON DELETE CASCADE from monitors.

Revision ID: 0001
Revises: (none)
Create Date: 2026-12-07 00:16:17.344723

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "monitors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        sa.Column(
            "next_check_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "enabled OR status = 'PAUSED'", name=op.f("ck_monitors_disabled_means_paused")
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'UP', 'FAILING', 'DOWN', 'PAUSED')",
            name=op.f("ck_monitors_status_valid"),
        ),
        sa.CheckConstraint("url ~ '^https?://'", name=op.f("ck_monitors_url_http_scheme")),
        sa.CheckConstraint(
            "consecutive_failures >= 0", name=op.f("ck_monitors_failures_non_negative")
        ),
        sa.CheckConstraint(
            "interval_seconds BETWEEN 10 AND 604800", name=op.f("ck_monitors_interval_range")
        ),
        sa.CheckConstraint("length(btrim(name)) > 0", name=op.f("ck_monitors_name_not_blank")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_monitors")),
    )
    op.create_index(
        "ix_monitors_due",
        "monitors",
        ["next_check_at"],
        unique=False,
        postgresql_where=sa.text("enabled"),
    )
    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(length=64), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("worker_id", name=op.f("pk_worker_heartbeats")),
    )
    op.create_table(
        "check_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("monitor_id", sa.Uuid(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_up", sa.Boolean(), nullable=False),
        sa.Column("status_code", sa.SmallInteger(), nullable=True),
        sa.Column("response_time_ms", sa.Integer(), nullable=True),
        sa.Column("error_kind", sa.String(length=16), nullable=True),
        sa.Column("error_detail", sa.String(length=300), nullable=True),
        sa.CheckConstraint(
            "error_kind IS NULL OR error_kind IN ('dns', 'connect', 'timeout', 'tls', 'blocked', 'http_status', 'protocol')",
            name=op.f("ck_check_results_error_kind_valid"),
        ),
        sa.CheckConstraint(
            "(is_up AND error_kind IS NULL) OR (NOT is_up AND error_kind IS NOT NULL)",
            name=op.f("ck_check_results_error_matches_result"),
        ),
        sa.CheckConstraint(
            "response_time_ms IS NULL OR response_time_ms >= 0",
            name=op.f("ck_check_results_response_time_non_negative"),
        ),
        sa.CheckConstraint(
            "status_code IS NULL OR status_code BETWEEN 100 AND 599",
            name=op.f("ck_check_results_status_code_range"),
        ),
        sa.ForeignKeyConstraint(
            ["monitor_id"],
            ["monitors.id"],
            name=op.f("fk_check_results_monitor_id_monitors"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_check_results")),
    )
    op.create_index("ix_check_results_checked_at", "check_results", ["checked_at"], unique=False)
    op.create_index(
        "ix_check_results_monitor_time", "check_results", ["monitor_id", "checked_at"], unique=False
    )
    op.create_table(
        "incidents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("monitor_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution", sa.String(length=16), nullable=True),
        sa.Column("first_error_kind", sa.String(length=16), nullable=False),
        sa.Column("first_error_detail", sa.String(length=300), nullable=True),
        sa.Column("failed_checks_count", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "first_error_kind IN ('dns', 'connect', 'timeout', 'tls', 'blocked', 'http_status', 'protocol')",
            name=op.f("ck_incidents_error_kind_valid"),
        ),
        sa.CheckConstraint(
            "resolution IS NULL OR resolution IN ('recovered', 'paused', 'url_changed')",
            name=op.f("ck_incidents_resolution_valid"),
        ),
        sa.CheckConstraint(
            "(resolved_at IS NULL) = (resolution IS NULL)",
            name=op.f("ck_incidents_resolution_iff_resolved"),
        ),
        sa.CheckConstraint(
            "failed_checks_count >= 1", name=op.f("ck_incidents_failed_checks_positive")
        ),
        sa.CheckConstraint(
            "resolved_at IS NULL OR resolved_at >= started_at",
            name=op.f("ck_incidents_resolved_after_start"),
        ),
        sa.ForeignKeyConstraint(
            ["monitor_id"],
            ["monitors.id"],
            name=op.f("fk_incidents_monitor_id_monitors"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incidents")),
    )
    op.create_index(
        "ix_incidents_monitor_started", "incidents", ["monitor_id", "started_at"], unique=False
    )
    op.create_index("ix_incidents_started_at", "incidents", ["started_at"], unique=False)
    op.create_index(
        "uq_incidents_one_open_per_monitor",
        "incidents",
        ["monitor_id"],
        unique=True,
        postgresql_where=sa.text("resolved_at IS NULL"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "uq_incidents_one_open_per_monitor",
        table_name="incidents",
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.drop_index("ix_incidents_started_at", table_name="incidents")
    op.drop_index("ix_incidents_monitor_started", table_name="incidents")
    op.drop_table("incidents")
    op.drop_index("ix_check_results_monitor_time", table_name="check_results")
    op.drop_index("ix_check_results_checked_at", table_name="check_results")
    op.drop_table("check_results")
    op.drop_table("worker_heartbeats")
    op.drop_index("ix_monitors_due", table_name="monitors", postgresql_where=sa.text("enabled"))
    op.drop_table("monitors")
