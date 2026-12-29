"""Domain 4: Supply Chain Risk & AI Attribution Analysis (M3 Model Gateway + PII Redaction + Deterministic Fallback)."""

from __future__ import annotations

from decimal import Decimal
import json
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import BadRequestError, SCXErrorCode
from app.core.iam_auth import SCXIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.models.scx_models import InventoryAlert, PurchaseOrder, RiskAssessment, Supplier
from app.schemas.risk import RiskAssessmentCreateRequest
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import SCX_RISK_ASSESSMENTS_TOTAL

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict, redact_sensitive_text  # noqa: E402
from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402

_model_gateway_transport_override: httpx.AsyncBaseTransport | None = None


def set_model_gateway_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _model_gateway_transport_override
    _model_gateway_transport_override = transport


def serialize_risk_assessment(r: RiskAssessment) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "tenant_id": str(r.tenant_id),
        "target_type": r.target_type,
        "target_id": r.target_id,
        "event_category": r.event_category,
        "severity": r.severity,
        "risk_score": f"{Decimal(str(r.risk_score)):.2f}",
        "source_mode": r.source_mode,
        "model_used": r.model_used,
        "redacted_prompt_summary": r.redacted_prompt_summary,
        "attribution_summary": r.attribution_summary,
        "recommendations": r.recommendations_json,
        "metrics_snapshot": r.metrics_snapshot_json,
        "created_by": str(r.created_by),
        "trace_id": r.trace_id,
        "created_at": r.created_at.isoformat(),
    }


def _deterministic_risk_engine(
    payload: RiskAssessmentCreateRequest,
    context_snapshot: dict[str, Any],
) -> tuple[Decimal, str, str, list[str]]:
    """Offline deterministic attribution & risk scoring strategy (zero external network dependency)."""
    score = Decimal("20.00")
    reasons: list[str] = []
    recs: list[str] = []

    if payload.delay_days > 0:
        delay_contrib = min(Decimal("45.00"), Decimal(payload.delay_days) * Decimal("3.00"))
        score += delay_contrib
        reasons.append(f"Delivery delayed by {payload.delay_days} days (+{delay_contrib:.0f} risk)")
        recs.append("Activate secondary qualified supplier and expedite alternate freight lane")

    if payload.defect_rate_pct > 0:
        defect_contrib = min(Decimal("35.00"), Decimal(str(payload.defect_rate_pct)) * Decimal("2.50"))
        score += defect_contrib
        reasons.append(f"Observed defect rate {payload.defect_rate_pct:.2f}% (+{defect_contrib:.0f} risk)")
        recs.append("Trigger incoming QA hold and require corrective action report (8D)")

    if payload.event_category == "SUPPLY_DISRUPTION":
        score += Decimal("25.00")
        reasons.append("Upstream supply disruption event reported")
        recs.append("Reallocate safety stock across regional warehouses and review open POs")
    elif payload.event_category == "PRICE_VOLATILITY":
        score += Decimal("15.00")
        reasons.append("Abnormal procurement price volatility detected")
        recs.append("Lock forward contract pricing and audit multi-currency FX exposure")

    sup_status = context_snapshot.get("supplier_status")
    if sup_status in {"SUSPENDED", "BLACKLISTED", "DEACTIVATED"}:
        score += Decimal("30.00")
        reasons.append(f"Supplier status is currently {sup_status}")
        recs.append("Block new PO issuance and migrate active SKUs to backup vendors")

    open_alerts = int(context_snapshot.get("open_alerts_count", 0))
    if open_alerts > 0:
        score += min(Decimal("20.00"), Decimal(open_alerts * 5))
        reasons.append(f"{open_alerts} open inventory alerts correlate with supply strain")
        recs.append("Prioritize replenishment for SKUs below safety stock")

    score = min(Decimal("100.00"), score).quantize(Decimal("0.01"))
    if score >= Decimal("80.00"):
        severity = "CRITICAL"
    elif score >= Decimal("60.00"):
        severity = "HIGH"
    elif score >= Decimal("35.00"):
        severity = "MEDIUM"
    else:
        severity = "LOW"

    if not reasons:
        reasons.append(f"Baseline monitoring assessment for {payload.event_category}")
    if not recs:
        recs.append("Continue routine supplier KPI and lead-time tracking")

    summary = f"[Deterministic Attribution | {severity} ({score:.2f})] " + "; ".join(reasons)
    return score, severity, summary, recs


