from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import MonitorStatus, sql_in


class Monitor(Base):
    __tablename__ = "monitors"
    __table_args__ = (
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
        CheckConstraint("url ~* '^https?://'", name="url_http_scheme"),
        # Wide DB-level bounds; the tighter, configurable bounds live in the API.
        CheckConstraint("interval_seconds BETWEEN 10 AND 604800", name="interval_range"),
        CheckConstraint(f"status IN ({sql_in(MonitorStatus)})", name="status_valid"),
        CheckConstraint("consecutive_failures >= 0", name="failures_non_negative"),
        CheckConstraint("enabled OR status = 'PAUSED'", name="disabled_means_paused"),
        CheckConstraint(
            "(lease_token IS NULL) = (lease_expires_at IS NULL)", name="lease_complete"
        ),
        # Scheduler query: "enabled monitors due now". Partial = small and hot.
        CheckConstraint("config_version >= 1", name="config_version_positive"),
        Index("ix_monitors_owner", "owner_id"),
        Index(
            "ix_monitors_due",
            "next_check_at",
            postgresql_where=text("enabled"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # NULL only for monitors created before authentication existed (migration
    # 0003); `python -m app.cli claim-monitors` assigns them. Never visible to users.
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    # Bumped whenever the monitored target changes; results carry the version
    # they were recorded under, so statistics never mix two targets.
    config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=MonitorStatus.PENDING.value
    )
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_check_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Identifies ONE leased check. A result is accepted only if its token still
    # matches, so a check of an old URL (or an expired lease) can never be
    # recorded against a newer configuration.
    lease_token: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
