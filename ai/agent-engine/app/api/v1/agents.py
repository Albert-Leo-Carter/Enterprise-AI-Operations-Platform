"""Agent Registry & Versioning endpoints (tenant-isolated, IAM-authorized)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.errors import NotFoundError
from app.core.iam_auth import AgentIdentity, require_agent_permission
from app.core.rls import apply_async_agent_rls_context
from app.models.agent import AgentDefinition, AgentVersion
from app.schemas.agent import AgentCreateRequest, AgentUpdateRequest, ApiResponse
from app.services import registry_service

router = APIRouter(prefix="/ai/agents", tags=["Agent Registry"])


def serialize_agent(a: AgentDefinition) -> dict[str, object]:
    return {
        "agent_id": str(a.id),
        "id": str(a.id),
        "tenant_id": str(a.tenant_id),
        "application_id": a.application_id,
        "agent_code": a.agent_code,
        "agent_name": a.agent_name,
        "description": a.description,
        "agent_type": a.agent_type,
        "version": a.version,
        "model_policy": a.model_policy,
        "tool_permissions": a.tool_permissions,
        "system_prompt": a.system_prompt,
        "system_prompt_version": a.system_prompt_version,
        "configuration": a.configuration,
        "status": a.status,
        "created_by": str(a.created_by),
        "created_at": a.created_at.isoformat(),
        "updated_at": a.updated_at.isoformat(),
    }


@router.get("", response_model=ApiResponse[list[dict[str, object]]])
async def list_agents(
    request: Request,
    status: str | None = None,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    stmt = select(AgentDefinition).where(AgentDefinition.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(AgentDefinition.status == status.upper())
    rows = (await session.scalars(stmt.order_by(desc(AgentDefinition.updated_at)))).all()
    return ApiResponse(data=[serialize_agent(r) for r in rows], trace_id=request.state.trace_id)


@router.post("", response_model=ApiResponse[dict[str, object]])
async def create_agent(
    request: Request,
    payload: AgentCreateRequest,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    agent, _ = await registry_service.register_agent(
        session,
        tenant_id=identity.tenant_id,
        actor_user_id=identity.user_id,
        application_id=payload.application_id or identity.application_id,
        agent_code=payload.agent_code,
        agent_name=payload.agent_name,
        description=payload.description,
        agent_type=payload.agent_type,
        system_prompt=payload.system_prompt,
        system_prompt_version=payload.system_prompt_version,
        model_policy=payload.model_policy.model_dump(),
        tool_permissions=payload.tool_permissions,
        configuration=payload.configuration.model_dump(),
        status=payload.status,
    )
    return ApiResponse(data=serialize_agent(agent), trace_id=request.state.trace_id)


@router.get("/{agent_id}", response_model=ApiResponse[dict[str, object]])
async def get_agent_detail(
    request: Request,
    agent_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    row = await session.scalar(
        select(AgentDefinition).where(AgentDefinition.tenant_id == identity.tenant_id, AgentDefinition.id == agent_id)
    )
    if not row:
        raise NotFoundError("Agent not found")
    return ApiResponse(data=serialize_agent(row), trace_id=request.state.trace_id)


@router.patch("/{agent_id}", response_model=ApiResponse[dict[str, object]])
async def patch_agent(
    request: Request,
    agent_id: UUID,
    payload: AgentUpdateRequest,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    updated = await registry_service.update_agent(
        session,
        tenant_id=identity.tenant_id,
        agent_id=agent_id,
        actor_user_id=identity.user_id,
        agent_name=payload.agent_name,
        description=payload.description,
        system_prompt=payload.system_prompt,
        system_prompt_version=payload.system_prompt_version,
        model_policy=payload.model_policy.model_dump() if payload.model_policy else None,
        tool_permissions=payload.tool_permissions,
        configuration=payload.configuration.model_dump() if payload.configuration else None,
        status=payload.status,
        change_summary=payload.change_summary,
    )
    return ApiResponse(data=serialize_agent(updated), trace_id=request.state.trace_id)


@router.get("/{agent_id}/versions", response_model=ApiResponse[list[dict[str, object]]])
async def list_agent_versions(
    request: Request,
    agent_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AgentVersion)
            .where(AgentVersion.tenant_id == identity.tenant_id, AgentVersion.agent_id == agent_id)
            .order_by(desc(AgentVersion.version))
        )
    ).all()
    return ApiResponse(
        data=[
            {
                "id": str(v.id),
                "agent_id": str(v.agent_id),
                "version": v.version,
                "system_prompt_version": v.system_prompt_version,
                "model_policy": v.model_policy,
                "tool_permissions": v.tool_permissions,
                "configuration": v.configuration,
                "change_summary": v.change_summary,
                "created_by": str(v.created_by),
                "created_at": v.created_at.isoformat(),
            }
            for v in rows
        ],
        trace_id=request.state.trace_id,
    )
