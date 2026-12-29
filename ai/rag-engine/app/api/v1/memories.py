"""5-Layer Controlled Memory APIs (`/api/v1/ai/memories/*`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import M6Identity, require_permission
from app.schemas.m6 import (
    ApiResponse,
    MemoryCleanupResponse,
    MemoryEraseRequest,
    MemoryEraseResponse,
    MemoryOut,
    MemoryRetrieveRequest,
    MemoryWriteRequest,
)
from app.services import memory_service

router = APIRouter(prefix="/ai/memories", tags=["5-Layer Memory"])


@router.post("", response_model=ApiResponse[MemoryOut])
async def write_memory(
    request: Request,
    payload: MemoryWriteRequest,
    identity: M6Identity = Depends(require_permission("ai:memory:write")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[MemoryOut]:
    item = await memory_service.write_memory(session, identity=identity, payload=payload)
    return ApiResponse(data=item, trace_id=request.state.trace_id)


@router.get("", response_model=ApiResponse[list[MemoryOut]])
async def list_memories(
    request: Request,
    memory_type: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
    agent_id: UUID | None = Query(default=None),
    app_code: str | None = Query(default=None),
    business_key: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    identity: M6Identity = Depends(require_permission("ai:memory:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[MemoryOut]]:
    rows = await memory_service.list_memories(
        session,
        identity=identity,
        memory_type=memory_type,
        session_id=session_id,
        agent_id=agent_id,
        app_code=app_code,
        business_key=business_key,
        limit=limit,
    )
    return ApiResponse(data=rows, trace_id=request.state.trace_id)


@router.post("/retrieve", response_model=ApiResponse[list[MemoryOut]])
async def retrieve_memories(
    request: Request,
    payload: MemoryRetrieveRequest,
    identity: M6Identity = Depends(require_permission("ai:memory:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[MemoryOut]]:
    rows = await memory_service.retrieve_memories(session, identity=identity, payload=payload)
    return ApiResponse(data=rows, trace_id=request.state.trace_id)


@router.post("/cleanup", response_model=ApiResponse[MemoryCleanupResponse])
async def cleanup_memories(
    request: Request,
    memory_type: str | None = Query(default=None),
    identity: M6Identity = Depends(require_permission("ai:memory:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[MemoryCleanupResponse]:
    res = await memory_service.cleanup_expired_memories(session, identity=identity, memory_type=memory_type)
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.post("/erase", response_model=ApiResponse[MemoryEraseResponse])
async def erase_memories(
    request: Request,
    payload: MemoryEraseRequest,
    identity: M6Identity = Depends(require_permission("ai:memory:write")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[MemoryEraseResponse]:
    res = await memory_service.erase_memories_privacy(session, identity=identity, payload=payload)
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.get("/audits", response_model=ApiResponse[list[dict[str, object]]])
async def memory_audits(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    identity: M6Identity = Depends(require_permission("ai:audit:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    rows = await memory_service.list_memory_audits(session, identity=identity, limit=limit)
    data = [
        {
            "id": str(r.id),
            "tenant_id": str(r.tenant_id),
            "actor_user_id": str(r.actor_user_id),
            "target_user_id": str(r.target_user_id) if r.target_user_id else None,
            "trace_id": r.trace_id,
            "action": r.action,
            "memory_type": r.memory_type,
            "affected_count": r.affected_count,
            "details_redacted": r.details_redacted,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.delete("/{memory_id}", response_model=ApiResponse[dict[str, str]])
async def delete_memory(
    request: Request,
    memory_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:memory:write")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, str]]:
    await memory_service.delete_single_memory(session, identity=identity, memory_id=memory_id)
    return ApiResponse(data={"deleted_memory_id": str(memory_id)}, trace_id=request.state.trace_id)
