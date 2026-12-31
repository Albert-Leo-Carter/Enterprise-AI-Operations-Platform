"""Append-only redacted audit event helper for AssetX (`assetx_audit_events`)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages
from app.core.iam_auth import AssetXIdentity
from app.core.ids import utcnow
from app.models.assetx_models import AssetAuditEvent

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict  # noqa: E402


def record_audit_event(
    session: AsyncSession,
    identity: AssetXIdentity,
    *,
    event_type: str,
    resource_type: str,
    resource_id: str,
    decision: str = "RECORDED",
    details: dict[str, Any] | None = None,
) -> AssetAuditEvent:
    """Append an immutable, PII-redacted audit record to `assetx_audit_events`."""
    ev = AssetAuditEvent(
        tenant_id=identity.tenant_id,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=str(resource_id),
        actor_id=identity.user_id,
        decision=decision,
        details_redacted_json=mask_pii_dict(details or {}),
        trace_id=identity.trace_id,
        created_at=utcnow(),
    )
    session.add(ev)
    return ev
