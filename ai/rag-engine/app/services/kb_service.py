"""Knowledge Base management & document ingestion pipeline (short-tx commit before M3 embedding)."""

from __future__ import annotations

import base64
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.model_gateway import get_model_gateway_client
from app.core.config import attach_monorepo_packages
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from app.core.iam_auth import M6Identity
from app.core.ids import utc_now
from app.core.rls import bind_rls_tenant
from app.models.rag_memory import AIKBChunk, AIKBDocument, AIKnowledgeBase
from app.schemas.m6 import DocumentIngestRequest, KnowledgeBaseCreate, KnowledgeBaseUpdate

attach_monorepo_packages()

from eaop_kb import chunk_sections, compute_sha256, is_kb_accessible, parse_document  # noqa: E402
from eaop_platform_core.redaction import redact_sensitive_text  # noqa: E402

VALID_VISIBILITY_SCOPES = frozenset({"TENANT_ALL", "ORG_SCOPED", "ROLE_SCOPED"})
VALID_VECTOR_BACKENDS = frozenset({"pg_hybrid", "milvus"})


async def create_knowledge_base(
    session: AsyncSession,
    *,
    identity: M6Identity,
    payload: KnowledgeBaseCreate,
) -> AIKnowledgeBase:
    scope = payload.visibility_scope.strip().upper()
    if scope not in VALID_VISIBILITY_SCOPES:
        raise ValidationError(f"Unsupported visibility_scope: {payload.visibility_scope}")
    backend = payload.vector_backend.strip().lower()
    if backend not in VALID_VECTOR_BACKENDS:
        raise ValidationError(f"Unsupported vector_backend: {payload.vector_backend}")

    await bind_rls_tenant(session, identity.tenant_id)
    existing = await session.scalar(
        select(AIKnowledgeBase).where(
            AIKnowledgeBase.tenant_id == identity.tenant_id,
            AIKnowledgeBase.code == payload.code,
        )
    )
    if existing is not None:
        raise ConflictError(f"Knowledge base code '{payload.code}' already exists in tenant")

    kb = AIKnowledgeBase(
        tenant_id=identity.tenant_id,
        code=payload.code,
        name=payload.name,
        description=payload.description,
        visibility_scope=scope,
        allowed_org_ids=list(payload.allowed_org_ids),
        allowed_role_codes=list(payload.allowed_role_codes),
        embedding_model_code=payload.embedding_model_code,
        vector_backend=backend,
        chunk_size=payload.chunk_size,
        chunk_overlap=payload.chunk_overlap,
        status="ACTIVE",
        created_by=identity.user_id,
    )
    session.add(kb)
    await session.commit()
    await session.refresh(kb)
    return kb


async def list_knowledge_bases(
    session: AsyncSession,
    *,
    identity: M6Identity,
) -> list[AIKnowledgeBase]:
    await bind_rls_tenant(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AIKnowledgeBase)
            .where(AIKnowledgeBase.tenant_id == identity.tenant_id)
            .order_by(desc(AIKnowledgeBase.created_at))
        )
    ).all()
    return [
        kb
        for kb in rows
        if is_kb_accessible(
            visibility_scope=kb.visibility_scope,
            allowed_org_ids=kb.allowed_org_ids,
            allowed_role_codes=kb.allowed_role_codes,
            user_roles=identity.roles,
            user_org_ids=identity.org_ids,
        )
    ]


async def get_knowledge_base(
    session: AsyncSession,
    *,
    identity: M6Identity,
    kb_id: UUID,
) -> AIKnowledgeBase:
    await bind_rls_tenant(session, identity.tenant_id)
    kb = await session.scalar(
        select(AIKnowledgeBase).where(
            AIKnowledgeBase.tenant_id == identity.tenant_id,
            AIKnowledgeBase.id == kb_id,
        )
    )
    if kb is None:
        raise NotFoundError("Knowledge base not found")
    if not is_kb_accessible(
        visibility_scope=kb.visibility_scope,
        allowed_org_ids=kb.allowed_org_ids,
        allowed_role_codes=kb.allowed_role_codes,
        user_roles=identity.roles,
        user_org_ids=identity.org_ids,
    ):
        raise ForbiddenError("Caller lacks visibility scope access to this knowledge base")
    return kb


