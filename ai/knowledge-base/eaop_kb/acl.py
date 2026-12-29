"""Pre-retrieval tenant, org, and role ACL hard-filtering helpers."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

ADMIN_BYPASS_ROLES = frozenset({"PLATFORM_SUPER_ADMIN", "GROUP_ADMIN", "TENANT_ADMIN"})


def is_kb_accessible(
    *,
    visibility_scope: str,
    allowed_org_ids: Iterable[str] | None,
    allowed_role_codes: Iterable[str] | None,
    user_roles: Iterable[str],
    user_org_ids: Iterable[str],
) -> bool:
    """Evaluate whether a caller within the SAME tenant can access a knowledge base.

    Tenant isolation is already enforced at the PostgreSQL 16 FORCE RLS layer;
    this function enforces intra-tenant visibility_scope (TENANT_ALL / ORG_SCOPED / ROLE_SCOPED).
    """
    role_set = {str(r).strip() for r in user_roles if str(r).strip()}
    if role_set & ADMIN_BYPASS_ROLES:
        return True

    scope = (visibility_scope or "TENANT_ALL").strip().upper()
    if scope == "TENANT_ALL":
        return True

    if scope == "ORG_SCOPED":
        allowed_orgs = {str(o).strip() for o in (allowed_org_ids or []) if str(o).strip()}
        caller_orgs = {str(o).strip() for o in user_org_ids if str(o).strip()}
        return bool(allowed_orgs and (allowed_orgs & caller_orgs))

    if scope == "ROLE_SCOPED":
        allowed_roles = {str(r).strip() for r in (allowed_role_codes or []) if str(r).strip()}
        return bool(allowed_roles and (allowed_roles & role_set))

    # Fail-closed on unknown visibility scope
    return False


def is_document_accessible(
    *,
    visibility_override: dict[str, Any] | None,
    user_roles: Iterable[str],
    user_org_ids: Iterable[str],
) -> bool:
    """Evaluate optional document-level org/role restriction on top of KB visibility."""
    if not visibility_override:
        return True
    role_set = {str(r).strip() for r in user_roles if str(r).strip()}
    if role_set & ADMIN_BYPASS_ROLES:
        return True

    req_orgs = {str(o).strip() for o in (visibility_override.get("allowed_org_ids") or []) if str(o).strip()}
    if req_orgs:
        caller_orgs = {str(o).strip() for o in user_org_ids if str(o).strip()}
        if not (req_orgs & caller_orgs):
            return False

    req_roles = {str(r).strip() for r in (visibility_override.get("allowed_role_codes") or []) if str(r).strip()}
    if req_roles and not (req_roles & role_set):
        return False

    return True
