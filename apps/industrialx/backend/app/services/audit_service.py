"""Append-only redacted audit event helper for IndustrialX (`indx_work_order_audit_events`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages
from app.core.iam_auth import INDXIdentity
from app.core.ids import utcnow
from app.models.indx_models import WorkOrderAuditEvent

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict  # noqa: E402


def record_audit_event(
    session: AsyncSession,
    identity: INDXIdentity,
    *,
    event_type: str,
    resource_type: str,
    resource_id: str,
    work_order_id: UUID | None = None,
    decision: str = "RECORDED",
    details: dict[str, Any] | None = None,
) -> WorkOrderAuditEvent:
    """Append an immutable, PII-redacted audit record to `indx_work_order_audit_events`."""
    ev = WorkOrderAuditEvent(
        tenant_id=identity.tenant_id,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=str(resource_id),
        work_order_id=work_order_id,
        actor_id=identity.user_id,
        decision=decision,
        details_redacted_json=mask_pii_dict(details or {}),
        trace_id=identity.trace_id,
        created_at=utcnow(),
    )
    session.add(ev)
    return ev
