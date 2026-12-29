"""Domain 2: Multi-Currency Procurement, Approval Center Contract (SHA-256 + SoD), and 3-Way Match Receipts."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError, SCXErrorCode
from app.core.iam_auth import SCXIdentity
from app.core.ids import canonical_sha256, utcnow
from app.core.money import (
    ZERO6,
    CurrencyMismatchError,
    Money,
    compute_line_amounts,
    normalize_currency,
    sum_money_by_currency,
    to_decimal6,
)
from app.core.rls import bind_rls_context
from app.models.scx_models import PurchaseOrder, PurchaseOrderLine, Receipt, ReceiptLine
from app.schemas.procurement import (
    PurchaseOrderApprovalDecisionRequest,
    PurchaseOrderCreateRequest,
    ReceiptCreateRequest,
)
from app.services.audit_service import record_audit_event
from app.services.inventory_service import apply_inbound_within_transaction
from app.services.supplier_service import assert_supplier_active_for_po
from app.telemetry.metrics import SCX_PO_EVENTS_TOTAL, SCX_RECEIPT_MATCH_TOTAL

attach_monorepo_packages()

from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402

_approval_http_transport_override: httpx.AsyncBaseTransport | None = None


def set_approval_http_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _approval_http_transport_override
    _approval_http_transport_override = transport


def _build_po_snapshot_payload(po: PurchaseOrder, lines: list[PurchaseOrderLine]) -> dict[str, Any]:
    return {
        "po_number": po.po_number,
        "supplier_id": str(po.supplier_id),
        "currency": po.currency,
        "subtotal_amount": f"{to_decimal6(po.subtotal_amount):.6f}",
        "tax_amount": f"{to_decimal6(po.tax_amount):.6f}",
        "total_amount": f"{to_decimal6(po.total_amount):.6f}",
        "lines": [
            {
                "line_no": ln.line_no,
                "sku_code": ln.sku_code,
                "ordered_qty": f"{to_decimal6(ln.ordered_qty):.6f}",
                "unit_price": f"{to_decimal6(ln.unit_price):.6f}",
                "tax_rate": f"{to_decimal6(ln.tax_rate):.6f}",
                "line_total": f"{to_decimal6(ln.line_total):.6f}",
            }
            for ln in sorted(lines, key=lambda x: x.line_no)
        ],
    }


def serialize_po(po: PurchaseOrder, lines: list[PurchaseOrderLine]) -> dict[str, Any]:
    return {
        "id": str(po.id),
        "tenant_id": str(po.tenant_id),
        "po_number": po.po_number,
        "supplier_id": str(po.supplier_id),
        "currency": po.currency,
        "subtotal_amount": f"{to_decimal6(po.subtotal_amount):.6f}",
        "tax_amount": f"{to_decimal6(po.tax_amount):.6f}",
        "total_amount": f"{to_decimal6(po.total_amount):.6f}",
        "status": po.status,
        "idempotency_key": po.idempotency_key,
        "requires_approval": po.requires_approval,
        "approval_request_id": str(po.approval_request_id) if po.approval_request_id else None,
        "approval_snapshot_sha256": po.approval_snapshot_sha256,
        "approved_by": str(po.approved_by) if po.approved_by else None,
        "approved_at": po.approved_at.isoformat() if po.approved_at else None,
        "rejection_reason": po.rejection_reason,
        "expected_delivery_date": po.expected_delivery_date.isoformat() if po.expected_delivery_date else None,
        "notes": po.notes,
        "created_by": str(po.created_by),
        "created_at": po.created_at.isoformat(),
        "updated_at": po.updated_at.isoformat(),
        "lines": [
            {
                "id": str(ln.id),
                "line_no": ln.line_no,
                "sku_code": ln.sku_code,
                "item_name": ln.item_name,
                "currency": ln.currency,
                "ordered_qty": f"{to_decimal6(ln.ordered_qty):.6f}",
                "received_qty": f"{to_decimal6(ln.received_qty):.6f}",
                "unit_price": f"{to_decimal6(ln.unit_price):.6f}",
                "tax_rate": f"{to_decimal6(ln.tax_rate):.6f}",
                "line_subtotal": f"{to_decimal6(ln.line_subtotal):.6f}",
                "line_tax": f"{to_decimal6(ln.line_tax):.6f}",
                "line_total": f"{to_decimal6(ln.line_total):.6f}",
            }
            for ln in sorted(lines, key=lambda x: x.line_no)
        ],
    }


def serialize_receipt(rcpt: Receipt, lines: list[ReceiptLine]) -> dict[str, Any]:
    return {
        "id": str(rcpt.id),
        "tenant_id": str(rcpt.tenant_id),
        "receipt_number": rcpt.receipt_number,
        "po_id": str(rcpt.po_id),
        "warehouse_code": rcpt.warehouse_code,
        "currency": rcpt.currency,
        "invoice_number": rcpt.invoice_number,
        "invoice_amount": f"{to_decimal6(rcpt.invoice_amount):.6f}",
        "receipt_subtotal": f"{to_decimal6(rcpt.receipt_subtotal):.6f}",
        "receipt_tax": f"{to_decimal6(rcpt.receipt_tax):.6f}",
        "receipt_total": f"{to_decimal6(rcpt.receipt_total):.6f}",
        "match_status": rcpt.match_status,
        "variance_amount": f"{to_decimal6(rcpt.variance_amount):.6f}",
        "match_details_json": rcpt.match_details_json,
        "received_by": str(rcpt.received_by),
        "received_at": rcpt.received_at.isoformat(),
        "lines": [
            {
                "id": str(ln.id),
                "po_line_id": str(ln.po_line_id),
                "sku_code": ln.sku_code,
                "received_qty": f"{to_decimal6(ln.received_qty):.6f}",
                "unit_price": f"{to_decimal6(ln.unit_price):.6f}",
                "tax_rate": f"{to_decimal6(ln.tax_rate):.6f}",
                "line_total": f"{to_decimal6(ln.line_total):.6f}",
            }
            for ln in lines
        ],
    }


async def _dispatch_to_approval_center_if_configured(
    identity: SCXIdentity,
    po: PurchaseOrder,
    snapshot_payload: dict[str, Any],
) -> UUID | None:
    """Dispatch high-value PO approval request to `platform/approval` after short DB commit."""
    settings = get_settings()
    base_url = (settings.APPROVAL_CENTER_BASE_URL or "").strip()
    if not base_url:
        return None
    try:
        clean_url, _ = validate_endpoint_url(
            base_url,
            allowed_hosts=settings.parsed_approval_allowed_hosts(),
            resolve_dns=settings.OUTBOUND_SSRF_RESOLVE_DNS,
        )
    except SSRFBlockedError as exc:
        raise BadRequestError(f"Approval Center URL blocked by SSRF policy: {exc}", code=SCXErrorCode.SSRF_BLOCKED) from exc

    body = {
        "template_code": "scx_high_value_po",
        "business_key": po.po_number,
        "title": f"SupplyChainX PO Approval: {po.po_number} ({po.currency} {to_decimal6(po.total_amount):.2f})",
        "amount": f"{to_decimal6(po.total_amount):.6f}",
        "currency": po.currency,
        "snapshot_payload": snapshot_payload,
        "expected_snapshot_sha256": po.approval_snapshot_sha256,
    }
    headers = {
        "X-Trace-Id": identity.trace_id,
        "Idempotency-Key": f"scx-po-{po.id}",
    }
    if identity.bearer_token:
        headers["Authorization"] = f"Bearer {identity.bearer_token}"

    client_kwargs: dict[str, Any] = {
        "timeout": settings.APPROVAL_TIMEOUT_SECONDS,
        "trust_env": False,
        "follow_redirects": False,
    }
    if _approval_http_transport_override is not None:
        client_kwargs["transport"] = _approval_http_transport_override
        client_kwargs["base_url"] = clean_url
        url = "/api/v1/approvals/requests"
    else:
        url = f"{clean_url}/api/v1/approvals/requests"

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.post(url, json=body, headers=headers)
        if resp.status_code in {200, 201}:
            data = resp.json().get("data") or {}
            req_id = data.get("id")
            if req_id:
                return UUID(str(req_id))
    except Exception:
        # Deterministic local approval contract remains authoritative when approval service is offline
        return None
    return None


async def create_purchase_order(
    session: AsyncSession,
    identity: SCXIdentity,
    payload: PurchaseOrderCreateRequest,
    *,
    idempotency_key_header: str | None = None,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    idemp_key = (idempotency_key_header or "").strip()
    if not idemp_key:
        raise BadRequestError("Idempotency-Key header is required for purchase order creation")

    po_currency = normalize_currency(payload.currency)
    req_hash = canonical_sha256(payload.model_dump(mode="json"))

    # 1. Idempotency check
    existing = (
        await session.execute(
            select(PurchaseOrder).where(
                PurchaseOrder.tenant_id == identity.tenant_id,
                PurchaseOrder.idempotency_key == idemp_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.request_payload_hash != req_hash:
            raise ConflictError(
                f"Idempotency-Key '{idemp_key}' already used with a different purchase order payload",
                code=SCXErrorCode.IDEMPOTENCY_CONFLICT,
            )
        existing_lines = (
            await session.execute(
                select(PurchaseOrderLine).where(
                    PurchaseOrderLine.tenant_id == identity.tenant_id,
                    PurchaseOrderLine.po_id == existing.id,
                )
            )
        ).scalars().all()
        return serialize_po(existing, list(existing_lines))

    # 2. Enforce active supplier (blocks DEACTIVATED/BLACKLISTED/SUSPENDED/PENDING_REVIEW)
    await assert_supplier_active_for_po(session, identity.tenant_id, payload.supplier_id)

    # 3. Exact Decimal(18, 6) multi-currency calculation (strictly forbid cross-currency lines)
    subtotal_acc = Money(ZERO6, po_currency)
    tax_acc = Money(ZERO6, po_currency)
    total_acc = Money(ZERO6, po_currency)

    now = utcnow()
    po = PurchaseOrder(
        tenant_id=identity.tenant_id,
        po_number=payload.po_number.strip().upper(),
        supplier_id=payload.supplier_id,
        currency=po_currency,
        status="DRAFT",
        idempotency_key=idemp_key,
        request_payload_hash=req_hash,
        approval_snapshot_sha256="",
        expected_delivery_date=payload.expected_delivery_date,
        notes=payload.notes.strip(),
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(po)
    await session.flush()

    line_models: list[PurchaseOrderLine] = []
    for idx, ln in enumerate(payload.lines, start=1):
        line_ccy = normalize_currency(ln.currency) if ln.currency else po_currency
        if line_ccy != po_currency:
            raise CurrencyMismatchError(po_currency, line_ccy)
        line_sub, line_tax, line_tot = compute_line_amounts(
            quantity=ln.ordered_qty,
            unit_price=ln.unit_price,
            tax_rate=ln.tax_rate,
            currency=line_ccy,
        )
        subtotal_acc = subtotal_acc + line_sub
        tax_acc = tax_acc + line_tax
        total_acc = total_acc + line_tot

        lm = PurchaseOrderLine(
            tenant_id=identity.tenant_id,
            po_id=po.id,
            line_no=idx,
            sku_code=ln.sku_code.strip().upper(),
            item_name=ln.item_name.strip(),
            currency=line_ccy,
            ordered_qty=to_decimal6(ln.ordered_qty),
            received_qty=ZERO6,
            unit_price=to_decimal6(ln.unit_price),
            tax_rate=to_decimal6(ln.tax_rate),
            line_subtotal=line_sub.amount,
            line_tax=line_tax.amount,
            line_total=line_tot.amount,
            created_at=now,
        )
        session.add(lm)
        line_models.append(lm)

    po.subtotal_amount = subtotal_acc.amount
    po.tax_amount = tax_acc.amount
    po.total_amount = total_acc.amount

    threshold = get_settings().approval_threshold_for_currency(po_currency)
    po.requires_approval = total_acc.amount >= threshold
    snapshot_payload = _build_po_snapshot_payload(po, line_models)
    po.approval_snapshot_sha256 = canonical_sha256(snapshot_payload)

    if payload.submit_immediately:
        po.status = "PENDING_APPROVAL" if po.requires_approval else "APPROVED"
        if not po.requires_approval:
            po.approved_at = now
    else:
        po.status = "DRAFT"

    record_audit_event(
        session,
        identity,
        event_type="PO_CREATED",
        resource_type="purchase_order",
        resource_id=str(po.id),
        details={
            "po_number": po.po_number,
            "currency": po.currency,
            "total_amount": f"{po.total_amount:.6f}",
            "requires_approval": po.requires_approval,
            "status": po.status,
            "snapshot_sha256": po.approval_snapshot_sha256,
        },
    )
    SCX_PO_EVENTS_TOTAL.labels(currency=po.currency, status=po.status).inc()

    try:
        # Short transaction commit BEFORE any outbound HTTP call to Approval Center
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Purchase order '{po.po_number}' already exists in tenant") from exc

    if po.status == "PENDING_APPROVAL":
        ext_req_id = await _dispatch_to_approval_center_if_configured(identity, po, snapshot_payload)
        if ext_req_id is not None:
            await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
            po.approval_request_id = ext_req_id
            po.updated_at = utcnow()
            await session.commit()

    await session.refresh(po)
    return serialize_po(po, line_models)


async def submit_purchase_order(
    session: AsyncSession,
    identity: SCXIdentity,
    po_id: UUID,
) -> dict[str, Any]:
    """Submit a DRAFT PO; re-validates supplier is still ACTIVE (prevents reviving old POs)."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    po = (
        await session.execute(
            select(PurchaseOrder).where(PurchaseOrder.tenant_id == identity.tenant_id, PurchaseOrder.id == po_id)
        )
    ).scalar_one_or_none()
    if po is None:
        raise NotFoundError(f"Purchase order {po_id} not found")
    if po.status != "DRAFT":
        raise ConflictError(
            f"Only DRAFT purchase orders can be submitted (current status: {po.status})",
            code=SCXErrorCode.INVALID_STATE_TRANSITION,
        )

    # Re-check supplier status to prevent reviving a pre-created DRAFT PO after supplier deactivation/blacklisting
    await assert_supplier_active_for_po(session, identity.tenant_id, po.supplier_id)

    lines = list(
        (
            await session.execute(
                select(PurchaseOrderLine).where(
                    PurchaseOrderLine.tenant_id == identity.tenant_id,
                    PurchaseOrderLine.po_id == po.id,
                )
            )
        ).scalars().all()
    )
    now = utcnow()
    po.status = "PENDING_APPROVAL" if po.requires_approval else "APPROVED"
    if not po.requires_approval:
        po.approved_at = now
    po.updated_at = now
    snapshot_payload = _build_po_snapshot_payload(po, lines)
    po.approval_snapshot_sha256 = canonical_sha256(snapshot_payload)

    record_audit_event(
        session,
        identity,
        event_type="PO_SUBMITTED",
        resource_type="purchase_order",
        resource_id=str(po.id),
        details={"po_number": po.po_number, "status": po.status, "snapshot_sha256": po.approval_snapshot_sha256},
    )
    SCX_PO_EVENTS_TOTAL.labels(currency=po.currency, status=po.status).inc()
    await session.commit()

    if po.status == "PENDING_APPROVAL":
        ext_req_id = await _dispatch_to_approval_center_if_configured(identity, po, snapshot_payload)
        if ext_req_id is not None:
            await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
            po.approval_request_id = ext_req_id
            po.updated_at = utcnow()
            await session.commit()

    await session.refresh(po)
    return serialize_po(po, lines)


