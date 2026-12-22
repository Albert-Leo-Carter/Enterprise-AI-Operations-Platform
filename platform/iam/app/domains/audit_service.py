"""Append-Only login log and security audit log recording & querying service."""

from __future__ import annotations

import ipaddress
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rls import get_identity_context
from app.models.audit import IAMAuditLog, IAMLoginLog
from app.schemas.common import PaginatedData
from app.schemas.iam import AuditLogSummary, LoginLogSummary


def normalize_client_ip(raw_ip: str | None) -> str | None:
    if not raw_ip:
        return None
    candidate = str(raw_ip).strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


async def record_login_log(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    login_identifier: str,
    event_type: str,
    user_id: UUID | None = None,
    failure_reason: str | None = None,
    session_id: UUID | None = None,
    client_ip: str | None = None,
    user_agent: str | None = None,
    trace_id: str | None = None,
) -> IAMLoginLog:
    ctx = get_identity_context()
    entry = IAMLoginLog(
        tenant_id=tenant_id,
        user_id=user_id,
        login_identifier=login_identifier[:255],
        event_type=event_type,
        failure_reason=failure_reason,
        session_id=session_id,
        client_ip=normalize_client_ip(client_ip or (ctx.client_ip if ctx else None)),
        user_agent=(user_agent or (ctx.user_agent if ctx else None) or "")[:512] or None,
        trace_id=trace_id or (ctx.trace_id if ctx and ctx.trace_id else "internal"),
    )
    session.add(entry)
    return entry


async def record_audit_log(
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
) -> IAMAuditLog:
    ctx = get_identity_context()
    resolved_actor = actor_id or (str(ctx.user_id) if ctx else "system")
    resolved_trace = trace_id or (ctx.trace_id if ctx and ctx.trace_id else "internal")
    resolved_ip = normalize_client_ip(client_ip or (ctx.client_ip if ctx else None))

    entry = IAMAuditLog(
        tenant_id=tenant_id,
        actor_type=actor_type,
        actor_id=resolved_actor[:64],
        action=action[:64],
        resource_type=resource_type[:64],
        resource_id=resource_id,
        before_state=before_state,
        after_state=after_state,
        trace_id=resolved_trace[:64],
        client_ip=resolved_ip,
    )
    session.add(entry)
    return entry


async def list_login_logs(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    event_type: str | None = None,
    user_id: UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> PaginatedData[LoginLogSummary]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    stmt = select(IAMLoginLog).where(IAMLoginLog.tenant_id == tenant_id)
    count_stmt = select(func.count(IAMLoginLog.id)).where(IAMLoginLog.tenant_id == tenant_id)
    if event_type:
        stmt = stmt.where(IAMLoginLog.event_type == event_type)
        count_stmt = count_stmt.where(IAMLoginLog.event_type == event_type)
    if user_id:
        stmt = stmt.where(IAMLoginLog.user_id == user_id)
        count_stmt = count_stmt.where(IAMLoginLog.user_id == user_id)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = (
        await session.execute(
            stmt.order_by(IAMLoginLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()

    return PaginatedData(
        items=[
            LoginLogSummary(
                id=r.id,
                tenant_id=r.tenant_id,
                user_id=r.user_id,
                login_identifier=r.login_identifier,
                event_type=r.event_type,
                failure_reason=r.failure_reason,
                session_id=r.session_id,
                client_ip=str(r.client_ip) if r.client_ip else None,
                user_agent=r.user_agent,
                trace_id=r.trace_id,
                created_at=r.created_at,
            )
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


async def list_audit_logs(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    action: str | None = None,
    resource_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> PaginatedData[AuditLogSummary]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    stmt = select(IAMAuditLog).where(IAMAuditLog.tenant_id == tenant_id)
    count_stmt = select(func.count(IAMAuditLog.id)).where(IAMAuditLog.tenant_id == tenant_id)
    if action:
        stmt = stmt.where(IAMAuditLog.action == action)
        count_stmt = count_stmt.where(IAMAuditLog.action == action)
    if resource_type:
        stmt = stmt.where(IAMAuditLog.resource_type == resource_type)
        count_stmt = count_stmt.where(IAMAuditLog.resource_type == resource_type)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = (
        await session.execute(
            stmt.order_by(IAMAuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()

    return PaginatedData(
        items=[
            AuditLogSummary(
                id=r.id,
                tenant_id=r.tenant_id,
                actor_type=r.actor_type,
                actor_id=r.actor_id,
                action=r.action,
                resource_type=r.resource_type,
                resource_id=r.resource_id,
                before_state=r.before_state,
                after_state=r.after_state,
                trace_id=r.trace_id,
                client_ip=str(r.client_ip) if r.client_ip else None,
                created_at=r.created_at,
            )
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )
