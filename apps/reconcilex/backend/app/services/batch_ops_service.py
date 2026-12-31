"""V1.1 Exception clustering, cluster AI attribution, batch resolution/approval/SoD, and batch reverify."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import defaultdict
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.ai.graph import run_cluster_attribution
from app.core.audit import write_audit_log
from app.core.config import get_settings
from app.core.decimal_utils import ZERO_DECIMAL, format_money, quantize_money
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, ReconcileXError
from app.core.security import (
    acquire_distributed_lock,
    enforce_sod,
    evaluate_approval_requirements,
    require_permission,
)
from app.core.tenant import apply_for_update_if_supported, apply_sync_rls_context
from app.db.session import SyncSessionLocal
from app.engines.reverify.engine import EXECUTION_REQUIRED_ACTIONS, verify_exception_resolution
from app.models.batch_ops import (
    AiClusterRun,
    BatchApprovalRecord,
    BatchResolution,
    BatchResolutionItem,
    ExceptionCluster,
    ExceptionClusterMember,
)
from app.models.exception import ExceptionResolution, ReconciliationException
from app.models.governance import AuditLog, ReverificationRun
from app.models.reconciliation import ReconciliationJob
from app.models.tenant import Tenant
from app.schemas.batch_ops import (
    AiClusterRunResponse,
    BatchApprovalRecordResponse,
    BatchResolutionCreate,
    BatchResolutionItemResponse,
    BatchResolutionResponse,
    ExceptionClusterResponse,
)
from app.schemas.exception import ApprovalDecisionRequest
from app.services.carryover_service import (
    open_carryover_for_verified_exception_async,
    open_carryover_for_verified_exception_sync,
)
from app.services.exception_service import (
    evaluate_execution_receipt_async,
    evaluate_execution_receipt_sync,
)

MAX_BATCH_SIZE = 500
SYNC_REVERIFY_THRESHOLD = 50
_OPEN_EXCEPTION_STATUSES = ("OPEN", "AI_ANALYZED", "REJECTED")
_SEVERITY_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
_MONETARY_ACTIONS = frozenset({"MANUAL_ADJUSTMENT", "WRITE_OFF_FEE"})


def _serialize_cluster_ai(run: AiClusterRun) -> AiClusterRunResponse:
    return AiClusterRunResponse(
        id=run.id,
        tenant_id=run.tenant_id,
        job_id=run.job_id,
        cluster_id=run.cluster_id,
        langgraph_thread_id=run.langgraph_thread_id,
        status=run.status,
        sampled_exception_ids=run.sampled_exception_ids or [],
        target_exception_count=run.target_exception_count,
        total_abs_diff_amount=run.total_abs_diff_amount,
        root_cause_category=run.root_cause_category,
        root_cause_summary=run.root_cause_summary,
        evidence_chain=run.evidence_chain or [],
        suggested_actions=run.suggested_actions or [],
        confidence_score=f"{Decimal(str(run.confidence_score)):.4f}" if run.confidence_score is not None else None,
        guardrail_report=run.guardrail_report or {},
        model_name=run.model_name,
        token_usage=run.token_usage or {},
        created_at=run.created_at,
    )


def _compute_batch_snapshot_hash(res: BatchResolution) -> str:
    payload = {
        "batch_resolution_id": str(res.id),
        "job_id": str(res.job_id),
        "exception_type": res.exception_type,
        "action_type": res.action_type,
        "adjustment_mode": res.adjustment_mode,
        "item_count": res.item_count,
        "total_adjustment_amount": format_money(res.total_adjustment_amount),
        "risk_level": res.risk_level,
        "required_approval_levels": res.required_approval_levels,
        "proposer_id": str(res.proposer_id),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _serialize_batch_resolution(
    res: BatchResolution,
    *,
    approvals: list[BatchApprovalRecord],
    items: list[BatchResolutionItem] | None = None,
) -> BatchResolutionResponse:
    return BatchResolutionResponse(
        id=res.id,
        tenant_id=res.tenant_id,
        job_id=res.job_id,
        cluster_id=res.cluster_id,
        ai_cluster_run_id=res.ai_cluster_run_id,
        exception_type=res.exception_type,
        action_type=res.action_type,
        adjustment_mode=res.adjustment_mode,
        item_count=res.item_count,
        total_abs_diff_amount=res.total_abs_diff_amount,
        total_adjustment_amount=res.total_adjustment_amount,
        reason=res.reason,
        attachments=res.attachments or [],
        risk_level=res.risk_level,
        required_approval_levels=res.required_approval_levels,
        current_approval_level=res.current_approval_level,
        status=res.status,
        proposer_id=res.proposer_id,
        version=res.version,
        created_at=res.created_at,
        updated_at=res.updated_at,
        approvals=[BatchApprovalRecordResponse.model_validate(a) for a in approvals],
        items=[BatchResolutionItemResponse.model_validate(it) for it in (items or [])],
    )


def _cluster_fingerprint(exc: ReconciliationException) -> tuple[str, str, str, str, str]:
    diff_val = quantize_money(Decimal(str(exc.diff_amount)))
    if diff_val > ZERO_DECIMAL:
        direction = "POS"
    elif diff_val < ZERO_DECIMAL:
        direction = "NEG"
    else:
        direction = "ZERO"

    detail = exc.diff_detail or {}
    system_pattern = str(
        detail.get("risk_pattern")
        or detail.get("scope")
        or detail.get("missing_side")
        or detail.get("side")
        or detail.get("relation")
        or "STANDARD"
    )
    left_st = str(detail.get("left_status") or detail.get("order_status") or "*")
    right_st = str(
        detail.get("right_status")
        or detail.get("right_effective_status")
        or detail.get("erp_status")
        or detail.get("payment_status")
        or "*"
    )
    reason_tag = str(detail.get("reason") or "")[:80]
    currency = str(detail.get("currency") or "CNY")[:3].upper()

    fp_obj = {
        "exception_type": exc.exception_type,
        "direction": direction,
        "system_pattern": system_pattern,
        "status_pair": f"{left_st}->{right_st}",
        "reason_tag": reason_tag,
        "currency": currency,
    }
    cluster_key = hashlib.sha256(json.dumps(fp_obj, sort_keys=True).encode("utf-8")).hexdigest()[:32]
    label = f"{exc.exception_type} · {system_pattern} · {direction}"
    return cluster_key, label, direction, system_pattern, currency


def _pick_sample_ids(excs: list[ReconciliationException], limit: int = 5) -> list[str]:
    ordered = sorted(
        excs,
        key=lambda e: (abs(Decimal(str(e.diff_amount))), str(e.id)),
        reverse=True,
    )
    if len(ordered) <= limit:
        return [str(e.id) for e in ordered]
    picked = [ordered[0], ordered[-1], ordered[len(ordered) // 2]]
    seen = {e.id for e in picked}
    for e in ordered:
        if len(picked) >= limit:
            break
        if e.id not in seen:
            picked.append(e)
            seen.add(e.id)
    return [str(e.id) for e in picked]


async def compute_job_clusters(
    session: AsyncSession, *, tenant_id: UUID, job_id: UUID
) -> list[ExceptionClusterResponse]:
    with acquire_distributed_lock(f"cluster_compute:{tenant_id}:{job_id}", ttl_seconds=120) as acquired:
        if not acquired:
            raise ConflictError("Cluster computation is already running for this reconciliation job")
        job = await session.scalar(
            apply_for_update_if_supported(
                select(ReconciliationJob).where(
                    ReconciliationJob.tenant_id == tenant_id,
                    ReconciliationJob.id == job_id,
                ),
                session,
            )
        )
        if not job:
            raise NotFoundError("Reconciliation job not found")

        open_excs = (
            await session.execute(
                select(ReconciliationException).where(
                    ReconciliationException.tenant_id == tenant_id,
                    ReconciliationException.job_id == job_id,
                    ReconciliationException.status.in_(_OPEN_EXCEPTION_STATUSES),
                )
            )
        ).scalars().all()

        # Clear cluster member mappings for this job before re-computing cleanly
        await session.execute(
            delete(ExceptionClusterMember).where(
                ExceptionClusterMember.tenant_id == tenant_id,
                ExceptionClusterMember.job_id == job_id,
            )
        )

        existing_clusters = (
            await session.execute(
                select(ExceptionCluster).where(
                    ExceptionCluster.tenant_id == tenant_id,
                    ExceptionCluster.job_id == job_id,
                )
            )
        ).scalars().all()
        existing_by_key = {c.cluster_key: c for c in existing_clusters}

        grouped: dict[str, list[ReconciliationException]] = defaultdict(list)
        meta_by_key: dict[str, tuple[str, str, str, str]] = {}
        for ex in open_excs:
            ck, label, direction, pattern, ccy = _cluster_fingerprint(ex)
            grouped[ck].append(ex)
            meta_by_key[ck] = (label, direction, pattern, ccy)

        active_keys = set(grouped.keys())
        for ck, c in existing_by_key.items():
            if ck not in active_keys:
                c.member_count = 0
                c.total_abs_diff_amount = ZERO_DECIMAL
                c.net_diff_amount = ZERO_DECIMAL
                c.status = "RESOLVED"
                c.version += 1

        for ck, members in grouped.items():
            label, direction, pattern, ccy = meta_by_key[ck]
            total_abs = quantize_money(sum((abs(Decimal(str(m.diff_amount))) for m in members), ZERO_DECIMAL))
            net_diff = quantize_money(sum((Decimal(str(m.diff_amount)) for m in members), ZERO_DECIMAL))
            top_sev = max(members, key=lambda m: _SEVERITY_RANK.get(m.severity, 0)).severity
            samples = _pick_sample_ids(members, limit=5)

            cluster = existing_by_key.get(ck)
            if cluster is None:
                cluster = ExceptionCluster(
                    tenant_id=tenant_id,
                    job_id=job_id,
                    cluster_key=ck,
                    cluster_label=label,
                    exception_type=members[0].exception_type,
                    severity=top_sev,
                    diff_direction=direction,
                    system_pattern=pattern,
                    currency=ccy,
                    member_count=len(members),
                    total_abs_diff_amount=total_abs,
                    net_diff_amount=net_diff,
                    sample_exception_ids=samples,
                    status="OPEN",
                )
                session.add(cluster)
                await session.flush()
            else:
                cluster.cluster_label = label
                cluster.severity = top_sev
                cluster.member_count = len(members)
                cluster.total_abs_diff_amount = total_abs
                cluster.net_diff_amount = net_diff
                cluster.sample_exception_ids = samples
                if cluster.status == "RESOLVED":
                    cluster.status = "OPEN"
                cluster.version += 1

            for m in members:
                session.add(
                    ExceptionClusterMember(
                        tenant_id=tenant_id,
                        job_id=job_id,
                        cluster_id=cluster.id,
                        exception_id=m.id,
                    )
                )

        await write_audit_log(
            session,
            tenant_id=tenant_id,
            action="EXCEPTION_CLUSTERS_COMPUTED",
            resource_type="reconciliation_job",
            resource_id=job_id,
            after_state={"cluster_count": len(grouped), "open_exception_count": len(open_excs)},
        )
        await session.commit()
    return await list_job_clusters(session, tenant_id=tenant_id, job_id=job_id)


async def list_job_clusters(
    session: AsyncSession, *, tenant_id: UUID, job_id: UUID
) -> list[ExceptionClusterResponse]:
    job = await session.scalar(
        select(ReconciliationJob).where(
            ReconciliationJob.tenant_id == tenant_id,
            ReconciliationJob.id == job_id,
        )
    )
    if not job:
        raise NotFoundError("Reconciliation job not found")

    clusters = (
        await session.execute(
            select(ExceptionCluster)
            .where(
                ExceptionCluster.tenant_id == tenant_id,
                ExceptionCluster.job_id == job_id,
            )
            .order_by(ExceptionCluster.total_abs_diff_amount.desc(), ExceptionCluster.created_at.desc())
        )
    ).scalars().all()
    if not clusters:
        return []

    c_ids = [c.id for c in clusters]
    open_member_rows = (
        await session.execute(
            select(ExceptionClusterMember.cluster_id, ExceptionClusterMember.exception_id)
            .join(
                ReconciliationException,
                ReconciliationException.id == ExceptionClusterMember.exception_id,
            )
            .where(
                ExceptionClusterMember.tenant_id == tenant_id,
                ExceptionClusterMember.cluster_id.in_(c_ids),
                ReconciliationException.status.in_(_OPEN_EXCEPTION_STATUSES),
            )
        )
    ).all()
    open_by_cluster: dict[UUID, list[UUID]] = defaultdict(list)
    for cid, eid in open_member_rows:
        open_by_cluster[cid].append(eid)

    ai_rows = (
        await session.execute(
            select(AiClusterRun)
            .where(AiClusterRun.tenant_id == tenant_id, AiClusterRun.cluster_id.in_(c_ids))
            .order_by(AiClusterRun.created_at.desc())
        )
    ).scalars().all()
    latest_ai_by_cluster: dict[UUID, AiClusterRun] = {}
    for ar in ai_rows:
        if ar.cluster_id and ar.cluster_id not in latest_ai_by_cluster:
            latest_ai_by_cluster[ar.cluster_id] = ar

    out: list[ExceptionClusterResponse] = []
    for c in clusters:
        open_ids = open_by_cluster.get(c.id, [])
        ai_run = latest_ai_by_cluster.get(c.id)
        out.append(
            ExceptionClusterResponse(
                id=c.id,
                tenant_id=c.tenant_id,
                job_id=c.job_id,
                cluster_key=c.cluster_key,
                cluster_label=c.cluster_label,
                exception_type=c.exception_type,
                severity=c.severity,
                diff_direction=c.diff_direction,
                system_pattern=c.system_pattern,
                currency=c.currency,
                member_count=c.member_count,
                open_member_count=len(open_ids),
                open_exception_ids=open_ids,
                total_abs_diff_amount=c.total_abs_diff_amount,
                net_diff_amount=c.net_diff_amount,
                sample_exception_ids=c.sample_exception_ids or [],
                status=c.status,
                version=c.version,
                created_at=c.created_at,
                updated_at=c.updated_at,
                latest_ai_run=_serialize_cluster_ai(ai_run) if ai_run else None,
            )
        )
    return out


def run_cluster_ai_sync(
    session: Session,
    *,
    tenant_id: UUID,
    cluster_id: UUID,
    trace_id: str = "ai-cluster-worker",
    bearer_token: str | None = None,
) -> AiClusterRun:
    """Run LangGraph cluster attribution under Redis lock + PG FOR UPDATE + redelivery idempotency (RX2-02)."""
    with acquire_distributed_lock(f"ai_cluster:{tenant_id}:{cluster_id}", ttl_seconds=180) as acquired:
        apply_sync_rls_context(session, tenant_id)
        if not acquired:
            existing = session.scalar(
                select(AiClusterRun)
                .where(
                    AiClusterRun.tenant_id == tenant_id,
                    AiClusterRun.cluster_id == cluster_id,
                )
                .order_by(AiClusterRun.created_at.desc())
            )
            if existing is not None:
                return existing
            raise ConflictError("Cluster AI analysis is already running for this cluster")

        # Lock cluster row to serialize concurrent workers even if Redis lock expires/falls back
        cluster = session.scalar(
            apply_for_update_if_supported(
                select(ExceptionCluster).where(
                    ExceptionCluster.tenant_id == tenant_id,
                    ExceptionCluster.id == cluster_id,
                ),
                session,
            )
        )
        if cluster is None:
            raise NotFoundError("Exception cluster not found")

        # Redelivery idempotency guard (task_acks_late=True): avoid duplicate LLM call for same trace_id
        if trace_id and trace_id not in ("ai-cluster-worker", "ai-cluster"):
            prior_audit = session.scalar(
                select(AuditLog)
                .where(
                    AuditLog.tenant_id == tenant_id,
                    AuditLog.action == "AI_CLUSTER_ANALYZED",
                    AuditLog.resource_id == cluster_id,
                    AuditLog.trace_id == trace_id,
                )
                .order_by(AuditLog.created_at.desc())
            )
            if prior_audit is not None and isinstance(prior_audit.after_state, dict):
                prior_run_id = prior_audit.after_state.get("ai_cluster_run_id")
                if prior_run_id:
                    prior_run = session.scalar(
                        select(AiClusterRun).where(
                            AiClusterRun.tenant_id == tenant_id,
                            AiClusterRun.id == UUID(str(prior_run_id)),
                        )
                    )
                    if prior_run is not None:
                        return prior_run

        run = run_cluster_attribution(
            session,
            tenant_id=tenant_id,
            cluster_id=cluster_id,
            bearer_token=bearer_token,
            trace_id=trace_id,
        )
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_type="AI_AGENT",
                actor_id="langgraph-cluster-agent",
                action="AI_CLUSTER_ANALYZED",
                resource_type="exception_cluster",
                resource_id=cluster_id,
                after_state={
                    "ai_cluster_run_id": str(run.id),
                    "status": run.status,
                    "root_cause_category": run.root_cause_category,
                    "target_exception_count": run.target_exception_count,
                    "total_abs_diff_amount": format_money(run.total_abs_diff_amount),
                    "guardrail_passed": run.guardrail_report.get("passed"),
                },
                trace_id=trace_id,
            )
        )
        session.commit()
        return run


async def trigger_cluster_ai_analysis(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    cluster_id: UUID,
    trace_id: str,
    bearer_token: str | None = None,
) -> AiClusterRunResponse:
    cluster = await session.scalar(
        select(ExceptionCluster).where(
            ExceptionCluster.tenant_id == tenant_id,
            ExceptionCluster.id == cluster_id,
        )
    )
    if not cluster:
        raise NotFoundError("Exception cluster not found")
    if not cluster.sample_exception_ids or cluster.member_count == 0:
        raise ConflictError("Cluster has no open exceptions to analyze")

    settings = get_settings()
    run_inline_eaop = settings.LLM_PROVIDER.strip().lower() == "eaop_gateway" and bool((bearer_token or "").strip())
    if settings.CELERY_TASK_ALWAYS_EAGER or run_inline_eaop:
        # Release async read transaction before blocking in-thread sync attribution & outbound M3 call
        if session.in_transaction():
            await session.commit()

        def _exec() -> UUID:
            with SyncSessionLocal() as sync_sess:
                run = run_cluster_ai_sync(
                    sync_sess,
                    tenant_id=tenant_id,
                    cluster_id=cluster_id,
                    trace_id=trace_id,
                    bearer_token=bearer_token,
                )
                return run.id

        run_id = await asyncio.to_thread(_exec)
        saved = await session.scalar(
            select(AiClusterRun).where(AiClusterRun.tenant_id == tenant_id, AiClusterRun.id == run_id)
        )
        return _serialize_cluster_ai(saved)
    else:
        from app.tasks.ai_tasks import analyze_cluster_task

        # Never pass Bearer tokens in Celery task arguments
        analyze_cluster_task.delay(str(tenant_id), str(cluster_id), trace_id)
        latest = await session.scalar(
            select(AiClusterRun)
            .where(AiClusterRun.tenant_id == tenant_id, AiClusterRun.cluster_id == cluster_id)
            .order_by(AiClusterRun.created_at.desc())
        )
        if latest:
            return _serialize_cluster_ai(latest)
        raise ReconcileXError("AI_ANALYSIS_QUEUED_202", "Cluster AI analysis task queued", status_code=202)


async def list_cluster_ai_analyses(
    session: AsyncSession, *, tenant_id: UUID, cluster_id: UUID
) -> list[AiClusterRunResponse]:
    rows = (
        await session.execute(
            select(AiClusterRun)
            .where(AiClusterRun.tenant_id == tenant_id, AiClusterRun.cluster_id == cluster_id)
            .order_by(AiClusterRun.created_at.desc())
        )
    ).scalars().all()
    return [_serialize_cluster_ai(r) for r in rows]


async def propose_batch_resolution(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    payload: BatchResolutionCreate,
) -> BatchResolutionResponse:
    unique_ids = list(dict.fromkeys(payload.exception_ids))
    if not unique_ids or len(unique_ids) > MAX_BATCH_SIZE:
        raise ReconcileXError(
            "VALIDATION_422",
            f"Batch resolution requires between 1 and {MAX_BATCH_SIZE} unique exceptions",
            status_code=422,
        )

    is_monetary = payload.action_type in _MONETARY_ACTIONS
    if is_monetary and payload.adjustment_mode != "MATCH_EXCEPTION_DIFF":
        raise ReconcileXError(
            "VALIDATION_422",
            f"{payload.action_type} requires adjustment_mode='MATCH_EXCEPTION_DIFF'",
            status_code=422,
        )
    if not is_monetary and payload.adjustment_mode != "ZERO_NON_MONETARY":
        raise ReconcileXError(
            "VALIDATION_422",
            f"{payload.action_type} requires adjustment_mode='ZERO_NON_MONETARY'",
            status_code=422,
        )

    excs = (
        await session.execute(
            select(ReconciliationException).where(
                ReconciliationException.tenant_id == tenant_id,
                ReconciliationException.job_id == payload.job_id,
                ReconciliationException.id.in_(unique_ids),
            )
        )
    ).scalars().all()
    if len(excs) != len(unique_ids):
        raise NotFoundError("One or more exceptions were not found under the specified job")

    exc_types = {e.exception_type for e in excs}
    if len(exc_types) > 1:
        raise ReconcileXError(
            "VALIDATION_422",
            f"Batch resolution requires homogeneous exception_type; got {sorted(exc_types)}",
            status_code=422,
        )
    batch_exc_type = next(iter(exc_types))

    bad_statuses = [str(e.id) for e in excs if e.status not in _OPEN_EXCEPTION_STATUSES]
    if bad_statuses:
        raise ConflictError(
            f"Some exceptions are not open/reproposable (count={len(bad_statuses)})",
            detail={"locked_exception_ids": bad_statuses[:10]},
        )

    active_single = await session.scalar(
        select(ExceptionResolution.exception_id).where(
            ExceptionResolution.tenant_id == tenant_id,
            ExceptionResolution.exception_id.in_(unique_ids),
            ExceptionResolution.status.in_(("PENDING_APPROVAL", "APPROVED", "EXECUTED", "VERIFIED")),
        )
    )
    if active_single is not None:
        raise ConflictError(f"Exception {active_single} already has an active single resolution")

    active_batch = await session.scalar(
        select(BatchResolutionItem.exception_id)
        .join(BatchResolution, BatchResolution.id == BatchResolutionItem.batch_resolution_id)
        .where(
            BatchResolutionItem.tenant_id == tenant_id,
            BatchResolutionItem.exception_id.in_(unique_ids),
            BatchResolution.status.in_(("PENDING_APPROVAL", "APPROVED", "EXECUTED", "VERIFIED")),
        )
    )
    if active_batch is not None:
        raise ConflictError(f"Exception {active_batch} is already included in an active batch resolution")

    if payload.cluster_id is not None:
        cl = await session.scalar(
            select(ExceptionCluster.id).where(
                ExceptionCluster.id == payload.cluster_id,
                ExceptionCluster.tenant_id == tenant_id,
                ExceptionCluster.job_id == payload.job_id,
            )
        )
        if cl is None:
            raise NotFoundError("Referenced cluster not found for this job")

    if payload.ai_cluster_run_id is not None:
        ar = await session.scalar(
            select(AiClusterRun).where(
                AiClusterRun.id == payload.ai_cluster_run_id,
                AiClusterRun.tenant_id == tenant_id,
                AiClusterRun.job_id == payload.job_id,
            )
        )
        if ar is None or (payload.cluster_id is not None and ar.cluster_id != payload.cluster_id):
            raise NotFoundError("Referenced AI cluster run not found for this job/cluster")

    item_adjs: list[tuple[ReconciliationException, Decimal, Decimal]] = []
    total_abs_diff = ZERO_DECIMAL
    total_adj = ZERO_DECIMAL
    for ex in excs:
        b_diff = quantize_money(Decimal(str(ex.diff_amount)))
        adj = b_diff if is_monetary else ZERO_DECIMAL
        total_abs_diff = quantize_money(total_abs_diff + abs(b_diff))
        total_adj = quantize_money(total_adj + abs(adj))
        item_adjs.append((ex, b_diff, adj))

    tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
    # Anti-split security rule: risk evaluated strictly on CUMULATIVE batch total!
    req = evaluate_approval_requirements(
        action_type=payload.action_type,
        abs_diff_amount=max(total_adj, total_abs_diff),
        tenant_policy=tenant.approval_policy if tenant else None,
    )
    if req.requires_voucher and not payload.attachments:
        raise ReconcileXError(
            "VOUCHER_REQUIRED_422",
            f"{req.risk_level} cumulative batch resolution (total={format_money(max(total_adj, total_abs_diff))}) requires voucher attachments",
            status_code=422,
        )

    # Atomic CAS lock across all selected exceptions
    cas = await session.execute(
        update(ReconciliationException)
        .where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id.in_(unique_ids),
            ReconciliationException.status.in_(_OPEN_EXCEPTION_STATUSES),
        )
        .values(status="PENDING_APPROVAL", version=ReconciliationException.version + 1)
    )
    if cas.rowcount != len(unique_ids):
        await session.rollback()
        raise ConflictError("Concurrent modification detected while locking exceptions for batch resolution")

    batch_res = BatchResolution(
        tenant_id=tenant_id,
        job_id=payload.job_id,
        cluster_id=payload.cluster_id,
        ai_cluster_run_id=payload.ai_cluster_run_id,
        exception_type=batch_exc_type,
        action_type=payload.action_type,
        adjustment_mode=payload.adjustment_mode,
        item_count=len(unique_ids),
        total_abs_diff_amount=total_abs_diff,
        total_adjustment_amount=total_adj,
        reason=payload.reason.strip(),
        attachments=payload.attachments,
        risk_level=req.risk_level,
        required_approval_levels=req.required_approval_levels,
        current_approval_level=0,
        status="PENDING_APPROVAL",
        proposer_id=user_id,
    )
    session.add(batch_res)
    await session.flush()

    created_items: list[BatchResolutionItem] = []
    for ex, b_diff, adj in item_adjs:
        it = BatchResolutionItem(
            tenant_id=tenant_id,
            batch_resolution_id=batch_res.id,
            exception_id=ex.id,
            before_diff_amount=b_diff,
            adjustment_amount=adj,
            verify_status="PENDING",
        )
        session.add(it)
        created_items.append(it)

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="BATCH_RESOLUTION_PROPOSED",
        resource_type="batch_resolution",
        resource_id=batch_res.id,
        after_state={
            "job_id": str(payload.job_id),
            "item_count": len(unique_ids),
            "action_type": batch_res.action_type,
            "total_abs_diff_amount": format_money(total_abs_diff),
            "total_adjustment_amount": format_money(total_adj),
            "risk_level": batch_res.risk_level,
            "required_approval_levels": batch_res.required_approval_levels,
        },
    )
    await session.commit()
    await session.refresh(batch_res)
    return _serialize_batch_resolution(batch_res, approvals=[], items=created_items)


async def list_pending_batch_approvals(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    permissions: set[str],
) -> list[BatchResolutionResponse]:
    can_l1 = "approval:approve_l1" in permissions
    can_l2 = "approval:approve_l2" in permissions
    is_read_only_observer = not (can_l1 or can_l2) and "audit_log:read" in permissions

    stmt = select(BatchResolution).where(
        BatchResolution.tenant_id == tenant_id,
        BatchResolution.status == "PENDING_APPROVAL",
    )
    if not is_read_only_observer:
        stmt = stmt.where(BatchResolution.proposer_id != user_id)

    rows = (await session.execute(stmt.order_by(BatchResolution.created_at.asc()))).scalars().all()
    if not rows:
        return []

    b_ids = [r.id for r in rows]
    app_rows = (
        await session.execute(
            select(BatchApprovalRecord).where(
                BatchApprovalRecord.tenant_id == tenant_id,
                BatchApprovalRecord.batch_resolution_id.in_(b_ids),
            )
        )
    ).scalars().all()
    apps_by_batch: dict[UUID, list[BatchApprovalRecord]] = defaultdict(list)
    for a in app_rows:
        apps_by_batch[a.batch_resolution_id].append(a)

    out: list[BatchResolutionResponse] = []
    for r in rows:
        apps = apps_by_batch.get(r.id, [])
        if is_read_only_observer:
            out.append(_serialize_batch_resolution(r, approvals=apps))
            continue
        if any(a.approver_id == user_id for a in apps):
            continue
        next_level = r.current_approval_level + 1
        if next_level == 1 and not (can_l1 or can_l2):
            continue
        if next_level >= 2 and not can_l2:
            continue
        out.append(_serialize_batch_resolution(r, approvals=apps))
    return out


async def decide_batch_approval(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    approver_id: UUID,
    permissions: set[str],
    batch_id: UUID,
    payload: ApprovalDecisionRequest,
) -> BatchResolutionResponse:
    res = await session.scalar(
        select(BatchResolution).where(
            BatchResolution.tenant_id == tenant_id,
            BatchResolution.id == batch_id,
        )
    )
    if not res:
        raise NotFoundError("Batch resolution not found")
    if res.status != "PENDING_APPROVAL":
        raise ConflictError(f"Batch resolution is no longer pending approval (status={res.status})")

    next_level = res.current_approval_level + 1
    if next_level == 1:
        if "approval:approve_l1" not in permissions and "approval:approve_l2" not in permissions:
            raise ForbiddenError("Missing required permission: approval:approve_l1")
    else:
        require_permission(permissions, "approval:approve_l2")

    existing_apps = (
        await session.execute(
            select(BatchApprovalRecord)
            .where(
                BatchApprovalRecord.tenant_id == tenant_id,
                BatchApprovalRecord.batch_resolution_id == res.id,
            )
            .order_by(BatchApprovalRecord.approval_level.asc())
        )
    ).scalars().all()

    enforce_sod(
        proposer_id=res.proposer_id,
        approver_id=approver_id,
        existing_approver_ids=[a.approver_id for a in existing_apps],
    )

    snapshot_hash = _compute_batch_snapshot_hash(res)
    record = BatchApprovalRecord(
        tenant_id=tenant_id,
        batch_resolution_id=res.id,
        approval_level=next_level,
        approver_id=approver_id,
        decision=payload.decision,
        comment=payload.comment,
        snapshot_hash=snapshot_hash,
    )
    session.add(record)

    member_exc_ids = (
        await session.execute(
            select(BatchResolutionItem.exception_id).where(
                BatchResolutionItem.tenant_id == tenant_id,
                BatchResolutionItem.batch_resolution_id == res.id,
            )
        )
    ).scalars().all()

    if payload.decision == "REJECTED":
        new_status = "REJECTED"
        new_level = res.current_approval_level
        if member_exc_ids:
            await session.execute(
                update(ReconciliationException)
                .where(
                    ReconciliationException.tenant_id == tenant_id,
                    ReconciliationException.id.in_(member_exc_ids),
                    ReconciliationException.status == "PENDING_APPROVAL",
                )
                .values(status="REJECTED", version=ReconciliationException.version + 1)
            )
    else:
        new_level = next_level
        if new_level >= res.required_approval_levels:
            new_status = "APPROVED"
            if member_exc_ids:
                await session.execute(
                    update(ReconciliationException)
                    .where(
                        ReconciliationException.tenant_id == tenant_id,
                        ReconciliationException.id.in_(member_exc_ids),
                        ReconciliationException.status == "PENDING_APPROVAL",
                    )
                    .values(status="PENDING_REVERIFY", version=ReconciliationException.version + 1)
                )
        else:
            new_status = "PENDING_APPROVAL"

    cas = await session.execute(
        update(BatchResolution)
        .where(
            BatchResolution.id == res.id,
            BatchResolution.tenant_id == tenant_id,
            BatchResolution.version == res.version,
        )
        .values(
            current_approval_level=new_level,
            status=new_status,
            version=res.version + 1,
        )
    )
    if cas.rowcount == 0:
        await session.rollback()
        raise ConflictError("Concurrent batch approval detected; please refresh")

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action=f"BATCH_RESOLUTION_{payload.decision}_L{next_level}",
        resource_type="batch_resolution",
        resource_id=res.id,
        after_state={
            "decision": payload.decision,
            "approval_level": next_level,
            "new_status": new_status,
            "snapshot_hash": snapshot_hash,
        },
    )
    await session.commit()
    await session.refresh(res)

    if new_status == "APPROVED" and res.action_type not in EXECUTION_REQUIRED_ACTIONS:
        settings = get_settings()
        if res.item_count <= SYNC_REVERIFY_THRESHOLD or settings.CELERY_TASK_ALWAYS_EAGER:
            await reverify_batch_resolution_async(
                session, tenant_id=tenant_id, user_id=approver_id, batch_id=res.id
            )
            await session.refresh(res)
        else:
            from app.tasks.recovery_tasks import execute_batch_reverify_task

            execute_batch_reverify_task.delay(str(tenant_id), str(approver_id), str(res.id))

    all_apps = (
        await session.execute(
            select(BatchApprovalRecord)
            .where(BatchApprovalRecord.tenant_id == tenant_id, BatchApprovalRecord.batch_resolution_id == res.id)
            .order_by(BatchApprovalRecord.approval_level.asc())
        )
    ).scalars().all()
    items = (
        await session.execute(
            select(BatchResolutionItem).where(
                BatchResolutionItem.tenant_id == tenant_id,
                BatchResolutionItem.batch_resolution_id == res.id,
            )
        )
    ).scalars().all()
    return _serialize_batch_resolution(res, approvals=list(all_apps), items=list(items))


async def _refresh_job_metrics_after_batch(
    session: AsyncSession, *, tenant_id: UUID, job_id: UUID
) -> None:
    open_excs = (
        await session.execute(
            select(ReconciliationException).where(
                ReconciliationException.tenant_id == tenant_id,
                ReconciliationException.job_id == job_id,
                ReconciliationException.status != "CLOSED_VERIFIED",
            )
        )
    ).scalars().all()
    job = await session.scalar(
        select(ReconciliationJob).where(ReconciliationJob.tenant_id == tenant_id, ReconciliationJob.id == job_id)
    )
    if job is not None:
        job.unresolved_exception_count = len(open_excs)
        job.net_diff_amount = quantize_money(sum((Decimal(str(e.diff_amount)) for e in open_excs), ZERO_DECIMAL))
        if len(open_excs) == 0:
            job.status = "CLOSED"


async def reverify_batch_resolution_async(
    session: AsyncSession, *, tenant_id: UUID, user_id: UUID, batch_id: UUID
) -> BatchResolutionResponse:
    with acquire_distributed_lock(f"batch_reverify:{tenant_id}:{batch_id}", ttl_seconds=300) as acquired:
        if not acquired:
            raise ConflictError("Batch resolution reverification is already running")
        res = await session.scalar(
            apply_for_update_if_supported(
                select(BatchResolution).where(
                    BatchResolution.tenant_id == tenant_id,
                    BatchResolution.id == batch_id,
                ),
                session,
            )
        )
        if not res:
            raise NotFoundError("Batch resolution not found")
        if res.status not in ("APPROVED", "EXECUTED", "VERIFIED"):
            raise ConflictError(f"Batch resolution must be APPROVED before reverify (status={res.status})")

        apps = (
            await session.execute(
                select(BatchApprovalRecord)
                .where(
                    BatchApprovalRecord.tenant_id == tenant_id,
                    BatchApprovalRecord.batch_resolution_id == res.id,
                    BatchApprovalRecord.decision == "APPROVED",
                )
                .order_by(BatchApprovalRecord.approval_level.asc())
            )
        ).scalars().all()
        approver_ids = [a.approver_id for a in apps]

        items = (
            await session.execute(
                apply_for_update_if_supported(
                    select(BatchResolutionItem).where(
                        BatchResolutionItem.tenant_id == tenant_id,
                        BatchResolutionItem.batch_resolution_id == res.id,
                    ),
                    session,
                )
            )
        ).scalars().all()

        if res.status != "VERIFIED":
            exc_ids = [it.exception_id for it in items]
            excs = (
                await session.execute(
                    apply_for_update_if_supported(
                        select(ReconciliationException).where(
                            ReconciliationException.tenant_id == tenant_id,
                            ReconciliationException.id.in_(exc_ids),
                        ),
                        session,
                    )
                )
            ).scalars().all()
            exc_map = {e.id: e for e in excs}
            job = await session.scalar(
                apply_for_update_if_supported(
                    select(ReconciliationJob).where(
                        ReconciliationJob.tenant_id == tenant_id,
                        ReconciliationJob.id == res.job_id,
                    ),
                    session,
                )
            )

            all_passed = True
            verified_cnt = 0
            for it in items:
                if it.verify_status == "VERIFIED":
                    verified_cnt += 1
                    continue
                exc = exc_map.get(it.exception_id)
                if exc is None:
                    it.verify_status = "FAILED"
                    it.error_message = "Exception not found"
                    all_passed = False
                    continue
                if exc.status == "CLOSED_VERIFIED":
                    it.verify_status = "VERIFIED"
                    verified_cnt += 1
                    continue

                exec_verified = False
                recalc_diff: Decimal | None = None
                exec_evidence: dict[str, Any] | None = None
                if res.action_type in EXECUTION_REQUIRED_ACTIONS:
                    exec_verified, recalc_diff, exec_evidence = await evaluate_execution_receipt_async(
                        session,
                        tenant_id=tenant_id,
                        exc=exc,
                        job=job,
                        resolution_created_at=res.created_at,
                        action_type=res.action_type,
                    )

                outcome = verify_exception_resolution(
                    exception_type=exc.exception_type,
                    diff_amount=Decimal(str(exc.diff_amount)),
                    action_type=res.action_type,
                    adjustment_amount=Decimal(str(it.adjustment_amount)),
                    resolution_status=res.status,
                    required_approval_levels=res.required_approval_levels,
                    proposer_id=res.proposer_id,
                    approved_approver_ids=approver_ids,
                    execution_receipt_verified=exec_verified,
                    recalculated_diff_amount=recalc_diff,
                    execution_evidence=exec_evidence,
                )
                run = ReverificationRun(
                    tenant_id=tenant_id,
                    job_id=exc.job_id,
                    exception_id=exc.id,
                    resolution_id=None,
                    before_diff_amount=outcome.before_diff_amount,
                    after_diff_amount=outcome.after_diff_amount,
                    verify_result="PASSED" if outcome.passed else "FAILED",
                    verify_detail={**outcome.detail, "batch_resolution_id": str(res.id)},
                    triggered_by=user_id,
                )
                session.add(run)

                if outcome.passed:
                    it.verify_status = "VERIFIED"
                    exc.status = "CLOSED_VERIFIED"
                    exc.version += 1
                    verified_cnt += 1
                    if res.action_type == "MARK_CROSS_PERIOD" and job is not None:
                        await open_carryover_for_verified_exception_async(
                            session,
                            tenant_id=tenant_id,
                            exc=exc,
                            job=job,
                            batch_resolution_id=res.id,
                        )
                else:
                    it.verify_status = "FAILED"
                    it.error_message = "Deterministic verification checks failed"
                    all_passed = False

            await session.flush()
            if all_passed:
                cas_ver = await session.execute(
                    update(BatchResolution)
                    .where(
                        BatchResolution.id == res.id,
                        BatchResolution.tenant_id == tenant_id,
                        BatchResolution.version == res.version,
                        BatchResolution.status.in_(("APPROVED", "EXECUTED")),
                    )
                    .values(status="VERIFIED", version=res.version + 1)
                )
                if cas_ver.rowcount == 0:
                    await session.rollback()
                    raise ConflictError("Concurrent batch reverification detected")
            if res.cluster_id is not None:
                cl = await session.scalar(
                    select(ExceptionCluster).where(
                        ExceptionCluster.tenant_id == tenant_id, ExceptionCluster.id == res.cluster_id
                    )
                )
                if cl is not None:
                    rem = int(
                        (
                            await session.scalar(
                                select(func.count())
                                .select_from(ExceptionClusterMember)
                                .join(
                                    ReconciliationException,
                                    ReconciliationException.id == ExceptionClusterMember.exception_id,
                                )
                                .where(
                                    ExceptionClusterMember.tenant_id == tenant_id,
                                    ExceptionClusterMember.cluster_id == cl.id,
                                    ReconciliationException.status.in_(_OPEN_EXCEPTION_STATUSES),
                                )
                            )
                        )
                        or 0
                    )
                    cl.status = "RESOLVED" if rem == 0 else "PARTIALLY_RESOLVED"
                    cl.version += 1

            await _refresh_job_metrics_after_batch(session, tenant_id=tenant_id, job_id=res.job_id)
            await write_audit_log(
                session,
                tenant_id=tenant_id,
                action="BATCH_RESOLUTION_REVERIFIED",
                resource_type="batch_resolution",
                resource_id=res.id,
                after_state={
                    "verified_count": verified_cnt,
                    "total_items": len(items),
                    "batch_status": "VERIFIED" if all_passed else res.status,
                },
            )
            await session.commit()
            await session.refresh(res)

        return _serialize_batch_resolution(res, approvals=list(apps), items=list(items))


def reverify_batch_resolution_sync(
    session: Session, *, tenant_id: UUID, user_id: UUID, batch_id: UUID, trace_id: str = "reverify-worker"
) -> dict:
    """Idempotent batch reverification under Redis lock + PG FOR UPDATE + atomic version CAS (RX2-02)."""
    with acquire_distributed_lock(f"batch_reverify:{tenant_id}:{batch_id}", ttl_seconds=300) as acquired:
        if not acquired:
            return {"batch_resolution_id": str(batch_id), "skipped": True, "reason": "lock_held"}
        apply_sync_rls_context(session, tenant_id)
        res = session.scalar(
            apply_for_update_if_supported(
                select(BatchResolution).where(
                    BatchResolution.tenant_id == tenant_id,
                    BatchResolution.id == batch_id,
                ),
                session,
            )
        )
        if res is None or res.status not in ("APPROVED", "EXECUTED"):
            return {"batch_resolution_id": str(batch_id), "skipped": True, "reason": "not_runnable_status"}

        apps = (
            session.execute(
                select(BatchApprovalRecord).where(
                    BatchApprovalRecord.tenant_id == tenant_id,
                    BatchApprovalRecord.batch_resolution_id == res.id,
                    BatchApprovalRecord.decision == "APPROVED",
                )
            )
            .scalars()
            .all()
        )
        approver_ids = [a.approver_id for a in apps]
        items = (
            session.execute(
                apply_for_update_if_supported(
                    select(BatchResolutionItem).where(
                        BatchResolutionItem.tenant_id == tenant_id,
                        BatchResolutionItem.batch_resolution_id == res.id,
                    ),
                    session,
                )
            )
            .scalars()
            .all()
        )
        exc_ids = [i.exception_id for i in items]
        exc_map = (
            {
                e.id: e
                for e in session.execute(
                    apply_for_update_if_supported(
                        select(ReconciliationException).where(
                            ReconciliationException.tenant_id == tenant_id,
                            ReconciliationException.id.in_(exc_ids),
                        ),
                        session,
                    )
                )
                .scalars()
                .all()
            }
            if exc_ids
            else {}
        )
        job = session.scalar(
            apply_for_update_if_supported(
                select(ReconciliationJob).where(
                    ReconciliationJob.tenant_id == tenant_id,
                    ReconciliationJob.id == res.job_id,
                ),
                session,
            )
        )

        all_passed = True
        verified_cnt = 0
        newly_verified = 0
        for it in items:
            if it.verify_status == "VERIFIED":
                verified_cnt += 1
                continue
            exc = exc_map.get(it.exception_id)
            if exc is None:
                it.verify_status = "FAILED"
                all_passed = False
                continue
            if exc.status == "CLOSED_VERIFIED":
                it.verify_status = "VERIFIED"
                verified_cnt += 1
                continue
            exec_verified = False
            recalc_diff: Decimal | None = None
            exec_evidence: dict[str, Any] | None = None
            if res.action_type in EXECUTION_REQUIRED_ACTIONS:
                exec_verified, recalc_diff, exec_evidence = evaluate_execution_receipt_sync(
                    session,
                    tenant_id=tenant_id,
                    exc=exc,
                    job=job,
                    resolution_created_at=res.created_at,
                    action_type=res.action_type,
                )
            outcome = verify_exception_resolution(
                exception_type=exc.exception_type,
                diff_amount=Decimal(str(exc.diff_amount)),
                action_type=res.action_type,
                adjustment_amount=Decimal(str(it.adjustment_amount)),
                resolution_status=res.status,
                required_approval_levels=res.required_approval_levels,
                proposer_id=res.proposer_id,
                approved_approver_ids=approver_ids,
                execution_receipt_verified=exec_verified,
                recalculated_diff_amount=recalc_diff,
                execution_evidence=exec_evidence,
            )
            session.add(
                ReverificationRun(
                    tenant_id=tenant_id,
                    job_id=exc.job_id,
                    exception_id=exc.id,
                    resolution_id=None,
                    before_diff_amount=outcome.before_diff_amount,
                    after_diff_amount=outcome.after_diff_amount,
                    verify_result="PASSED" if outcome.passed else "FAILED",
                    verify_detail={**outcome.detail, "batch_resolution_id": str(res.id)},
                    triggered_by=user_id,
                )
            )
            if outcome.passed:
                it.verify_status = "VERIFIED"
                exc.status = "CLOSED_VERIFIED"
                exc.version += 1
                verified_cnt += 1
                newly_verified += 1
                if res.action_type == "MARK_CROSS_PERIOD" and job is not None:
                    open_carryover_for_verified_exception_sync(
                        session,
                        tenant_id=tenant_id,
                        exc=exc,
                        job=job,
                        batch_resolution_id=res.id,
                        trace_id=trace_id,
                    )
            else:
                it.verify_status = "FAILED"
                all_passed = False

        session.flush()
        final_status = res.status
        if all_passed:
            cas_ver = session.execute(
                update(BatchResolution)
                .where(
                    BatchResolution.id == res.id,
                    BatchResolution.tenant_id == tenant_id,
                    BatchResolution.version == res.version,
                    BatchResolution.status.in_(("APPROVED", "EXECUTED")),
                )
                .values(status="VERIFIED", version=res.version + 1)
            )
            if cas_ver.rowcount == 0:
                session.rollback()
                return {"batch_resolution_id": str(res.id), "skipped": True, "reason": "concurrent_update"}
            final_status = "VERIFIED"
        if res.cluster_id is not None:
            cl = session.scalar(
                select(ExceptionCluster).where(
                    ExceptionCluster.tenant_id == tenant_id, ExceptionCluster.id == res.cluster_id
                )
            )
            if cl is not None:
                rem = int(
                    session.scalar(
                        select(func.count())
                        .select_from(ExceptionClusterMember)
                        .join(
                            ReconciliationException,
                            ReconciliationException.id == ExceptionClusterMember.exception_id,
                        )
                        .where(
                            ExceptionClusterMember.tenant_id == tenant_id,
                            ExceptionClusterMember.cluster_id == cl.id,
                            ReconciliationException.status.in_(_OPEN_EXCEPTION_STATUSES),
                        )
                    )
                    or 0
                )
                cl.status = "RESOLVED" if rem == 0 else "PARTIALLY_RESOLVED"
                cl.version += 1

        open_excs = (
            session.execute(
                select(ReconciliationException).where(
                    ReconciliationException.tenant_id == tenant_id,
                    ReconciliationException.job_id == res.job_id,
                    ReconciliationException.status != "CLOSED_VERIFIED",
                )
            )
            .scalars()
            .all()
        )
        if job is not None:
            job.unresolved_exception_count = len(open_excs)
            job.net_diff_amount = quantize_money(sum((Decimal(str(e.diff_amount)) for e in open_excs), ZERO_DECIMAL))
            if len(open_excs) == 0:
                job.status = "CLOSED"

        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_type="SYSTEM",
                actor_id="batch-reverify-worker",
                action="BATCH_RESOLUTION_REVERIFIED",
                resource_type="batch_resolution",
                resource_id=res.id,
                after_state={
                    "verified_count": verified_cnt,
                    "newly_verified": newly_verified,
                    "batch_status": final_status,
                },
                trace_id=trace_id,
            )
        )
        session.commit()
        return {"batch_resolution_id": str(res.id), "verified_count": verified_cnt, "status": final_status}


async def list_batch_resolutions(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    job_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[BatchResolutionResponse]:
    stmt = select(BatchResolution).where(BatchResolution.tenant_id == tenant_id)
    if job_id is not None:
        stmt = stmt.where(BatchResolution.job_id == job_id)
    if status:
        stmt = stmt.where(BatchResolution.status == status)
    rows = (
        await session.execute(stmt.order_by(BatchResolution.created_at.desc()).limit(limit))
    ).scalars().all()
    if not rows:
        return []
    b_ids = [r.id for r in rows]
    app_rows = (
        await session.execute(
            select(BatchApprovalRecord)
            .where(
                BatchApprovalRecord.tenant_id == tenant_id,
                BatchApprovalRecord.batch_resolution_id.in_(b_ids),
            )
            .order_by(BatchApprovalRecord.approval_level.asc())
        )
    ).scalars().all()
    apps_by_batch: dict[UUID, list[BatchApprovalRecord]] = defaultdict(list)
    for a in app_rows:
        apps_by_batch[a.batch_resolution_id].append(a)
    return [_serialize_batch_resolution(r, approvals=apps_by_batch.get(r.id, [])) for r in rows]


async def get_batch_resolution(
    session: AsyncSession, *, tenant_id: UUID, batch_id: UUID
) -> BatchResolutionResponse:
    res = await session.scalar(
        select(BatchResolution).where(
            BatchResolution.tenant_id == tenant_id,
            BatchResolution.id == batch_id,
        )
    )
    if not res:
        raise NotFoundError("Batch resolution not found")
    apps = (
        await session.execute(
            select(BatchApprovalRecord)
            .where(BatchApprovalRecord.tenant_id == tenant_id, BatchApprovalRecord.batch_resolution_id == res.id)
            .order_by(BatchApprovalRecord.approval_level.asc())
        )
    ).scalars().all()
    items = (
        await session.execute(
            select(BatchResolutionItem).where(
                BatchResolutionItem.tenant_id == tenant_id,
                BatchResolutionItem.batch_resolution_id == res.id,
            )
        )
    ).scalars().all()
    return _serialize_batch_resolution(res, approvals=list(apps), items=list(items))