async def update_knowledge_base(
    session: AsyncSession,
    *,
    identity: M6Identity,
    kb_id: UUID,
    payload: KnowledgeBaseUpdate,
) -> AIKnowledgeBase:
    kb = await get_knowledge_base(session, identity=identity, kb_id=kb_id)
    if payload.name is not None:
        kb.name = payload.name
    if payload.description is not None:
        kb.description = payload.description
    if payload.visibility_scope is not None:
        scope = payload.visibility_scope.strip().upper()
        if scope not in VALID_VISIBILITY_SCOPES:
            raise ValidationError(f"Unsupported visibility_scope: {payload.visibility_scope}")
        kb.visibility_scope = scope
    if payload.allowed_org_ids is not None:
        kb.allowed_org_ids = list(payload.allowed_org_ids)
    if payload.allowed_role_codes is not None:
        kb.allowed_role_codes = list(payload.allowed_role_codes)
    if payload.status is not None:
        kb.status = payload.status.strip().upper()
    kb.updated_at = utc_now()
    await session.commit()
    await session.refresh(kb)
    return kb


async def delete_knowledge_base(
    session: AsyncSession,
    *,
    identity: M6Identity,
    kb_id: UUID,
) -> None:
    kb = await get_knowledge_base(session, identity=identity, kb_id=kb_id)
    await session.delete(kb)
    await session.commit()


