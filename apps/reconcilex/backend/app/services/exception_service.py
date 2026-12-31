"""Exception workbench, AI attribution, tiered approval/SoD, and deterministic re-verification services."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.ai.graph import run_exception_attribution
from app.core.audit import write_audit_log
from app.core.config import get_settings
from app.core.decimal_utils import ZERO_DECIMAL, format_money, quantize_money
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, ReconcileXError
from app.core.security import acquire_distributed_lock, enforce_sod, evaluate_approval_requirements, require_permission
from app.core.tenant import apply_for_update_if_supported, apply_sync_rls_context
from app.db.session import SyncSessionLocal
from app.engines.reverify.engine import EXECUTION_REQUIRED_ACTIONS, verify_exception_resolution
from app.models.exception import (
    AiAnalysisRun,
    ApprovalRecord,
    ExceptionResolution,
    ReconciliationException,
)
from app.models.governance import AuditLog, ReverificationRun
from app.models.ingestion import ImportBatch, StandardizedTransaction
from app.models.reconciliation import ReconciliationJob
from app.models.tenant import Tenant
from app.schemas.exception import (
    AiAnalysisRunResponse,
    ApprovalDecisionRequest,
    ApprovalRecordResponse,
    ExceptionDetailResponse,
    ExceptionResolutionResponse,
    ReconciliationExceptionResponse,
    ResolutionCreate,
    ReverificationRunResponse,
)


def _compute_resolution_snapshot_hash(res: ExceptionResolution) -> str:
    payload = {
        "resolution_id": str(res.id),
        "exception_id": str(res.exception_id),
        "action_type": res.action_type,
        "adjustment_amount": format_money(res.adjustment_amount),
        "risk_level": res.risk_level,
        "required_approval_levels": res.required_approval_levels,
        "proposer_id": str(res.proposer_id),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _serialize_ai_run(run: AiAnalysisRun) -> AiAnalysisRunResponse:
    return AiAnalysisRunResponse(
        id=run.id,
        tenant_id=run.tenant_id,
        exception_id=run.exception_id,
        langgraph_thread_id=run.langgraph_thread_id,
        status=run.status,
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


async def list_exceptions(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    job_id: UUID | None = None,
    status: str | None = None,
    exception_type: str | None = None,
    severity: str | None = None,
    business_key: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[ReconciliationException], int]:
    stmt = select(ReconciliationException).where(ReconciliationException.tenant_id == tenant_id)
    if job_id:
        stmt = stmt.where(ReconciliationException.job_id == job_id)
    if status:
        normalized_status = status.strip().upper()
        if normalized_status == "APPROVED":
            # RX06: Backward-compatible alias for canonical PENDING_REVERIFY
            stmt = stmt.where(ReconciliationException.status.in_(("PENDING_REVERIFY", "APPROVED")))
        else:
            stmt = stmt.where(ReconciliationException.status == normalized_status)
    if exception_type:
        stmt = stmt.where(ReconciliationException.exception_type == exception_type)
    if severity:
        stmt = stmt.where(ReconciliationException.severity == severity)
    if business_key:
        stmt = stmt.where(ReconciliationException.primary_business_key.ilike(f"%{business_key.strip()}%"))

    total = int((await session.scalar(select(func.count()).select_from(stmt.subquery()))) or 0)
    rows = (
        await session.execute(
            stmt.order_by(ReconciliationException.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return list(rows), total


async def get_exception_detail(
    session: AsyncSession, *, tenant_id: UUID, exception_id: UUID
) -> ExceptionDetailResponse:
    exc = await session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id == exception_id,
        )
    )
    if not exc:
        raise NotFoundError("Exception not found")

    rel = exc.related_tx_ids or {}
    tx_groups: dict[str, list[dict]] = {"left": [], "right": [], "third": []}
    for side in ("left", "right", "third"):
        ids = [UUID(x) for x in rel.get(side, []) if x]
        if not ids:
            continue
        txs = (
            await session.execute(
                select(StandardizedTransaction).where(
                    StandardizedTransaction.tenant_id == tenant_id,
                    StandardizedTransaction.id.in_(ids),
                )
            )
        ).scalars().all()
        tx_groups[side] = [
            {
                "id": str(t.id),
                "system_type": t.system_type,
                "business_key": t.business_key,
                "parent_business_key": t.parent_business_key,
                "external_ref_key": t.external_ref_key,
                "trans_type": t.trans_type,
                "gross_amount": format_money(t.gross_amount),
                "fee_amount": format_money(t.fee_amount),
                "net_amount": format_money(t.net_amount),
                "standard_status": t.standard_status,
                "raw_status": t.raw_status,
                "biz_date": t.biz_date.isoformat(),
                "duplicate_flag": t.duplicate_flag,
            }
            for t in txs
        ]

    ai_runs = (
        await session.execute(
            select(AiAnalysisRun)
            .where(AiAnalysisRun.tenant_id == tenant_id, AiAnalysisRun.exception_id == exception_id)
            .order_by(AiAnalysisRun.created_at.desc())
        )
    ).scalars().all()

    resolutions = (
        await session.execute(
            select(ExceptionResolution)
            .where(
                ExceptionResolution.tenant_id == tenant_id,
                ExceptionResolution.exception_id == exception_id,
            )
            .order_by(ExceptionResolution.created_at.desc())
        )
    ).scalars().all()

    res_ids = [r.id for r in resolutions]
    approvals_by_res: dict[UUID, list[ApprovalRecordResponse]] = {}
    if res_ids:
        app_rows = (
            await session.execute(
                select(ApprovalRecord)
                .where(ApprovalRecord.tenant_id == tenant_id, ApprovalRecord.resolution_id.in_(res_ids))
                .order_by(ApprovalRecord.approval_level.asc())
            )
        ).scalars().all()
        for a in app_rows:
            approvals_by_res.setdefault(a.resolution_id, []).append(
                ApprovalRecordResponse.model_validate(a)
            )

    reverifications = (
        await session.execute(
            select(ReverificationRun)
            .where(
                ReverificationRun.tenant_id == tenant_id,
                ReverificationRun.exception_id == exception_id,
            )
            .order_by(ReverificationRun.created_at.desc())
        )
    ).scalars().all()

    return ExceptionDetailResponse(
        exception=ReconciliationExceptionResponse.model_validate(exc),
        transactions=tx_groups,
        ai_analyses=[_serialize_ai_run(r) for r in ai_runs],
        resolutions=[
            ExceptionResolutionResponse(
                id=r.id,
                tenant_id=r.tenant_id,
                exception_id=r.exception_id,
                ai_analysis_id=r.ai_analysis_id,
                action_type=r.action_type,
                adjustment_amount=r.adjustment_amount,
                reason=r.reason,
                attachments=r.attachments or [],
                risk_level=r.risk_level,
                required_approval_levels=r.required_approval_levels,
                current_approval_level=r.current_approval_level,
                status=r.status,
                proposer_id=r.proposer_id,
                version=r.version,
                created_at=r.created_at,
                approvals=approvals_by_res.get(r.id, []),
            )
            for r in resolutions
        ],
        reverifications=[ReverificationRunResponse.model_validate(v) for v in reverifications],
    )


def run_ai_analysis_sync(
    session: Session,
    *,
    tenant_id: UUID,
    exception_id: UUID,
    trace_id: str = "ai-worker",
    bearer_token: str | None = None,
) -> AiAnalysisRun:
    with acquire_distributed_lock(f"ai:{tenant_id}:{exception_id}", ttl_seconds=180) as acquired:
        apply_sync_rls_context(session, tenant_id)
        if not acquired:
            existing = session.scalar(
                select(AiAnalysisRun)
                .where(
                    AiAnalysisRun.tenant_id == tenant_id,
                    AiAnalysisRun.exception_id == exception_id,
                )
                .order_by(AiAnalysisRun.created_at.desc())
            )
            if existing is not None:
                return existing
            raise ConflictError("AI analysis is already running for this exception")

        # Serialize DB mutations on this exception row and deduplicate Celery redeliveries by trace_id
        session.scalar(
            apply_for_update_if_supported(
                select(ReconciliationException).where(
                    ReconciliationException.tenant_id == tenant_id,
                    ReconciliationException.id == exception_id,
                ),
                session,
            )
        )
        if trace_id and trace_id not in ("ai-worker", "ai-celery"):
            prior_audit = session.scalar(
                select(AuditLog)
                .where(
                    AuditLog.tenant_id == tenant_id,
                    AuditLog.action == "AI_EXCEPTION_ANALYZED",
                    AuditLog.resource_id == exception_id,
                    AuditLog.trace_id == trace_id,
                )
                .order_by(AuditLog.created_at.desc())
            )
            if prior_audit is not None and isinstance(prior_audit.after_state, dict):
                prior_id = prior_audit.after_state.get("analysis_id")
                if prior_id:
                    prior_run = session.scalar(
                        select(AiAnalysisRun).where(
                            AiAnalysisRun.tenant_id == tenant_id,
                            AiAnalysisRun.id == UUID(str(prior_id)),
                        )
                    )
                    if prior_run is not None:
                        return prior_run

        run = run_exception_attribution(
            session,
            tenant_id=tenant_id,
            exception_id=exception_id,
            bearer_token=bearer_token,
            trace_id=trace_id,
        )
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_type="AI_AGENT",
                actor_id="langgraph-attribution-agent",
                action="AI_EXCEPTION_ANALYZED",
                resource_type="reconciliation_exception",
                resource_id=exception_id,
                after_state={
                    "analysis_id": str(run.id),
                    "status": run.status,
                    "root_cause_category": run.root_cause_category,
                    "guardrail_passed": run.guardrail_report.get("passed"),
                },
                trace_id=trace_id,
            )
        )
        session.commit()
        return run


async def trigger_ai_analysis(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    exception_id: UUID,
    trace_id: str,
    bearer_token: str | None = None,
) -> AiAnalysisRunResponse:
    exc = await session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id == exception_id,
        )
    )
    if not exc:
        raise NotFoundError("Exception not found")

    settings = get_settings()
    run_inline_eaop = settings.LLM_PROVIDER.strip().lower() == "eaop_gateway" and bool((bearer_token or "").strip())
    if settings.CELERY_TASK_ALWAYS_EAGER or run_inline_eaop:
        # Release async read transaction before blocking in-thread sync attribution & outbound M3 call
        if session.in_transaction():
            await session.commit()

        def _exec() -> UUID:
            with SyncSessionLocal() as sync_sess:
                run = run_ai_analysis_sync(
                    sync_sess,
                    tenant_id=tenant_id,
                    exception_id=exception_id,
                    trace_id=trace_id,
                    bearer_token=bearer_token,
                )
                return run.id

        run_id = await asyncio.to_thread(_exec)
        saved = await session.scalar(
            select(AiAnalysisRun).where(AiAnalysisRun.tenant_id == tenant_id, AiAnalysisRun.id == run_id)
        )
        return _serialize_ai_run(saved)
    else:
        from app.tasks.ai_tasks import analyze_exception_task

        # Never pass Bearer tokens in Celery task arguments
        analyze_exception_task.delay(str(tenant_id), str(exception_id), trace_id)
        # Return latest existing if any or placeholder status
        latest = await session.scalar(
            select(AiAnalysisRun)
            .where(AiAnalysisRun.tenant_id == tenant_id, AiAnalysisRun.exception_id == exception_id)
            .order_by(AiAnalysisRun.created_at.desc())
        )
        if latest:
            return _serialize_ai_run(latest)
        raise ReconcileXError("AI_ANALYSIS_QUEUED_202", "AI analysis task queued", status_code=202)


async def list_ai_analyses(
    session: AsyncSession, *, tenant_id: UUID, exception_id: UUID
) -> list[AiAnalysisRunResponse]:
    rows = (
        await session.execute(
            select(AiAnalysisRun)
            .where(AiAnalysisRun.tenant_id == tenant_id, AiAnalysisRun.exception_id == exception_id)
            .order_by(AiAnalysisRun.created_at.desc())
        )
    ).scalars().all()
    return [_serialize_ai_run(r) for r in rows]


async def propose_resolution(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    exception_id: UUID,
    payload: ResolutionCreate,
) -> ExceptionResolutionResponse:
    exc = await session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id == exception_id,
        )
    )
    if not exc:
        raise NotFoundError("Exception not found")
    if exc.status == "CLOSED_VERIFIED":
        raise ConflictError("Exception is already CLOSED_VERIFIED")
    if exc.status not in ("OPEN", "AI_ANALYZED", "REJECTED"):
        raise ConflictError(f"Exception cannot accept new resolution in status '{exc.status}'")

    active_res = await session.scalar(
        select(ExceptionResolution.id).where(
            ExceptionResolution.tenant_id == tenant_id,
            ExceptionResolution.exception_id == exception_id,
            ExceptionResolution.status.in_(("PENDING_APPROVAL", "APPROVED", "EXECUTED", "VERIFIED")),
        )
    )
    if active_res is not None:
        raise ConflictError("An active or approved resolution already exists for this exception")

    from app.models.batch_ops import BatchResolution, BatchResolutionItem

    active_batch = await session.scalar(
        select(BatchResolutionItem.id)
        .join(BatchResolution, BatchResolution.id == BatchResolutionItem.batch_resolution_id)
        .where(
            BatchResolutionItem.tenant_id == tenant_id,
            BatchResolutionItem.exception_id == exception_id,
            BatchResolution.status.in_(("PENDING_APPROVAL", "APPROVED", "EXECUTED", "VERIFIED")),
        )
    )
    if active_batch is not None:
        raise ConflictError("This exception is already locked by an active batch resolution")

    if payload.ai_analysis_id is not None:
        ai_run = await session.scalar(
            select(AiAnalysisRun.id).where(
                AiAnalysisRun.id == payload.ai_analysis_id,
                AiAnalysisRun.tenant_id == tenant_id,
                AiAnalysisRun.exception_id == exception_id,
            )
        )
        if ai_run is None:
            raise NotFoundError("Referenced AI analysis run not found for this exception")

    tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
    adj = quantize_money(payload.adjustment_amount)
    diff_abs = abs(quantize_money(Decimal(str(exc.diff_amount))))

    if payload.action_type in ("MANUAL_ADJUSTMENT", "WRITE_OFF_FEE"):
        if adj == ZERO_DECIMAL:
            raise ReconcileXError(
                "VALIDATION_422",
                f"{payload.action_type} requires a non-zero adjustment_amount",
                status_code=422,
            )
        if abs(adj) > diff_abs:
            raise ReconcileXError(
                "VALIDATION_422",
                f"Adjustment amount {format_money(adj)} cannot exceed exception diff {format_money(diff_abs)}",
                status_code=422,
            )

    req = evaluate_approval_requirements(
        action_type=payload.action_type,
        abs_diff_amount=max(abs(adj), diff_abs),
        tenant_policy=tenant.approval_policy if tenant else None,
    )
    if req.requires_voucher and not payload.attachments:
        raise ReconcileXError(
            "VOUCHER_REQUIRED_422",
            f"{req.risk_level} risk resolution (> 10,000 or high-risk action) requires at least one voucher/evidence reference",
            status_code=422,
        )

    res = ExceptionResolution(
        tenant_id=tenant_id,
        exception_id=exception_id,
        ai_analysis_id=payload.ai_analysis_id,
        action_type=payload.action_type,
        adjustment_amount=adj,
        reason=payload.reason.strip(),
        attachments=payload.attachments,
        risk_level=req.risk_level,
        required_approval_levels=req.required_approval_levels,
        current_approval_level=0,
        status="PENDING_APPROVAL",
        proposer_id=user_id,
    )
    cas_exc = await session.execute(
        update(ReconciliationException)
        .where(
            ReconciliationException.id == exception_id,
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.version == exc.version,
            ReconciliationException.status.in_(("OPEN", "AI_ANALYZED", "REJECTED")),
        )
        .values(status="PENDING_APPROVAL", version=exc.version + 1)
    )
    if cas_exc.rowcount == 0:
        await session.rollback()
        raise ConflictError("Concurrent update locked this exception; please refresh")
    session.add(res)
    await session.flush()

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="RESOLUTION_PROPOSED",
        resource_type="exception_resolution",
        resource_id=res.id,
        after_state={
            "exception_id": str(exception_id),
            "action_type": res.action_type,
            "adjustment_amount": format_money(res.adjustment_amount),
            "risk_level": res.risk_level,
            "required_approval_levels": res.required_approval_levels,
        },
    )
    await session.commit()
    return ExceptionResolutionResponse(
        id=res.id,
        tenant_id=res.tenant_id,
        exception_id=res.exception_id,
        ai_analysis_id=res.ai_analysis_id,
        action_type=res.action_type,
        adjustment_amount=res.adjustment_amount,
        reason=res.reason,
        attachments=res.attachments or [],
        risk_level=res.risk_level,
        required_approval_levels=res.required_approval_levels,
        current_approval_level=res.current_approval_level,
        status=res.status,
        proposer_id=res.proposer_id,
        version=res.version,
        created_at=res.created_at,
        approvals=[],
    )


async def list_pending_approvals(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    permissions: set[str],
) -> list[ExceptionResolutionResponse]:
    can_l1 = "approval:approve_l1" in permissions
    can_l2 = "approval:approve_l2" in permissions
    is_read_only_observer = not (can_l1 or can_l2) and "audit_log:read" in permissions

    stmt = select(ExceptionResolution).where(
        ExceptionResolution.tenant_id == tenant_id,
        ExceptionResolution.status == "PENDING_APPROVAL",
    )
    if not is_read_only_observer:
        stmt = stmt.where(ExceptionResolution.proposer_id != user_id)

    rows = (await session.execute(stmt.order_by(ExceptionResolution.created_at.asc()))).scalars().all()
    if not rows:
        return []

    res_ids = [r.id for r in rows]
    app_rows = (
        await session.execute(
            select(ApprovalRecord).where(
                ApprovalRecord.tenant_id == tenant_id,
                ApprovalRecord.resolution_id.in_(res_ids),
            )
        )
    ).scalars().all()
    apps_by_res: dict[UUID, list[ApprovalRecord]] = {}
    for a in app_rows:
        apps_by_res.setdefault(a.resolution_id, []).append(a)

    out: list[ExceptionResolutionResponse] = []
    for r in rows:
        existing_apps = apps_by_res.get(r.id, [])
        if not is_read_only_observer:
            if any(a.approver_id == user_id for a in existing_apps):
                continue
            next_level = r.current_approval_level + 1
            if next_level == 1 and not (can_l1 or can_l2):
                continue
            if next_level >= 2 and not can_l2:
                continue
        out.append(
            ExceptionResolutionResponse(
                id=r.id,
                tenant_id=r.tenant_id,
                exception_id=r.exception_id,
                ai_analysis_id=r.ai_analysis_id,
                action_type=r.action_type,
                adjustment_amount=r.adjustment_amount,
                reason=r.reason,
                attachments=r.attachments or [],
                risk_level=r.risk_level,
                required_approval_levels=r.required_approval_levels,
                current_approval_level=r.current_approval_level,
                status=r.status,
                proposer_id=r.proposer_id,
                version=r.version,
                created_at=r.created_at,
                approvals=[ApprovalRecordResponse.model_validate(a) for a in existing_apps],
            )
        )
    return out


async def decide_approval(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    approver_id: UUID,
    permissions: set[str],
    resolution_id: UUID,
    payload: ApprovalDecisionRequest,
) -> ExceptionResolutionResponse:
    res = await session.scalar(
        select(ExceptionResolution).where(
            ExceptionResolution.tenant_id == tenant_id,
            ExceptionResolution.id == resolution_id,
        )
    )
    if not res:
        raise NotFoundError("Resolution not found")
    if res.status != "PENDING_APPROVAL":
        raise ConflictError(f"Resolution is no longer pending approval (status={res.status})")

    next_level = res.current_approval_level + 1
    if next_level == 1:
        if "approval:approve_l1" not in permissions and "approval:approve_l2" not in permissions:
            raise ForbiddenError("Missing required permission: approval:approve_l1")
    else:
        require_permission(permissions, "approval:approve_l2")

    existing_apps = (
        await session.execute(
            select(ApprovalRecord)
            .where(
                ApprovalRecord.tenant_id == tenant_id,
                ApprovalRecord.resolution_id == resolution_id,
            )
            .order_by(ApprovalRecord.approval_level.asc())
        )
    ).scalars().all()

    # Strict Separation of Duties & distinct dual-approver check
    enforce_sod(
        proposer_id=res.proposer_id,
        approver_id=approver_id,
        existing_approver_ids=[a.approver_id for a in existing_apps],
    )

    snapshot_hash = _compute_resolution_snapshot_hash(res)
    record = ApprovalRecord(
        tenant_id=tenant_id,
        resolution_id=res.id,
        approval_level=next_level,
        approver_id=approver_id,
        decision=payload.decision,
        comment=payload.comment,
        snapshot_hash=snapshot_hash,
    )
    session.add(record)

    exc = await session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id == res.exception_id,
        )
    )

    if payload.decision == "REJECTED":
        new_status = "REJECTED"
        new_level = res.current_approval_level
        if exc:
            exc.status = "REJECTED"
            exc.version += 1
    else:
        new_level = next_level
        if new_level >= res.required_approval_levels:
            new_status = "APPROVED"
            if exc:
                exc.status = "PENDING_REVERIFY"
                exc.version += 1
        else:
            new_status = "PENDING_APPROVAL"

    # Optimistic CAS update on ExceptionResolution
    cas = await session.execute(
        update(ExceptionResolution)
        .where(
            ExceptionResolution.id == res.id,
            ExceptionResolution.tenant_id == tenant_id,
            ExceptionResolution.version == res.version,
        )
        .values(
            current_approval_level=new_level,
            status=new_status,
            version=res.version + 1,
        )
    )
    if cas.rowcount == 0:
        await session.rollback()
        raise ConflictError("Concurrent approval update detected; please refresh")

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action=f"RESOLUTION_{payload.decision}_L{next_level}",
        resource_type="exception_resolution",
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

    all_apps = (
        await session.execute(
            select(ApprovalRecord)
            .where(ApprovalRecord.tenant_id == tenant_id, ApprovalRecord.resolution_id == res.id)
            .order_by(ApprovalRecord.approval_level.asc())
        )
    ).scalars().all()

    return ExceptionResolutionResponse(
        id=res.id,
        tenant_id=res.tenant_id,
        exception_id=res.exception_id,
        ai_analysis_id=res.ai_analysis_id,
        action_type=res.action_type,
        adjustment_amount=res.adjustment_amount,
        reason=res.reason,
        attachments=res.attachments or [],
        risk_level=res.risk_level,
        required_approval_levels=res.required_approval_levels,
        current_approval_level=res.current_approval_level,
        status=res.status,
        proposer_id=res.proposer_id,
        version=res.version,
        created_at=res.created_at,
        approvals=[ApprovalRecordResponse.model_validate(a) for a in all_apps],
    )


async def void_resolution(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    exception_id: UUID,
    resolution_id: UUID,
    reason: str = "Voided by operator",
) -> ExceptionResolutionResponse:
    """Void a PENDING_APPROVAL or APPROVED resolution and reopen the exception (RX05)."""
    res = await session.scalar(
        select(ExceptionResolution).where(
            ExceptionResolution.tenant_id == tenant_id,
            ExceptionResolution.exception_id == exception_id,
            ExceptionResolution.id == resolution_id,
        )
    )
    if not res:
        raise NotFoundError("Resolution not found")
    if res.status not in ("PENDING_APPROVAL", "APPROVED"):
        raise ConflictError(f"Resolution in status '{res.status}' cannot be voided")

    exc = await session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id == exception_id,
        )
    )
    if not exc:
        raise NotFoundError("Exception not found")
    if exc.status == "CLOSED_VERIFIED":
        raise ConflictError("Cannot void resolution of a CLOSED_VERIFIED exception")

    cas = await session.execute(
        update(ExceptionResolution)
        .where(
            ExceptionResolution.id == res.id,
            ExceptionResolution.tenant_id == tenant_id,
            ExceptionResolution.version == res.version,
            ExceptionResolution.status.in_(("PENDING_APPROVAL", "APPROVED")),
        )
        .values(status="VOIDED", version=res.version + 1)
    )
    if cas.rowcount == 0:
        await session.rollback()
        raise ConflictError("Concurrent update detected while voiding resolution")

    exc.status = "OPEN"
    exc.version += 1

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="RESOLUTION_VOIDED",
        resource_type="exception_resolution",
        resource_id=res.id,
        after_state={
            "exception_id": str(exception_id),
            "voided_by": str(user_id),
            "reason": reason.strip(),
            "new_status": "VOIDED",
        },
    )
    await session.commit()
    await session.refresh(res)

    all_apps = (
        await session.execute(
            select(ApprovalRecord)
            .where(ApprovalRecord.tenant_id == tenant_id, ApprovalRecord.resolution_id == res.id)
            .order_by(ApprovalRecord.approval_level.asc())
        )
    ).scalars().all()

    return ExceptionResolutionResponse(
        id=res.id,
        tenant_id=res.tenant_id,
        exception_id=res.exception_id,
        ai_analysis_id=res.ai_analysis_id,
        action_type=res.action_type,
        adjustment_amount=res.adjustment_amount,
        reason=res.reason,
        attachments=res.attachments or [],
        risk_level=res.risk_level,
        required_approval_levels=res.required_approval_levels,
        current_approval_level=res.current_approval_level,
        status=res.status,
        proposer_id=res.proposer_id,
        version=res.version,
        created_at=res.created_at,
        approvals=[ApprovalRecordResponse.model_validate(a) for a in all_apps],
    )


def _compute_execution_receipt_from_rows(
    *,
    tx_rows: list[Any],
    left_ds_id: UUID,
    right_ds_id: UUID,
    original_batch_ids: set[UUID],
    resolution_created_at: datetime,
    amount_field: str,
) -> tuple[bool, Decimal | None, dict[str, Any]]:
    """Deterministically verify whether new ledger transactions arrived and recompute diff (RX01)."""
    new_txs = [
        tx
        for tx in tx_rows
        if tx.batch_id not in original_batch_ids
        or (tx.created_at is not None and resolution_created_at is not None and tx.created_at >= resolution_created_at)
    ]
    if not new_txs:
        return (
            False,
            None,
            {
                "receipt_found": False,
                "reason": "no_new_completed_transactions_for_business_key",
            },
        )

    currencies = {(tx.currency or "CNY").upper()[:3] for tx in tx_rows}
    if len(currencies) > 1:
        return (
            True,
            None,
            {
                "receipt_found": True,
                "currency_mismatch": True,
                "currencies": sorted(currencies),
            },
        )

    left_sum = ZERO_DECIMAL
    right_sum = ZERO_DECIMAL
    for tx in tx_rows:
        raw_amt = tx.net_amount if amount_field == "net_amount" else tx.gross_amount
        amt = quantize_money(Decimal(str(raw_amt)))
        if tx.data_source_id == left_ds_id:
            left_sum = quantize_money(left_sum + amt)
        elif tx.data_source_id == right_ds_id:
            right_sum = quantize_money(right_sum + amt)

    recalculated = quantize_money(left_sum - right_sum)
    return (
        True,
        recalculated,
        {
            "receipt_found": True,
            "new_tx_ids": [str(t.id) for t in new_txs[:20]],
            "new_tx_count": len(new_txs),
            "left_sum": format_money(left_sum),
            "right_sum": format_money(right_sum),
            "recalculated_diff": format_money(recalculated),
        },
    )


def _resolve_exception_source_pair(
    exc: ReconciliationException, job: ReconciliationJob, *, action_type: str = ""
) -> tuple[UUID, UUID, set[UUID], str]:
    snap = job.rule_snapshot or {}
    left_ds_id = UUID(str(snap["left_source_id"]))
    detail = exc.diff_detail or {}
    rel = exc.related_tx_ids or {}
    use_third = (
        (
            detail.get("scope") == "ORDER_ERP"
            or exc.exception_type == "THREE_WAY_MISMATCH"
            or action_type == "TRIGGER_ERP_SYNC"
            or bool(rel.get("third"))
        )
        and bool(snap.get("third_source_id"))
    )
    right_ds_id = UUID(str(snap["third_source_id"])) if use_third else UUID(str(snap["right_source_id"]))
    original_batch_ids = {
        UUID(str(bid))
        for bids in (job.input_batch_ids or {}).values()
        for bid in (bids or [])
    }
    amount_field = str(snap.get("amount_field", "gross_amount"))
    return left_ds_id, right_ds_id, original_batch_ids, amount_field


async def evaluate_execution_receipt_async(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    exc: ReconciliationException,
    job: ReconciliationJob | None,
    resolution_created_at: datetime,
    action_type: str = "",
) -> tuple[bool, Decimal | None, dict[str, Any]]:
    if job is None:
        return False, None, {"receipt_found": False, "reason": "job_not_found"}
    left_ds_id, right_ds_id, original_batch_ids, amount_field = _resolve_exception_source_pair(
        exc, job, action_type=action_type
    )
    key = exc.primary_business_key
    tx_rows = (
        await session.execute(
            select(StandardizedTransaction)
            .join(ImportBatch, ImportBatch.id == StandardizedTransaction.batch_id)
            .where(
                StandardizedTransaction.tenant_id == tenant_id,
                ImportBatch.tenant_id == tenant_id,
                ImportBatch.status == "COMPLETED",
                StandardizedTransaction.duplicate_flag == "NONE",
                StandardizedTransaction.data_source_id.in_((left_ds_id, right_ds_id)),
                or_(
                    StandardizedTransaction.business_key == key,
                    StandardizedTransaction.parent_business_key == key,
                    StandardizedTransaction.external_ref_key == key,
                ),
            )
        )
    ).scalars().all()
    return _compute_execution_receipt_from_rows(
        tx_rows=list(tx_rows),
        left_ds_id=left_ds_id,
        right_ds_id=right_ds_id,
        original_batch_ids=original_batch_ids,
        resolution_created_at=resolution_created_at,
        amount_field=amount_field,
    )


def evaluate_execution_receipt_sync(
    session: Session,
    *,
    tenant_id: UUID,
    exc: ReconciliationException,
    job: ReconciliationJob | None,
    resolution_created_at: datetime,
    action_type: str = "",
) -> tuple[bool, Decimal | None, dict[str, Any]]:
    if job is None:
        return False, None, {"receipt_found": False, "reason": "job_not_found"}
    left_ds_id, right_ds_id, original_batch_ids, amount_field = _resolve_exception_source_pair(
        exc, job, action_type=action_type
    )
    key = exc.primary_business_key
    tx_rows = (
        session.execute(
            select(StandardizedTransaction)
            .join(ImportBatch, ImportBatch.id == StandardizedTransaction.batch_id)
            .where(
                StandardizedTransaction.tenant_id == tenant_id,
                ImportBatch.tenant_id == tenant_id,
                ImportBatch.status == "COMPLETED",
                StandardizedTransaction.duplicate_flag == "NONE",
                StandardizedTransaction.data_source_id.in_((left_ds_id, right_ds_id)),
                or_(
                    StandardizedTransaction.business_key == key,
                    StandardizedTransaction.parent_business_key == key,
                    StandardizedTransaction.external_ref_key == key,
                ),
            )
        )
        .scalars()
        .all()
    )
    return _compute_execution_receipt_from_rows(
        tx_rows=list(tx_rows),
        left_ds_id=left_ds_id,
        right_ds_id=right_ds_id,
        original_batch_ids=original_batch_ids,
        resolution_created_at=resolution_created_at,
        amount_field=amount_field,
    )


async def _refresh_job_metrics_after_reverify(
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
    unresolved_cnt = len(open_excs)
    net_diff = quantize_money(sum((Decimal(str(e.diff_amount)) for e in open_excs), ZERO_DECIMAL))

    job = await session.scalar(
        select(ReconciliationJob).where(
            ReconciliationJob.tenant_id == tenant_id, ReconciliationJob.id == job_id
        )
    )
    if job:
        job.unresolved_exception_count = unresolved_cnt
        job.net_diff_amount = net_diff
        if unresolved_cnt == 0:
            job.status = "CLOSED"


async def reverify_exception(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    exception_id: UUID,
) -> ReverificationRunResponse:
    exc = await session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id == exception_id,
        )
    )
    if not exc:
        raise NotFoundError("Exception not found")

    res = await session.scalar(
        select(ExceptionResolution)
        .where(
            ExceptionResolution.tenant_id == tenant_id,
            ExceptionResolution.exception_id == exception_id,
            ExceptionResolution.status.in_(("APPROVED", "EXECUTED", "VERIFIED")),
        )
        .order_by(ExceptionResolution.created_at.desc())
    )
    if not res:
        raise ConflictError("No APPROVED resolution found for this exception")

    apps = (
        await session.execute(
            select(ApprovalRecord).where(
                ApprovalRecord.tenant_id == tenant_id,
                ApprovalRecord.resolution_id == res.id,
                ApprovalRecord.decision == "APPROVED",
            )
        )
    ).scalars().all()

    exec_verified = False
    recalc_diff: Decimal | None = None
    exec_evidence: dict[str, Any] | None = None
    job: ReconciliationJob | None = None
    if res.action_type in EXECUTION_REQUIRED_ACTIONS:
        job = await session.scalar(
            select(ReconciliationJob).where(
                ReconciliationJob.tenant_id == tenant_id,
                ReconciliationJob.id == exc.job_id,
            )
        )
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
        adjustment_amount=Decimal(str(res.adjustment_amount)),
        resolution_status=res.status,
        required_approval_levels=res.required_approval_levels,
        proposer_id=res.proposer_id,
        approved_approver_ids=[a.approver_id for a in apps],
        execution_receipt_verified=exec_verified,
        recalculated_diff_amount=recalc_diff,
        execution_evidence=exec_evidence,
    )

    run = ReverificationRun(
        tenant_id=tenant_id,
        job_id=exc.job_id,
        exception_id=exc.id,
        resolution_id=res.id,
        before_diff_amount=outcome.before_diff_amount,
        after_diff_amount=outcome.after_diff_amount,
        verify_result="PASSED" if outcome.passed else "FAILED",
        verify_detail=outcome.detail,
        triggered_by=user_id,
    )
    session.add(run)

    if outcome.passed:
        exc.status = "CLOSED_VERIFIED"
        exc.version += 1
        res.status = "VERIFIED"
        res.version += 1
        await session.flush()
        if res.action_type == "MARK_CROSS_PERIOD":
            from app.services.carryover_service import open_carryover_for_verified_exception_async

            if job is None:
                job = await session.scalar(
                    select(ReconciliationJob).where(
                        ReconciliationJob.tenant_id == tenant_id,
                        ReconciliationJob.id == exc.job_id,
                    )
                )
            if job is not None:
                await open_carryover_for_verified_exception_async(
                    session,
                    tenant_id=tenant_id,
                    exc=exc,
                    job=job,
                    resolution_id=res.id,
                )
        await _refresh_job_metrics_after_reverify(session, tenant_id=tenant_id, job_id=exc.job_id)
    elif res.action_type in EXECUTION_REQUIRED_ACTIONS:
        # RX01: Awaiting execution receipt / supplemental ledger; keep PENDING_REVERIFY & APPROVED
        pass
    else:
        # RX05: Recover from partial adjustment or failed reverify without 409 permanent lock
        checks = outcome.detail.get("checks") or {}
        is_partial_monetary = (
            res.action_type in ("MANUAL_ADJUSTMENT", "WRITE_OFF_FEE")
            and checks.get("resolution_approved") is True
            and checks.get("sufficient_approvals") is True
            and checks.get("sod_enforced") is True
            and outcome.after_diff_amount != ZERO_DECIMAL
            and abs(outcome.after_diff_amount) < abs(outcome.before_diff_amount)
        )
        if is_partial_monetary:
            exc.diff_amount = outcome.after_diff_amount
            exc.diff_detail = {
                **(exc.diff_detail or {}),
                "last_partial_adjustment": format_money(res.adjustment_amount),
                "remaining_diff_amount": format_money(outcome.after_diff_amount),
            }
            exc.status = "OPEN"
            exc.version += 1
            res.status = "PARTIALLY_APPLIED"
            res.version += 1
            await session.flush()
            await _refresh_job_metrics_after_reverify(session, tenant_id=tenant_id, job_id=exc.job_id)
        else:
            res.status = "VERIFY_FAILED"
            res.version += 1
            exc.status = "OPEN"
            exc.version += 1

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="EXCEPTION_REVERIFIED",
        resource_type="reconciliation_exception",
        resource_id=exc.id,
        after_state={
            "verify_result": run.verify_result,
            "before_diff": format_money(run.before_diff_amount),
            "after_diff": format_money(run.after_diff_amount),
        },
    )
    await session.commit()
    return ReverificationRunResponse.model_validate(run)


async def reverify_job(
    session: AsyncSession, *, tenant_id: UUID, user_id: UUID, job_id: UUID
) -> list[ReverificationRunResponse]:
    excs = (
        await session.execute(
            select(ReconciliationException.id).where(
                ReconciliationException.tenant_id == tenant_id,
                ReconciliationException.job_id == job_id,
                ReconciliationException.status == "PENDING_REVERIFY",
            )
        )
    ).scalars().all()
    results: list[ReverificationRunResponse] = []
    for eid in excs:
        results.append(await reverify_exception(session, tenant_id=tenant_id, user_id=user_id, exception_id=eid))
    return results
