from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class IncidentRead(BaseModel):
    id: uuid.UUID
    monitor_id: uuid.UUID
    monitor_name: str
    started_at: datetime
    resolved_at: datetime | None
    resolution: str | None
    first_error_kind: str
    first_error_detail: str | None
    failed_checks_count: int
    duration_seconds: int  # until resolution, or until now for an open incident