async def ingest_document(
    session: AsyncSession,
    *,
    identity: M6Identity,
    kb_id: UUID,
    payload: DocumentIngestRequest,
) -> AIKBDocument:
    """Ingest a document with SHA-256 idempotency, parse, chunk, short-tx commit, M3 embedding, and index."""
    kb = await get_knowledge_base(session, identity=identity, kb_id=kb_id)

    if payload.content_base64:
        try:
            raw_bytes = base64.b64decode(payload.content_base64, validate=True)
        except Exception as exc:
            raise ValidationError(f"Invalid base64 document payload: {exc}") from exc
    elif payload.content is not None:
        raw_bytes = payload.content.encode("utf-8")
    else:
        raise ValidationError("Either 'content' or 'content_base64' must be provided")

    if not raw_bytes:
        raise ValidationError("Document content cannot be empty")

    sha256_hash = compute_sha256(raw_bytes)
    existing = await session.scalar(
        select(AIKBDocument).where(
            AIKBDocument.tenant_id == identity.tenant_id,
            AIKBDocument.kb_id == kb.id,
            AIKBDocument.sha256_hash == sha256_hash,
        )
    )
    if existing is not None and existing.status == "INDEXED":
        return existing

    file_type = (payload.file_type or "").strip().lower().lstrip(".")
    if not file_type and "." in payload.filename:
        file_type = payload.filename.rsplit(".", 1)[-1].lower()
    file_type = file_type or "txt"

    if existing is None:
        doc = AIKBDocument(
            tenant_id=identity.tenant_id,
            kb_id=kb.id,
            filename=payload.filename,
            file_type=file_type,
            file_size_bytes=len(raw_bytes),
            sha256_hash=sha256_hash,
            status="PARSING",
            chunk_count=0,
            visibility_override=payload.visibility_override,
            uploaded_by=identity.user_id,
        )
        session.add(doc)
    else:
        doc = existing
        doc.status = "PARSING"
        doc.error_message = None
        doc.updated_at = utc_now()

    # Short-transaction commit BEFORE parsing/external M3 embedding HTTP call
    await session.commit()
    doc_id = doc.id
    embedding_model = kb.embedding_model_code
    chunk_size = kb.chunk_size
    chunk_overlap = kb.chunk_overlap

    try:
        sections = parse_document(payload.filename, raw_bytes, file_type=file_type)
        chunks = chunk_sections(sections, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        if not chunks:
            raise ValidationError("Document produced zero indexable text chunks")

        # External HTTP call to M3 Model Gateway while NO DB transaction is held open
        gw_client = get_model_gateway_client()
        embeddings = await gw_client.create_embeddings(
            inputs=[c.content for c in chunks],
            model_name=embedding_model,
            bearer_token=identity.raw_bearer_token,
            trace_id=identity.trace_id,
            application_id=identity.application_id,
        )
        if len(embeddings) != len(chunks):
            raise RuntimeError("Embedding count mismatch returned from M3 Model Gateway")

        # Re-open short transaction with PG16 RLS bound
        await bind_rls_tenant(session, identity.tenant_id)
        doc_row = await session.scalar(
            select(AIKBDocument).where(AIKBDocument.tenant_id == identity.tenant_id, AIKBDocument.id == doc_id)
        )
        if doc_row is None:
            raise NotFoundError("Document disappeared during ingestion")

        for ch, vec in zip(chunks, embeddings):
            session.add(
                AIKBChunk(
                    tenant_id=identity.tenant_id,
                    kb_id=kb_id,
                    document_id=doc_id,
                    chunk_index=ch.chunk_index,
                    section_title=ch.section_title,
                    page_anchor=ch.page_anchor,
                    content=ch.content,
                    token_count=ch.token_count,
                    embedding_json=vec,
                    metadata_json={
                        "filename": payload.filename,
                        "file_type": file_type,
                        "section_title": ch.section_title,
                        "page_anchor": ch.page_anchor,
                    },
                )
            )
        doc_row.status = "INDEXED"
        doc_row.chunk_count = len(chunks)
        doc_row.error_message = None
        doc_row.updated_at = utc_now()
        await session.commit()
        await session.refresh(doc_row)
        return doc_row
    except Exception as exc:
        await bind_rls_tenant(session, identity.tenant_id)
        doc_row = await session.scalar(
            select(AIKBDocument).where(AIKBDocument.tenant_id == identity.tenant_id, AIKBDocument.id == doc_id)
        )
        if doc_row is not None:
            doc_row.status = "FAILED"
            doc_row.error_message = redact_sensitive_text(str(exc))[:500]
            doc_row.updated_at = utc_now()
            await session.commit()
        raise


async def list_documents(
    session: AsyncSession,
    *,
    identity: M6Identity,
    kb_id: UUID,
) -> list[AIKBDocument]:
    await get_knowledge_base(session, identity=identity, kb_id=kb_id)
    rows = (
        await session.scalars(
            select(AIKBDocument)
            .where(AIKBDocument.tenant_id == identity.tenant_id, AIKBDocument.kb_id == kb_id)
            .order_by(desc(AIKBDocument.created_at))
        )
    ).all()
    return list(rows)


async def list_document_chunks(
    session: AsyncSession,
    *,
    identity: M6Identity,
    kb_id: UUID,
    doc_id: UUID,
) -> list[AIKBChunk]:
    await get_knowledge_base(session, identity=identity, kb_id=kb_id)
    rows = (
        await session.scalars(
            select(AIKBChunk)
            .where(
                AIKBChunk.tenant_id == identity.tenant_id,
                AIKBChunk.kb_id == kb_id,
                AIKBChunk.document_id == doc_id,
            )
            .order_by(AIKBChunk.chunk_index)
        )
    ).all()
    return list(rows)


async def delete_document(
    session: AsyncSession,
    *,
    identity: M6Identity,
    kb_id: UUID,
    doc_id: UUID,
) -> None:
    await get_knowledge_base(session, identity=identity, kb_id=kb_id)
    doc = await session.scalar(
        select(AIKBDocument).where(
            AIKBDocument.tenant_id == identity.tenant_id,
            AIKBDocument.kb_id == kb_id,
            AIKBDocument.id == doc_id,
        )
    )
    if doc is None:
        raise NotFoundError("Document not found")
    await session.delete(doc)
    await session.commit()
