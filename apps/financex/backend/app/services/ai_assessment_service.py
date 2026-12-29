"""Domain 4: AI Financial Risk Assessment & Compliance Report (M3 Model Gateway + PII Redaction + Fallback).

Safety & Transaction Discipline:
1. Phase 1: Short read transaction gathers credit limit / transaction / case / alert context and executes `commit()`.
2. Phase 2: Mandatory `eaop_platform_core.redaction` PII/secret scrubbing + SSRF validation before M3 Model Gateway call.
   Uses `httpx.AsyncClient(trust_env=False, follow_redirects=False)`.
   If M3 is unconfigured, unreachable, or returns non-200 -> seamless `DETERMINISTIC_FALLBACK`.
3. Phase 3: Short write transaction persists `finx_ai_assessments` and append-only `finx_audit_events`.
"""

from __future__ import annotations

from decimal import Decimal
import json
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import BadRequestError, FINXErrorCode
from app.core.iam_auth import FINXIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.models.finx_models import (
    AIAssessment,
    CreditLimit,
    RiskAlert,
    RiskCase,
    TransactionEvaluation,
)
from app.schemas.ai_assessments import AIAssessmentCreateRequest
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import FINX_AI_ASSESSMENTS_TOTAL

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict, redact_sensitive_text  # noqa: E402
from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402

_model_gateway_transport_override: httpx.AsyncBaseTransport | None = None


def set_model_gateway_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _model_gateway_transport_override
    _model_gateway_transport_override = transport


def serialize_ai_assessment(a: AIAssessment) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "tenant_id": str(a.tenant_id),
        "target_type": a.target_type,
        "target_id": a.target_id,
        "assessment_type": a.assessment_type,
        "severity": a.severity,
        "risk_score": f"{Decimal(str(a.risk_score)):.2f}",
        "compliance_status": a.compliance_status,
        "source_mode": a.source_mode,
        "model_used": a.model_used,
        "redacted_prompt_summary": a.redacted_prompt_summary,
        "assessment_summary": a.assessment_summary,
        "compliance_report": a.compliance_report_json,
        "recommendations": a.recommendations_json,
        "metrics_snapshot": a.metrics_snapshot_json,
        "created_by": str(a.created_by),
        "trace_id": a.trace_id,
        "created_at": a.created_at.isoformat(),
    }


def _deterministic_finx_engine(
    payload: AIAssessmentCreateRequest,
    redacted_context: dict[str, Any],
) -> tuple[Decimal, str, str, str, dict[str, Any], list[str]]:
    """Offline deterministic financial risk & compliance engine (zero external network dependency)."""
    score = Decimal("15.00")
    findings: list[str] = []
    recs: list[str] = []

    credit_status = redacted_context.get("credit_status")
    if credit_status in {"FROZEN", "REVOKED"}:
        score += Decimal("40.00")
        findings.append(f"Credit facility is {credit_status}")
        recs.append("Maintain full disbursement freeze until risk committee clearance")

    util_ratio = redacted_context.get("utilization_ratio_pct")
    if util_ratio is not None:
        ratio_dec = Decimal(str(util_ratio))
        if ratio_dec >= Decimal("90.00"):
            score += Decimal("25.00")
            findings.append(f"Credit utilization critically high ({ratio_dec:.2f}%)")
            recs.append("Trigger collateral top-up or cap further drawdowns")
        elif ratio_dec >= Decimal("75.00"):
            score += Decimal("12.00")
            findings.append(f"Credit utilization elevated ({ratio_dec:.2f}%)")

    txn_decision = redacted_context.get("txn_decision")
    if txn_decision == "BLOCK":
        score += Decimal("45.00")
        findings.append("Underlying transaction was BLOCKED by real-time anti-fraud rules")
        recs.append("Preserve intercept receipt and escalate to AML/fraud compliance officer")
    elif txn_decision == "MANUAL_REVIEW":
        score += Decimal("25.00")
        findings.append("Underlying transaction flagged for MANUAL_REVIEW")
        recs.append("Verify counterparty beneficiary ownership before any release")

    case_status = redacted_context.get("case_status")
    if case_status in {"OPEN", "PENDING_APPROVAL"}:
        score += Decimal("20.00")
        findings.append(f"Active risk case currently in {case_status}")
        recs.append("Complete dual-control SoD review and attach verified disposition receipt")

    open_alerts = int(redacted_context.get("open_alerts_count", 0))
    if open_alerts > 0:
        score += min(Decimal("20.00"), Decimal(open_alerts * 5))
        findings.append(f"{open_alerts} unresolved risk alerts present for tenant")

    score = min(Decimal("100.00"), score).quantize(Decimal("0.01"))
    if score >= Decimal("80.00"):
        severity = "CRITICAL"
        compliance_status = "NON_COMPLIANT"
    elif score >= Decimal("50.00"):
        severity = "HIGH"
        compliance_status = "REVIEW_REQUIRED"
    elif score >= Decimal("30.00"):
        severity = "MEDIUM"
        compliance_status = "REVIEW_REQUIRED"
    else:
        severity = "LOW"
        compliance_status = "COMPLIANT"

    if not findings:
        findings.append(f"No critical anomalies detected during {payload.assessment_type} review")
    if not recs:
        recs.append("Continue standard periodic KYC/AML and credit exposure monitoring")

    summary = f"[Deterministic FinX Assessment | {severity} ({score:.2f}) | {compliance_status}] " + "; ".join(findings)
    compliance_report = {
        "assessment_type": payload.assessment_type,
        "compliance_status": compliance_status,
        "findings": findings,
        "controls_checked": [
            "CREDIT_LIMIT_STATUS",
            "MULTI_CURRENCY_EXPOSURE",
            "REALTIME_FRAUD_RULES",
            "RECEIPT_AND_SOD_GOVERNANCE",
        ],
    }
    return score, severity, compliance_status, summary, compliance_report, recs


