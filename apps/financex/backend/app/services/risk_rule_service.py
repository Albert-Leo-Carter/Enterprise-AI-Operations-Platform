"""Domain 2: Real-Time Risk Rules, Blacklist & Transaction Anti-Fraud Evaluation.

Capabilities:
- Versioned risk rules (`SINGLE_TXN_LIMIT`, `VELOCITY_WINDOW`, `BLACKLIST`, `CROSS_CURRENCY_COUNTERPARTY`).
- `Idempotency-Key` deduplication (same key + same payload -> replay; same key + different payload -> 409).
- Deterministic risk scoring (0.00-100.00) and decision (`ALLOW` | `MANUAL_REVIEW` | `BLOCK`).
- Abnormal transactions (`MANUAL_REVIEW` / `BLOCK`) automatically open a `RiskAlert` and `RiskCase`.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import BadRequestError, ConflictError, FINXErrorCode
from app.core.iam_auth import FINXIdentity
from app.core.ids import canonical_sha256, new_uuid, utcnow
from app.core.money import normalize_currency, to_decimal6
from app.core.rls import bind_rls_context
from app.models.finx_models import (
    BlacklistEntry,
    CreditLimit,
    RiskAlert,
    RiskCase,
    RiskRule,
    TransactionEvaluation,
)
from app.schemas.risk_rules import (
    BlacklistEntryCreateRequest,
    RiskRuleCreateRequest,
    TransactionEvaluateRequest,
)
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import FINX_CASES_TOTAL, FINX_TXN_EVALUATIONS_TOTAL


def serialize_risk_rule(rule: RiskRule) -> dict[str, Any]:
    return {
        "id": str(rule.id),
        "tenant_id": str(rule.tenant_id),
        "rule_code": rule.rule_code,
        "version": rule.version,
        "name": rule.name,
        "rule_type": rule.rule_type,
        "currency": rule.currency,
        "threshold_amount": f"{to_decimal6(rule.threshold_amount):.6f}" if rule.threshold_amount is not None else None,
        "window_seconds": rule.window_seconds,
        "max_count_in_window": rule.max_count_in_window,
        "score_weight": f"{Decimal(str(rule.score_weight)):.2f}",
        "action_on_hit": rule.action_on_hit,
        "config": rule.config_json,
        "is_active": rule.is_active,
        "created_by": str(rule.created_by),
        "created_at": rule.created_at.isoformat(),
    }


def serialize_blacklist_entry(entry: BlacklistEntry) -> dict[str, Any]:
    return {
        "id": str(entry.id),
        "tenant_id": str(entry.tenant_id),
        "entity_type": entry.entity_type,
        "entity_value": entry.entity_value,
        "reason": entry.reason,
        "severity": entry.severity,
        "is_active": entry.is_active,
        "created_by": str(entry.created_by),
        "created_at": entry.created_at.isoformat(),
    }


def serialize_txn_evaluation(ev: TransactionEvaluation, *, idempotent_replay: bool = False) -> dict[str, Any]:
    return {
        "id": str(ev.id),
        "tenant_id": str(ev.tenant_id),
        "idempotency_key": ev.idempotency_key,
        "idempotent_replay": idempotent_replay,
        "transaction_ref": ev.transaction_ref,
        "customer_code": ev.customer_code,
        "counterparty_code": ev.counterparty_code,
        "counterparty_country": ev.counterparty_country,
        "currency": ev.currency,
        "amount": f"{to_decimal6(ev.amount):.6f}",
        "channel": ev.channel,
        "risk_score": f"{Decimal(str(ev.risk_score)):.2f}",
        "decision": ev.decision,
        "matched_rules": ev.matched_rules_json,
        "credit_limit_id": str(ev.credit_limit_id) if ev.credit_limit_id else None,
        "alert_id": str(ev.alert_id) if ev.alert_id else None,
        "case_id": str(ev.case_id) if ev.case_id else None,
        "evaluated_by": str(ev.evaluated_by),
        "trace_id": ev.trace_id,
        "evaluated_at": ev.evaluated_at.isoformat(),
    }


async def create_or_version_risk_rule(
    session: AsyncSession,
    identity: FINXIdentity,
    payload: RiskRuleCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    code = payload.rule_code.strip().upper()
    ccy = normalize_currency(payload.currency) if payload.currency else None
    threshold = to_decimal6(payload.threshold_amount) if payload.threshold_amount is not None else None

    if payload.rule_type == "SINGLE_TXN_LIMIT" and (ccy is None or threshold is None):
        raise BadRequestError("SINGLE_TXN_LIMIT rule requires both currency and threshold_amount")
    if payload.rule_type == "VELOCITY_WINDOW" and (
        payload.window_seconds is None or payload.max_count_in_window is None
    ):
        raise BadRequestError("VELOCITY_WINDOW rule requires both window_seconds and max_count_in_window")

    existing_versions = (
        await session.execute(
            select(RiskRule)
            .where(RiskRule.tenant_id == identity.tenant_id, RiskRule.rule_code == code)
            .order_by(RiskRule.version.desc())
        )
    ).scalars().all()
    next_version = (existing_versions[0].version + 1) if existing_versions else 1
    now = utcnow()

    if payload.activate:
        for old_rule in existing_versions:
            if old_rule.is_active:
                old_rule.is_active = False
                old_rule.updated_at = now

    rule = RiskRule(
        id=new_uuid(),
        tenant_id=identity.tenant_id,
        rule_code=code,
        version=next_version,
        name=payload.name.strip(),
        rule_type=payload.rule_type,
        currency=ccy,
        threshold_amount=threshold,
        window_seconds=payload.window_seconds,
        max_count_in_window=payload.max_count_in_window,
        score_weight=Decimal(str(payload.score_weight)).quantize(Decimal("0.01")),
        action_on_hit=payload.action_on_hit,
        config_json=dict(payload.config),
        is_active=payload.activate,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(rule)
    record_audit_event(
        session,
        identity,
        event_type="RISK_RULE_VERSIONED",
        resource_type="risk_rule",
        resource_id=f"{code}:v{next_version}",
        decision="ACTIVE" if payload.activate else "INACTIVE",
        details={"rule_type": payload.rule_type, "action_on_hit": payload.action_on_hit, "currency": ccy or ""},
    )
    await session.commit()
    await session.refresh(rule)
    return serialize_risk_rule(rule)


async def list_risk_rules(
    session: AsyncSession,
    identity: FINXIdentity,
    *,
    active_only: bool = True,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(RiskRule)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(RiskRule.tenant_id == identity.tenant_id)
    if active_only:
        stmt = stmt.where(RiskRule.is_active.is_(True))
    rows = (await session.execute(stmt.order_by(RiskRule.rule_code.asc(), RiskRule.version.desc()))).scalars().all()
    return [serialize_risk_rule(r) for r in rows]


async def create_blacklist_entry(
    session: AsyncSession,
    identity: FINXIdentity,
    payload: BlacklistEntryCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    val = payload.entity_value.strip().upper()
    existing = (
        await session.execute(
            select(BlacklistEntry).where(
                BlacklistEntry.tenant_id == identity.tenant_id,
                BlacklistEntry.entity_type == payload.entity_type,
                BlacklistEntry.entity_value == val,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.is_active = True
        existing.reason = payload.reason.strip()
        existing.severity = payload.severity
        await session.commit()
        await session.refresh(existing)
        return serialize_blacklist_entry(existing)

    entry = BlacklistEntry(
        id=new_uuid(),
        tenant_id=identity.tenant_id,
        entity_type=payload.entity_type,
        entity_value=val,
        reason=payload.reason.strip(),
        severity=payload.severity,
        is_active=True,
        created_by=identity.user_id,
        created_at=utcnow(),
    )
    session.add(entry)
    record_audit_event(
        session,
        identity,
        event_type="BLACKLIST_ENTRY_ADDED",
        resource_type="blacklist",
        resource_id=f"{payload.entity_type}:{val}",
        decision=payload.severity,
        details={"reason": payload.reason.strip()},
    )
    await session.commit()
    await session.refresh(entry)
    return serialize_blacklist_entry(entry)


async def list_blacklist_entries(session: AsyncSession, identity: FINXIdentity) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(BlacklistEntry).where(BlacklistEntry.is_active.is_(True))
    if not identity.is_hq_supervisory:
        stmt = stmt.where(BlacklistEntry.tenant_id == identity.tenant_id)
    rows = (await session.execute(stmt.order_by(BlacklistEntry.created_at.desc()))).scalars().all()
    return [serialize_blacklist_entry(r) for r in rows]


async def evaluate_transaction(
    session: AsyncSession,
    identity: FINXIdentity,
    payload: TransactionEvaluateRequest,
    *,
    header_idempotency_key: str | None = None,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    settings = get_settings()
    ccy = normalize_currency(payload.currency)
    amt = to_decimal6(payload.amount)
    cust_code = payload.customer_code.strip().upper()
    cp_code = payload.counterparty_code.strip().upper()
    cp_country = payload.counterparty_country.strip().upper()
    acct_no = payload.account_no.strip().upper()
    txn_ref = payload.transaction_ref.strip()

    idemp_key = (header_idempotency_key or payload.idempotency_key or f"eval-{txn_ref}").strip()[:128]
    req_hash = canonical_sha256(
        {
            "transaction_ref": txn_ref,
            "customer_code": cust_code,
            "counterparty_code": cp_code,
            "counterparty_country": cp_country,
            "currency": ccy,
            "amount": f"{amt:.6f}",
            "channel": payload.channel.strip().upper(),
            "account_no": acct_no,
        }
    )

    existing = (
        await session.execute(
            select(TransactionEvaluation).where(
                TransactionEvaluation.tenant_id == identity.tenant_id,
                TransactionEvaluation.idempotency_key == idemp_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.request_payload_hash != req_hash:
            raise ConflictError(
                "Idempotency-Key already used with a different transaction payload",
                code=FINXErrorCode.IDEMPOTENCY_CONFLICT,
            )
        return serialize_txn_evaluation(existing, idempotent_replay=True)

    now = utcnow()
    active_rules = (
        await session.execute(
            select(RiskRule).where(RiskRule.tenant_id == identity.tenant_id, RiskRule.is_active.is_(True))
        )
    ).scalars().all()
    active_blacklist = (
        await session.execute(
            select(BlacklistEntry).where(
                BlacklistEntry.tenant_id == identity.tenant_id, BlacklistEntry.is_active.is_(True)
            )
        )
    ).scalars().all()
    customer_limits = (
        await session.execute(
            select(CreditLimit).where(
                CreditLimit.tenant_id == identity.tenant_id,
                CreditLimit.customer_code == cust_code,
            )
        )
    ).scalars().all()

    matched_credit_limit = next((cl for cl in customer_limits if cl.currency == ccy), None)
    blacklist_lookup = {(b.entity_type, b.entity_value): b for b in active_blacklist}
    high_risk_countries = settings.parsed_high_risk_countries()

    total_score = Decimal("0.00")
    matched_rules: list[dict[str, Any]] = []
    force_block = False
    force_review = False

    # Check if customer's matched credit line is FROZEN or REVOKED
    if matched_credit_limit is not None and matched_credit_limit.status in {"FROZEN", "REVOKED"}:
        total_score += Decimal("90.00")
        force_block = True
        matched_rules.append(
            {
                "rule_code": "BUILTIN_CREDIT_LINE_BLOCKED",
                "version": 1,
                "rule_type": "CREDIT_STATUS",
                "action": "BLOCK",
                "score_weight": "90.00",
                "reason": f"Customer credit line {cust_code}/{ccy} is {matched_credit_limit.status}",
            }
        )

    # Check direct blacklist hits even if no custom BLACKLIST rule is configured
    direct_bl_candidates = [
        ("COUNTERPARTY", cp_code),
        ("CUSTOMER", cust_code),
        ("COUNTRY", cp_country),
    ]
    if acct_no:
        direct_bl_candidates.append(("ACCOUNT", acct_no))
    direct_bl_hits = [blacklist_lookup[k] for k in direct_bl_candidates if k in blacklist_lookup]

    has_blacklist_rule = any(r.rule_type == "BLACKLIST" for r in active_rules)
    if direct_bl_hits and not has_blacklist_rule:
        total_score += Decimal("95.00")
        force_block = True
        for b in direct_bl_hits:
            matched_rules.append(
                {
                    "rule_code": "BUILTIN_BLACKLIST",
                    "version": 1,
                    "rule_type": "BLACKLIST",
                    "action": "BLOCK",
                    "score_weight": "95.00",
                    "reason": f"Blacklist hit on {b.entity_type}={b.entity_value}: {b.reason}",
                }
            )

    for rule in active_rules:
        hit_reason: str | None = None
        if rule.rule_type == "SINGLE_TXN_LIMIT":
            if rule.currency == ccy and rule.threshold_amount is not None and amt >= to_decimal6(rule.threshold_amount):
                hit_reason = (
                    f"Single txn amount {amt:.6f} {ccy} >= threshold {to_decimal6(rule.threshold_amount):.6f} {ccy}"
                )
        elif rule.rule_type == "VELOCITY_WINDOW":
            win_sec = int(rule.window_seconds or 300)
            max_cnt = int(rule.max_count_in_window or 3)
            since = now - timedelta(seconds=win_sec)
            recent_cnt = (
                await session.execute(
                    select(func.count(TransactionEvaluation.id)).where(
                        TransactionEvaluation.tenant_id == identity.tenant_id,
                        TransactionEvaluation.customer_code == cust_code,
                        TransactionEvaluation.evaluated_at >= since,
                    )
                )
            ).scalar_one()
            if (int(recent_cnt) + 1) > max_cnt:
                hit_reason = f"Velocity window exceeded: {int(recent_cnt) + 1} txns in {win_sec}s (max {max_cnt})"
        elif rule.rule_type == "BLACKLIST":
            if direct_bl_hits:
                first_b = direct_bl_hits[0]
                hit_reason = f"Blacklist hit on {first_b.entity_type}={first_b.entity_value}: {first_b.reason}"
        elif rule.rule_type == "CROSS_CURRENCY_COUNTERPARTY":
            cfg_countries = {str(c).upper() for c in (rule.config_json.get("high_risk_countries") or [])}
            effective_countries = cfg_countries or high_risk_countries
            active_ccys = {cl.currency for cl in customer_limits if cl.status == "ACTIVE"}
            if cp_country in effective_countries:
                hit_reason = f"High-risk counterparty jurisdiction {cp_country}"
            elif active_ccys and ccy not in active_ccys:
                hit_reason = f"Cross-currency anomaly: txn currency {ccy} not in customer credit currencies {sorted(active_ccys)}"

        if hit_reason is not None:
            weight = Decimal(str(rule.score_weight)).quantize(Decimal("0.01"))
            total_score += weight
            if rule.action_on_hit == "BLOCK":
                force_block = True
            elif rule.action_on_hit == "MANUAL_REVIEW":
                force_review = True
            matched_rules.append(
                {
                    "rule_code": rule.rule_code,
                    "version": rule.version,
                    "rule_type": rule.rule_type,
                    "action": rule.action_on_hit,
                    "score_weight": f"{weight:.2f}",
                    "reason": hit_reason,
                }
            )

    final_score = min(Decimal("100.00"), total_score).quantize(Decimal("0.01"))
    if force_block or final_score >= settings.RISK_BLOCK_SCORE_THRESHOLD:
        decision = "BLOCK"
        severity = "CRITICAL"
    elif force_review or final_score >= settings.RISK_REVIEW_SCORE_THRESHOLD:
        decision = "MANUAL_REVIEW"
        severity = "HIGH"
    else:
        decision = "ALLOW"
        severity = "LOW"

    eval_id = new_uuid()
    alert_id = None
    case_id = None

    if decision in {"BLOCK", "MANUAL_REVIEW"}:
        alert_id = new_uuid()
        case_id = new_uuid()
        alert_num = f"ALT-{now.strftime('%Y%m%d')}-{alert_id.hex[:8].upper()}"
        case_num = f"CASE-{now.strftime('%Y%m%d')}-{case_id.hex[:8].upper()}"
        reason_summary = "; ".join(m["reason"] for m in matched_rules[:3]) or f"Score {final_score:.2f}"

        alert = RiskAlert(
            id=alert_id,
            tenant_id=identity.tenant_id,
            alert_number=alert_num,
            alert_type="TXN_BLOCKED" if decision == "BLOCK" else "TXN_MANUAL_REVIEW",
            severity=severity,
            status="OPEN",
            transaction_eval_id=eval_id,
            customer_code=cust_code,
            currency=ccy,
            amount=amt,
            message=f"[{decision}] Txn {txn_ref} ({amt:.6f} {ccy}): {reason_summary}"[:512],
            detected_at=now,
        )
        risk_case = RiskCase(
            id=case_id,
            tenant_id=identity.tenant_id,
            case_number=case_num,
            transaction_eval_id=eval_id,
            alert_id=alert_id,
            customer_code=cust_code,
            currency=ccy,
            amount=amt,
            risk_score=final_score,
            severity=severity,
            status="OPEN",
            disposition_action="NONE",
            receipt_verified=False,
            receipt_payload_json={},
            requires_approval=(decision == "BLOCK"),
            created_by=identity.user_id,
            created_at=now,
            updated_at=now,
        )
        session.add_all([alert, risk_case])
        FINX_CASES_TOTAL.labels(action="AUTO_OPENED", severity=severity).inc()

    ev = TransactionEvaluation(
        id=eval_id,
        tenant_id=identity.tenant_id,
        idempotency_key=idemp_key,
        request_payload_hash=req_hash,
        transaction_ref=txn_ref,
        customer_code=cust_code,
        counterparty_code=cp_code,
        counterparty_country=cp_country,
        currency=ccy,
        amount=amt,
        channel=payload.channel.strip().upper(),
        risk_score=final_score,
        decision=decision,
        matched_rules_json=matched_rules,
        credit_limit_id=matched_credit_limit.id if matched_credit_limit else None,
        alert_id=alert_id,
        case_id=case_id,
        evaluated_by=identity.user_id,
        trace_id=identity.trace_id,
        evaluated_at=now,
    )
    session.add(ev)
    record_audit_event(
        session,
        identity,
        event_type="TRANSACTION_EVALUATED",
        resource_type="transaction_evaluation",
        resource_id=txn_ref,
        decision=decision,
        details={
            "customer_code": cust_code,
            "counterparty_code": cp_code,
            "currency": ccy,
            "amount": f"{amt:.6f}",
            "risk_score": f"{final_score:.2f}",
            "matched_count": len(matched_rules),
        },
    )
    FINX_TXN_EVALUATIONS_TOTAL.labels(decision=decision, currency=ccy).inc()
    await session.commit()
    await session.refresh(ev)
    return serialize_txn_evaluation(ev, idempotent_replay=False)


async def list_transaction_evaluations(
    session: AsyncSession,
    identity: FINXIdentity,
    *,
    customer_code: str | None = None,
    decision: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(TransactionEvaluation)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(TransactionEvaluation.tenant_id == identity.tenant_id)
    if customer_code:
        stmt = stmt.where(TransactionEvaluation.customer_code == customer_code.strip().upper())
    if decision:
        stmt = stmt.where(TransactionEvaluation.decision == decision.strip().upper())
    rows = (
        await session.execute(stmt.order_by(TransactionEvaluation.evaluated_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_txn_evaluation(r) for r in rows]
