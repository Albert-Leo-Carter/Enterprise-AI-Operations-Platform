"""Service layer for EAOP Group Common Workflow Engine."""

from __future__ import annotations

from datetime import timedelta, timezone
from decimal import Decimal
import hashlib
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages
from app.core.errors import ConflictError, NotFoundError, ValidationError, WFErrorCode
from app.core.iam_auth import WFIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.models.workflow import WFCheckpoint, WFDefinition, WFInstance, WFStateEvent
from app.runtime.coordinator import get_wf_coordinator
from app.runtime.state_machine import (
    TERMINAL_STATUSES,
    WFStatus,
    assert_valid_transition,
    evaluate_edge_condition,
    validate_workflow_graph,
)
from app.schemas.workflow import (
    WFDefinitionCreateRequest,
    WFInstanceStartRequest,
)
from app.telemetry.metrics import WF_CHECKPOINTS_SAVED, WF_INSTANCES_STARTED

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict  # noqa: E402


def _deterministic_idempotency_key(
    tenant_id: UUID,
    workflow_code: str,
    version: int,
    business_key: str,
    header_key: str | None,
) -> str:
    if header_key and header_key.strip():
        return header_key.strip()[:128]
    raw = f"wf:{tenant_id}:{workflow_code}:v{version}:{business_key}"
    return f"auto:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:48]}"


def _serialize_definition(defn: WFDefinition) -> dict[str, Any]:
    return {
        "id": defn.id,
        "tenant_id": defn.tenant_id,
        "workflow_code": defn.workflow_code,
        "version": defn.version,
        "name": defn.name,
        "description": defn.description,
        "engine_mode": defn.engine_mode,
        "source_app": defn.source_app,
        "status": defn.status,
        "nodes": defn.nodes_json,
        "edges": defn.edges_json,
        "default_timeout_seconds": defn.default_timeout_seconds,
        "max_concurrency": defn.max_concurrency,
        "created_by": defn.created_by,
        "created_at": defn.created_at,
        "updated_at": defn.updated_at,
    }


def _serialize_instance(inst: WFInstance, *, idempotent_replay: bool = False) -> dict[str, Any]:
    return {
        "id": inst.id,
        "tenant_id": inst.tenant_id,
        "definition_id": inst.definition_id,
        "workflow_code": inst.workflow_code,
        "workflow_version": inst.workflow_version,
        "idempotency_key": inst.idempotency_key,
        "source_app": inst.source_app,
        "business_key": inst.business_key,
        "status": inst.status,
        "current_node_id": inst.current_node_id,
        "completed_nodes": list(inst.completed_nodes_json or []),
        "context": inst.context_json or {},
        "output": inst.output_json,
        "waiting_approval_id": inst.waiting_approval_id,
        "fencing_token": inst.fencing_token,
        "trace_id": inst.trace_id,
        "started_by": inst.started_by,
        "error_code": inst.error_code,
        "error_message": inst.error_message,
        "timeout_at": inst.timeout_at,
        "created_at": inst.created_at,
        "updated_at": inst.updated_at,
        "completed_at": inst.completed_at,
        "idempotent_replay": idempotent_replay,
    }


