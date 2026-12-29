"""OpenAPI / MCP contract validation and IAM secondary authorization evaluator."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

TOOL_PROTOCOLS = frozenset({"OPENAPI", "MCP", "REST", "FUNCTION"})
TOOL_RISK_LEVELS = frozenset({"LOW", "MEDIUM", "HIGH"})
ADMIN_ROLES = frozenset({"PLATFORM_SUPER_ADMIN", "GROUP_ADMIN", "TENANT_ADMIN"})


@dataclass(frozen=True)
class ToolAuthorizationDecision:
    allowed: bool
    reason: str
    effective_rpm_limit: int


def validate_tool_contract(protocol: str, contract_schema: dict[str, Any]) -> None:
    """Validate minimal structural contract for OPENAPI / MCP / REST / FUNCTION registrations."""
    proto = (protocol or "").strip().upper()
    if proto not in TOOL_PROTOCOLS:
        raise ValueError(f"Unsupported tool protocol: {protocol}")
    if not isinstance(contract_schema, dict):
        raise ValueError("contract_schema must be a JSON object")

    if proto == "OPENAPI":
        if "openapi" not in contract_schema and "paths" not in contract_schema:
            raise ValueError("OPENAPI contract_schema must include 'openapi' or 'paths'")
    elif proto == "MCP":
        if not contract_schema.get("method") and not contract_schema.get("tool_name"):
            raise ValueError("MCP contract_schema must include 'method' or 'tool_name'")


def evaluate_tool_authorization(
    *,
    enabled: bool,
    required_permissions: Iterable[str],
    allowed_roles: Iterable[str],
    allowed_app_codes: Iterable[str],
    default_rpm: int,
    grants: list[dict[str, Any]],
    caller_user_id: str,
    caller_roles: Iterable[str],
    caller_permissions: Iterable[str],
    caller_org_ids: Iterable[str],
    caller_app_code: str,
    is_hq_supervisory: bool,
) -> ToolAuthorizationDecision:
    """Zero-trust IAM secondary authorization before any tool invocation.

    Rules:
    1. Disabled tools are always denied.
    2. HQ supervisory sessions are strictly read-only and CANNOT invoke tools.
    3. Every `required_permissions` entry MUST be present in `caller_permissions` (403 otherwise).
    4. If `allowed_app_codes` is non-empty, `caller_app_code` MUST match.
    5. If `allowed_roles` is non-empty or explicit tenant `grants` exist, caller must satisfy
       either an admin role, an allowed role, or an active matching grant (USER / ROLE / ORG / APP).
    """
    if not enabled:
        return ToolAuthorizationDecision(False, "Tool is disabled", default_rpm)
    if is_hq_supervisory:
        return ToolAuthorizationDecision(False, "HQ supervisory sessions are read-only and cannot invoke tools", default_rpm)

    perm_set = {str(p).strip() for p in caller_permissions if str(p).strip()}
    req_perms = {str(p).strip() for p in required_permissions if str(p).strip()}
    missing_perms = sorted(req_perms - perm_set)
    if missing_perms:
        return ToolAuthorizationDecision(
            False,
            f"IAM secondary authz denied: missing required permissions {missing_perms}",
            default_rpm,
        )

    app_allow = {str(a).strip().lower() for a in allowed_app_codes if str(a).strip()}
    if app_allow and (caller_app_code or "").strip().lower() not in app_allow:
        return ToolAuthorizationDecision(
            False,
            f"Application '{caller_app_code}' is not authorized to invoke this tool",
            default_rpm,
        )

    role_set = {str(r).strip() for r in caller_roles if str(r).strip()}
    org_set = {str(o).strip() for o in caller_org_ids if str(o).strip()}
    role_allow = {str(r).strip() for r in allowed_roles if str(r).strip()}

    effective_rpm = max(1, int(default_rpm or 60))
    active_grants = [g for g in grants if g.get("enabled", True)]

    matched_grant_rpms: list[int] = []
    for g in active_grants:
        gtype = str(g.get("grantee_type") or "").upper()
        gid = str(g.get("grantee_id") or "").strip()
        matched = (
            (gtype == "USER" and gid == str(caller_user_id))
            or (gtype == "ROLE" and gid in role_set)
            or (gtype == "ORG" and gid in org_set)
            or (gtype == "APP" and gid.lower() == (caller_app_code or "").strip().lower())
        )
        if matched:
            override = g.get("max_rpm_override")
            matched_grant_rpms.append(int(override) if override else effective_rpm)

    if matched_grant_rpms:
        return ToolAuthorizationDecision(True, "Authorized via tenant tool grant", max(matched_grant_rpms))

    if role_set & ADMIN_ROLES:
        return ToolAuthorizationDecision(True, "Authorized via tenant admin role", effective_rpm)

    if role_allow:
        if role_allow & role_set:
            return ToolAuthorizationDecision(True, "Authorized via allowed_roles", effective_rpm)
        return ToolAuthorizationDecision(
            False,
            "IAM secondary authz denied: caller role is not in tool allowed_roles or tenant grants",
            effective_rpm,
        )

    if active_grants:
        # Tool has explicit grants configured, and caller matched none
        return ToolAuthorizationDecision(
            False,
            "IAM secondary authz denied: caller has no matching tenant grant for this tool",
            effective_rpm,
        )

    return ToolAuthorizationDecision(True, "Authorized within tenant boundary", effective_rpm)
