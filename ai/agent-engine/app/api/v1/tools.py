"""Tool Registry & discovery endpoints (FUNCTION_CALLING, INTERNAL_REST, MCP)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import AgentIdentity, require_agent_permission
from app.core.rls import apply_async_agent_rls_context
from app.models.agent import AgentTool
from app.schemas.agent import ApiResponse, ToolUpsertRequest
from app.services import registry_service

router = APIRouter(prefix="/ai/tools", tags=["Agent Tool Calling"])


def serialize_tool(t: AgentTool) -> dict[str, object]:
    return {
        "tool_id": str(t.id),
        "id": str(t.id),
        "tool_name": t.tool_name,
        "tool_type": t.tool_type,
        "description": t.description,
        "input_schema": t.input_schema,
        "output_schema": t.output_schema,
        "version": t.version,
        "permissions": t.permissions,
        "risk_level": t.risk_level,
        "requires_approval": t.requires_approval,
        "timeout_seconds": t.timeout_seconds,
        "retry_policy": t.retry_policy,
        "execution_config": t.execution_config,
        "enabled": t.enabled,
        "created_at": t.created_at.isoformat(),
        "updated_at": t.updated_at.isoformat(),
    }


@router.get("", response_model=ApiResponse[list[dict[str, object]]])
async def list_tools(
    request: Request,
    enabled_only: bool = False,
    identity: AgentIdentity = Depends(require_agent_permission("ai:tool:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    stmt = select(AgentTool).where(AgentTool.tenant_id == identity.tenant_id)
    if enabled_only:
        stmt = stmt.where(AgentTool.enabled.is_(True))
    rows = (await session.scalars(stmt.order_by(desc(AgentTool.updated_at)))).all()
    return ApiResponse(data=[serialize_tool(r) for r in rows], trace_id=request.state.trace_id)


@router.post("", response_model=ApiResponse[dict[str, object]])
async def upsert_tool(
    request: Request,
    payload: ToolUpsertRequest,
    identity: AgentIdentity = Depends(require_agent_permission("ai:tool:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    row = await registry_service.register_or_update_tool(
        session,
        tenant_id=identity.tenant_id,
        actor_user_id=identity.user_id,
        tool_name=payload.tool_name,
        tool_type=payload.tool_type,
        description=payload.description,
        input_schema=payload.input_schema,
        output_schema=payload.output_schema,
        version=payload.version,
        permissions=payload.permissions,
        risk_level=payload.risk_level,
        requires_approval=payload.requires_approval,
        timeout_seconds=payload.timeout_seconds,
        retry_policy=payload.retry_policy,
        execution_config=payload.execution_config,
        enabled=payload.enabled,
    )
    return ApiResponse(data=serialize_tool(row), trace_id=request.state.trace_id)
