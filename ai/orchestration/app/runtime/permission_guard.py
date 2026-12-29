"""Strict zero-privilege-escalation permission intersection & HQ read-only guard.

Invariant:
    effective_permissions = User IAM Permissions ∩ Workflow Policy ∩ Target Agent Tool Allowlist
    Group HQ supervisory sessions are ALWAYS locked read-only (blocks write nodes/plans).
"""

from __future__ import annotations

from collections.abc import Iterable

from app.core.errors import ForbiddenError, OrchErrorCode

_WRITE_PERMISSION_MARKERS = (":write", ":manage", ":delete", ":approve", ":execute_write", ":mutate")


def is_write_permission(perm: str) -> bool:
    low = (perm or "").strip().lower()
    return any(low.endswith(m) or m in low for m in _WRITE_PERMISSION_MARKERS)


def compute_effective_permissions(
    *,
    user_permissions: frozenset[str],
    workflow_policy_permissions: Iterable[str] | None,
    target_agent_allowlist: Iterable[str] | None,
    node_required_permissions: Iterable[str] | None = None,
    is_hq_supervisory: bool = False,
    requires_write: bool = False,
) -> list[str]:
    """Compute strict permission intersection and enforce zero privilege escalation."""
    if is_hq_supervisory and requires_write:
        raise ForbiddenError(
            "Group HQ supervisory session is strictly read-only; write/mutating orchestration node is forbidden",
            code=OrchErrorCode.HQ_READONLY_VIOLATION,
        )

    effective = set(user_permissions)

    wf_policy = {str(p).strip() for p in (workflow_policy_permissions or []) if str(p).strip()}
    if wf_policy:
        effective &= wf_policy

    agent_allow = {str(p).strip() for p in (target_agent_allowlist or []) if str(p).strip()}
    if agent_allow:
        effective &= agent_allow

    if is_hq_supervisory:
        effective = {p for p in effective if not is_write_permission(p)}

    req_perms = {str(p).strip() for p in (node_required_permissions or []) if str(p).strip()}
    if req_perms:
        missing = sorted(req_perms - effective)
        if missing:
            raise ForbiddenError(
                f"Zero-privilege-escalation gate blocked node execution; missing effective permissions: {', '.join(missing)}",
                code=OrchErrorCode.PERMISSION_DENIED,
            )

    return sorted(effective)
