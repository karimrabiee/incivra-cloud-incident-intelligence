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
    SmallInteger,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import ErrorKind, sql_in


class CheckResult(Base):
    __tablename__ = "check_results"
    __table_args__ = (
        CheckConstraint(
            "status_code IS NULL OR status_code BETWEEN 100 AND 599", name="status_code_range"
        ),
        CheckConstraint(
            "response_time_ms IS NULL OR response_time_ms >= 0", name="response_time_non_negative"
        ),
        CheckConstraint(
            f"error_kind IS NULL OR error_kind IN ({sql_in(ErrorKind)})", name="error_kind_valid"
        ),
        # An UP result carries no error; a DOWN result always says why.
        CheckConstraint(
            "(is_up AND error_kind IS NULL) OR (NOT is_up AND error_kind IS NOT NULL)",
            name="error_matches_result",
        ),
        # History, charts and uptime windows for one monitor.
        Index("ix_check_results_monitor_time", "monitor_id", "checked_at"),
        # Retention deletes by age across all monitors.
        Index("ix_check_results_checked_at", "checked_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    monitor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("monitors.id", ondelete="CASCADE"), nullable=False
    )
    config_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_up: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status_code: Mapped[int | None] = mapped_column(SmallInteger)
    response_time_ms: Mapped[int | None] = mapped_column(Integer)
    error_kind: Mapped[str | None] = mapped_column(String(16))
    error_detail: Mapped[str | None] = mapped_column(String(300))
