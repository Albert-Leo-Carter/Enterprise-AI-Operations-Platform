"""Domain 4B: AI Asset Utilization & Residual Value Insights (`/api/v1/assetx/ai-insights`).

Safety & Transaction Discipline:
1. Phase 1: Short read transaction gathers asset ledger, depreciation history, assignments, and inventory discrepancies,
   then executes `await session.commit()` BEFORE any outbound HTTP I/O.
2. Phase 2: Mandatory `eaop_platform_core.redaction` PII/secret scrubbing + SSRF validation before M3 Model Gateway call.
   Uses `httpx.AsyncClient(trust_env=False, follow_redirects=False)`.
   If M3 is unconfigured, unreachable, or returns non-200 -> seamless `DETERMINISTIC_FALLBACK`.
3. Phase 3: Short write transaction persists `assetx_ai_insights` and append-only `assetx_audit_events`.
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
from app.core.errors import AssetXErrorCode, BadRequestError
from app.core.iam_auth import AssetXIdentity
from app.core.ids import utcnow
from app.core.money import ZERO6, to_decimal6
from app.core.rls import bind_rls_context
from app.models.assetx_models import (
    AIInsight,
    AssetAssignment,
    DepreciationEntry,
    EnterpriseAsset,
    InventoryCount,
)
from app.schemas.ai_insights import AIInsightCreateRequest
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import ASSETX_AI_INSIGHTS_TOTAL

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict, redact_sensitive_text  # noqa: E402
from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402

_model_gateway_transport_override: httpx.AsyncBaseTransport | None = None


def set_model_gateway_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _model_gateway_transport_override
    _model_gateway_transport_override = transport


def serialize_ai_insight(ins: AIInsight) -> dict[str, Any]:
    return {
        "id": str(ins.id),
        "tenant_id": str(ins.tenant_id),
        "target_type": ins.target_type,
        "target_id": ins.target_id,
        "insight_type": ins.insight_type,
        "utilization_rating": ins.utilization_rating,
        "estimated_residual_value": f"{to_decimal6(ins.estimated_residual_value):.6f}",
        "currency": ins.currency,
        "confidence_score": f"{Decimal(str(ins.confidence_score)):.2f}",
        "source_mode": ins.source_mode,
        "model_used": ins.model_used,
        "redacted_prompt_summary": ins.redacted_prompt_summary,
        "insight_summary": ins.insight_summary,
        "analysis_report": ins.analysis_report_json,
        "recommendations": ins.recommendations_json,
        "asset_snapshot": ins.asset_snapshot_json,
        "created_by": str(ins.created_by),
        "trace_id": ins.trace_id,
        "created_at": ins.created_at.isoformat(),
    }


def _deterministic_assetx_engine(
    payload: AIInsightCreateRequest,
    redacted_context: dict[str, Any],
) -> tuple[str, Decimal, str, Decimal, str, dict[str, Any], list[str]]:
    """Offline deterministic asset utilization & residual value engine."""
    status = str(redacted_context.get("asset_status") or "IN_USE").upper()
    currency = str(redacted_context.get("currency") or "CNY").upper()
    acq_cost = to_decimal6(redacted_context.get("acquisition_cost") or "0")
    salvage_val = to_decimal6(redacted_context.get("salvage_value") or "0")
    nbv = to_decimal6(redacted_context.get("net_book_value") or "0")
    discrepancy_count = int(redacted_context.get("open_discrepancy_count") or 0)
    assignment_count = int(redacted_context.get("assignment_count") or 0)

    utilization_rating = "OPTIMAL"
    confidence = Decimal("82.00")
    findings: list[str] = []
    recs: list[str] = []

    # Residual value heuristic: blend NBV and salvage floor depending on asset status
    if status == "DISPOSED":
        utilization_rating = "END_OF_LIFE"
        est_residual = ZERO6
        confidence = Decimal("95.00")
        findings.append("Asset is already in irreversible DISPOSED state")
        recs.append("Archive historical depreciation and disposal receipt for statutory audit retention")
    elif status == "IDLE":
        utilization_rating = "IDLE_RISK"
        est_residual = max(salvage_val, to_decimal6(nbv * Decimal("0.85")))
        confidence = Decimal("88.50")
        findings.append("Asset is currently IDLE; carrying depreciation without operational output")
        recs.append("Initiate cross-department transfer to active cost center or evaluate secondary-market sale")
    elif status == "MAINTENANCE":
        utilization_rating = "UNDERUTILIZED"
        est_residual = max(salvage_val, to_decimal6(nbv * Decimal("0.80")))
        confidence = Decimal("84.00")
        findings.append("Asset is in MAINTENANCE status; verify repair-vs-replace break-even threshold")
        recs.append("Compare cumulative maintenance spend against remaining net book value")
    else:
        if acq_cost > ZERO6 and nbv <= to_decimal6(salvage_val * Decimal("1.15")):
            utilization_rating = "END_OF_LIFE"
            est_residual = salvage_val
            confidence = Decimal("87.00")
            findings.append("Asset net book value has converged near statutory salvage floor")
            recs.append("Include asset in upcoming CapEx replacement plan")
        else:
            utilization_rating = "OPTIMAL"
            est_residual = max(salvage_val, to_decimal6(nbv * Decimal("0.92")))
            findings.append(f"Asset is actively IN_USE with {assignment_count} recorded custodian assignments")
            recs.append("Maintain scheduled monthly depreciation and annual physical barcode verification")

    if discrepancy_count > 0:
        findings.append(f"{discrepancy_count} unreconciled physical inventory discrepancies detected")
        recs.append("Resolve open inventory count discrepancies before fiscal period close")
        if utilization_rating == "OPTIMAL":
            utilization_rating = "UNDERUTILIZED"

    summary = (
        f"[Deterministic AssetX Insight | {utilization_rating} | est_residual={est_residual:.6f} {currency} | "
        f"conf={confidence:.2f}%] " + "; ".join(findings)
    )
    report = {
        "insight_type": payload.insight_type,
        "utilization_rating": utilization_rating,
        "estimated_residual_value": f"{est_residual:.6f}",
        "currency": currency,
        "findings": findings,
    }
    return utilization_rating, est_residual, currency, confidence, summary, report, recs


async def _call_model_gateway(
    identity: AssetXIdentity,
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
            code=AssetXErrorCode.SSRF_BLOCKED,
        ) from exc

    headers = {
        "X-Trace-Id": identity.trace_id,
        "X-EAOP-App-Id": "eaop_assetx",
    }
    if identity.bearer_token:
        headers["Authorization"] = f"Bearer {identity.bearer_token}"

    req_body = {
        "model": settings.MODEL_GATEWAY_DEFAULT_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an enterprise fixed-asset lifecycle and financial valuation analyst. "
                    "Provide concise asset utilization and residual value recommendations."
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


async def create_ai_insight(
    session: AsyncSession,
    identity: AssetXIdentity,
    payload: AIInsightCreateRequest,
) -> dict[str, Any]:
    """Run AI asset utilization & residual value analysis with short-txn commit + mandatory PII redaction."""
    # Phase 1: Short read transaction
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    raw_context: dict[str, Any] = {
        "target_type": payload.target_type,
        "target_id": payload.target_id,
        "insight_type": payload.insight_type,
        "context_notes": payload.context_notes,
        "extra_signals": payload.extra_signals,
    }

    asset_uuid: UUID | None = None
    if payload.target_type == "ASSET":
        try:
            asset_uuid = UUID(payload.target_id)
        except ValueError:
            asset_uuid = None

    if asset_uuid is not None:
        asset = (
            await session.execute(
                select(EnterpriseAsset).where(
                    EnterpriseAsset.tenant_id == identity.tenant_id,
                    EnterpriseAsset.id == asset_uuid,
                )
            )
        ).scalar_one_or_none()
        if asset is not None:
            raw_context.update(
                {
                    "asset_code": asset.asset_code,
                    "asset_name": asset.asset_name,
                    "asset_type": asset.asset_type,
                    "asset_status": asset.status,
                    "department_code": asset.department_code,
                    "custodian_name": asset.custodian_name,
                    "custodian_email": asset.custodian_email,
                    "custodian_phone": asset.custodian_phone,
                    "currency": asset.currency,
                    "acquisition_cost": f"{to_decimal6(asset.acquisition_cost):.6f}",
                    "salvage_value": f"{to_decimal6(asset.salvage_value):.6f}",
                    "accumulated_depreciation": f"{to_decimal6(asset.accumulated_depreciation):.6f}",
                    "net_book_value": f"{to_decimal6(asset.net_book_value):.6f}",
                    "useful_life_months": asset.useful_life_months,
                    "depreciation_method": asset.depreciation_method,
                }
            )
        dep_entries = (
            await session.execute(
                select(DepreciationEntry)
                .where(
                    DepreciationEntry.tenant_id == identity.tenant_id,
                    DepreciationEntry.asset_id == asset_uuid,
                )
                .order_by(DepreciationEntry.created_at.desc())
                .limit(6)
            )
        ).scalars().all()
        raw_context["recent_depreciation_entries"] = [
            {
                "fiscal_period": e.fiscal_period,
                "depreciation_amount": f"{to_decimal6(e.depreciation_amount):.6f}",
                "closing_nbv": f"{to_decimal6(e.closing_nbv):.6f}",
            }
            for e in dep_entries
        ]
        assignments = (
            await session.execute(
                select(AssetAssignment).where(
                    AssetAssignment.tenant_id == identity.tenant_id,
                    AssetAssignment.asset_id == asset_uuid,
                )
            )
        ).scalars().all()
        raw_context["assignment_count"] = len(assignments)

    disc_stmt = select(InventoryCount).where(
        InventoryCount.tenant_id == identity.tenant_id,
        InventoryCount.reconciled.is_(False),
    )
    if asset_uuid is not None:
        disc_stmt = disc_stmt.where(InventoryCount.asset_id == asset_uuid)
    open_discs = (await session.execute(disc_stmt)).scalars().all()
    raw_context["open_discrepancy_count"] = len(open_discs)

    # Mandatory short-transaction commit BEFORE outbound HTTP I/O
    await session.commit()

    # Phase 2: Mandatory PII/secret redaction via `eaop_platform_core.redaction` BEFORE any AI egress
    redacted_context = mask_pii_dict(raw_context)
    redacted_prompt = redact_sensitive_text(
        f"Analyze enterprise asset utilization and residual value ({payload.insight_type}) for "
        f"{payload.target_type}={payload.target_id}. "
        f"Redacted context: {json.dumps(redacted_context, ensure_ascii=False, sort_keys=True)}"
    )

    (
        util_rating,
        est_residual,
        currency,
        confidence,
        det_summary,
        report,
        det_recs,
    ) = _deterministic_assetx_engine(payload, redacted_context)

    source_mode = "DETERMINISTIC_FALLBACK"
    model_used = "deterministic-assetx-rules-v1"
    insight_summary = det_summary

    if payload.use_model_gateway:
        gw_result = await _call_model_gateway(identity, redacted_prompt)
        if gw_result is not None:
            gw_content, gw_model = gw_result
            source_mode = "MODEL_GATEWAY"
            model_used = gw_model
            insight_summary = redact_sensitive_text(gw_content)

    # Phase 3: Short write transaction
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    ins = AIInsight(
        tenant_id=identity.tenant_id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        insight_type=payload.insight_type,
        utilization_rating=util_rating,
        estimated_residual_value=est_residual,
        currency=currency,
        confidence_score=confidence,
        source_mode=source_mode,
        model_used=model_used,
        redacted_prompt_summary=redacted_prompt[:2000],
        insight_summary=insight_summary,
        analysis_report_json=report,
        recommendations_json=det_recs,
        asset_snapshot_json=redacted_context,
        created_by=identity.user_id,
        trace_id=identity.trace_id,
        created_at=utcnow(),
    )
    session.add(ins)
    record_audit_event(
        session,
        identity,
        event_type="AI_INSIGHT_CREATED",
        resource_type="ai_insight",
        resource_id=f"{payload.target_type}:{payload.target_id}",
        decision=util_rating,
        details={
            "insight_type": payload.insight_type,
            "source_mode": source_mode,
            "utilization_rating": util_rating,
            "estimated_residual_value": f"{est_residual:.6f}",
            "currency": currency,
        },
    )
    ASSETX_AI_INSIGHTS_TOTAL.labels(source_mode=source_mode, utilization_rating=util_rating).inc()
    await session.commit()
    await session.refresh(ins)
    return serialize_ai_insight(ins)


async def list_ai_insights(
    session: AsyncSession,
    identity: AssetXIdentity,
    *,
    target_type: str | None = None,
    utilization_rating: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AIInsight)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AIInsight.tenant_id == identity.tenant_id)
    if target_type:
        stmt = stmt.where(AIInsight.target_type == target_type.strip().upper())
    if utilization_rating:
        stmt = stmt.where(AIInsight.utilization_rating == utilization_rating.strip().upper())
    rows = (
        await session.execute(stmt.order_by(AIInsight.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_ai_insight(r) for r in rows]