async def decide_purchase_order_approval(
    session: AsyncSession,
    identity: SCXIdentity,
    po_id: UUID,
    payload: PurchaseOrderApprovalDecisionRequest,
) -> dict[str, Any]:
    """Approve or reject a high-value PO enforcing SoD, SHA-256 snapshot integrity, and active supplier guard."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    po = (
        await session.execute(
            select(PurchaseOrder).where(PurchaseOrder.tenant_id == identity.tenant_id, PurchaseOrder.id == po_id)
        )
    ).scalar_one_or_none()
    if po is None:
        raise NotFoundError(f"Purchase order {po_id} not found")
    if po.status != "PENDING_APPROVAL":
        raise ConflictError(
            f"Purchase order {po.po_number} is not awaiting approval (status={po.status})",
            code=SCXErrorCode.INVALID_STATE_TRANSITION,
        )

    # 1. Strict SoD: requester cannot approve their own high-value PO
    if identity.user_id == po.created_by:
        raise ForbiddenError(
            "Segregation of Duties (SoD) violation: PO creator cannot approve or reject their own high-value PO",
            code=SCXErrorCode.SOD_VIOLATION,
        )

    # 2. Strict SHA-256 snapshot integrity check
    if payload.snapshot_sha256.strip().lower() != po.approval_snapshot_sha256.lower():
        raise ConflictError(
            "Approval snapshot SHA-256 mismatch; purchase order content changed or wrong snapshot supplied",
            code=SCXErrorCode.SNAPSHOT_MISMATCH,
        )

    lines = list(
        (
            await session.execute(
                select(PurchaseOrderLine).where(
                    PurchaseOrderLine.tenant_id == identity.tenant_id,
                    PurchaseOrderLine.po_id == po.id,
                )
            )
        ).scalars().all()
    )

    now = utcnow()
    if payload.action == "APPROVE":
        # 3. Re-verify supplier is still ACTIVE before approving (prevents reviving PO for deactivated supplier)
        await assert_supplier_active_for_po(session, identity.tenant_id, po.supplier_id)
        po.status = "APPROVED"
        po.approved_by = identity.user_id
        po.approved_at = now
    else:
        po.status = "REJECTED"
        po.rejection_reason = payload.comment.strip() or "Rejected by approver"

    po.updated_at = now
    record_audit_event(
        session,
        identity,
        event_type=f"PO_{payload.action}D",
        resource_type="purchase_order",
        resource_id=str(po.id),
        decision=payload.action,
        details={
            "po_number": po.po_number,
            "snapshot_sha256": po.approval_snapshot_sha256,
            "comment": payload.comment,
        },
    )
    SCX_PO_EVENTS_TOTAL.labels(currency=po.currency, status=po.status).inc()
    await session.commit()
    await session.refresh(po)
    return serialize_po(po, lines)


async def list_purchase_orders(
    session: AsyncSession,
    identity: SCXIdentity,
    *,
    status: str | None = None,
    currency: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(PurchaseOrder)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(PurchaseOrder.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(PurchaseOrder.status == status.strip().upper())
    if currency:
        stmt = stmt.where(PurchaseOrder.currency == normalize_currency(currency))
    pos = (await session.execute(stmt.order_by(PurchaseOrder.created_at.desc()).limit(min(max(1, limit), 500)))).scalars().all()

    po_ids = [p.id for p in pos]
    lines_by_po: dict[UUID, list[PurchaseOrderLine]] = {pid: [] for pid in po_ids}
    if po_ids:
        all_lines = (
            await session.execute(select(PurchaseOrderLine).where(PurchaseOrderLine.po_id.in_(po_ids)))
        ).scalars().all()
        for ln in all_lines:
            lines_by_po.setdefault(ln.po_id, []).append(ln)

    # Strictly aggregate totals grouped by currency (never summing across currencies)
    totals_by_ccy = sum_money_by_currency(Money(to_decimal6(p.total_amount), p.currency) for p in pos)
    return {
        "items": [serialize_po(p, lines_by_po.get(p.id, [])) for p in pos],
        "totals_by_currency": {ccy: f"{amt:.6f}" for ccy, amt in totals_by_ccy.items()},
    }


async def get_purchase_order(session: AsyncSession, identity: SCXIdentity, po_id: UUID) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(PurchaseOrder).where(PurchaseOrder.id == po_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(PurchaseOrder.tenant_id == identity.tenant_id)
    po = (await session.execute(stmt)).scalar_one_or_none()
    if po is None:
        raise NotFoundError(f"Purchase order {po_id} not found")
    lines = list(
        (await session.execute(select(PurchaseOrderLine).where(PurchaseOrderLine.po_id == po.id))).scalars().all()
    )
    return serialize_po(po, lines)


async def create_receipt_with_three_way_match(
    session: AsyncSession,
    identity: SCXIdentity,
    payload: ReceiptCreateRequest,
) -> dict[str, Any]:
    """Create goods receipt with 3-way match (PO vs Receipt vs Invoice) and post matched stock inbound."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    rcpt_ccy = normalize_currency(payload.currency)

    po = (
        await session.execute(
            select(PurchaseOrder).where(
                PurchaseOrder.tenant_id == identity.tenant_id,
                PurchaseOrder.id == payload.po_id,
            )
        )
    ).scalar_one_or_none()
    if po is None:
        raise NotFoundError(f"Purchase order {payload.po_id} not found")

    if po.status not in {"APPROVED", "PARTIALLY_RECEIVED"}:
        raise ConflictError(
            f"Cannot receive goods for PO '{po.po_number}' in status '{po.status}'",
            code=SCXErrorCode.INVALID_STATE_TRANSITION,
        )

    if rcpt_ccy != po.currency:
        raise CurrencyMismatchError(po.currency, rcpt_ccy)

    po_lines = list(
        (
            await session.execute(
                select(PurchaseOrderLine).where(
                    PurchaseOrderLine.tenant_id == identity.tenant_id,
                    PurchaseOrderLine.po_id == po.id,
                )
            )
        ).scalars().all()
    )
    po_line_map = {ln.id: ln for ln in po_lines}

    # Validate each receipt line against PO ordered_qty - received_qty
    sub_acc = Money(ZERO6, rcpt_ccy)
    tax_acc = Money(ZERO6, rcpt_ccy)
    tot_acc = Money(ZERO6, rcpt_ccy)
    computed_lines: list[tuple[PurchaseOrderLine, Decimal, Money]] = []

    for rline in payload.lines:
        pl = po_line_map.get(rline.po_line_id)
        if pl is None:
            raise NotFoundError(f"PO line {rline.po_line_id} does not belong to PO {po.po_number}")
        qty = to_decimal6(rline.received_qty)
        remaining = to_decimal6(to_decimal6(pl.ordered_qty) - to_decimal6(pl.received_qty))
        if qty > remaining:
            SCX_RECEIPT_MATCH_TOTAL.labels(match_status="QUANTITY_VARIANCE").inc()
            raise ConflictError(
                f"3-way match quantity variance for SKU {pl.sku_code}: "
                f"receiving {qty:.6f} exceeds remaining PO qty {remaining:.6f}",
                code=SCXErrorCode.THREE_WAY_MATCH_FAILED,
                details={
                    "match_status": "QUANTITY_VARIANCE",
                    "sku_code": pl.sku_code,
                    "requested_qty": f"{qty:.6f}",
                    "remaining_qty": f"{remaining:.6f}",
                },
            )
        l_sub, l_tax, l_tot = compute_line_amounts(
            quantity=qty,
            unit_price=pl.unit_price,
            tax_rate=pl.tax_rate,
            currency=rcpt_ccy,
        )
        sub_acc = sub_acc + l_sub
        tax_acc = tax_acc + l_tax
        tot_acc = tot_acc + l_tot
        computed_lines.append((pl, qty, l_tot))

    invoice_amt = to_decimal6(payload.invoice_amount)
    variance = to_decimal6(invoice_amt - tot_acc.amount)
    tolerance = get_settings().THREE_WAY_MATCH_AMOUNT_TOLERANCE
    amount_matched = abs(variance) <= tolerance
    match_status = "MATCHED" if amount_matched else "AMOUNT_VARIANCE"

    now = utcnow()
    rcpt = Receipt(
        tenant_id=identity.tenant_id,
        receipt_number=payload.receipt_number.strip().upper(),
        po_id=po.id,
        warehouse_code=payload.warehouse_code.strip().upper(),
        currency=rcpt_ccy,
        invoice_number=payload.invoice_number.strip(),
        invoice_amount=invoice_amt,
        receipt_subtotal=sub_acc.amount,
        receipt_tax=tax_acc.amount,
        receipt_total=tot_acc.amount,
        match_status=match_status,
        variance_amount=variance,
        match_details_json={
            "tolerance": f"{tolerance:.6f}",
            "amount_matched": amount_matched,
            "inventory_posted": amount_matched,
        },
        received_by=identity.user_id,
        received_at=now,
        created_at=now,
    )
    session.add(rcpt)
    await session.flush()

    rcpt_line_models: list[ReceiptLine] = []
    for pl, qty, l_tot in computed_lines:
        rl = ReceiptLine(
            tenant_id=identity.tenant_id,
            receipt_id=rcpt.id,
            po_line_id=pl.id,
            sku_code=pl.sku_code,
            received_qty=qty,
            unit_price=to_decimal6(pl.unit_price),
            tax_rate=to_decimal6(pl.tax_rate),
            line_total=l_tot.amount,
            created_at=now,
        )
        session.add(rl)
        rcpt_line_models.append(rl)

    # Only update PO received_qty & credit warehouse inventory when 3-way match passes!
    if amount_matched:
        for pl, qty, _ in computed_lines:
            pl.received_qty = to_decimal6(to_decimal6(pl.received_qty) + qty)
            await apply_inbound_within_transaction(
                session,
                identity,
                warehouse_code=rcpt.warehouse_code,
                sku_code=pl.sku_code,
                item_name=pl.item_name,
                quantity=qty,
                reference_type="RECEIPT",
                reference_id=rcpt.receipt_number,
            )
        all_received = all(to_decimal6(ln.received_qty) >= to_decimal6(ln.ordered_qty) for ln in po_lines)
        po.status = "RECEIVED" if all_received else "PARTIALLY_RECEIVED"
        po.updated_at = now

    SCX_RECEIPT_MATCH_TOTAL.labels(match_status=match_status).inc()
    record_audit_event(
        session,
        identity,
        event_type="RECEIPT_THREE_WAY_MATCH",
        resource_type="receipt",
        resource_id=str(rcpt.id),
        decision=match_status,
        details={
            "receipt_number": rcpt.receipt_number,
            "po_number": po.po_number,
            "currency": rcpt_ccy,
            "receipt_total": f"{tot_acc.amount:.6f}",
            "invoice_amount": f"{invoice_amt:.6f}",
            "variance_amount": f"{variance:.6f}",
            "inventory_posted": amount_matched,
        },
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Receipt number '{rcpt.receipt_number}' already exists in tenant") from exc

    await session.refresh(rcpt)
    return serialize_receipt(rcpt, rcpt_line_models)


async def list_receipts(
    session: AsyncSession,
    identity: SCXIdentity,
    *,
    po_id: UUID | None = None,
    match_status: str | None = None,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(Receipt)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(Receipt.tenant_id == identity.tenant_id)
    if po_id:
        stmt = stmt.where(Receipt.po_id == po_id)
    if match_status:
        stmt = stmt.where(Receipt.match_status == match_status.strip().upper())
    rows = (await session.execute(stmt.order_by(Receipt.created_at.desc()))).scalars().all()
    rcpt_ids = [r.id for r in rows]
    lines_by_r: dict[UUID, list[ReceiptLine]] = {rid: [] for rid in rcpt_ids}
    if rcpt_ids:
        all_lines = (await session.execute(select(ReceiptLine).where(ReceiptLine.receipt_id.in_(rcpt_ids)))).scalars().all()
        for ln in all_lines:
            lines_by_r.setdefault(ln.receipt_id, []).append(ln)
    return [serialize_receipt(r, lines_by_r.get(r.id, [])) for r in rows]
