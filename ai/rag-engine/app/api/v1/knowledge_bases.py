"""Knowledge Base & Document Ingestion APIs (`/api/v1/ai/knowledge-bases/*`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import M6Identity, require_permission
from app.schemas.m6 import (
    ApiResponse,
    ChunkOut,
    DocumentIngestRequest,
    DocumentOut,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    KnowledgeBaseUpdate,
)
from app.services import kb_service

router = APIRouter(prefix="/ai/knowledge-bases", tags=["Knowledge Base"])


@router.post("", response_model=ApiResponse[KnowledgeBaseOut])
async def create_kb(
    request: Request,
    payload: KnowledgeBaseCreate,
    identity: M6Identity = Depends(require_permission("ai:kb:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[KnowledgeBaseOut]:
    kb = await kb_service.create_knowledge_base(session, identity=identity, payload=payload)
    return ApiResponse(data=KnowledgeBaseOut.model_validate(kb), trace_id=request.state.trace_id)


@router.get("", response_model=ApiResponse[list[KnowledgeBaseOut]])
async def list_kbs(
    request: Request,
    identity: M6Identity = Depends(require_permission("ai:kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[KnowledgeBaseOut]]:
    rows = await kb_service.list_knowledge_bases(session, identity=identity)
    return ApiResponse(data=[KnowledgeBaseOut.model_validate(r) for r in rows], trace_id=request.state.trace_id)


@router.get("/{kb_id}", response_model=ApiResponse[KnowledgeBaseOut])
async def get_kb(
    request: Request,
    kb_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[KnowledgeBaseOut]:
    kb = await kb_service.get_knowledge_base(session, identity=identity, kb_id=kb_id)
    return ApiResponse(data=KnowledgeBaseOut.model_validate(kb), trace_id=request.state.trace_id)


@router.patch("/{kb_id}", response_model=ApiResponse[KnowledgeBaseOut])
async def update_kb(
    request: Request,
    kb_id: UUID,
    payload: KnowledgeBaseUpdate,
    identity: M6Identity = Depends(require_permission("ai:kb:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[KnowledgeBaseOut]:
    kb = await kb_service.update_knowledge_base(session, identity=identity, kb_id=kb_id, payload=payload)
    return ApiResponse(data=KnowledgeBaseOut.model_validate(kb), trace_id=request.state.trace_id)


@router.delete("/{kb_id}", response_model=ApiResponse[dict[str, str]])
async def delete_kb(
    request: Request,
    kb_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:kb:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, str]]:
    await kb_service.delete_knowledge_base(session, identity=identity, kb_id=kb_id)
    return ApiResponse(data={"deleted_kb_id": str(kb_id)}, trace_id=request.state.trace_id)


@router.post("/{kb_id}/documents", response_model=ApiResponse[DocumentOut])
async def ingest_document(
    request: Request,
    kb_id: UUID,
    payload: DocumentIngestRequest,
    identity: M6Identity = Depends(require_permission("ai:kb:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[DocumentOut]:
    doc = await kb_service.ingest_document(session, identity=identity, kb_id=kb_id, payload=payload)
    return ApiResponse(data=DocumentOut.model_validate(doc), trace_id=request.state.trace_id)


@router.get("/{kb_id}/documents", response_model=ApiResponse[list[DocumentOut]])
async def list_documents(
    request: Request,
    kb_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[DocumentOut]]:
    rows = await kb_service.list_documents(session, identity=identity, kb_id=kb_id)
    return ApiResponse(data=[DocumentOut.model_validate(r) for r in rows], trace_id=request.state.trace_id)


@router.get("/{kb_id}/documents/{doc_id}/chunks", response_model=ApiResponse[list[ChunkOut]])
async def list_chunks(
    request: Request,
    kb_id: UUID,
    doc_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[ChunkOut]]:
    rows = await kb_service.list_document_chunks(session, identity=identity, kb_id=kb_id, doc_id=doc_id)
    return ApiResponse(data=[ChunkOut.model_validate(r) for r in rows], trace_id=request.state.trace_id)


@router.delete("/{kb_id}/documents/{doc_id}", response_model=ApiResponse[dict[str, str]])
async def delete_document(
    request: Request,
    kb_id: UUID,
    doc_id: UUID,
    identity: M6Identity = Depends(require_permission("ai:kb:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, str]]:
    await kb_service.delete_document(session, identity=identity, kb_id=kb_id, doc_id=doc_id)
    return ApiResponse(data={"deleted_document_id": str(doc_id)}, trace_id=request.state.trace_id)
