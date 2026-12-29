"""4-stage Hybrid RAG Engine: Pre-filter ACL -> BM25 + Vector -> RRF Fusion -> Rerank -> Citations."""

from __future__ import annotations

import hashlib
import math
import time
from collections import Counter
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.model_gateway import cosine_similarity, get_model_gateway_client, tokenize_enterprise_text
from app.core.config import attach_monorepo_packages, get_settings
from app.core.iam_auth import M6Identity
from app.core.rls import bind_rls_tenant
from app.models.rag_memory import AIKBChunk, AIKBDocument, AIKnowledgeBase, AIRagQueryAudit
from app.schemas.m6 import RagCitation, RagQueryRequest, RagQueryResponse
from app.telemetry.metrics import RAG_QUERIES_TOTAL, RAG_QUERY_LATENCY_MS

attach_monorepo_packages()

from eaop_kb import is_document_accessible, is_kb_accessible  # noqa: E402
from eaop_platform_core.redaction import redact_sensitive_text  # noqa: E402


def compute_bm25_scores(query: str, corpus_texts: list[str], *, k1: float = 1.5, b: float = 0.75) -> list[float]:
    """Pure-Python Okapi BM25 over tokenized CJK/Latin enterprise chunks."""
    if not corpus_texts:
        return []
    query_tokens = tokenize_enterprise_text(query)
    if not query_tokens:
        return [0.0] * len(corpus_texts)

    tokenized_docs = [tokenize_enterprise_text(doc) for doc in corpus_texts]
    doc_lens = [len(d) for d in tokenized_docs]
    avgdl = sum(doc_lens) / max(1, len(doc_lens))
    n_docs = len(tokenized_docs)

    df: Counter[str] = Counter()
    tf_list: list[Counter[str]] = []
    for toks in tokenized_docs:
        counts = Counter(toks)
        tf_list.append(counts)
        for t in counts:
            df[t] += 1

    scores: list[float] = []
    for idx, counts in enumerate(tf_list):
        dl = doc_lens[idx]
        score = 0.0
        for qt in query_tokens:
            freq = counts.get(qt, 0)
            if freq == 0:
                continue
            doc_freq = df.get(qt, 0)
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * (freq * (k1 + 1.0)) / max(1e-9, denom)
        scores.append(score)
    return scores


