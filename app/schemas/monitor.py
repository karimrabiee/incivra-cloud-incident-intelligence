from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _NameMixin(BaseModel):
    @field_validator("name", check_fields=False)
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = " ".join(value.split())
        if not value:
            raise ValueError("name must not be blank")
        return value


class MonitorCreate(_NameMixin):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=2048)
    interval_seconds: int = Field(default=60)
    enabled: bool = True


class MonitorUpdate(_NameMixin):
    """Partial update. Only fields that are sent are changed."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    interval_seconds: int | None = None
    enabled: bool | None = None


class MonitorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    url: str
    config_version: int
    interval_seconds: int
    enabled: bool
    status: str
    consecutive_failures: int
    created_at: datetime
    updated_at: datetime
    last_checked_at: datetime | None
    next_check_at: datetime
