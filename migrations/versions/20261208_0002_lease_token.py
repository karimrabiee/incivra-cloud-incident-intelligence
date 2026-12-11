"""lease token on monitors

A lease now carries a unique token so that a check result is only accepted
from the exact lease it was started under (fixes a stale result being recorded
against a monitor whose URL changed while the check was in flight).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("monitors", sa.Column("lease_token", sa.Uuid(), nullable=True))
    # Any lease that exists during the upgrade has no token; drop it so the
    # monitor is simply checked again on the next poll.
    op.execute("UPDATE monitors SET lease_expires_at = NULL WHERE lease_expires_at IS NOT NULL")
    op.create_check_constraint(
        op.f("ck_monitors_lease_complete"),
        "monitors",
        "(lease_token IS NULL) = (lease_expires_at IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_monitors_lease_complete"), "monitors", type_="check")
    op.drop_column("monitors", "lease_token")
