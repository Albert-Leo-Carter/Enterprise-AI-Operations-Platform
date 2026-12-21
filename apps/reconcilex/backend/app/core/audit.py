"""Immutable audit logging service."""

from __future__ import annotations

import ipaddress
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import get_tenant_context
from app.models.governance import AuditLog


def _normalize_client_ip(raw_ip: str | None) -> str | None:
    if not raw_ip:
        return None
    candidate = str(raw_ip).strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


async def write_audit_log(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    action: str,
    resource_type: str,
    resource_id: UUID | None = None,
    actor_type: str = "USER",
    actor_id: str | None = None,
    before_state: dict[str, Any] | None = None,
    after_state: dict[str, Any] | None = None,
    trace_id: str | None = None,
    client_ip: str | None = None,
) -> AuditLog:
    ctx = get_tenant_context()
    resolved_actor_id = actor_id or (str(ctx.user_id) if ctx and ctx.user_id else "system")
    resolved_trace_id = trace_id or (ctx.trace_id if ctx and ctx.trace_id else "internal")
    resolved_ip = _normalize_client_ip(client_ip or (ctx.client_ip if ctx else None))

    entry = AuditLog(
        tenant_id=tenant_id,
        actor_type=actor_type,
        actor_id=resolved_actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        before_state=before_state,
        after_state=after_state,
        trace_id=resolved_trace_id,
        client_ip=resolved_ip,
    )
    session.add(entry)
    return entry
