"""5-Layer Controlled Memory Engine with PII redaction, strict user/tenant isolation, TTL cleanup & privacy erasure."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.model_gateway import cosine_similarity, get_model_gateway_client
from app.core.config import attach_monorepo_packages
from app.core.errors import ForbiddenError, NotFoundError, ValidationError
from app.core.iam_auth import M6Identity
from app.core.ids import new_uuid, utc_now
from app.core.redis_client import get_redis_store
from app.core.rls import bind_rls_tenant
from app.models.rag_memory import AIMemory, AIMemoryAudit
from app.schemas.m6 import (
    MemoryCleanupResponse,
    MemoryEraseRequest,
    MemoryEraseResponse,
    MemoryOut,
    MemoryRetrieveRequest,
    MemoryWriteRequest,
)
from app.services.rag_service import compute_bm25_scores
from app.telemetry.metrics import MEMORY_OPS_TOTAL

attach_monorepo_packages()

from eaop_memory import (  # noqa: E402
    DEFAULT_TTL_SECONDS,
    MEMORY_CATEGORIES,
    MEMORY_LAYERS,
    MEMORY_SOURCE_TYPES,
    M6LongTermMemoryProvider,
    MemoryLayer,
    build_short_term_redis_key,
    compute_expires_at,
    sanitize_memory_payload,
    sanitize_memory_text,
)

ADMIN_ROLES = frozenset({"PLATFORM_SUPER_ADMIN", "GROUP_ADMIN", "TENANT_ADMIN"})


def _is_expired(expires_at: datetime | None, now: datetime) -> bool:
    if expires_at is None:
        return False
    dt = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=timezone.utc)
    return dt <= now


def _to_memory_out(row: AIMemory) -> MemoryOut:
    return MemoryOut(
        id=str(row.id),
        tenant_id=row.tenant_id,
        memory_type=row.memory_type,
        category=row.category,
        owner_user_id=row.owner_user_id,
        agent_id=row.agent_id,
        run_id=row.run_id,
        app_code=row.app_code,
        business_key=row.business_key,
        entity_key=row.entity_key,
        content_redacted=row.content_redacted,
        source_type=row.source_type,
        confidence=row.confidence,
        importance_score=row.importance_score,
        metadata_redacted=row.metadata_redacted or {},
        approved_by=row.approved_by,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


async def write_memory(
    session: AsyncSession,
    *,
    identity: M6Identity,
    payload: MemoryWriteRequest,
) -> MemoryOut:
    mem_type = payload.memory_type.strip().upper()
    if mem_type not in MEMORY_LAYERS:
        raise ValidationError(f"Unsupported memory_type: {payload.memory_type}")
    category = payload.category.strip().upper()
    if category not in MEMORY_CATEGORIES:
        raise ValidationError(f"Unsupported memory category: {payload.category}")
    source_type = payload.source_type.strip().upper()
    if source_type not in MEMORY_SOURCE_TYPES:
        raise ValidationError(f"Unsupported source_type: {payload.source_type}")

    if mem_type == MemoryLayer.ENTERPRISE_KNOWLEDGE.value:
        if "ai:memory:manage" not in identity.permissions and not (set(identity.roles) & ADMIN_ROLES):
            raise ForbiddenError("Promoting memories to ENTERPRISE_KNOWLEDGE requires admin approval permission")

    content_clean = sanitize_memory_text(payload.content)
    meta_clean = sanitize_memory_payload(payload.metadata or {})
    now = utc_now()
    expires_at = compute_expires_at(mem_type, ttl_seconds=payload.ttl_seconds, now=now)

    # Layer 1: SHORT_TERM_SESSION -> Redis 7 (`eaop:ai:m6:mem:short:...`) with Fail-Closed
    if mem_type == MemoryLayer.SHORT_TERM_SESSION.value:
        session_id = (payload.session_id or "").strip()
        if not session_id:
            raise ValidationError("session_id is required for SHORT_TERM_SESSION memory")
        ttl_s = payload.ttl_seconds or int(DEFAULT_TTL_SECONDS[MemoryLayer.SHORT_TERM_SESSION.value] or 7200)
        key = build_short_term_redis_key(identity.tenant_id, identity.user_id, session_id)
        item_id = str(new_uuid())
        item_dict = {
            "id": item_id,
            "tenant_id": str(identity.tenant_id),
            "memory_type": mem_type,
            "category": category,
            "owner_user_id": str(identity.user_id),
            "agent_id": str(payload.agent_id) if payload.agent_id else None,
            "run_id": str(payload.run_id) if payload.run_id else None,
            "app_code": payload.app_code,
            "business_key": payload.business_key,
            "entity_key": payload.entity_key,
            "content_redacted": content_clean,
            "source_type": source_type,
            "confidence": payload.confidence,
            "importance_score": payload.importance_score,
            "metadata_redacted": meta_clean,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "created_at": now.isoformat(),
        }
        await get_redis_store().append_session_item(key, item_dict, ttl_seconds=ttl_s)
        MEMORY_OPS_TOTAL.labels(action="write", memory_type=mem_type).inc()

        await bind_rls_tenant(session, identity.tenant_id)
        session.add(
            AIMemoryAudit(
                tenant_id=identity.tenant_id,
                actor_user_id=identity.user_id,
                target_user_id=identity.user_id,
                trace_id=identity.trace_id or "",
                action="WRITE",
                memory_type=mem_type,
                affected_count=1,
                details_redacted={"session_id": session_id[:64], "category": category},
            )
        )
        await session.commit()
        return MemoryOut(
            id=item_id,
            tenant_id=identity.tenant_id,
            memory_type=mem_type,
            category=category,
            owner_user_id=identity.user_id,
            agent_id=payload.agent_id,
            run_id=payload.run_id,
            app_code=payload.app_code,
            business_key=payload.business_key,
            entity_key=payload.entity_key,
            content_redacted=content_clean,
            source_type=source_type,
            confidence=payload.confidence,
            importance_score=payload.importance_score,
            metadata_redacted=meta_clean,
            approved_by=None,
            expires_at=expires_at,
            created_at=now,
        )

    # Layers 2–5: PG16 `ai_memories` (short-tx commit BEFORE calling M3 Embedding!)
    await session.commit()
    gw_client = get_model_gateway_client()
    vecs = await gw_client.create_embeddings(
        inputs=[content_clean],
        bearer_token=identity.raw_bearer_token,
        trace_id=identity.trace_id,
        application_id=identity.application_id,
    )
    embedding = vecs[0] if vecs else []

    await bind_rls_tenant(session, identity.tenant_id)
    row = AIMemory(
        tenant_id=identity.tenant_id,
        memory_type=mem_type,
        category=category,
        owner_user_id=identity.user_id,
        agent_id=payload.agent_id,
        run_id=payload.run_id,
        app_code=payload.app_code,
        business_key=payload.business_key,
        entity_key=payload.entity_key,
        content_redacted=content_clean,
        embedding_json=embedding,
        source_type=source_type,
        source_run_id=payload.source_run_id,
        confidence=payload.confidence,
        importance_score=payload.importance_score,
        metadata_redacted=meta_clean,
        approved_by=identity.user_id if mem_type == MemoryLayer.ENTERPRISE_KNOWLEDGE.value else None,
        expires_at=expires_at,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.add(
        AIMemoryAudit(
            tenant_id=identity.tenant_id,
            actor_user_id=identity.user_id,
            target_user_id=identity.user_id,
            trace_id=identity.trace_id or "",
            action="PROMOTE" if mem_type == MemoryLayer.ENTERPRISE_KNOWLEDGE.value else "WRITE",
            memory_type=mem_type,
            affected_count=1,
            details_redacted={"category": category, "source_type": source_type},
        )
    )
    await session.commit()
    await session.refresh(row)
    MEMORY_OPS_TOTAL.labels(action="write", memory_type=mem_type).inc()
    return _to_memory_out(row)


async def list_memories(
    session: AsyncSession,
    *,
    identity: M6Identity,
    memory_type: str | None = None,
    session_id: str | None = None,
    agent_id: UUID | None = None,
    app_code: str | None = None,
    business_key: str | None = None,
    limit: int = 50,
) -> list[MemoryOut]:
    now = utc_now()
    results: list[MemoryOut] = []

    if memory_type == MemoryLayer.SHORT_TERM_SESSION.value:
        if not session_id:
            return []
        key = build_short_term_redis_key(identity.tenant_id, identity.user_id, session_id)
        ttl_s = int(DEFAULT_TTL_SECONDS[MemoryLayer.SHORT_TERM_SESSION.value] or 7200)
        raw_items = await get_redis_store().list_session_items(key, ttl_seconds=ttl_s)
        for item in raw_items[-limit:]:
            results.append(
                MemoryOut(
                    id=str(item["id"]),
                    tenant_id=UUID(item["tenant_id"]),
                    memory_type=item["memory_type"],
                    category=item.get("category", "EPISODIC"),
                    owner_user_id=UUID(item["owner_user_id"]),
                    agent_id=UUID(item["agent_id"]) if item.get("agent_id") else None,
                    run_id=UUID(item["run_id"]) if item.get("run_id") else None,
                    app_code=item.get("app_code"),
                    business_key=item.get("business_key"),
                    entity_key=item.get("entity_key"),
                    content_redacted=item["content_redacted"],
                    source_type=item.get("source_type", "USER_EXPLICIT"),
                    confidence=float(item.get("confidence", 1.0)),
                    importance_score=float(item.get("importance_score", 0.5)),
                    metadata_redacted=item.get("metadata_redacted") or {},
                    approved_by=None,
                    expires_at=datetime.fromisoformat(item["expires_at"]) if item.get("expires_at") else None,
                    created_at=datetime.fromisoformat(item["created_at"]),
                )
            )
        return results

    await bind_rls_tenant(session, identity.tenant_id)
    stmt = select(AIMemory).where(AIMemory.tenant_id == identity.tenant_id)
    if memory_type:
        stmt = stmt.where(AIMemory.memory_type == memory_type.strip().upper())
    if agent_id:
        stmt = stmt.where(AIMemory.agent_id == agent_id)
    if app_code:
        stmt = stmt.where(AIMemory.app_code == app_code)
    if business_key:
        stmt = stmt.where(AIMemory.business_key == business_key)
    stmt = stmt.order_by(desc(AIMemory.created_at)).limit(max(1, min(limit, 200)))

    rows = (await session.scalars(stmt)).all()
    for row in rows:
        if _is_expired(row.expires_at, now):
            continue
        # Layer 2 LONG_TERM_USER is strictly private to owner_user_id (even within same tenant!)
        if row.memory_type == MemoryLayer.LONG_TERM_USER.value and row.owner_user_id != identity.user_id:
            continue
        results.append(_to_memory_out(row))
    return results


async def retrieve_memories(
    session: AsyncSession,
    *,
    identity: M6Identity,
    payload: MemoryRetrieveRequest,
) -> list[MemoryOut]:
    """Semantic + lexical retrieval across authorized memory layers (enforces user isolation & TTL)."""
    now = utc_now()
    allowed_types = (
        {t.strip().upper() for t in payload.memory_types if t.strip()}
        if payload.memory_types
        else {
            MemoryLayer.LONG_TERM_USER.value,
            MemoryLayer.AGENT_RUN.value,
            MemoryLayer.BUSINESS_TASK.value,
            MemoryLayer.ENTERPRISE_KNOWLEDGE.value,
        }
    )

    await bind_rls_tenant(session, identity.tenant_id)
    stmt = select(AIMemory).where(
        AIMemory.tenant_id == identity.tenant_id,
        AIMemory.memory_type.in_(list(allowed_types - {MemoryLayer.SHORT_TERM_SESSION.value})),
    )
    if payload.agent_id:
        stmt = stmt.where(AIMemory.agent_id == payload.agent_id)
    if payload.app_code:
        stmt = stmt.where(AIMemory.app_code == payload.app_code)
    if payload.business_key:
        stmt = stmt.where(AIMemory.business_key == payload.business_key)

    rows = (await session.scalars(stmt)).all()
    valid_rows = [
        r
        for r in rows
        if not _is_expired(r.expires_at, now)
        and (r.memory_type != MemoryLayer.LONG_TERM_USER.value or r.owner_user_id == identity.user_id)
    ]

    # Commit short transaction before external M3 embedding HTTP call
    await session.commit()

    scored_outputs: list[tuple[float, MemoryOut]] = []
    if valid_rows:
        gw_client = get_model_gateway_client()
        q_vecs = await gw_client.create_embeddings(
            inputs=[payload.query],
            bearer_token=identity.raw_bearer_token,
            trace_id=identity.trace_id,
            application_id=identity.application_id,
        )
        q_vec = q_vecs[0] if q_vecs else []
        bm25_scores = compute_bm25_scores(payload.query, [r.content_redacted for r in valid_rows])
        max_bm25 = max(bm25_scores) if bm25_scores else 0.0

        for row, bm25 in zip(valid_rows, bm25_scores):
            vec_sim = cosine_similarity(q_vec, row.embedding_json or [])
            norm_bm25 = (bm25 / max_bm25) if max_bm25 > 0 else 0.0
            combined = 0.55 * max(0.0, vec_sim) + 0.35 * norm_bm25 + 0.10 * float(row.importance_score)
            scored_outputs.append((combined, _to_memory_out(row)))

    if MemoryLayer.SHORT_TERM_SESSION.value in allowed_types and payload.session_id:
        short_items = await list_memories(
            session,
            identity=identity,
            memory_type=MemoryLayer.SHORT_TERM_SESSION.value,
            session_id=payload.session_id,
            limit=payload.limit,
        )
        for item in short_items:
            scored_outputs.append((0.5, item))

    scored_outputs.sort(key=lambda pair: -pair[0])
    MEMORY_OPS_TOTAL.labels(action="retrieve", memory_type="MULTI").inc()
    return [out for _, out in scored_outputs[: payload.limit]]


async def cleanup_expired_memories(
    session: AsyncSession,
    *,
    identity: M6Identity,
    memory_type: str | None = None,
) -> MemoryCleanupResponse:
    """Physically delete expired PG16 memories (`expires_at <= now()`) and write Append-Only audit."""
    now = utc_now()
    await bind_rls_tenant(session, identity.tenant_id)

    stmt = delete(AIMemory).where(
        AIMemory.tenant_id == identity.tenant_id,
        AIMemory.expires_at.is_not(None),
        AIMemory.expires_at <= now,
    )
    target_type = "ALL"
    if memory_type:
        target_type = memory_type.strip().upper()
        stmt = stmt.where(AIMemory.memory_type == target_type)

    res = await session.execute(stmt)
    purged = int(res.rowcount or 0)
    session.add(
        AIMemoryAudit(
            tenant_id=identity.tenant_id,
            actor_user_id=identity.user_id,
            target_user_id=None,
            trace_id=identity.trace_id or "",
            action="CLEANUP_TTL",
            memory_type=target_type,
            affected_count=purged,
            details_redacted={"cutoff_utc": now.isoformat()},
        )
    )
    await session.commit()
    MEMORY_OPS_TOTAL.labels(action="cleanup_ttl", memory_type=target_type).inc()
    return MemoryCleanupResponse(purged_count=purged, memory_type=target_type)


async def erase_memories_privacy(
    session: AsyncSession,
    *,
    identity: M6Identity,
    payload: MemoryEraseRequest,
) -> MemoryEraseResponse:
    """Right-to-be-forgotten privacy erasure across PG16 + Redis with Append-Only compliance audit."""
    is_admin = bool(set(identity.roles) & ADMIN_ROLES) or ("ai:memory:manage" in identity.permissions)
    target_uid = payload.target_user_id or identity.user_id
    if target_uid != identity.user_id and not is_admin:
        raise ForbiddenError("Only tenant administrators may erase another user's memories")

    await bind_rls_tenant(session, identity.tenant_id)
    stmt = delete(AIMemory).where(
        AIMemory.tenant_id == identity.tenant_id,
        AIMemory.owner_user_id == target_uid,
    )
    if payload.memory_types:
        clean_types = [t.strip().upper() for t in payload.memory_types if t.strip()]
        stmt = stmt.where(AIMemory.memory_type.in_(clean_types))

    res = await session.execute(stmt)
    erased_pg = int(res.rowcount or 0)

    # Purge Redis Layer 1 short-term session memories for target user
    redis_prefix = f"eaop:ai:m6:mem:short:{identity.tenant_id}:{target_uid}:"
    erased_redis = await get_redis_store().delete_by_prefix(redis_prefix)

    session.add(
        AIMemoryAudit(
            tenant_id=identity.tenant_id,
            actor_user_id=identity.user_id,
            target_user_id=target_uid,
            trace_id=identity.trace_id or "",
            action="PRIVACY_ERASE",
            memory_type="ALL" if not payload.memory_types else ",".join(payload.memory_types)[:32],
            affected_count=erased_pg + erased_redis,
            details_redacted={"reason": sanitize_memory_text(payload.reason, max_chars=200)},
        )
    )
    await session.commit()
    MEMORY_OPS_TOTAL.labels(action="privacy_erase", memory_type="ALL").inc()
    return MemoryEraseResponse(
        erased_pg_count=erased_pg,
        erased_redis_keys=erased_redis,
        target_user_id=target_uid,
    )


async def delete_single_memory(
    session: AsyncSession,
    *,
    identity: M6Identity,
    memory_id: UUID,
) -> None:
    await bind_rls_tenant(session, identity.tenant_id)
    row = await session.scalar(
        select(AIMemory).where(AIMemory.tenant_id == identity.tenant_id, AIMemory.id == memory_id)
    )
    if row is None:
        raise NotFoundError("Memory record not found")
    is_admin = bool(set(identity.roles) & ADMIN_ROLES) or ("ai:memory:manage" in identity.permissions)
    if row.owner_user_id != identity.user_id and not is_admin:
        raise ForbiddenError("Cannot delete another user's private memory")
    mem_type = row.memory_type
    await session.delete(row)
    session.add(
        AIMemoryAudit(
            tenant_id=identity.tenant_id,
            actor_user_id=identity.user_id,
            target_user_id=row.owner_user_id,
            trace_id=identity.trace_id or "",
            action="DELETE_SINGLE",
            memory_type=mem_type,
            affected_count=1,
            details_redacted={"memory_id": str(memory_id)},
        )
    )
    await session.commit()


async def list_memory_audits(
    session: AsyncSession,
    *,
    identity: M6Identity,
    limit: int = 50,
) -> list[AIMemoryAudit]:
    await bind_rls_tenant(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AIMemoryAudit)
            .where(AIMemoryAudit.tenant_id == identity.tenant_id)
            .order_by(desc(AIMemoryAudit.created_at))
            .limit(max(1, min(limit, 200)))
        )
    ).all()
    return list(rows)


def build_m4_long_term_memory_provider(session: AsyncSession) -> M6LongTermMemoryProvider:
    """Create a concrete M4 `LongTermMemoryInterface` provider backed by M6 PG16 memories."""

    async def _retrieve(tenant_id: UUID, user_id: UUID, agent_id: UUID, query: str, limit: int) -> list[str]:
        synthetic_identity = M6Identity(
            tenant_id=tenant_id,
            tenant_code="agent_bridge",
            tenant_type="SUBSIDIARY",
            user_id=user_id,
            email="",
            display_name="agent_bridge",
            application_id="eaop_agent",
            roles=("SYSTEM_AI_AGENT",),
            org_ids=(),
            permissions=frozenset({"ai:memory:read"}),
            is_hq_supervisory=False,
            trace_id="",
        )
        items = await retrieve_memories(
            session,
            identity=synthetic_identity,
            payload=MemoryRetrieveRequest(
                query=query,
                memory_types=[
                    MemoryLayer.LONG_TERM_USER.value,
                    MemoryLayer.AGENT_RUN.value,
                    MemoryLayer.ENTERPRISE_KNOWLEDGE.value,
                ],
                agent_id=None,
                limit=limit,
            ),
        )
        return [item.content_redacted for item in items]

    return M6LongTermMemoryProvider(_retrieve)
