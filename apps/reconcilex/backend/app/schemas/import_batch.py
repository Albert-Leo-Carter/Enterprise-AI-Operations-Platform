from __future__ import annotations

from datetime import date, datetime
from ipaddress import IPv4Address, IPv4Interface, IPv6Address, IPv6Interface
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict


def _coerce_inet_to_str(value: Any) -> Any:
    """Convert PostgreSQL asyncpg IPv4/IPv6 address objects back to strings."""
    if isinstance(value, (IPv4Address, IPv6Address, IPv4Interface, IPv6Interface)):
        return str(value)
    return value

from app.core.decimal_utils import MoneyDecimal


class ImportBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    data_source_id: UUID
    mapping_template_id: UUID | None
    business_date_start: date
    business_date_end: date
    file_name: str
    file_sha256: str
    idempotency_key: str
    status: str
    total_rows: int
    valid_rows: int
    duplicate_rows: int
    error_rows: int
    total_amount: MoneyDecimal
    error_summary: dict[str, Any] | None
    parquet_path: str | None
    created_by: UUID
    created_at: datetime


class StandardizedTransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    batch_id: UUID
    data_source_id: UUID
    system_type: str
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
    counterparty_id: str | None
    dedup_hash: str
    duplicate_flag: str
    raw_row_number: int


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    actor_type: str
    actor_id: str
    actor_display_name: str | None = None
    action: str
    resource_type: str
    resource_id: UUID | None
    before_state: dict[str, Any] | None
    after_state: dict[str, Any] | None
    trace_id: str
    client_ip: Annotated[str | None, BeforeValidator(_coerce_inet_to_str)]
    created_at: datetime


class ImportRowErrorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    batch_id: UUID
    row_number: int
    error_message: str
    raw_payload: dict[str, Any]
    created_at: datetime
