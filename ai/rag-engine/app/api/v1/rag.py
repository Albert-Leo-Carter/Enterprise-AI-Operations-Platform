"""Hybrid RAG Retrieval & Audit APIs (`/api/v1/ai/rag/*`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import M6Identity, require_permission
from app.schemas.m6 import ApiResponse, RagQueryRequest, RagQueryResponse
from app.services import rag_service

router = APIRouter(prefix="/ai/rag", tags=["RAG Engine"])


@router.post("/query", response_model=ApiResponse[RagQueryResponse])
async def rag_query(
    request: Request,
    payload: RagQueryRequest,
    identity: M6Identity = Depends(require_permission("ai:rag:query")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[RagQueryResponse]:
    res = await rag_service.execute_hybrid_rag_query(session, identity=identity, payload=payload)
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.get("/audits", response_model=ApiResponse[list[dict[str, object]]])
async def rag_audits(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    identity: M6Identity = Depends(require_permission("ai:audit:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    rows = await rag_service.list_rag_audits(session, identity=identity, limit=limit)
    data = [
        {
            "id": str(r.id),
            "tenant_id": str(r.tenant_id),
            "user_id": str(r.user_id),
            "trace_id": r.trace_id,
            "query_hash": r.query_hash,
            "query_redacted": r.query_redacted,
            "authorized_kb_count": r.authorized_kb_count,
            "result_count": r.result_count,
            "vector_backend": r.vector_backend,
            "rerank_used": r.rerank_used,
            "latency_ms": r.latency_ms,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
    return ApiResponse(data=data, trace_id=request.state.trace_id)
