from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CheckResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    checked_at: datetime
    config_version: int  # which target (see monitor revisions) this result belongs to
    is_up: bool
    status_code: int | None
    response_time_ms: int | None
    error_kind: str | None
    error_detail: str | None


class CheckPage(BaseModel):
    items: list[CheckResultRead]
    next_before: datetime | None  # pass as ?before= to get the next (older) page
