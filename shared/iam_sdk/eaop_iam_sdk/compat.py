"""Bidirectional permission compatibility mapper between EAOP IAM standard codes and ReconcileX V1.x codes."""

from __future__ import annotations

RECONCILEX_PREFIX = "reconcilex:"

LEGACY_TO_IAM_PERMS: dict[str, str] = {
    "datasource:read": "reconcilex:datasource:read",
    "datasource:manage": "reconcilex:datasource:manage",
    "import:read": "reconcilex:import:read",
    "import:execute": "reconcilex:import:execute",
    "rule:manage": "reconcilex:rule:manage",
    "recon_job:run": "reconcilex:recon_job:run",
    "exception:read": "reconcilex:exception:read",
    "exception:read_single": "reconcilex:exception:read_single",
    "exception:ai_analyze": "reconcilex:exception:ai_analyze",
    "ai_draft:write": "reconcilex:ai_draft:write",
    "resolution:propose": "reconcilex:resolution:propose",
    "resolution:comment": "reconcilex:resolution:comment",
    "approval:approve_l1": "reconcilex:approval:approve_l1",
    "approval:approve_l2": "reconcilex:approval:approve_l2",
    "audit_log:read": "reconcilex:audit_log:read",
    "tenant:manage_users": "reconcilex:tenant:manage_users",
}

IAM_TO_LEGACY_PERMS: dict[str, str] = {v: k for k, v in LEGACY_TO_IAM_PERMS.items()}


def from_reconcilex_legacy_permission(legacy_code: str) -> str:
    return LEGACY_TO_IAM_PERMS.get(legacy_code, legacy_code)


def to_reconcilex_legacy_permission(iam_code: str) -> str:
    if iam_code in IAM_TO_LEGACY_PERMS:
        return IAM_TO_LEGACY_PERMS[iam_code]
    if iam_code.startswith(RECONCILEX_PREFIX):
        return iam_code[len(RECONCILEX_PREFIX) :]
    return iam_code


def map_iam_permissions_to_reconcilex(iam_permissions: set[str] | frozenset[str] | list[str]) -> frozenset[str]:
    """Translate `reconcilex:<res>:<act>` permissions into ReconcileX's canonical permission strings."""
    mapped: set[str] = set()
    for perm in iam_permissions:
        if perm in IAM_TO_LEGACY_PERMS:
            mapped.add(IAM_TO_LEGACY_PERMS[perm])
        elif perm.startswith(RECONCILEX_PREFIX):
            mapped.add(perm[len(RECONCILEX_PREFIX) :])
    return frozenset(mapped)