async def _record_event(
    session: AsyncSession,
    inst: WFInstance,
    *,
    from_status: str | None,
    to_status: str,
    event_type: str,
    actor_id: UUID | None,
    trace_id: str,
    node_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> WFStateEvent:
    ev = WFStateEvent(
        tenant_id=inst.tenant_id,
        instance_id=inst.id,
        from_status=from_status,
        to_status=to_status,
        node_id=node_id or inst.current_node_id,
        event_type=event_type,
        fencing_token=inst.fencing_token,
        actor_id=actor_id,
        trace_id=trace_id,
        payload_redacted=mask_pii_dict(payload or {}),
    )
    session.add(ev)
    return ev


async def _save_checkpoint(
    session: AsyncSession,
    inst: WFInstance,
    *,
    node_id: str,
    fencing_token: int,
) -> WFCheckpoint:
    max_step = (
        await session.execute(
            select(func.coalesce(func.max(WFCheckpoint.step_index), 0)).where(WFCheckpoint.instance_id == inst.id)
        )
    ).scalar_one()
    chk = WFCheckpoint(
        tenant_id=inst.tenant_id,
        instance_id=inst.id,
        step_index=int(max_step) + 1,
        node_id=node_id,
        status_at_checkpoint=inst.status,
        fencing_token=fencing_token,
        state_snapshot_json=mask_pii_dict(
            {
                "current_node_id": inst.current_node_id,
                "completed_nodes": list(inst.completed_nodes_json or []),
                "context": inst.context_json or {},
                "output": inst.output_json,
                "waiting_approval_id": str(inst.waiting_approval_id) if inst.waiting_approval_id else None,
            }
        ),
    )
    session.add(chk)
    WF_CHECKPOINTS_SAVED.labels(workflow_code=inst.workflow_code).inc()
    return chk


async def create_definition(
    session: AsyncSession,
    identity: WFIdentity,
    req: WFDefinitionCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    nodes_raw = [n.model_dump() for n in req.nodes]
    edges_raw = [e.model_dump() for e in req.edges]
    validate_workflow_graph(req.engine_mode, nodes_raw, edges_raw)

    latest_ver = (
        await session.execute(
            select(func.coalesce(func.max(WFDefinition.version), 0)).where(
                WFDefinition.tenant_id == identity.tenant_id,
                WFDefinition.workflow_code == req.workflow_code,
            )
        )
    ).scalar_one()

    now = utcnow()
    defn = WFDefinition(
        tenant_id=identity.tenant_id,
        workflow_code=req.workflow_code,
        version=int(latest_ver) + 1,
        name=req.name,
        description=req.description,
        engine_mode=req.engine_mode,
        source_app=req.source_app,
        status=req.status,
        nodes_json=nodes_raw,
        edges_json=edges_raw,
        default_timeout_seconds=req.default_timeout_seconds,
        max_concurrency=req.max_concurrency,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(defn)
    await session.commit()
    await session.refresh(defn)
    return _serialize_definition(defn)


async def list_definitions(
    session: AsyncSession,
    identity: WFIdentity,
    *,
    workflow_code: str | None = None,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(WFDefinition).order_by(WFDefinition.workflow_code, desc(WFDefinition.version))
    if not identity.is_hq_supervisory:
        stmt = stmt.where(WFDefinition.tenant_id == identity.tenant_id)
    if workflow_code:
        stmt = stmt.where(WFDefinition.workflow_code == workflow_code)
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_definition(r) for r in rows]


async def get_definition(
    session: AsyncSession,
    identity: WFIdentity,
    definition_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(WFDefinition).where(WFDefinition.id == definition_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(WFDefinition.tenant_id == identity.tenant_id)
    defn = (await session.execute(stmt)).scalar_one_or_none()
    if defn is None:
        raise NotFoundError(f"Workflow definition '{definition_id}' not found")
    return _serialize_definition(defn)


async def _execute_from_current_node(
    session: AsyncSession,
    identity: WFIdentity,
    defn: WFDefinition,
    inst: WFInstance,
    *,
    worker_id: str,
) -> WFInstance:
    """Execute workflow nodes under a Redis Lua lease + monotonic fencing token."""
    coord = get_wf_coordinator()
    lease = await coord.acquire_lease(
        tenant_id=inst.tenant_id,
        definition_id=defn.id,
        instance_id=inst.id,
        worker_id=worker_id,
        max_workflow_concurrency=defn.max_concurrency,
        min_fencing_token=inst.fencing_token,
    )
    try:
        if lease.fencing_token <= inst.fencing_token:
            raise ConflictError(
                f"Stale fencing token {lease.fencing_token} <= {inst.fencing_token}",
                code=WFErrorCode.FENCING_TOKEN_STALE,
            )
        inst.fencing_token = lease.fencing_token
        inst.lease_owner = lease.owner_token
        inst.lease_expires_at = utcnow() + timedelta(seconds=lease.ttl_seconds)

        # Transition DRAFT -> PENDING -> RUNNING if needed
        if inst.status == WFStatus.DRAFT.value:
            assert_valid_transition(inst.status, WFStatus.PENDING.value)
            prev = inst.status
            inst.status = WFStatus.PENDING.value
            await _record_event(
                session,
                inst,
                from_status=prev,
                to_status=inst.status,
                event_type="QUEUED",
                actor_id=identity.user_id,
                trace_id=identity.trace_id,
            )

        if inst.status in {WFStatus.PENDING.value, WFStatus.WAITING_APPROVAL.value}:
            assert_valid_transition(inst.status, WFStatus.RUNNING.value)
            prev = inst.status
            inst.status = WFStatus.RUNNING.value
            await _record_event(
                session,
                inst,
                from_status=prev,
                to_status=inst.status,
                event_type="STARTED",
                actor_id=identity.user_id,
                trace_id=identity.trace_id,
            )

        node_map: dict[str, dict[str, Any]] = {n["node_id"]: n for n in (defn.nodes_json or [])}
        edges_by_src: dict[str, list[dict[str, Any]]] = {}
        for edge in defn.edges_json or []:
            edges_by_src.setdefault(edge["from_node"], []).append(edge)

        completed = list(inst.completed_nodes_json or [])
        context = dict(inst.context_json or {})
        output = dict(inst.output_json or {})

        # Find starting node if none set
        cur_id = inst.current_node_id
        if not cur_id:
            start_nodes = [n["node_id"] for n in (defn.nodes_json or []) if n.get("node_type") == "START"]
            cur_id = start_nodes[0] if start_nodes else None

        max_steps = max(len(node_map) * 3, 16)
        steps_run = 0

        while cur_id and steps_run < max_steps:
            steps_run += 1
            now = utcnow()
            # Check timeout
            timeout_at = inst.timeout_at
            if timeout_at is not None and timeout_at.tzinfo is None:
                timeout_at = timeout_at.replace(tzinfo=timezone.utc)
            if timeout_at and now > timeout_at:
                prev = inst.status
                assert_valid_transition(inst.status, WFStatus.TIMEOUT.value)
                inst.status = WFStatus.TIMEOUT.value
                inst.completed_at = now
                inst.error_code = "WF_TIMEOUT"
                inst.error_message = "Workflow execution exceeded timeout deadline"
                await _record_event(
                    session,
                    inst,
                    from_status=prev,
                    to_status=inst.status,
                    event_type="TIMED_OUT",
                    actor_id=identity.user_id,
                    trace_id=identity.trace_id,
                    node_id=cur_id,
                )
                break

            # Check cancel signal
            if await coord.is_cancel_signalled(inst.id):
                prev = inst.status
                assert_valid_transition(inst.status, WFStatus.CANCELLED.value)
                inst.status = WFStatus.CANCELLED.value
                inst.completed_at = now
                await _record_event(
                    session,
                    inst,
                    from_status=prev,
                    to_status=inst.status,
                    event_type="CANCELLED",
                    actor_id=identity.user_id,
                    trace_id=identity.trace_id,
                    node_id=cur_id,
                )
                break

            node = node_map.get(cur_id)
            if node is None:
                raise ValidationError(f"Workflow node '{cur_id}' missing from definition")

            inst.current_node_id = cur_id
            ntype = str(node.get("node_type") or "").upper()

            if cur_id not in completed:
                if ntype == "APPROVAL":
                    # Pause workflow and spawn cross-app approval request
                    from approval_engine.service import create_approval_request_internal

                    tpl_code = node.get("approval_template_code") or context.get("approval_template_code")
                    if not tpl_code:
                        raise ValidationError(
                            f"APPROVAL node '{cur_id}' requires 'approval_template_code' in node or context"
                        )
                    amt_raw = context.get("amount")
                    amount_val = Decimal(str(amt_raw)) if amt_raw is not None else None
                    currency_val = str(context.get("currency") or "CNY").upper()
                    snapshot_payload = context.get("snapshot_payload") or {
                        "workflow_code": inst.workflow_code,
                        "business_key": inst.business_key,
                        "node_id": cur_id,
                        "amount": str(amount_val) if amount_val is not None else None,
                        "currency": currency_val,
                    }

                    appr_req = await create_approval_request_internal(
                        session=session,
                        identity=identity,
                        template_code=str(tpl_code),
                        business_key=f"{inst.business_key}:{cur_id}",
                        idempotency_key=f"wf-appr:{inst.id}:{cur_id}",
                        title=str(context.get("approval_title") or f"{defn.name} - {node.get('name', cur_id)}"),
                        amount=amount_val,
                        currency=currency_val,
                        snapshot_payload=snapshot_payload,
                        workflow_instance_id=inst.id,
                        callback_url=context.get("callback_url"),
                        auto_commit=False,
                    )
                    prev = inst.status
                    assert_valid_transition(inst.status, WFStatus.WAITING_APPROVAL.value)
                    inst.status = WFStatus.WAITING_APPROVAL.value
                    inst.waiting_approval_id = appr_req.id
                    inst.completed_nodes_json = completed
                    inst.context_json = mask_pii_dict(context)
                    inst.output_json = output
                    inst.updated_at = utcnow()
                    await _save_checkpoint(session, inst, node_id=cur_id, fencing_token=inst.fencing_token)
                    await _record_event(
                        session,
                        inst,
                        from_status=prev,
                        to_status=inst.status,
                        event_type="APPROVAL_REQUESTED",
                        actor_id=identity.user_id,
                        trace_id=identity.trace_id,
                        node_id=cur_id,
                        payload={"approval_request_id": str(appr_req.id), "template_code": tpl_code},
                    )
                    break

                # Execute START / TASK / CONDITION / END deterministically
                output[cur_id] = {
                    "node_type": ntype,
                    "name": node.get("name", cur_id),
                    "completed_at": now.isoformat(),
                }
                completed.append(cur_id)
                inst.completed_nodes_json = list(completed)
                inst.output_json = dict(output)
                inst.updated_at = utcnow()
                await _save_checkpoint(session, inst, node_id=cur_id, fencing_token=inst.fencing_token)
                await _record_event(
                    session,
                    inst,
                    from_status=inst.status,
                    to_status=inst.status,
                    event_type="NODE_COMPLETED",
                    actor_id=identity.user_id,
                    trace_id=identity.trace_id,
                    node_id=cur_id,
                )

                if ntype == "END":
                    prev = inst.status
                    assert_valid_transition(inst.status, WFStatus.SUCCEEDED.value)
                    inst.status = WFStatus.SUCCEEDED.value
                    inst.completed_at = utcnow()
                    await _record_event(
                        session,
                        inst,
                        from_status=prev,
                        to_status=inst.status,
                        event_type="COMPLETED",
                        actor_id=identity.user_id,
                        trace_id=identity.trace_id,
                        node_id=cur_id,
                    )
                    break

            # Route to next node via outgoing edges (conditional routing)
            outgoing = edges_by_src.get(cur_id, [])
            next_id: str | None = None
            for edge in outgoing:
                if evaluate_edge_condition(edge, context):
                    next_id = edge["to_node"]
                    break
            if next_id is None:
                # Reached terminal node without explicit END
                prev = inst.status
                assert_valid_transition(inst.status, WFStatus.SUCCEEDED.value)
                inst.status = WFStatus.SUCCEEDED.value
                inst.completed_at = utcnow()
                await _record_event(
                    session,
                    inst,
                    from_status=prev,
                    to_status=inst.status,
                    event_type="COMPLETED",
                    actor_id=identity.user_id,
                    trace_id=identity.trace_id,
                    node_id=cur_id,
                )
                break
            cur_id = next_id

        inst.lease_owner = None
        inst.lease_expires_at = None
        inst.updated_at = utcnow()
        await session.commit()
        await session.refresh(inst)
        return inst
    finally:
        try:
            await coord.release_lease(lease)
        except Exception:
            pass


async def start_instance(
    session: AsyncSession,
    identity: WFIdentity,
    req: WFInstanceStartRequest,
    *,
    idempotency_key_header: str | None = None,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    # Resolve workflow definition
    stmt = select(WFDefinition).where(
        WFDefinition.tenant_id == identity.tenant_id,
        WFDefinition.workflow_code == req.workflow_code,
        WFDefinition.status == "PUBLISHED",
    )
    if req.workflow_version is not None:
        stmt = stmt.where(WFDefinition.version == req.workflow_version)
    else:
        stmt = stmt.order_by(desc(WFDefinition.version)).limit(1)
    defn = (await session.execute(stmt)).scalar_one_or_none()
    if defn is None:
        raise NotFoundError(f"Published workflow definition '{req.workflow_code}' not found")

    idemp_key = _deterministic_idempotency_key(
        identity.tenant_id, defn.workflow_code, defn.version, req.business_key, idempotency_key_header
    )

    # Deterministic Idempotency-Key deduplication
    existing = (
        await session.execute(
            select(WFInstance).where(
                WFInstance.tenant_id == identity.tenant_id,
                WFInstance.idempotency_key == idemp_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return _serialize_instance(existing, idempotent_replay=True)

    now = utcnow()
    timeout_s = req.timeout_seconds or defn.default_timeout_seconds
    inst = WFInstance(
        tenant_id=identity.tenant_id,
        definition_id=defn.id,
        workflow_code=defn.workflow_code,
        workflow_version=defn.version,
        idempotency_key=idemp_key,
        source_app=req.source_app,
        business_key=req.business_key,
        status=WFStatus.DRAFT.value,
        completed_nodes_json=[],
        context_json=mask_pii_dict(req.context),
        output_json={},
        fencing_token=0,
        timeout_at=now + timedelta(seconds=timeout_s),
        trace_id=identity.trace_id,
        started_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(inst)
    await session.flush()
    await _record_event(
        session,
        inst,
        from_status=None,
        to_status=WFStatus.DRAFT.value,
        event_type="CREATED",
        actor_id=identity.user_id,
        trace_id=identity.trace_id,
        payload={"business_key": req.business_key, "idempotency_key": idemp_key},
    )

    if req.auto_execute:
        inst = await _execute_from_current_node(session, identity, defn, inst, worker_id="api-inline")
    else:
        await session.commit()
        await session.refresh(inst)

    WF_INSTANCES_STARTED.labels(workflow_code=defn.workflow_code, status=inst.status).inc()
    return _serialize_instance(inst, idempotent_replay=False)


async def resolve_workflow_approval(
    session: AsyncSession,
    identity: WFIdentity,
    instance_id: UUID,
    *,
    approved: bool,
    approval_request_id: UUID,
    comment: str = "",
) -> WFInstance | None:
    """Advance or reject a workflow instance waiting on an approval request."""
    inst = (
        await session.execute(
            select(WFInstance).where(
                WFInstance.id == instance_id,
                WFInstance.tenant_id == identity.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if inst is None or inst.status != WFStatus.WAITING_APPROVAL.value:
        return inst

    defn = (
        await session.execute(select(WFDefinition).where(WFDefinition.id == inst.definition_id))
    ).scalar_one()

    if not approved:
        prev = inst.status
        assert_valid_transition(inst.status, WFStatus.REJECTED.value)
        inst.status = WFStatus.REJECTED.value
        inst.completed_at = utcnow()
        inst.updated_at = utcnow()
        inst.error_code = "APPROVAL_REJECTED"
        inst.error_message = comment[:512] if comment else "Approval request rejected"
        await _record_event(
            session,
            inst,
            from_status=prev,
            to_status=inst.status,
            event_type="APPROVAL_RESOLVED",
            actor_id=identity.user_id,
            trace_id=identity.trace_id,
            payload={"approved": False, "approval_request_id": str(approval_request_id)},
        )
        await session.commit()
        await session.refresh(inst)
        return inst

    # Approved: mark the APPROVAL node completed and resume execution
    completed = list(inst.completed_nodes_json or [])
    if inst.current_node_id and inst.current_node_id not in completed:
        completed.append(inst.current_node_id)
    inst.completed_nodes_json = completed
    out = dict(inst.output_json or {})
    if inst.current_node_id:
        out[inst.current_node_id] = {
            "node_type": "APPROVAL",
            "approved": True,
            "approval_request_id": str(approval_request_id),
            "resolved_at": utcnow().isoformat(),
        }
    inst.output_json = out
    await _record_event(
        session,
        inst,
        from_status=inst.status,
        to_status=WFStatus.RUNNING.value,
        event_type="APPROVAL_RESOLVED",
        actor_id=identity.user_id,
        trace_id=identity.trace_id,
        payload={"approved": True, "approval_request_id": str(approval_request_id)},
    )
    return await _execute_from_current_node(session, identity, defn, inst, worker_id="approval-callback")


async def recover_instance(
    session: AsyncSession,
    identity: WFIdentity,
    instance_id: UUID,
    *,
    worker_id: str,
    resume_context_patch: dict[str, Any],
) -> dict[str, Any]:
    """Breakpoint recovery from latest PG16 checkpoint with strictly increasing fencing token."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    inst = (
        await session.execute(
            select(WFInstance).where(WFInstance.id == instance_id, WFInstance.tenant_id == identity.tenant_id)
        )
    ).scalar_one_or_none()
    if inst is None:
        raise NotFoundError(f"Workflow instance '{instance_id}' not found")
    if inst.status in TERMINAL_STATUSES:
        raise ConflictError(
            f"Cannot recover workflow instance in terminal state '{inst.status}'",
            code=WFErrorCode.INVALID_STATE_TRANSITION,
        )

    latest_chk = (
        await session.execute(
            select(WFCheckpoint)
            .where(WFCheckpoint.instance_id == inst.id)
            .order_by(desc(WFCheckpoint.step_index))
            .limit(1)
        )
    ).scalar_one_or_none()

    if latest_chk is not None:
        snap = latest_chk.state_snapshot_json or {}
        if snap.get("completed_nodes"):
            inst.completed_nodes_json = list(snap["completed_nodes"])
        if snap.get("current_node_id"):
            inst.current_node_id = snap["current_node_id"]
        if isinstance(snap.get("context"), dict):
            merged = dict(snap["context"])
            merged.update(mask_pii_dict(resume_context_patch))
            inst.context_json = merged
    elif resume_context_patch:
        merged = dict(inst.context_json or {})
        merged.update(mask_pii_dict(resume_context_patch))
        inst.context_json = merged

    await _record_event(
        session,
        inst,
        from_status=inst.status,
        to_status=inst.status,
        event_type="RECOVERED",
        actor_id=identity.user_id,
        trace_id=identity.trace_id,
        payload={"worker_id": worker_id, "checkpoint_step": latest_chk.step_index if latest_chk else 0},
    )

    if inst.status == WFStatus.WAITING_APPROVAL.value:
        await session.commit()
        await session.refresh(inst)
        return _serialize_instance(inst)

    defn = (await session.execute(select(WFDefinition).where(WFDefinition.id == inst.definition_id))).scalar_one()
    inst = await _execute_from_current_node(session, identity, defn, inst, worker_id=worker_id)
    return _serialize_instance(inst)


async def cancel_instance(
    session: AsyncSession,
    identity: WFIdentity,
    instance_id: UUID,
    *,
    reason: str,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    inst = (
        await session.execute(
            select(WFInstance).where(WFInstance.id == instance_id, WFInstance.tenant_id == identity.tenant_id)
        )
    ).scalar_one_or_none()
    if inst is None:
        raise NotFoundError(f"Workflow instance '{instance_id}' not found")
    assert_valid_transition(inst.status, WFStatus.CANCELLED.value)

    coord = get_wf_coordinator()
    await coord.signal_cancel(inst.id)

    prev = inst.status
    inst.status = WFStatus.CANCELLED.value
    inst.completed_at = utcnow()
    inst.updated_at = utcnow()
    inst.error_code = "CANCELLED"
    inst.error_message = reason[:512]
    await _record_event(
        session,
        inst,
        from_status=prev,
        to_status=inst.status,
        event_type="CANCELLED",
        actor_id=identity.user_id,
        trace_id=identity.trace_id,
        payload={"reason": reason},
    )
    await session.commit()
    await session.refresh(inst)
    return _serialize_instance(inst)


async def list_instances(
    session: AsyncSession,
    identity: WFIdentity,
    *,
    status: str | None = None,
    workflow_code: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(WFInstance).order_by(desc(WFInstance.created_at)).limit(min(max(limit, 1), 200))
    if not identity.is_hq_supervisory:
        stmt = stmt.where(WFInstance.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(WFInstance.status == status)
    if workflow_code:
        stmt = stmt.where(WFInstance.workflow_code == workflow_code)
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_instance(r) for r in rows]


async def get_instance_detail(
    session: AsyncSession,
    identity: WFIdentity,
    instance_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(WFInstance).where(WFInstance.id == instance_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(WFInstance.tenant_id == identity.tenant_id)
    inst = (await session.execute(stmt)).scalar_one_or_none()
    if inst is None:
        raise NotFoundError(f"Workflow instance '{instance_id}' not found")

    chks = (
        await session.execute(
            select(WFCheckpoint).where(WFCheckpoint.instance_id == inst.id).order_by(WFCheckpoint.step_index)
        )
    ).scalars().all()
    events = (
        await session.execute(
            select(WFStateEvent).where(WFStateEvent.instance_id == inst.id).order_by(WFStateEvent.created_at)
        )
    ).scalars().all()

    data = _serialize_instance(inst)
    data["checkpoints"] = [
        {
            "id": c.id,
            "instance_id": c.instance_id,
            "step_index": c.step_index,
            "node_id": c.node_id,
            "status_at_checkpoint": c.status_at_checkpoint,
            "fencing_token": c.fencing_token,
            "state_snapshot": c.state_snapshot_json,
            "created_at": c.created_at,
        }
        for c in chks
    ]
    data["events"] = [
        {
            "id": e.id,
            "instance_id": e.instance_id,
            "from_status": e.from_status,
            "to_status": e.to_status,
            "node_id": e.node_id,
            "event_type": e.event_type,
            "fencing_token": e.fencing_token,
            "actor_id": e.actor_id,
            "trace_id": e.trace_id,
            "payload_redacted": e.payload_redacted,
            "created_at": e.created_at,
        }
        for e in events
    ]
    return data