async def execute_hybrid_rag_query(
    session: AsyncSession,
    *,
    identity: M6Identity,
    payload: RagQueryRequest,
) -> RagQueryResponse:
    """Execute 4-stage hybrid RAG with strict pre-filtering, short-tx commits, and mandatory citations."""
    started = time.perf_counter()
    settings = get_settings()

    # Stage 1: Pre-filter authorized Knowledge Bases & Documents inside tenant RLS boundary
    await bind_rls_tenant(session, identity.tenant_id)
    kb_stmt = select(AIKnowledgeBase).where(
        AIKnowledgeBase.tenant_id == identity.tenant_id,
        AIKnowledgeBase.status == "ACTIVE",
    )
    if payload.kb_ids:
        kb_stmt = kb_stmt.where(AIKnowledgeBase.id.in_(payload.kb_ids))
    all_kbs = (await session.scalars(kb_stmt)).all()

    authorized_kbs = {
        kb.id: kb
        for kb in all_kbs
        if is_kb_accessible(
            visibility_scope=kb.visibility_scope,
            allowed_org_ids=kb.allowed_org_ids,
            allowed_role_codes=kb.allowed_role_codes,
            user_roles=identity.roles,
            user_org_ids=identity.org_ids,
        )
    }

    candidates: list[dict[str, object]] = []
    embedding_model = settings.DEFAULT_EMBEDDING_MODEL

    if authorized_kbs:
        first_kb = next(iter(authorized_kbs.values()))
        embedding_model = first_kb.embedding_model_code

        docs = (
            await session.scalars(
                select(AIKBDocument).where(
                    AIKBDocument.tenant_id == identity.tenant_id,
                    AIKBDocument.kb_id.in_(list(authorized_kbs.keys())),
                    AIKBDocument.status == "INDEXED",
                )
            )
        ).all()

        authorized_docs = {
            doc.id: doc
            for doc in docs
            if is_document_accessible(
                visibility_override=doc.visibility_override,
                user_roles=identity.roles,
                user_org_ids=identity.org_ids,
            )
        }

        if authorized_docs:
            chunks = (
                await session.scalars(
                    select(AIKBChunk).where(
                        AIKBChunk.tenant_id == identity.tenant_id,
                        AIKBChunk.document_id.in_(list(authorized_docs.keys())),
                    )
                )
            ).all()
            for ch in chunks:
                doc_obj = authorized_docs[ch.document_id]
                kb_obj = authorized_kbs[ch.kb_id]
                candidates.append(
                    {
                        "chunk_id": ch.id,
                        "kb_id": kb_obj.id,
                        "kb_name": kb_obj.name,
                        "document_id": doc_obj.id,
                        "filename": doc_obj.filename,
                        "chunk_index": ch.chunk_index,
                        "section_title": ch.section_title,
                        "page_anchor": ch.page_anchor,
                        "content": ch.content,
                        "embedding": ch.embedding_json or [],
                    }
                )

    # Short-transaction commit BEFORE external M3 Model Gateway HTTP calls (v3.5.0-qsr rule)
    await session.commit()

    citations: list[RagCitation] = []
    rerank_used = False

    if candidates:
        # Stage 2: Dual Retrieval (BM25 + Dense Vector via M3 Embedding)
        gw_client = get_model_gateway_client()
        query_vecs = await gw_client.create_embeddings(
            inputs=[payload.query],
            model_name=embedding_model,
            bearer_token=identity.raw_bearer_token,
            trace_id=identity.trace_id,
            application_id=identity.application_id,
        )
        query_vec = query_vecs[0] if query_vecs else []

        bm25_scores = compute_bm25_scores(payload.query, [str(c["content"]) for c in candidates])
        vec_scores = [cosine_similarity(query_vec, list(c["embedding"])) for c in candidates]  # type: ignore[arg-type]

        bm25_order = sorted(range(len(candidates)), key=lambda i: (-bm25_scores[i], i))
        vec_order = sorted(range(len(candidates)), key=lambda i: (-vec_scores[i], i))

        bm25_ranks = {idx: rank for rank, idx in enumerate(bm25_order, start=1) if bm25_scores[idx] > 0.0}
        vec_ranks = {idx: rank for rank, idx in enumerate(vec_order, start=1) if vec_scores[idx] > 0.0}

        # Stage 3: Reciprocal Rank Fusion (RRF)
        rrf_k = max(1, int(settings.RAG_RRF_K))
        fused: list[tuple[int, float]] = []
        for idx in range(len(candidates)):
            r_bm25 = bm25_ranks.get(idx)
            r_vec = vec_ranks.get(idx)
            score = 0.0
            if r_bm25 is not None:
                score += payload.bm25_weight / (rrf_k + r_bm25)
            if r_vec is not None:
                score += payload.vector_weight / (rrf_k + r_vec)
            # Small tie-breaker for cosine even if negative/zero when corpus is tiny
            if score == 0.0 and vec_scores[idx] != 0.0:
                score = max(0.0, vec_scores[idx]) * 1e-4
            fused.append((idx, score))

        fused.sort(key=lambda item: (-item[1], item[0]))
        pool_size = min(len(fused), max(payload.top_k * 3, 10))
        top_pool = fused[:pool_size]

        # Stage 4: Rerank & Mandatory Citation Provenance
        rerank_scores_map: dict[int, float] = {}
        if payload.use_rerank and top_pool:
            rerank_used = True
            pool_docs = [str(candidates[idx]["content"]) for idx, _ in top_pool]
            reranked = await gw_client.rerank(
                query=payload.query,
                documents=pool_docs,
                top_n=payload.top_k,
                model_name=payload.rerank_model,
                bearer_token=identity.raw_bearer_token,
                trace_id=identity.trace_id,
                application_id=identity.application_id,
            )
            ordered_indices: list[tuple[int, float, float | None]] = []
            rrf_lookup = dict(top_pool)
            for item in reranked:
                pool_pos = int(item["index"])
                if 0 <= pool_pos < len(top_pool):
                    orig_idx = top_pool[pool_pos][0]
                    r_score = float(item["relevance_score"])
                    rerank_scores_map[orig_idx] = r_score
                    # Blend rerank relevance + RRF stability
                    final_score = round(0.75 * r_score + 0.25 * min(1.0, rrf_lookup[orig_idx] * 30.0), 6)
                    ordered_indices.append((orig_idx, final_score, r_score))
        else:
            ordered_indices = [(idx, round(rrf_sc, 6), None) for idx, rrf_sc in top_pool[: payload.top_k]]

        rrf_map = dict(fused)
        for rank_num, (orig_idx, final_score, r_score) in enumerate(ordered_indices[: payload.top_k], start=1):
            c = candidates[orig_idx]
            raw_content = str(c["content"])
            snippet = raw_content[:320] + ("..." if len(raw_content) > 320 else "")
            citations.append(
                RagCitation(
                    citation_id=f"cit_{rank_num}",
                    kb_id=c["kb_id"],  # type: ignore[arg-type]
                    kb_name=str(c["kb_name"]),
                    document_id=c["document_id"],  # type: ignore[arg-type]
                    filename=str(c["filename"]),
                    chunk_id=c["chunk_id"],  # type: ignore[arg-type]
                    chunk_index=int(c["chunk_index"]),  # type: ignore[arg-type]
                    section_title=str(c["section_title"]),
                    page_anchor=str(c["page_anchor"]),
                    score=final_score,
                    bm25_rank=bm25_ranks.get(orig_idx),
                    vector_rank=vec_ranks.get(orig_idx),
                    rrf_score=round(rrf_map[orig_idx], 6),
                    rerank_score=round(r_score, 6) if r_score is not None else None,
                    snippet=snippet,
                )
            )

    latency_ms = int((time.perf_counter() - started) * 1000)
    RAG_QUERIES_TOTAL.labels(vector_backend=settings.RAG_VECTOR_BACKEND, rerank_used=str(rerank_used).lower()).inc()
    RAG_QUERY_LATENCY_MS.observe(latency_ms)

    # Persist Append-Only audit log (strictly redacted query, never raw PII/tokens)
    await bind_rls_tenant(session, identity.tenant_id)
    session.add(
        AIRagQueryAudit(
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            trace_id=identity.trace_id or "",
            query_hash=hashlib.sha256(payload.query.encode("utf-8")).hexdigest(),
            query_redacted=redact_sensitive_text(payload.query)[:500],
            authorized_kb_count=len(authorized_kbs),
            result_count=len(citations),
            vector_backend=settings.RAG_VECTOR_BACKEND,
            rerank_used=rerank_used,
            latency_ms=latency_ms,
        )
    )
    await session.commit()

    return RagQueryResponse(
        query=payload.query,
        authorized_kb_ids=list(authorized_kbs.keys()),
        vector_backend=settings.RAG_VECTOR_BACKEND,
        rerank_used=rerank_used,
        latency_ms=latency_ms,
        citations=citations,
    )


async def list_rag_audits(
    session: AsyncSession,
    *,
    identity: M6Identity,
    limit: int = 50,
) -> list[AIRagQueryAudit]:
    await bind_rls_tenant(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AIRagQueryAudit)
            .where(AIRagQueryAudit.tenant_id == identity.tenant_id)
            .order_by(desc(AIRagQueryAudit.created_at))
            .limit(max(1, min(limit, 200)))
        )
    ).all()
    return list(rows)
