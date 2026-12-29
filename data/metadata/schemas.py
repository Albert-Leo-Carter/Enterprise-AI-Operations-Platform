"""Pydantic v2 schemas for `data/metadata/`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

PIILevel = Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED_PII"]
PIITag = Literal["NONE", "PHONE", "EMAIL", "ID_CARD", "BANK_CARD", "NAME", "ADDRESS", "CREDENTIAL"]


class AssetFieldInput(BaseModel):
    field_name: str = Field(..., min_length=1, max_length=128)
    data_type: str = Field(..., min_length=1, max_length=64)
    nullable: bool = True
    is_primary_key: bool = False
    pii_tag: PIITag = "NONE"
    sensitivity_level: PIILevel = "INTERNAL"
    description: str = Field(default="", max_length=512)


class AssetCreateRequest(BaseModel):
    database_name: str = Field(..., min_length=1, max_length=128)
    schema_name: str = Field(default="public", min_length=1, max_length=128)
    table_name: str = Field(..., min_length=1, max_length=128)
    asset_type: Literal["TABLE", "VIEW", "DATASET"] = "TABLE"
    domain: str = Field(default="general", min_length=1, max_length=64)
    business_owner: str = Field(..., min_length=1, max_length=128)
    pii_level: PIILevel = "INTERNAL"
    description: str = Field(default="", max_length=2000)
    tags: list[str] = Field(default_factory=list)
    fields: list[AssetFieldInput] = Field(default_factory=list)


class AssetUpdateRequest(BaseModel):
    business_owner: str | None = Field(default=None, min_length=1, max_length=128)
    domain: str | None = Field(default=None, min_length=1, max_length=64)
    pii_level: PIILevel | None = None
    description: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = None
    fields: list[AssetFieldInput] | None = None
    change_summary: str = Field(default="Schema/metadata update", min_length=1, max_length=512)


class AssetFieldResponse(BaseModel):
    id: UUID
    field_name: str
    data_type: str
    nullable: bool
    is_primary_key: bool
    pii_tag: str
    sensitivity_level: str
    description: str


class AssetVersionResponse(BaseModel):
    id: UUID
    asset_id: UUID
    version_number: int
    change_summary: str
    schema_snapshot: dict[str, Any]
    changed_by: UUID
    created_at: datetime


class AssetResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    asset_qualified_name: str
    database_name: str
    schema_name: str
    table_name: str
    asset_type: str
    domain: str
    business_owner: str
    pii_level: str
    description: str
    tags: list[str]
    current_version: int
    fields: list[AssetFieldResponse]
    created_by: UUID
    created_at: datetime
    updated_at: datetime
