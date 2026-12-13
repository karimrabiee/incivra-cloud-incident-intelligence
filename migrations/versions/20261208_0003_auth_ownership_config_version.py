"""users, sessions, login throttle, monitor ownership, configuration versions

Additive and non-destructive. Existing monitors keep their data and get
``owner_id = NULL`` (hidden from every user until
``python -m app.cli claim-monitors --username <name>`` assigns them).
Existing check results are labelled configuration version 1; if a URL was
edited before this migration those older results cannot be told apart, which
is documented in docs/database-design.md.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "username = lower(username) AND length(username) >= 3",
            name=op.f("ck_users_username_ok"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("username", name=op.f("uq_users_username")),
    )
    op.create_table(
        "user_sessions",
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_sessions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("token_hash", name=op.f("pk_user_sessions")),
    )
    op.create_index("ix_user_sessions_user", "user_sessions", ["user_id"])
    op.create_table(
        "auth_throttle",
        sa.Column("key", sa.String(160), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_auth_throttle")),
    )

    op.add_column("monitors", sa.Column("owner_id", sa.Uuid(), nullable=True))
    op.add_column(
        "monitors", sa.Column("config_version", sa.Integer(), server_default="1", nullable=False)
    )
    op.create_foreign_key(
        op.f("fk_monitors_owner_id_users"),
        "monitors",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_monitors_owner", "monitors", ["owner_id"])
    op.create_check_constraint(
        op.f("ck_monitors_config_version_positive"), "monitors", "config_version >= 1"
    )
    op.drop_constraint(op.f("ck_monitors_url_http_scheme"), "monitors", type_="check")
    op.create_check_constraint(
        op.f("ck_monitors_url_http_scheme"), "monitors", "url ~* '^https?://'"
    )
    op.execute(
        "UPDATE monitors SET url = lower(substring(url from '^[A-Za-z]+')) || substring(url from '^[A-Za-z]+(.*)$')"
    )

    op.add_column(
        "check_results",
        sa.Column("config_version", sa.Integer(), server_default="1", nullable=False),
    )
    op.create_table(
        "monitor_revisions",
        sa.Column("monitor_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["monitor_id"],
            ["monitors.id"],
            name=op.f("fk_monitor_revisions_monitor_id_monitors"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("monitor_id", "version", name=op.f("pk_monitor_revisions")),
    )
    op.execute(
        "INSERT INTO monitor_revisions (monitor_id, version, url) SELECT id, 1, url FROM monitors"
    )


def downgrade() -> None:
    op.drop_table("monitor_revisions")
    op.drop_column("check_results", "config_version")
    op.drop_constraint(op.f("ck_monitors_url_http_scheme"), "monitors", type_="check")
    op.create_check_constraint(
        op.f("ck_monitors_url_http_scheme"), "monitors", "url ~ '^https?://'"
    )
    op.drop_constraint(op.f("ck_monitors_config_version_positive"), "monitors", type_="check")
    op.drop_index("ix_monitors_owner", table_name="monitors")
    op.drop_constraint(op.f("fk_monitors_owner_id_users"), "monitors", type_="foreignkey")
    op.drop_column("monitors", "config_version")
    op.drop_column("monitors", "owner_id")
    op.drop_table("auth_throttle")
    op.drop_table("user_sessions")
    op.drop_table("users")
