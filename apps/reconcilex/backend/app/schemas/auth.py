from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    tenant_code: str = Field(..., min_length=2, max_length=64)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)


class BootstrapTenantRequest(BaseModel):
    tenant_code: str = Field(..., min_length=2, max_length=64)
    tenant_name: str = Field(..., min_length=2, max_length=128)
    admin_email: str = Field(..., min_length=3, max_length=255)
    admin_name: str = Field(..., min_length=1, max_length=100)
    admin_password: str = Field(..., min_length=8, max_length=128)


class CreateUserRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    full_name: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=8, max_length=128)
    role_codes: list[str] = Field(..., min_length=1)


class UserProfile(BaseModel):
    user_id: UUID
    tenant_id: UUID
    tenant_code: str
    tenant_name: str
    email: str
    full_name: str
    roles: list[str]
    permissions: list[str]
    approval_policy: dict[str, Any]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    profile: UserProfile


class TenantUserSummary(BaseModel):
    id: UUID
    email: str
    full_name: str
    is_active: bool
    roles: list[str]
    created_at: datetime


class TenantRegistrationReceipt(BaseModel):
    tenant_id: UUID
    tenant_code: str
    tenant_name: str
    status: str
    admin_email: str
    message: str


class UpdateUserRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None
    role_codes: list[str] | None = Field(default=None, min_length=1)
    password: str | None = Field(default=None, min_length=8, max_length=128)


class ApprovalPolicyUpdate(BaseModel):
    low_risk_threshold: str = Field(..., min_length=1, max_length=32)
    high_risk_threshold: str = Field(..., min_length=1, max_length=32)


class RuntimeModeResponse(BaseModel):
    allow_dev_bootstrap: bool
    allow_self_registration: bool
