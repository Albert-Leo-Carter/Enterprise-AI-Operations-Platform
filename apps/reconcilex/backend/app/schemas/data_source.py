from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DataSourceCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=128)
    system_type: Literal["ORDER", "PAYMENT", "ERP"]
    ingest_mode: Literal["FILE", "API", "SFTP"] = "FILE"
    timezone: str = Field(default="Asia/Shanghai", max_length=64)
    default_currency: str = Field(default="CNY", min_length=3, max_length=3)


class DataSourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    ingest_mode: Literal["FILE", "API", "SFTP"] | None = None
    timezone: str | None = Field(default=None, max_length=64)
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    is_active: bool | None = None


class DataSourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    code: str
    name: str
    system_type: str
    ingest_mode: str
    timezone: str
    default_currency: str
    is_active: bool
    created_at: datetime
