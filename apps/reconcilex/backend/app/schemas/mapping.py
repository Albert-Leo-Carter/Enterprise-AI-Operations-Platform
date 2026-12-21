from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import MoneyDecimal


class MappingTemplateCreate(BaseModel):
    data_source_id: UUID
    name: str = Field(..., min_length=2, max_length=128)
    file_format: Literal["CSV", "XLSX", "JSON"] = "CSV"
    header_row_index: int = Field(default=0, ge=0, le=50)
    column_mappings: dict[str, str]
    status_mappings: dict[str, str] = Field(default_factory=dict)
    sign_rules: dict[str, Any] = Field(default_factory=dict)


class MappingTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    is_active: bool | None = None


class MappingTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    data_source_id: UUID
    name: str
    version: int
    file_format: str
    header_row_index: int
    column_mappings: dict[str, Any]
    status_mappings: dict[str, str]
    sign_rules: dict[str, Any]
    is_active: bool
    created_at: datetime


class StandardizedRowPreview(BaseModel):
    raw_row_number: int
    business_key: str
    parent_business_key: str | None
    external_ref_key: str | None
    trans_type: str
    currency: str
    gross_amount: MoneyDecimal
    fee_amount: MoneyDecimal
    net_amount: MoneyDecimal
    standard_status: str
    raw_status: str
    biz_time: datetime
    biz_date: date
    duplicate_flag: str


class MappingPreviewResponse(BaseModel):
    total_rows: int
    valid_rows: int
    duplicate_rows: int
    error_rows: int
    total_amount: MoneyDecimal
    sample_rows: list[StandardizedRowPreview]
    sample_errors: list[dict[str, Any]]