async def _call_model_gateway_attribution(
    identity: SCXIdentity,
    redacted_prompt: str,
) -> tuple[str, str] | None:
    """Invoke M3 Model Gateway (`POST /api/v1/ai/chat/completions`) with strict SSRF & httpx safety."""
    settings = get_settings()
    base_url = (settings.MODEL_GATEWAY_BASE_URL or "").strip()
    if not base_url:
        return None
    try:
        clean_url, _ = validate_endpoint_url(
            base_url,
            allowed_hosts=settings.parsed_model_gateway_allowed_hosts(),
            resolve_dns=settings.OUTBOUND_SSRF_RESOLVE_DNS,
        )
    except SSRFBlockedError as exc:
        raise BadRequestError(f"Model Gateway URL blocked by SSRF policy: {exc}", code=SCXErrorCode.SSRF_BLOCKED) from exc

    headers = {
        "X-Trace-Id": identity.trace_id,
        "X-EAOP-App-Id": "eaop_supplychainx",
    }
    if identity.bearer_token:
        headers["Authorization"] = f"Bearer {identity.bearer_token}"

    req_body = {
        "model": settings.MODEL_GATEWAY_DEFAULT_MODEL,
        "messages": [
            {
                "role": "system",
                "content": "You are an enterprise supply chain risk analyst. Provide concise root-cause attribution and actionable mitigations.",
            },
            {"role": "user", "content": redacted_prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 400,
    }

    client_kwargs: dict[str, Any] = {
        "timeout": settings.MODEL_GATEWAY_TIMEOUT_SECONDS,
        "trust_env": False,
        "follow_redirects": False,
    }
    if _model_gateway_transport_override is not None:
        client_kwargs["transport"] = _model_gateway_transport_override
        client_kwargs["base_url"] = clean_url
        url = "/api/v1/ai/chat/completions"
    else:
        url = f"{clean_url}/api/v1/ai/chat/completions"

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.post(url, json=req_body, headers=headers)
        if resp.status_code != 200:
            return None
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return None
        content = str((choices[0].get("message") or {}).get("content") or "").strip()
        model_used = str(data.get("model") or settings.MODEL_GATEWAY_DEFAULT_MODEL)
        if not content:
            return None
        return content, model_used
    except Exception:
        return None


async def create_risk_assessment(
    session: AsyncSession,
    identity: SCXIdentity,
    payload: RiskAssessmentCreateRequest,
) -> dict[str, Any]:
    """Run risk attribution: short read txn + commit -> PII redaction -> optional M3 call -> short write txn."""
    # Phase 1: Short read transaction to gather context metrics
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    raw_context: dict[str, Any] = {
        "target_type": payload.target_type,
        "target_id": payload.target_id,
        "event_category": payload.event_category,
        "delay_days": payload.delay_days,
        "defect_rate_pct": payload.defect_rate_pct,
        "context_notes": payload.context_notes,
        "extra_signals": payload.extra_signals,
    }

    if payload.target_type == "SUPPLIER":
        try:
            sup_uuid = UUID(payload.target_id)
            sup = (
                await session.execute(
                    select(Supplier).where(Supplier.tenant_id == identity.tenant_id, Supplier.id == sup_uuid)
                )
            ).scalar_one_or_none()
            if sup is not None:
                raw_context.update(
                    {
                        "supplier_code": sup.supplier_code,
                        "supplier_name": sup.name,
                        "supplier_status": sup.status,
                        "qualification_score": str(sup.qualification_score),
                        "contact_email": sup.contact_email,
                        "contact_phone": sup.contact_phone,
                        "bank_account": sup.bank_account,
                    }
                )
        except ValueError:
            pass
    elif payload.target_type == "PURCHASE_ORDER":
        try:
            po_uuid = UUID(payload.target_id)
            po = (
                await session.execute(
                    select(PurchaseOrder).where(PurchaseOrder.tenant_id == identity.tenant_id, PurchaseOrder.id == po_uuid)
                )
            ).scalar_one_or_none()
            if po is not None:
                raw_context.update(
                    {
                        "po_number": po.po_number,
                        "currency": po.currency,
                        "total_amount": str(po.total_amount),
                        "po_status": po.status,
                        "po_notes": po.notes,
                    }
                )
        except ValueError:
            pass

    open_alerts = (
        await session.execute(
            select(InventoryAlert).where(
                InventoryAlert.tenant_id == identity.tenant_id,
                InventoryAlert.status == "OPEN",
            )
        )
    ).scalars().all()
    raw_context["open_alerts_count"] = len(open_alerts)

    # Mandatory short-transaction commit BEFORE outbound HTTP I/O
    await session.commit()

    # Phase 2: Mandatory PII redaction via `eaop_platform_core.redaction` BEFORE any AI egress
    redacted_context = mask_pii_dict(raw_context)
    redacted_prompt = redact_sensitive_text(
        f"Analyze supply chain risk event ({payload.event_category}) for {payload.target_type}={payload.target_id}. "
        f"Redacted context: {json.dumps(redacted_context, ensure_ascii=False, sort_keys=True)}"
    )

    # Always compute deterministic baseline risk score & recommendations
    det_score, det_severity, det_summary, det_recs = _deterministic_risk_engine(payload, redacted_context)

    source_mode = "DETERMINISTIC_FALLBACK"
    model_used = "deterministic-rules-v1"
    attribution_summary = det_summary

    if payload.use_model_gateway:
        gw_result = await _call_model_gateway_attribution(identity, redacted_prompt)
        if gw_result is not None:
            gw_content, gw_model = gw_result
            source_mode = "MODEL_GATEWAY"
            model_used = gw_model
            attribution_summary = redact_sensitive_text(gw_content)

    # Phase 3: Short write transaction to persist assessment & audit event
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    assessment = RiskAssessment(
        tenant_id=identity.tenant_id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        event_category=payload.event_category,
        severity=det_severity,
        risk_score=det_score,
        source_mode=source_mode,
        model_used=model_used,
        redacted_prompt_summary=redacted_prompt[:2000],
        attribution_summary=attribution_summary,
        recommendations_json=det_recs,
        metrics_snapshot_json=redacted_context,
        created_by=identity.user_id,
        trace_id=identity.trace_id,
        created_at=utcnow(),
    )
    session.add(assessment)
    record_audit_event(
        session,
        identity,
        event_type="RISK_ASSESSMENT_CREATED",
        resource_type="risk_assessment",
        resource_id=f"{payload.target_type}:{payload.target_id}",
        decision=det_severity,
        details={
            "event_category": payload.event_category,
            "source_mode": source_mode,
            "risk_score": str(det_score),
        },
    )
    SCX_RISK_ASSESSMENTS_TOTAL.labels(source_mode=source_mode, severity=det_severity).inc()
    await session.commit()
    await session.refresh(assessment)
    return serialize_risk_assessment(assessment)


async def list_risk_assessments(
    session: AsyncSession,
    identity: SCXIdentity,
    *,
    target_type: str | None = None,
    severity: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(RiskAssessment)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(RiskAssessment.tenant_id == identity.tenant_id)
    if target_type:
        stmt = stmt.where(RiskAssessment.target_type == target_type.strip().upper())
    if severity:
        stmt = stmt.where(RiskAssessment.severity == severity.strip().upper())
    rows = (
        await session.execute(stmt.order_by(RiskAssessment.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_risk_assessment(r) for r in rows]
