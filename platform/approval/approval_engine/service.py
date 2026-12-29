"""Service layer for EAOP Group Multi-Level Approval Center (`platform/approval`).

Enforces:
- Exact Decimal(18, 6) + multi-currency amount-tiered routing (no cross-currency mixing).
- Multi-level SERIAL & COUNTERSIGN (会签) stage advancement with distinct reviewer checks.
- Mandatory dual-person SoD (`reviewed_by != requested_by` -> 403 Forbidden).
- SHA-256 canonical business snapshot tamper-proof verification (-> 409 Conflict on mismatch).
- Anti-privilege-escalation delegation / transfer.
- Short-transaction DB commit BEFORE outbound SSRF-protected HMAC-SHA256 webhook dispatch.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import hashlib
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError, WFErrorCode
from app.core.iam_auth import WFIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.telemetry.metrics import APPR_DECISIONS_TOTAL, APPR_REQUESTS_CREATED, APPR_SECURITY_BLOCKS

from approval_engine.models import ApprDecision, ApprRequest, ApprTask, ApprTemplate
from approval_engine.routing import quantize_amount, resolve_approval_route
from approval_engine.schemas import (
    ApprDecisionRequest,
    ApprDelegateRequest,
    ApprRequestCreateRequest,
    ApprTemplateCreateRequest,
)
from approval_engine.snapshot import compute_snapshot_sha256, verify_snapshot_sha256
from approval_engine.webhook import dispatch_approval_webhook, validate_webhook_url

_webhook_transport_for_tests: httpx.AsyncBaseTransport | None = None


def set_webhook_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _webhook_transport_for_tests
    _webhook_transport_for_tests = transport


def _serialize_template(tpl: ApprTemplate) -> dict[str, Any]:
    return {
        "id": tpl.id,
        "tenant_id": tpl.tenant_id,
        "template_code": tpl.template_code,
        "name": tpl.name,
        "description": tpl.description,
        "source_app": tpl.source_app,
        "require_sod": tpl.require_sod,
        "require_snapshot_hash": tpl.require_snapshot_hash,
        "allow_delegation": tpl.allow_delegation,
        "timeout_seconds": tpl.timeout_seconds,
        "callback_url": tpl.callback_url,
        "currency_tiers": tpl.currency_tiers_json,
        "default_stages": tpl.default_stages_json,
        "enabled": tpl.enabled,
        "created_by": tpl.created_by,
        "created_at": tpl.created_at,
        "updated_at": tpl.updated_at,
    }


def _serialize_task(t: ApprTask) -> dict[str, Any]:
    return {
        "id": t.id,
        "request_id": t.request_id,
        "stage_order": t.stage_order,
        "stage_name": t.stage_name,
        "stage_mode": t.stage_mode,
        "required_approvals": t.required_approvals,
        "approved_count": t.approved_count,
        "approver_roles": list(t.approver_roles_json or []),
        "assignee_user_id": t.assignee_user_id,
        "delegated_from_user_id": t.delegated_from_user_id,
        "delegation_reason": t.delegation_reason,
        "status": t.status,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
        "completed_at": t.completed_at,
    }


def _serialize_decision(d: ApprDecision) -> dict[str, Any]:
    return {
        "id": d.id,
        "request_id": d.request_id,
        "task_id": d.task_id,
        "stage_order": d.stage_order,
        "action": d.action,
        "requested_by": d.requested_by,
        "reviewed_by": d.reviewed_by,
        "reviewed_by_roles": list(d.reviewed_by_roles_json or []),
        "snapshot_sha256_verified": d.snapshot_sha256_verified,
        "comment": d.comment,
        "delegate_to_user_id": d.delegate_to_user_id,
        "trace_id": d.trace_id,
        "created_at": d.created_at,
    }


def _serialize_request(
    req: ApprRequest,
    *,
    tasks: list[ApprTask] | None = None,
    decisions: list[ApprDecision] | None = None,
    idempotent_replay: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": req.id,
        "tenant_id": req.tenant_id,
        "template_id": req.template_id,
        "template_code": req.template_code,
        "source_app": req.source_app,
        "business_key": req.business_key,
        "idempotency_key": req.idempotency_key,
        "workflow_instance_id": req.workflow_instance_id,
        "title": req.title,
        "amount": format(req.amount, "f") if req.amount is not None else None,
        "currency": req.currency,
        "matched_tier_code": req.matched_tier_code,
        "snapshot_payload": req.snapshot_payload_json,
        "snapshot_sha256": req.snapshot_sha256,
        "status": req.status,
        "current_stage_order": req.current_stage_order,
        "total_stages": req.total_stages,
        "requested_by": req.requested_by,
        "requested_by_email": req.requested_by_email,
        "callback_url": req.callback_url,
        "callback_status": req.callback_status,
        "trace_id": req.trace_id,
        "expires_at": req.expires_at,
        "created_at": req.created_at,
        "updated_at": req.updated_at,
        "completed_at": req.completed_at,
        "idempotent_replay": idempotent_replay,
    }
    if tasks is not None:
        out["tasks"] = [_serialize_task(t) for t in tasks]
    if decisions is not None:
        out["decisions"] = [_serialize_decision(d) for d in decisions]
    return out


async def create_template(
    session: AsyncSession,
    identity: WFIdentity,
    req: ApprTemplateCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    clean_cb: str | None = None
    if req.callback_url:
        clean_cb = validate_webhook_url(req.callback_url)

    currency_tiers_raw: dict[str, list[dict[str, Any]]] = {}
    for curr, tiers in req.currency_tiers.items():
        curr_u = curr.strip().upper()
        currency_tiers_raw[curr_u] = [t.model_dump() for t in tiers]
    default_stages_raw = [s.model_dump() for s in req.default_stages]

    if not currency_tiers_raw and not default_stages_raw:
        raise ValidationError("Approval template must configure currency_tiers or default_stages")

    # Validate stage definitions eagerly
    for curr_u, tiers in currency_tiers_raw.items():
        for tier in tiers:
            min_d = quantize_amount(tier.get("min_amount", "0"))
            max_d = quantize_amount(tier["max_amount"]) if tier.get("max_amount") is not None else None
            if min_d is not None and max_d is not None and max_d <= min_d:
                raise ValidationError(f"Invalid tier range for {curr_u}: max_amount must exceed min_amount")

    existing = (
        await session.execute(
            select(ApprTemplate).where(
                ApprTemplate.tenant_id == identity.tenant_id,
                ApprTemplate.template_code == req.template_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Approval template '{req.template_code}' already exists in this tenant")

    now = utcnow()
    tpl = ApprTemplate(
        tenant_id=identity.tenant_id,
        template_code=req.template_code,
        name=req.name,
        description=req.description,
        source_app=req.source_app,
        require_sod=req.require_sod,
        require_snapshot_hash=req.require_snapshot_hash,
        allow_delegation=req.allow_delegation,
        timeout_seconds=req.timeout_seconds,
        callback_url=clean_cb,
        currency_tiers_json=currency_tiers_raw,
        default_stages_json=default_stages_raw,
        enabled=req.enabled,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(tpl)
    await session.commit()
    await session.refresh(tpl)
    return _serialize_template(tpl)


async def list_templates(
    session: AsyncSession,
    identity: WFIdentity,
    *,
    source_app: str | None = None,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(ApprTemplate).order_by(ApprTemplate.template_code)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(ApprTemplate.tenant_id == identity.tenant_id)
    if source_app:
        stmt = stmt.where(ApprTemplate.source_app == source_app)
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_template(r) for r in rows]


async def create_approval_request_internal(
    *,
    session: AsyncSession,
    identity: WFIdentity,
    template_code: str,
    business_key: str,
    idempotency_key: str,
    title: str,
    amount: Decimal | str | None,
    currency: str,
    snapshot_payload: dict[str, Any],
    expected_snapshot_sha256: str | None = None,
    workflow_instance_id: UUID | None = None,
    callback_url: str | None = None,
    auto_commit: bool = True,
) -> ApprRequest:
    tpl = (
        await session.execute(
            select(ApprTemplate).where(
                ApprTemplate.tenant_id == identity.tenant_id,
                ApprTemplate.template_code == template_code,
                ApprTemplate.enabled.is_(True),
            )
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise NotFoundError(f"Enabled approval template '{template_code}' not found")

    q_amount = quantize_amount(amount)
    curr = (currency or "CNY").strip().upper()

    # SSRF validation on callback URL if overridden
    effective_cb = tpl.callback_url
    if callback_url:
        effective_cb = validate_webhook_url(callback_url)

    # Resolve multi-currency amount-tiered routing
    route = resolve_approval_route(
        currency_tiers=tpl.currency_tiers_json or {},
        default_stages=tpl.default_stages_json or [],
        amount=q_amount,
        currency=curr,
    )

    # Compute canonical SHA-256 business snapshot digest
    computed_sha = compute_snapshot_sha256(snapshot_payload)
    if expected_snapshot_sha256:
        if computed_sha != expected_snapshot_sha256.strip().lower():
            APPR_SECURITY_BLOCKS.labels(reason="snapshot_tamper").inc()
            raise ConflictError(
                "Expected snapshot_sha256 does not match computed SHA-256 of snapshot_payload",
                code=WFErrorCode.SNAPSHOT_TAMPERED,
            )

    now = utcnow()
    appr_req = ApprRequest(
        tenant_id=identity.tenant_id,
        template_id=tpl.id,
        template_code=tpl.template_code,
        source_app=tpl.source_app,
        business_key=business_key,
        idempotency_key=idempotency_key,
        workflow_instance_id=workflow_instance_id,
        title=title,
        amount=q_amount,
        currency=curr,
        matched_tier_code=route.matched_tier_code,
        snapshot_payload_json=snapshot_payload,
        snapshot_sha256=computed_sha,
        status="PENDING",
        current_stage_order=1,
        total_stages=len(route.stages),
        requested_by=identity.user_id,
        requested_by_email=identity.email,
        callback_url=effective_cb,
        callback_status="NONE",
        trace_id=identity.trace_id,
        expires_at=now + timedelta(seconds=tpl.timeout_seconds),
        created_at=now,
        updated_at=now,
    )
    session.add(appr_req)
    await session.flush()

    for stage in route.stages:
        task = ApprTask(
            tenant_id=identity.tenant_id,
            request_id=appr_req.id,
            stage_order=stage.stage_order,
            stage_name=stage.stage_name,
            stage_mode=stage.stage_mode,
            required_approvals=stage.required_approvals,
            approved_count=0,
            approver_roles_json=list(stage.approver_roles),
            status="PENDING" if stage.stage_order == 1 else "WAITING",
            created_at=now,
            updated_at=now,
        )
        session.add(task)

    APPR_REQUESTS_CREATED.labels(source_app=tpl.source_app, currency=curr).inc()
    if auto_commit:
        await session.commit()
        await session.refresh(appr_req)
    return appr_req


async def create_approval_request(
    session: AsyncSession,
    identity: WFIdentity,
    req: ApprRequestCreateRequest,
    *,
    idempotency_key_header: str | None = None,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    if idempotency_key_header and idempotency_key_header.strip():
        idemp_key = idempotency_key_header.strip()[:128]
    else:
        raw = f"appr:{identity.tenant_id}:{req.template_code}:{req.business_key}"
        idemp_key = f"auto:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:48]}"

    existing = (
        await session.execute(
            select(ApprRequest).where(
                ApprRequest.tenant_id == identity.tenant_id,
                ApprRequest.idempotency_key == idemp_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        tasks = (
            await session.execute(
                select(ApprTask).where(ApprTask.request_id == existing.id).order_by(ApprTask.stage_order)
            )
        ).scalars().all()
        return _serialize_request(existing, tasks=list(tasks), idempotent_replay=True)

    appr_req = await create_approval_request_internal(
        session=session,
        identity=identity,
        template_code=req.template_code,
        business_key=req.business_key,
        idempotency_key=idemp_key,
        title=req.title,
        amount=req.amount,
        currency=req.currency,
        snapshot_payload=req.snapshot_payload,
        expected_snapshot_sha256=req.expected_snapshot_sha256,
        workflow_instance_id=req.workflow_instance_id,
        callback_url=req.callback_url,
        auto_commit=True,
    )
    tasks = (
        await session.execute(
            select(ApprTask).where(ApprTask.request_id == appr_req.id).order_by(ApprTask.stage_order)
        )
    ).scalars().all()
    return _serialize_request(appr_req, tasks=list(tasks), idempotent_replay=False)


def _assert_reviewer_eligible_for_task(identity: WFIdentity, task: ApprTask) -> None:
    if task.assignee_user_id is not None:
        if task.assignee_user_id == identity.user_id:
            return
        raise ForbiddenError("Approval task is explicitly assigned/delegated to another approver")
    allowed_roles = set(task.approver_roles_json or [])
    if not (set(identity.roles) & allowed_roles):
        raise ForbiddenError(
            f"Reviewer lacks required stage role; expected one of {sorted(allowed_roles)}"
        )


async def decide_approval_request(
    session: AsyncSession,
    identity: WFIdentity,
    request_id: UUID,
    req: ApprDecisionRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    appr_req = (
        await session.execute(
            select(ApprRequest).where(ApprRequest.id == request_id, ApprRequest.tenant_id == identity.tenant_id)
        )
    ).scalar_one_or_none()
    if appr_req is None:
        raise NotFoundError(f"Approval request '{request_id}' not found")
    if appr_req.status != "PENDING":
        raise ConflictError(
            f"Approval request is already finalized with status '{appr_req.status}'",
            code=WFErrorCode.INVALID_STATE_TRANSITION,
        )

    tpl = (await session.execute(select(ApprTemplate).where(ApprTemplate.id == appr_req.template_id))).scalar_one()

    # 1. Mandatory Dual-Person SoD check: reviewed_by != requested_by
    if tpl.require_sod and identity.user_id == appr_req.requested_by:
        APPR_SECURITY_BLOCKS.labels(reason="sod").inc()
        raise ForbiddenError(
            "Separation of Duties (SoD) violation: requester cannot approve or reject their own request",
            code=WFErrorCode.SOD_VIOLATION,
        )

    # 2. SHA-256 Business Snapshot Tamper-Proof verification
    if tpl.require_snapshot_hash and not req.snapshot_sha256:
        raise ValidationError("This approval template requires explicit 'snapshot_sha256' confirmation")
    snap_ok, snap_reason = verify_snapshot_sha256(
        appr_req.snapshot_payload_json or {},
        appr_req.snapshot_sha256,
        supplied_sha256=req.snapshot_sha256,
    )
    if not snap_ok:
        APPR_SECURITY_BLOCKS.labels(reason="snapshot_tamper").inc()
        raise ConflictError(snap_reason, code=WFErrorCode.SNAPSHOT_TAMPERED)

    # 3. Locate current PENDING stage task and verify role/assignee eligibility
    task = (
        await session.execute(
            select(ApprTask).where(
                ApprTask.request_id == appr_req.id,
                ApprTask.stage_order == appr_req.current_stage_order,
                ApprTask.status == "PENDING",
            )
        )
    ).scalar_one_or_none()
    if task is None:
        raise ConflictError("No active PENDING stage task found for this approval request")

    _assert_reviewer_eligible_for_task(identity, task)

    # 4. In COUNTERSIGN mode, prevent duplicate approval by the same reviewer in the same stage
    if req.action == "APPROVE" and task.stage_mode == "COUNTERSIGN":
        prior_same = (
            await session.execute(
                select(ApprDecision).where(
                    ApprDecision.task_id == task.id,
                    ApprDecision.action == "APPROVE",
                    ApprDecision.reviewed_by == identity.user_id,
                )
            )
        ).scalar_one_or_none()
        if prior_same is not None:
            raise ConflictError("Reviewer has already countersigned this stage; distinct reviewers required")

    now = utcnow()
    decision = ApprDecision(
        tenant_id=appr_req.tenant_id,
        request_id=appr_req.id,
        task_id=task.id,
        stage_order=task.stage_order,
        action=req.action,
        requested_by=appr_req.requested_by,
        reviewed_by=identity.user_id,
        reviewed_by_roles_json=list(identity.roles),
        snapshot_sha256_verified=appr_req.snapshot_sha256,
        comment=req.comment,
        trace_id=identity.trace_id,
        created_at=now,
    )
    session.add(decision)
    APPR_DECISIONS_TOTAL.labels(action=req.action).inc()

    finalized = False
    if req.action == "REJECT":
        task.status = "REJECTED"
        task.completed_at = now
        task.updated_at = now
        appr_req.status = "REJECTED"
        appr_req.completed_at = now
        appr_req.updated_at = now
        # Cancel any remaining WAITING stages
        later_tasks = (
            await session.execute(
                select(ApprTask).where(
                    ApprTask.request_id == appr_req.id,
                    ApprTask.stage_order > task.stage_order,
                )
            )
        ).scalars().all()
        for lt in later_tasks:
            lt.status = "CANCELLED"
            lt.updated_at = now
        finalized = True
    else:
        task.approved_count += 1
        task.updated_at = now
        if task.approved_count >= task.required_approvals:
            task.status = "APPROVED"
            task.completed_at = now
            # Activate next stage or finalize request
            next_task = (
                await session.execute(
                    select(ApprTask).where(
                        ApprTask.request_id == appr_req.id,
                        ApprTask.stage_order == task.stage_order + 1,
                    )
                )
            ).scalar_one_or_none()
            if next_task is not None:
                next_task.status = "PENDING"
                next_task.updated_at = now
                appr_req.current_stage_order = next_task.stage_order
                appr_req.updated_at = now
            else:
                appr_req.status = "APPROVED"
                appr_req.completed_at = now
                appr_req.updated_at = now
                finalized = True

    # Short-TX Rule: Commit DB state BEFORE any outbound webhook HTTP call!
    await session.commit()

    # Notify linked workflow instance if finalized
    if finalized and appr_req.workflow_instance_id is not None:
        from app.services.workflow_service import resolve_workflow_approval

        await resolve_workflow_approval(
            session,
            identity,
            appr_req.workflow_instance_id,
            approved=(appr_req.status == "APPROVED"),
            approval_request_id=appr_req.id,
            comment=req.comment,
        )

    # Dispatch outbound SSRF-protected HMAC webhook strictly AFTER DB commit
    if finalized and appr_req.callback_url:
        cb_payload = {
            "event": "approval.completed",
            "approval_request_id": str(appr_req.id),
            "tenant_id": str(appr_req.tenant_id),
            "template_code": appr_req.template_code,
            "source_app": appr_req.source_app,
            "business_key": appr_req.business_key,
            "status": appr_req.status,
            "amount": format(appr_req.amount, "f") if appr_req.amount is not None else None,
            "currency": appr_req.currency,
            "snapshot_sha256": appr_req.snapshot_sha256,
            "reviewed_by": str(identity.user_id),
            "trace_id": identity.trace_id,
        }
        cb_status, _ = await dispatch_approval_webhook(
            callback_url=appr_req.callback_url,
            payload=cb_payload,
            trace_id=identity.trace_id,
            http_transport=_webhook_transport_for_tests,
        )
        # Update callback_status in a separate short transaction
        await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
        appr_req.callback_status = cb_status
        appr_req.updated_at = utcnow()
        await session.commit()

    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    await session.refresh(appr_req)
    tasks = (
        await session.execute(
            select(ApprTask).where(ApprTask.request_id == appr_req.id).order_by(ApprTask.stage_order)
        )
    ).scalars().all()
    decisions = (
        await session.execute(
            select(ApprDecision).where(ApprDecision.request_id == appr_req.id).order_by(ApprDecision.created_at)
        )
    ).scalars().all()
    return _serialize_request(appr_req, tasks=list(tasks), decisions=list(decisions))


async def delegate_approval_task(
    session: AsyncSession,
    identity: WFIdentity,
    request_id: UUID,
    req: ApprDelegateRequest,
) -> dict[str, Any]:
    """Delegate/transfer an active approval task with strict anti-privilege-escalation checks."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    appr_req = (
        await session.execute(
            select(ApprRequest).where(ApprRequest.id == request_id, ApprRequest.tenant_id == identity.tenant_id)
        )
    ).scalar_one_or_none()
    if appr_req is None:
        raise NotFoundError(f"Approval request '{request_id}' not found")
    if appr_req.status != "PENDING":
        raise ConflictError(f"Cannot delegate finalized approval request '{appr_req.status}'")

    tpl = (await session.execute(select(ApprTemplate).where(ApprTemplate.id == appr_req.template_id))).scalar_one()
    if not tpl.allow_delegation:
        raise ForbiddenError("Delegation is disabled by this approval template")

    # Anti-SoD bypass via delegation: cannot delegate back to requester
    if tpl.require_sod and req.delegate_to_user_id == appr_req.requested_by:
        APPR_SECURITY_BLOCKS.labels(reason="sod").inc()
        raise ForbiddenError(
            "Cannot delegate approval task to the original requester (SoD violation)",
            code=WFErrorCode.SOD_VIOLATION,
        )

    if req.delegate_to_user_id == identity.user_id:
        raise ValidationError("Cannot delegate an approval task to yourself")

    task = (
        await session.execute(
            select(ApprTask).where(
                ApprTask.request_id == appr_req.id,
                ApprTask.stage_order == appr_req.current_stage_order,
                ApprTask.status == "PENDING",
            )
        )
    ).scalar_one_or_none()
    if task is None:
        raise ConflictError("No active PENDING stage task to delegate")

    # Delegator must be eligible for this stage
    _assert_reviewer_eligible_for_task(identity, task)

    # Anti-privilege-escalation: target MUST hold an allowed role for this stage
    # AND delegator cannot transfer authority outside delegator's own eligible role intersection
    stage_roles = set(task.approver_roles_json or [])
    target_roles = set(req.delegate_to_roles)
    delegator_stage_roles = set(identity.roles) & stage_roles
    if not (target_roles & stage_roles):
        APPR_SECURITY_BLOCKS.labels(reason="delegation_escalation").inc()
        raise ForbiddenError(
            "Delegation rejected (privilege escalation): target user lacks any authorized role for this stage",
            code=WFErrorCode.DELEGATION_PRIVILEGE_ESCALATION,
        )
    if delegator_stage_roles and not (target_roles & delegator_stage_roles):
        APPR_SECURITY_BLOCKS.labels(reason="delegation_escalation").inc()
        raise ForbiddenError(
            "Delegation rejected (privilege escalation): target role exceeds delegator's stage authority",
            code=WFErrorCode.DELEGATION_PRIVILEGE_ESCALATION,
        )

    now = utcnow()
    task.assignee_user_id = req.delegate_to_user_id
    task.delegated_from_user_id = identity.user_id
    task.delegation_reason = req.reason
    task.updated_at = now

    decision = ApprDecision(
        tenant_id=appr_req.tenant_id,
        request_id=appr_req.id,
        task_id=task.id,
        stage_order=task.stage_order,
        action="DELEGATE",
        requested_by=appr_req.requested_by,
        reviewed_by=identity.user_id,
        reviewed_by_roles_json=list(identity.roles),
        snapshot_sha256_verified=appr_req.snapshot_sha256,
        comment=req.reason,
        delegate_to_user_id=req.delegate_to_user_id,
        trace_id=identity.trace_id,
        created_at=now,
    )
    session.add(decision)
    APPR_DECISIONS_TOTAL.labels(action="DELEGATE").inc()

    await session.commit()
    await session.refresh(appr_req)
    tasks = (
        await session.execute(
            select(ApprTask).where(ApprTask.request_id == appr_req.id).order_by(ApprTask.stage_order)
        )
    ).scalars().all()
    decisions = (
        await session.execute(
            select(ApprDecision).where(ApprDecision.request_id == appr_req.id).order_by(ApprDecision.created_at)
        )
    ).scalars().all()
    return _serialize_request(appr_req, tasks=list(tasks), decisions=list(decisions))


