"""Alert rule management and real-time threshold evaluation service (SSRF-guarded + Redis cooldown)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ObsErrorCode, ValidationError
from app.core.iam_auth import ObsIdentity
from app.core.ids import utcnow
from app.core.redaction import sanitize_obs_payload, sanitize_obs_text, sanitize_url_no_userinfo
from app.core.redis_client import get_redis_store
from app.core.rls import bind_rls_context
from app.models.observability import AIObsAlertEvent, AIObsAlertRule, AIObsCostLedger, AIObsTraceSpan
from app.schemas.observability import AlertRuleCreateRequest, AlertRuleUpdateRequest
from app.services.observability_service import compute_percentile, q6, resolve_scope_tenant_filter
from app.telemetry.metrics import ALERTS_TRIGGERED_TOTAL

attach_monorepo_packages()

from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402


def _validate_webhook_url(webhook_url: str | None) -> str | None:
    if not webhook_url:
        return None
    settings = get_settings()
    try:
        validate_endpoint_url(
            webhook_url.strip(),
            allowed_hosts=settings.ssrf_allowed_hosts_list,
            resolve_dns=settings.SSRF_RESOLVE_DNS,
        )
    except SSRFBlockedError as exc:
        raise ValidationError(f"Webhook URL blocked by SSRF guard: {exc}", code=ObsErrorCode.SSRF_BLOCKED) from exc
    return sanitize_url_no_userinfo(webhook_url.strip())


def _serialize_rule(rule: AIObsAlertRule) -> dict[str, Any]:
    return {
        "id": str(rule.id),
        "tenant_id": str(rule.tenant_id),
        "rule_code": rule.rule_code,
        "name": rule.name,
        "description": rule.description,
        "metric_type": rule.metric_type,
        "source_module": rule.source_module,
        "threshold_value": str(q6(rule.threshold_value)),
        "currency": rule.currency,
        "window_minutes": rule.window_minutes,
        "severity": rule.severity,
        "cooldown_seconds": rule.cooldown_seconds,
        "webhook_url": sanitize_url_no_userinfo(rule.webhook_url or "") or None,
        "enabled": rule.enabled,
        "created_at": rule.created_at.isoformat(),
        "updated_at": rule.updated_at.isoformat(),
    }


def _serialize_event(ev: AIObsAlertEvent) -> dict[str, Any]:
    return {
        "id": str(ev.id),
        "tenant_id": str(ev.tenant_id),
        "rule_id": str(ev.rule_id) if ev.rule_id else None,
        "rule_code": ev.rule_code,
        "trace_id": ev.trace_id,
        "severity": ev.severity,
        "metric_type": ev.metric_type,
        "source_module": ev.source_module,
        "observed_value": str(q6(ev.observed_value)),
        "threshold_value": str(q6(ev.threshold_value)),
        "currency": ev.currency,
        "status": ev.status,
        "summary_redacted": ev.summary_redacted,
        "details_redacted": ev.details_redacted,
        "created_at": ev.created_at.isoformat(),
    }


async def create_alert_rule(
    session: AsyncSession,
    identity: ObsIdentity,
    req: AlertRuleCreateRequest,
) -> dict[str, Any]:
    if identity.is_hq_supervisory:
        raise ForbiddenError("HQ supervisory session is strictly read-only and cannot create alert rules")
    if req.metric_type == "DAILY_COST_DECIMAL" and not req.currency:
        raise ValidationError("currency is required for DAILY_COST_DECIMAL alert rules")

    safe_webhook = _validate_webhook_url(req.webhook_url)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=False)

    existing = (
        await session.execute(
            select(AIObsAlertRule).where(
                AIObsAlertRule.tenant_id == identity.tenant_id,
                AIObsAlertRule.rule_code == req.rule_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Alert rule '{req.rule_code}' already exists for this tenant")

    now = utcnow()
    rule = AIObsAlertRule(
        tenant_id=identity.tenant_id,
        rule_code=req.rule_code.strip(),
        name=sanitize_obs_text(req.name, max_len=128),
        description=sanitize_obs_text(req.description, max_len=1024),
        metric_type=req.metric_type,
        source_module=req.source_module,
        threshold_value=q6(req.threshold_value),
        currency=req.currency.strip().upper() if req.currency else None,
        window_minutes=int(req.window_minutes),
        severity=req.severity,
        cooldown_seconds=int(req.cooldown_seconds),
        webhook_url=safe_webhook,
        enabled=req.enabled,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return _serialize_rule(rule)


async def list_alert_rules(
    session: AsyncSession,
    identity: ObsIdentity,
    *,
    target_tenant_id: UUID | None = None,
) -> dict[str, Any]:
    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    stmt = select(AIObsAlertRule).order_by(desc(AIObsAlertRule.created_at))
    if effective_tid is not None:
        stmt = stmt.where(AIObsAlertRule.tenant_id == effective_tid)
    rules = list((await session.execute(stmt)).scalars().all())
    return {"total": len(rules), "items": [_serialize_rule(r) for r in rules]}


async def update_alert_rule(
    session: AsyncSession,
    identity: ObsIdentity,
    rule_id: UUID,
    req: AlertRuleUpdateRequest,
) -> dict[str, Any]:
    if identity.is_hq_supervisory:
        raise ForbiddenError("HQ supervisory session is strictly read-only and cannot update alert rules")
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=False)

    rule = (
        await session.execute(
            select(AIObsAlertRule).where(
                AIObsAlertRule.id == rule_id,
                AIObsAlertRule.tenant_id == identity.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise NotFoundError(f"Alert rule '{rule_id}' not found")

    if req.name is not None:
        rule.name = sanitize_obs_text(req.name, max_len=128)
    if req.description is not None:
        rule.description = sanitize_obs_text(req.description, max_len=1024)
    if req.threshold_value is not None:
        rule.threshold_value = q6(req.threshold_value)
    if req.window_minutes is not None:
        rule.window_minutes = int(req.window_minutes)
    if req.severity is not None:
        rule.severity = req.severity
    if req.cooldown_seconds is not None:
        rule.cooldown_seconds = int(req.cooldown_seconds)
    if req.webhook_url is not None:
        rule.webhook_url = _validate_webhook_url(req.webhook_url)
    if req.enabled is not None:
        rule.enabled = req.enabled
    rule.updated_at = utcnow()

    await session.commit()
    await session.refresh(rule)
    return _serialize_rule(rule)


async def evaluate_alerts(
    session: AsyncSession,
    identity: ObsIdentity,
) -> dict[str, Any]:
    if identity.is_hq_supervisory:
        raise ForbiddenError("HQ supervisory session is strictly read-only and cannot trigger alert mutations")
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=False)

    rules = list(
        (
            await session.execute(
                select(AIObsAlertRule).where(
                    AIObsAlertRule.tenant_id == identity.tenant_id,
                    AIObsAlertRule.enabled.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )

    now = utcnow()
    prefix = get_settings().REDIS_KEY_PREFIX
    triggered: list[dict[str, Any]] = []
    suppressed_count = 0

    for rule in rules:
        since = now - timedelta(minutes=rule.window_minutes)
        observed: Decimal | None = None

        if rule.metric_type == "DAILY_COST_DECIMAL":
            today = now.date()
            l_stmt = select(AIObsCostLedger).where(
                AIObsCostLedger.tenant_id == identity.tenant_id,
                AIObsCostLedger.billing_date == today,
                AIObsCostLedger.currency == (rule.currency or "USD"),
            )
            if rule.source_module:
                l_stmt = l_stmt.where(AIObsCostLedger.source_module == rule.source_module)
            l_rows = list((await session.execute(l_stmt)).scalars().all())
            observed = q6(sum((q6(x.total_cost) for x in l_rows), Decimal("0.000000")))
        else:
            s_stmt = select(AIObsTraceSpan).where(
                AIObsTraceSpan.tenant_id == identity.tenant_id,
                AIObsTraceSpan.created_at >= since,
            )
            if rule.source_module:
                s_stmt = s_stmt.where(AIObsTraceSpan.source_module == rule.source_module)
            spans = list((await session.execute(s_stmt)).scalars().all())
            if not spans:
                continue

            if rule.metric_type == "LATENCY_P95_MS":
                observed = q6(compute_percentile([s.latency_ms for s in spans], 95))
            elif rule.metric_type == "LATENCY_P99_MS":
                observed = q6(compute_percentile([s.latency_ms for s in spans], 99))
            elif rule.metric_type == "ERROR_RATE_PCT":
                errs = sum(1 for s in spans if s.status != "OK")
                observed = q6((errs / len(spans)) * 100.0)
            elif rule.metric_type == "HALLUCINATION_RATE_PCT":
                h_vals = [float(s.hallucination_score) for s in spans if s.hallucination_score is not None]
                if not h_vals:
                    continue
                observed = q6((sum(h_vals) / len(h_vals)) * 100.0)

        if observed is None or observed <= q6(rule.threshold_value):
            continue

        cooldown_key = f"{prefix}alert:cooldown:{identity.tenant_id}:{rule.id}"
        should_fire = await get_redis_store().acquire_alert_cooldown(
            cooldown_key, ttl_seconds=rule.cooldown_seconds
        )
        if not should_fire:
            suppressed_count += 1
            continue

        summary = sanitize_obs_text(
            f"[{rule.severity}] {rule.rule_code}: {rule.metric_type}={observed} exceeded threshold {q6(rule.threshold_value)}",
            max_len=512,
        )
        details = sanitize_obs_payload(
            {
                "rule_code": rule.rule_code,
                "metric_type": rule.metric_type,
                "source_module": rule.source_module,
                "window_minutes": rule.window_minutes,
                "observed_value": str(observed),
                "threshold_value": str(q6(rule.threshold_value)),
                "currency": rule.currency,
            }
        )
        ev = AIObsAlertEvent(
            tenant_id=identity.tenant_id,
            rule_id=rule.id,
            rule_code=rule.rule_code,
            trace_id=identity.trace_id or f"alert_{rule.rule_code}",
            severity=rule.severity,
            metric_type=rule.metric_type,
            source_module=rule.source_module,
            observed_value=observed,
            threshold_value=q6(rule.threshold_value),
            currency=rule.currency,
            status="TRIGGERED",
            summary_redacted=summary,
            details_redacted=details if isinstance(details, dict) else {},
            triggered_by=identity.user_id,
            created_at=now,
        )
        session.add(ev)
        await session.flush()
        ALERTS_TRIGGERED_TOTAL.labels(metric_type=rule.metric_type, severity=rule.severity).inc()
        triggered.append(_serialize_event(ev))

    await session.commit()
    return {
        "evaluated_rules": len(rules),
        "triggered_count": len(triggered),
        "suppressed_by_cooldown": suppressed_count,
        "triggered_events": triggered,
    }


async def list_alert_events(
    session: AsyncSession,
    identity: ObsIdentity,
    *,
    severity: str | None = None,
    metric_type: str | None = None,
    target_tenant_id: UUID | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    stmt = select(AIObsAlertEvent).order_by(desc(AIObsAlertEvent.created_at)).limit(max(1, min(limit, 200)))
    if effective_tid is not None:
        stmt = stmt.where(AIObsAlertEvent.tenant_id == effective_tid)
    if severity:
        stmt = stmt.where(AIObsAlertEvent.severity == severity.strip().upper())
    if metric_type:
        stmt = stmt.where(AIObsAlertEvent.metric_type == metric_type.strip().upper())

    events = list((await session.execute(stmt)).scalars().all())
    return {"total": len(events), "items": [_serialize_event(e) for e in events]}
