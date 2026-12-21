"""Server-side exact Decimal analytics repository (PostgreSQL 16 default, ClickHouse-ready abstraction).

All monetary aggregations use database NUMERIC SUM / Python Decimal (ROUND_HALF_EVEN).
No float arithmetic is performed.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Protocol
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.decimal_utils import ZERO_DECIMAL, quantize_money
from app.models.batch_ops import BatchResolution
from app.models.carryover import CrossPeriodCarryover
from app.models.exception import ExceptionResolution, ReconciliationException
from app.models.ingestion import DataSource, ImportBatch
from app.models.reconciliation import ReconciliationJob
from app.schemas.analytics import (
    AnalyticsOverviewResponse,
    CarryoverAgingBucket,
    DailyReconTrendPoint,
    ExceptionTypeMetric,
)


def _to_money(val: object) -> Decimal:
    if val is None:
        return ZERO_DECIMAL
    return quantize_money(Decimal(str(val)))


def _pct_str(numerator: int, denominator: int) -> str:
    if denominator <= 0:
        return "0.00"
    pct = (Decimal(numerator) / Decimal(denominator) * Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_EVEN
    )
    return f"{pct:.2f}"


class AnalyticsRepository(Protocol):
    async def get_overview(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        window_days: int,
        include_approvals: bool,
    ) -> AnalyticsOverviewResponse: ...


class PostgresAnalyticsRepository:
    """Exact SQL aggregation over PostgreSQL 16 (enforced by tenant_id filter + FORCE RLS)."""

    async def get_overview(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        window_days: int = 30,
        include_approvals: bool = False,
    ) -> AnalyticsOverviewResponse:
        today = date.today()
        cutoff_date = today - timedelta(days=window_days)

        # 1. Active sources by system_type
        src_rows = (
            await session.execute(
                select(DataSource.system_type, func.count(DataSource.id))
                .where(DataSource.tenant_id == tenant_id, DataSource.is_active.is_(True))
                .group_by(DataSource.system_type)
            )
        ).all()
        active_sources = {"ORDER": 0, "PAYMENT": 0, "ERP": 0}
        for st, cnt in src_rows:
            active_sources[str(st)] = int(cnt or 0)

        # 2. Import batches count
        batch_row = (
            await session.execute(
                select(
                    func.count(ImportBatch.id),
                    func.sum(case((ImportBatch.status == "COMPLETED", 1), else_=0)),
                ).where(ImportBatch.tenant_id == tenant_id)
            )
        ).one()
        total_batches = int(batch_row[0] or 0)
        completed_batches = int(batch_row[1] or 0)

        # 3. Reconciliation jobs totals
        job_row = (
            await session.execute(
                select(
                    func.count(ReconciliationJob.id),
                    func.coalesce(func.sum(ReconciliationJob.matched_count), 0),
                    func.coalesce(func.sum(ReconciliationJob.carryover_settled_count), 0),
                    func.coalesce(func.sum(ReconciliationJob.exception_count), 0),
                    func.coalesce(func.sum(ReconciliationJob.unresolved_exception_count), 0),
                    func.coalesce(func.sum(ReconciliationJob.matched_amount), 0),
                    func.coalesce(func.sum(ReconciliationJob.carryover_settled_amount), 0),
                    func.coalesce(func.sum(ReconciliationJob.net_diff_amount), 0),
                ).where(ReconciliationJob.tenant_id == tenant_id)
            )
        ).one()
        total_jobs = int(job_row[0] or 0)
        sum_matched_cnt = int(job_row[1] or 0) + int(job_row[2] or 0)
        sum_exc_cnt = int(job_row[3] or 0)
        unresolved_from_jobs = int(job_row[4] or 0)
        total_matched_amt = _to_money(job_row[5])
        total_co_settled_amt = _to_money(job_row[6])
        total_net_diff_amt = _to_money(job_row[7])
        overall_rate = _pct_str(sum_matched_cnt, sum_matched_cnt + sum_exc_cnt)

        # 4. Daily reconciliation trend (grouped by biz_date_start in window; falls back to all dates if empty)
        trend_rows = (
            await session.execute(
                select(
                    ReconciliationJob.biz_date_start,
                    func.count(ReconciliationJob.id),
                    func.coalesce(func.sum(ReconciliationJob.matched_count), 0),
                    func.coalesce(func.sum(ReconciliationJob.carryover_settled_count), 0),
                    func.coalesce(func.sum(ReconciliationJob.exception_count), 0),
                    func.coalesce(func.sum(ReconciliationJob.matched_amount), 0),
                    func.coalesce(func.sum(ReconciliationJob.carryover_settled_amount), 0),
                    func.coalesce(func.sum(ReconciliationJob.net_diff_amount), 0),
                )
                .where(
                    ReconciliationJob.tenant_id == tenant_id,
                    ReconciliationJob.biz_date_start >= cutoff_date,
                )
                .group_by(ReconciliationJob.biz_date_start)
                .order_by(ReconciliationJob.biz_date_start.asc())
            )
        ).all()
        if not trend_rows and total_jobs > 0:
            trend_rows = (
                await session.execute(
                    select(
                        ReconciliationJob.biz_date_start,
                        func.count(ReconciliationJob.id),
                        func.coalesce(func.sum(ReconciliationJob.matched_count), 0),
                        func.coalesce(func.sum(ReconciliationJob.carryover_settled_count), 0),
                        func.coalesce(func.sum(ReconciliationJob.exception_count), 0),
                        func.coalesce(func.sum(ReconciliationJob.matched_amount), 0),
                        func.coalesce(func.sum(ReconciliationJob.carryover_settled_amount), 0),
                        func.coalesce(func.sum(ReconciliationJob.net_diff_amount), 0),
                    )
                    .where(ReconciliationJob.tenant_id == tenant_id)
                    .group_by(ReconciliationJob.biz_date_start)
                    .order_by(ReconciliationJob.biz_date_start.asc())
                    .limit(30)
                )
            ).all()

        daily_trend: list[DailyReconTrendPoint] = []
        for row in trend_rows:
            matched_g = int(row[2] or 0) + int(row[3] or 0)
            exc_g = int(row[4] or 0)
            daily_trend.append(
                DailyReconTrendPoint(
                    biz_date=row[0],
                    job_count=int(row[1] or 0),
                    matched_count=matched_g,
                    exception_count=exc_g,
                    matched_amount=_to_money(row[5]),
                    carryover_settled_amount=_to_money(row[6]),
                    net_diff_amount=_to_money(row[7]),
                    match_rate_pct=_pct_str(matched_g, matched_g + exc_g),
                )
            )

        # 5. Full-tenant exact exception breakdown by type
        exc_rows = (
            await session.execute(
                select(
                    ReconciliationException.exception_type,
                    func.count(ReconciliationException.id),
                    func.sum(case((ReconciliationException.status == "OPEN", 1), else_=0)),
                    func.coalesce(func.sum(func.abs(ReconciliationException.diff_amount)), 0),
                )
                .where(ReconciliationException.tenant_id == tenant_id)
                .group_by(ReconciliationException.exception_type)
                .order_by(func.count(ReconciliationException.id).desc())
            )
        ).all()
        total_exc = 0
        open_exc = 0
        exception_breakdown: list[ExceptionTypeMetric] = []
        for etype, cnt, ocnt, abs_sum in exc_rows:
            c = int(cnt or 0)
            oc = int(ocnt or 0)
            total_exc += c
            open_exc += oc
            exception_breakdown.append(
                ExceptionTypeMetric(
                    exception_type=str(etype),
                    count=c,
                    open_count=oc,
                    abs_diff_amount=_to_money(abs_sum),
                )
            )

        # 6. Cross-period carryover totals & aging buckets
        co_rows = (
            await session.execute(
                select(
                    CrossPeriodCarryover.status,
                    CrossPeriodCarryover.target_settle_date,
                    CrossPeriodCarryover.expected_amount,
                    CrossPeriodCarryover.settled_amount,
                ).where(CrossPeriodCarryover.tenant_id == tenant_id)
            )
        ).all()
        co_open_cnt = co_settled_cnt = co_exp_cnt = 0
        co_open_amt = co_settled_amt = co_exp_amt = ZERO_DECIMAL
        aging_normal_cnt = aging_soon_cnt = aging_overdue_cnt = 0
        aging_normal_amt = aging_soon_amt = aging_overdue_amt = ZERO_DECIMAL

        for st, target_dt, exp_amt, set_amt in co_rows:
            amt = _to_money(exp_amt)
            if st == "OPEN_CARRYOVER":
                co_open_cnt += 1
                co_open_amt += amt
                days_left = (target_dt - today).days
                if days_left < 0:
                    aging_overdue_cnt += 1
                    aging_overdue_amt += amt
                elif days_left <= 3:
                    aging_soon_cnt += 1
                    aging_soon_amt += amt
                else:
                    aging_normal_cnt += 1
                    aging_normal_amt += amt
            elif st == "SETTLED":
                co_settled_cnt += 1
                co_settled_amt += _to_money(set_amt if set_amt is not None else exp_amt)
            elif st == "EXPIRED_UNSETTLED":
                co_exp_cnt += 1
                co_exp_amt += amt
                aging_overdue_cnt += 1
                aging_overdue_amt += amt

        carryover_aging = [
            CarryoverAgingBucket(
                bucket="NORMAL",
                label="正常在途（剩余 > 3 天）",
                count=aging_normal_cnt,
                amount=quantize_money(aging_normal_amt),
            ),
            CarryoverAgingBucket(
                bucket="DUE_SOON",
                label="临近截止（≤ 3 天）",
                count=aging_soon_cnt,
                amount=quantize_money(aging_soon_amt),
            ),
            CarryoverAgingBucket(
                bucket="OVERDUE",
                label="超期未达预警",
                count=aging_overdue_cnt,
                amount=quantize_money(aging_overdue_amt),
            ),
        ]

        # 7. Pending approvals (only computed when caller has approval rights)
        pending_single = 0
        pending_batch = 0
        if include_approvals:
            pending_single = int(
                (
                    await session.scalar(
                        select(func.count(ExceptionResolution.id)).where(
                            ExceptionResolution.tenant_id == tenant_id,
                            ExceptionResolution.status.in_(("PENDING_APPROVAL", "PENDING_L1", "PENDING_L2")),
                        )
                    )
                )
                or 0
            )
            pending_batch = int(
                (
                    await session.scalar(
                        select(func.count(BatchResolution.id)).where(
                            BatchResolution.tenant_id == tenant_id,
                            BatchResolution.status.in_(("PENDING_APPROVAL", "PENDING_L1", "PENDING_L2")),
                        )
                    )
                )
                or 0
            )

        return AnalyticsOverviewResponse(
            engine="postgresql",
            window_days=window_days,
            total_jobs=total_jobs,
            total_batches=total_batches,
            completed_batches=completed_batches,
            active_sources_by_type=active_sources,
            total_matched_amount=total_matched_amt,
            total_carryover_settled_amount=total_co_settled_amt,
            total_net_diff_amount=total_net_diff_amt,
            overall_match_rate_pct=overall_rate,
            open_exceptions_count=open_exc,
            unresolved_exceptions_count=unresolved_from_jobs,
            total_exceptions_count=total_exc,
            pending_single_approvals=pending_single,
            pending_batch_approvals=pending_batch,
            carryover_open_count=co_open_cnt,
            carryover_open_amount=quantize_money(co_open_amt),
            carryover_settled_count=co_settled_cnt,
            carryover_settled_amount=quantize_money(co_settled_amt),
            carryover_expired_count=co_exp_cnt,
            carryover_expired_amount=quantize_money(co_exp_amt),
            daily_trend=daily_trend,
            exception_breakdown=exception_breakdown,
            carryover_aging=carryover_aging,
        )


_default_repo: AnalyticsRepository = PostgresAnalyticsRepository()


def get_analytics_repository() -> AnalyticsRepository:
    """Return active analytics repository (PostgreSQL default; future ClickHouse drop-in point)."""
    return _default_repo