async def list_approval_requests(
    session: AsyncSession,
    identity: WFIdentity,
    *,
    status: str | None = None,
    source_app: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(ApprRequest).order_by(desc(ApprRequest.created_at)).limit(min(max(limit, 1), 200))
    if not identity.is_hq_supervisory:
        stmt = stmt.where(ApprRequest.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(ApprRequest.status == status)
    if source_app:
        stmt = stmt.where(ApprRequest.source_app == source_app)
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_request(r) for r in rows]


async def get_approval_request_detail(
    session: AsyncSession,
    identity: WFIdentity,
    request_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(ApprRequest).where(ApprRequest.id == request_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(ApprRequest.tenant_id == identity.tenant_id)
    appr_req = (await session.execute(stmt)).scalar_one_or_none()
    if appr_req is None:
        raise NotFoundError(f"Approval request '{request_id}' not found")
    tasks = (
        await session.execute(
            select(ApprTask).where(ApprTask.request_id == appr_req.id).order_by(ApprTask.stage_order)
        )
    ).scalars().all()
    decisions = (
        await session.execute(
            select(ApprDecision).where(ApprDecision.request_id == appr_req.id).order_by(ApprDecision.created_at)
        )
    ).scalars().all()
    return _serialize_request(appr_req, tasks=list(tasks), decisions=list(decisions))
