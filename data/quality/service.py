"""Service layer for `data/quality/` (rule management, DuckDB profiling, append-only run logs)."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.iam_auth import DataIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.telemetry.metrics import DATA_QUALITY_RUNS_TOTAL, DATA_QUALITY_SCORE_HISTOGRAM
from quality.analytics_repo import AnalyticsRepository, QualityRuleSpec, get_analytics_repository
from quality.models import QualityRule, QualityRunLog
from quality.schemas import (
    QualityProfileExecuteRequest,
    QualityRuleCreateRequest,
    QualityRuleResponse,
    QualityRunLogResponse,
)

_QUANT6 = Decimal("0.000001")


def _to_rule_resp(row: QualityRule) -> QualityRuleResponse:
    return QualityRuleResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        rule_code=row.rule_code,
        name=row.name,
        asset_qualified_name=row.asset_qualified_name,
        field_name=row.field_name,
        rule_type=row.rule_type,
        params=row.params_json or {},
        threshold=str(Decimal(row.threshold).quantize(_QUANT6, rounding=ROUND_HALF_EVEN)),
        severity=row.severity,
        enabled=row.enabled,
        created_by=row.created_by,
        created_at=row.created_at,
    )


def _to_run_resp(row: QualityRunLog) -> QualityRunLogResponse:
    return QualityRunLogResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        asset_qualified_name=row.asset_qualified_name,
        engine_name=row.engine_name,
        total_rows=row.total_rows,
        rules_evaluated=row.rules_evaluated,
        rules_passed=row.rules_passed,
        overall_score=str(Decimal(row.overall_score).quantize(_QUANT6, rounding=ROUND_HALF_EVEN)),
        status=row.status,
        rule_results=list(row.rule_results_json or []),
        triggered_by=row.triggered_by,
        trace_id=row.trace_id,
        created_at=row.created_at,
    )


async def create_quality_rule(
    session: AsyncSession,
    identity: DataIdentity,
    req: QualityRuleCreateRequest,
) -> QualityRuleResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    existing = (
        await session.execute(
            select(QualityRule).where(
                QualityRule.tenant_id == identity.tenant_id,
                QualityRule.rule_code == req.rule_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Quality rule '{req.rule_code}' already exists in tenant")

    now = utcnow()
    row = QualityRule(
        tenant_id=identity.tenant_id,
        rule_code=req.rule_code,
        name=req.name,
        asset_qualified_name=req.asset_qualified_name.strip().lower(),
        field_name=req.field_name,
        rule_type=req.rule_type,
        params_json=req.params,
        threshold=req.threshold.quantize(_QUANT6, rounding=ROUND_HALF_EVEN),
        severity=req.severity,
        enabled=True,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _to_rule_resp(row)


async def list_quality_rules(
    session: AsyncSession,
    identity: DataIdentity,
    *,
    asset_qualified_name: str | None = None,
) -> list[QualityRuleResponse]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(QualityRule).order_by(QualityRule.created_at.desc())
    if not identity.is_hq_supervisory:
        stmt = stmt.where(QualityRule.tenant_id == identity.tenant_id)
    if asset_qualified_name:
        stmt = stmt.where(QualityRule.asset_qualified_name == asset_qualified_name.strip().lower())
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_rule_resp(r) for r in rows]


async def execute_quality_profile(
    session: AsyncSession,
    identity: DataIdentity,
    req: QualityProfileExecuteRequest,
    *,
    analytics_repo: AnalyticsRepository | None = None,
) -> QualityRunLogResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    qname = req.asset_qualified_name.strip().lower()

    stmt = select(QualityRule).where(
        QualityRule.tenant_id == identity.tenant_id,
        QualityRule.asset_qualified_name == qname,
        QualityRule.enabled.is_(True),
    )
    if req.rule_codes:
        stmt = stmt.where(QualityRule.rule_code.in_(req.rule_codes))
    rules = list((await session.execute(stmt)).scalars().all())
    if not rules:
        raise NotFoundError(f"No enabled quality rules found for asset '{qname}'")

    specs = [
        QualityRuleSpec(
            rule_code=r.rule_code,
            field_name=r.field_name,
            rule_type=r.rule_type,
            params=r.params_json or {},
            threshold=Decimal(r.threshold).quantize(_QUANT6, rounding=ROUND_HALF_EVEN),
            severity=r.severity,
        )
        for r in rules
    ]

    repo = analytics_repo or get_analytics_repository()
    report = repo.profile_dataset(
        asset_qualified_name=qname,
        records=req.records,
        rules=specs,
    )

    serialized_results: list[dict[str, Any]] = [
        {
            "rule_code": rr.rule_code,
            "field_name": rr.field_name,
            "rule_type": rr.rule_type,
            "severity": rr.severity,
            "total_rows": rr.total_rows,
            "passed_rows": rr.passed_rows,
            "failed_rows": rr.failed_rows,
            "pass_rate": str(rr.pass_rate),
            "threshold": str(rr.threshold),
            "passed": rr.passed,
            "details": rr.details,
        }
        for rr in report.rule_results
    ]

    run_log = QualityRunLog(
        tenant_id=identity.tenant_id,
        asset_qualified_name=qname,
        engine_name=report.engine_name,
        total_rows=report.total_rows,
        rules_evaluated=report.rules_evaluated,
        rules_passed=report.rules_passed,
        overall_score=report.overall_score,
        status=report.status,
        rule_results_json=serialized_results,
        triggered_by=identity.user_id,
        trace_id=identity.trace_id,
        created_at=utcnow(),
    )
    session.add(run_log)
    await session.commit()
    await session.refresh(run_log)

    DATA_QUALITY_RUNS_TOTAL.labels(status=report.status).inc()
    DATA_QUALITY_SCORE_HISTOGRAM.observe(float(report.overall_score))
    return _to_run_resp(run_log)


async def list_quality_runs(
    session: AsyncSession,
    identity: DataIdentity,
    *,
    asset_qualified_name: str | None = None,
) -> list[QualityRunLogResponse]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(QualityRunLog).order_by(QualityRunLog.created_at.desc()).limit(200)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(QualityRunLog.tenant_id == identity.tenant_id)
    if asset_qualified_name:
        stmt = stmt.where(QualityRunLog.asset_qualified_name == asset_qualified_name.strip().lower())
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_run_resp(r) for r in rows]
