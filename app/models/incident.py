from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import ErrorKind, IncidentResolution, sql_in


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(
            "resolved_at IS NULL OR resolved_at >= started_at", name="resolved_after_start"
        ),
        CheckConstraint("failed_checks_count >= 1", name="failed_checks_positive"),
        CheckConstraint(f"first_error_kind IN ({sql_in(ErrorKind)})", name="error_kind_valid"),
        CheckConstraint(
            f"resolution IS NULL OR resolution IN ({sql_in(IncidentResolution)})",
            name="resolution_valid",
        ),
        CheckConstraint(
            "(resolved_at IS NULL) = (resolution IS NULL)", name="resolution_iff_resolved"
        ),
        # The database itself guarantees at most ONE open incident per monitor,
        # even if application code races or has a bug.
        Index(
            "uq_incidents_one_open_per_monitor",
            "monitor_id",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
        ),
        # Per-monitor history and fast ON DELETE CASCADE.
        Index("ix_incidents_monitor_started", "monitor_id", "started_at"),
        Index("ix_incidents_started_at", "started_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    monitor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("monitors.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution: Mapped[str | None] = mapped_column(String(16))
    first_error_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    first_error_detail: Mapped[str | None] = mapped_column(String(300))
    failed_checks_count: Mapped[int] = mapped_column(Integer, nullable=False)
