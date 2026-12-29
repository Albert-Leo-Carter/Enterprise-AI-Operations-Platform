"""Enterprise Tool Registry APIs (`/api/v1/ai/tool-registry/*`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import M6Identity, require_permission
from app.schemas.m6 import (
    ApiResponse,
    ToolGrantCreate,
    ToolGrantOut,
    ToolInvokeRequest,
    ToolInvokeResponse,
    ToolOut,
    ToolRegisterRequest,
    ToolUpdateRequest,
)
from app.services import tool_registry_service

router = APIRouter(prefix="/ai/tool-registry", tags=["Tool Registry"])


@router.post("/tools", response_model=ApiResponse[ToolOut])
async def register_tool(
    request: Request,
    payload: ToolRegisterRequest,
    identity: M6Identity = Depends(require_permission("ai:tool:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[ToolOut]:
    tool = await tool_registry_service.register_tool(session, identity=identity, payload=payload)
    return ApiResponse(data=ToolOut.model_validate(tool), trace_id=request.state.trace_id)


@router.get("/tools", response_model=ApiResponse[list[ToolOut]])
async def list_tools(
    request: Request,
    identity: M6Identity = Depends(require_permission("ai:tool:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[ToolOut]]:
    rows = await tool_registry_service.list_tools(session, identity=identity)
    return ApiResponse(data=[ToolOut.model_validate(r) for r in rows], trace_id=request.state.trace_id)


@router.get("/tools/{tool_id}", response_model=ApiResponse[ToolOut])
async def get_tool(
    request: Request,
    tool_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:tool:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[ToolOut]:
    tool = await tool_registry_service.get_tool(session, identity=identity, tool_id=tool_id)
    return ApiResponse(data=ToolOut.model_validate(tool), trace_id=request.state.trace_id)


@router.patch("/tools/{tool_id}", response_model=ApiResponse[ToolOut])
async def update_tool(
    request: Request,
    tool_id: UUID,
    payload: ToolUpdateRequest,
    identity: M6Identity = Depends(require_permission("ai:tool:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[ToolOut]:
    tool = await tool_registry_service.update_tool(session, identity=identity, tool_id=tool_id, payload=payload)
    return ApiResponse(data=ToolOut.model_validate(tool), trace_id=request.state.trace_id)


@router.delete("/tools/{tool_id}", response_model=ApiResponse[dict[str, str]])
async def delete_tool(
    request: Request,
    tool_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:tool:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, str]]:
    await tool_registry_service.delete_tool(session, identity=identity, tool_id=tool_id)
    return ApiResponse(data={"deleted_tool_id": str(tool_id)}, trace_id=request.state.trace_id)


@router.post("/tools/{tool_id}/grants", response_model=ApiResponse[ToolGrantOut])
async def create_grant(
    request: Request,
    tool_id: UUID,
    payload: ToolGrantCreate,
    identity: M6Identity = Depends(require_permission("ai:tool:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[ToolGrantOut]:
    grant = await tool_registry_service.create_tool_grant(session, identity=identity, tool_id=tool_id, payload=payload)
    return ApiResponse(data=ToolGrantOut.model_validate(grant), trace_id=request.state.trace_id)


@router.get("/tools/{tool_id}/grants", response_model=ApiResponse[list[ToolGrantOut]])
async def list_grants(
    request: Request,
    tool_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:tool:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[ToolGrantOut]]:
    rows = await tool_registry_service.list_tool_grants(session, identity=identity, tool_id=tool_id)
    return ApiResponse(data=[ToolGrantOut.model_validate(r) for r in rows], trace_id=request.state.trace_id)


@router.post("/tools/{tool_id}/invoke", response_model=ApiResponse[ToolInvokeResponse])
async def invoke_tool(
    request: Request,
    tool_id: UUID,
    payload: ToolInvokeRequest,
    identity: M6Identity = Depends(require_permission("ai:tool:invoke")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[ToolInvokeResponse]:
    res = await tool_registry_service.invoke_tool(session, identity=identity, tool_id=tool_id, payload=payload)
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.get("/audits", response_model=ApiResponse[list[dict[str, object]]])
async def tool_audits(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    identity: M6Identity = Depends(require_permission("ai:audit:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    rows = await tool_registry_service.list_tool_audits(session, identity=identity, limit=limit)
    data = [
        {
            "id": str(r.id),
            "tenant_id": str(r.tenant_id),
            "tool_id": str(r.tool_id) if r.tool_id else None,
            "tool_code": r.tool_code,
            "user_id": str(r.user_id),
            "trace_id": r.trace_id,
            "protocol": r.protocol,
            "status": r.status,
            "http_status": r.http_status,
            "latency_ms": r.latency_ms,
            "request_summary_redacted": r.request_summary_redacted,
            "error_message_redacted": r.error_message_redacted,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
    return ApiResponse(data=data, trace_id=request.state.trace_id)