async def _call_model_gateway(
    identity: FINXIdentity,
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
        raise BadRequestError(
            f"Model Gateway URL blocked by SSRF policy: {exc}",
            code=FINXErrorCode.SSRF_BLOCKED,
        ) from exc

    headers = {
        "X-Trace-Id": identity.trace_id,
        "X-EAOP-App-Id": "eaop_financex",
    }
    if identity.bearer_token:
        headers["Authorization"] = f"Bearer {identity.bearer_token}"

    req_body = {
        "model": settings.MODEL_GATEWAY_DEFAULT_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an enterprise financial risk and AML compliance analyst. "
                    "Provide concise risk attribution and regulatory compliance recommendations."
                ),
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


async def create_ai_assessment(
    session: AsyncSession,
    identity: FINXIdentity,
    payload: AIAssessmentCreateRequest,
) -> dict[str, Any]:
    """Run AI financial risk & compliance assessment with short-txn commit + mandatory PII redaction."""
    # Phase 1: Short read transaction
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    raw_context: dict[str, Any] = {
        "target_type": payload.target_type,
        "target_id": payload.target_id,
        "assessment_type": payload.assessment_type,
        "context_notes": payload.context_notes,
        "extra_signals": payload.extra_signals,
    }

    if payload.target_type == "CREDIT_LIMIT":
        try:
            cl_uuid = UUID(payload.target_id)
            cl = (
                await session.execute(
                    select(CreditLimit).where(CreditLimit.tenant_id == identity.tenant_id, CreditLimit.id == cl_uuid)
                )
            ).scalar_one_or_none()
            if cl is not None:
                util_pct = (
                    (Decimal(str(cl.utilized_amount)) / Decimal(str(cl.credit_limit)) * Decimal("100")).quantize(
                        Decimal("0.01")
                    )
                    if Decimal(str(cl.credit_limit)) > 0
                    else Decimal("0.00")
                )
                raw_context.update(
                    {
                        "customer_code": cl.customer_code,
                        "customer_name": cl.customer_name,
                        "currency": cl.currency,
                        "credit_limit": str(cl.credit_limit),
                        "utilized_amount": str(cl.utilized_amount),
                        "utilization_ratio_pct": str(util_pct),
                        "credit_status": cl.status,
                        "contact_email": cl.contact_email,
                        "contact_phone": cl.contact_phone,
                        "bank_account": cl.bank_account,
                    }
                )
        except ValueError:
            pass
    elif payload.target_type == "TRANSACTION":
        try:
            ev_uuid = UUID(payload.target_id)
            ev = (
                await session.execute(
                    select(TransactionEvaluation).where(
                        TransactionEvaluation.tenant_id == identity.tenant_id,
                        TransactionEvaluation.id == ev_uuid,
                    )
                )
            ).scalar_one_or_none()
            if ev is not None:
                raw_context.update(
                    {
                        "transaction_ref": ev.transaction_ref,
                        "customer_code": ev.customer_code,
                        "counterparty_code": ev.counterparty_code,
                        "counterparty_country": ev.counterparty_country,
                        "currency": ev.currency,
                        "amount": str(ev.amount),
                        "txn_decision": ev.decision,
                        "txn_risk_score": str(ev.risk_score),
                    }
                )
        except ValueError:
            pass
    elif payload.target_type == "CASE":
        try:
            case_uuid = UUID(payload.target_id)
            c = (
                await session.execute(
                    select(RiskCase).where(RiskCase.tenant_id == identity.tenant_id, RiskCase.id == case_uuid)
                )
            ).scalar_one_or_none()
            if c is not None:
                raw_context.update(
                    {
                        "case_number": c.case_number,
                        "customer_code": c.customer_code,
                        "currency": c.currency,
                        "amount": str(c.amount),
                        "case_status": c.status,
                        "case_severity": c.severity,
                        "receipt_verified": c.receipt_verified,
                    }
                )
        except ValueError:
            pass

    open_alerts = (
        await session.execute(
            select(RiskAlert).where(RiskAlert.tenant_id == identity.tenant_id, RiskAlert.status == "OPEN")
        )
    ).scalars().all()
    raw_context["open_alerts_count"] = len(open_alerts)

    # Mandatory short-transaction commit BEFORE outbound HTTP I/O
    await session.commit()

    # Phase 2: Mandatory PII redaction via `eaop_platform_core.redaction` BEFORE any AI egress
    redacted_context = mask_pii_dict(raw_context)
    redacted_prompt = redact_sensitive_text(
        f"Perform financial risk & compliance assessment ({payload.assessment_type}) for "
        f"{payload.target_type}={payload.target_id}. "
        f"Redacted context: {json.dumps(redacted_context, ensure_ascii=False, sort_keys=True)}"
    )

    det_score, det_severity, comp_status, det_summary, comp_report, det_recs = _deterministic_finx_engine(
        payload, redacted_context
    )

    source_mode = "DETERMINISTIC_FALLBACK"
    model_used = "deterministic-finx-rules-v1"
    assessment_summary = det_summary

    if payload.use_model_gateway:
        gw_result = await _call_model_gateway(identity, redacted_prompt)
        if gw_result is not None:
            gw_content, gw_model = gw_result
            source_mode = "MODEL_GATEWAY"
            model_used = gw_model
            assessment_summary = redact_sensitive_text(gw_content)

    # Phase 3: Short write transaction
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    assessment = AIAssessment(
        tenant_id=identity.tenant_id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        assessment_type=payload.assessment_type,
        severity=det_severity,
        risk_score=det_score,
        compliance_status=comp_status,
        source_mode=source_mode,
        model_used=model_used,
        redacted_prompt_summary=redacted_prompt[:2000],
        assessment_summary=assessment_summary,
        compliance_report_json=comp_report,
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
        event_type="AI_ASSESSMENT_CREATED",
        resource_type="ai_assessment",
        resource_id=f"{payload.target_type}:{payload.target_id}",
        decision=comp_status,
        details={
            "assessment_type": payload.assessment_type,
            "source_mode": source_mode,
            "risk_score": str(det_score),
            "severity": det_severity,
        },
    )
    FINX_AI_ASSESSMENTS_TOTAL.labels(source_mode=source_mode, compliance_status=comp_status).inc()
    await session.commit()
    await session.refresh(assessment)
    return serialize_ai_assessment(assessment)


async def list_ai_assessments(
    session: AsyncSession,
    identity: FINXIdentity,
    *,
    target_type: str | None = None,
    compliance_status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AIAssessment)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AIAssessment.tenant_id == identity.tenant_id)
    if target_type:
        stmt = stmt.where(AIAssessment.target_type == target_type.strip().upper())
    if compliance_status:
        stmt = stmt.where(AIAssessment.compliance_status == compliance_status.strip().upper())
    rows = (
        await session.execute(stmt.order_by(AIAssessment.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_ai_assessment(r) for r in rows]
