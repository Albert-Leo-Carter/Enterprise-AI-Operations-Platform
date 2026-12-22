"""Standardized EAOP IAM token claim and verified identity dataclasses."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class IAMTokenClaims:
    issuer: str
    user_id: UUID
    tenant_id: UUID
    tenant_code: str
    tenant_type: str
    session_id: UUID
    jti: str
    token_version: int
    roles: tuple[str, ...]
    pver: str
    audiences: tuple[str, ...]
    iat: int
    exp: int
    primary_org_id: UUID | None = None
    hq_tenant_id: UUID | None = None


@dataclass(frozen=True)
class VerifiedIdentity:
    claims: IAMTokenClaims
    email: str
    display_name: str
    effective_roles: tuple[str, ...]
    effective_permissions: frozenset[str]
    primary_org_path: str | None = None
    is_hq_supervisory: bool = False
