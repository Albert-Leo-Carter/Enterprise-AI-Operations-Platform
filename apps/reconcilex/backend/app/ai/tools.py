"""5 strictly read-only, tenant-isolated evidence tools for LangGraph attribution agent.

PostgreSQL sessions execute `SET TRANSACTION READ ONLY` before any query so AI tools can
NEVER mutate database state even under prompt injection.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import TypeVar
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.ai.pii import mask_pii_dict
from app.core.decimal_utils import format_money
from app.core.tenant import apply_sync_rls_context
from app.models.exception import AiAnalysisRun, ReconciliationException
from app.models.ingestion import ImportBatch, StandardizedTransaction
from app.models.reconciliation import ReconciliationRule

_T = TypeVar("_T")


def _enforce_read_only(session: Session, tenant_id: UUID) -> None:
    apply_sync_rls_context(session, tenant_id)
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.execute(text("SET LOCAL transaction_read_only = on"))


def _run_readonly(caller_session: Session, tenant_id: UUID, fn: Callable[[Session], _T]) -> _T:
    """Execute read-only AI tool queries on an isolated read-only transaction on PostgreSQL.

    Opening a fresh Session bound to the same engine guarantees `SET LOCAL transaction_read_only = on`
    cannot poison the caller's write transaction when persisting AiAnalysisRun and AuditLog.
    """
    bind = caller_session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        with Session(bind=bind, future=True) as ro_session:
            try:
                _enforce_read_only(ro_session, tenant_id)
                return fn(ro_session)
            finally:
                ro_session.rollback()
    apply_sync_rls_context(caller_session, tenant_id)
    with caller_session.no_autoflush:
        return fn(caller_session)


def _serialize_tx(tx: StandardizedTransaction) -> dict:
    return {
        "record_id": str(tx.id),
        "batch_id": str(tx.batch_id),
        "system_type": tx.system_type,
        "business_key": tx.business_key,
        "parent_business_key": tx.parent_business_key,
        "external_ref_key": tx.external_ref_key,
        "trans_type": tx.trans_type,
        "currency": tx.currency,
        "gross_amount": format_money(tx.gross_amount),
        "fee_amount": format_money(tx.fee_amount),
        "net_amount": format_money(tx.net_amount),
        "standard_status": tx.standard_status,
        "raw_status": tx.raw_status,
        "biz_date": tx.biz_date.isoformat(),
        "biz_time": tx.biz_time.isoformat(),
        "duplicate_flag": tx.duplicate_flag,
        "raw_payload": mask_pii_dict(tx.raw_payload or {}),
    }


def query_related_transactions_by_key(
    session: Session,
    *,
    tenant_id: UUID,
    key: str,
    window_days: int = 3,
    anchor_date=None,
) -> list[dict]:
    """Tool 1: Fetch cross-system transactions linked by business/parent/external key."""
    def _query(ro_sess: Session) -> list[dict]:
        stmt = select(StandardizedTransaction).where(
            StandardizedTransaction.tenant_id == tenant_id,
            or_(
                StandardizedTransaction.business_key == key,
                StandardizedTransaction.parent_business_key == key,
                StandardizedTransaction.external_ref_key == key,
            ),
        )
        if anchor_date is not None and window_days >= 0:
            stmt = stmt.where(
                StandardizedTransaction.biz_date >= anchor_date - timedelta(days=window_days),
                StandardizedTransaction.biz_date <= anchor_date + timedelta(days=window_days),
            )
        rows = ro_sess.execute(stmt.limit(50)).scalars().all()
        return [_serialize_tx(r) for r in rows]

    return _run_readonly(session, tenant_id, _query)


def query_fee_and_refund_siblings(
    session: Session,
    *,
    tenant_id: UUID,
    parent_key: str,
) -> list[dict]:
    """Tool 2: Fetch sibling fee & refund records under the same parent order key."""
    def _query(ro_sess: Session) -> list[dict]:
        rows = (
            ro_sess.execute(
                select(StandardizedTransaction).where(
                    StandardizedTransaction.tenant_id == tenant_id,
                    or_(
                        StandardizedTransaction.parent_business_key == parent_key,
                        StandardizedTransaction.business_key == parent_key,
                    ),
                )
                .limit(50)
            )
            .scalars()
            .all()
        )
        return [_serialize_tx(r) for r in rows]

    return _run_readonly(session, tenant_id, _query)


def query_batch_metadata(session: Session, *, tenant_id: UUID, batch_id: UUID) -> dict | None:
    """Tool 3: Fetch summary & duplicate counts for an import batch."""
    def _query(ro_sess: Session) -> dict | None:
        batch = ro_sess.scalar(
            select(ImportBatch).where(ImportBatch.tenant_id == tenant_id, ImportBatch.id == batch_id)
        )
        if not batch:
            return None
        return {
            "batch_id": str(batch.id),
            "file_name": batch.file_name,
            "status": batch.status,
            "total_rows": batch.total_rows,
            "valid_rows": batch.valid_rows,
            "duplicate_rows": batch.duplicate_rows,
            "error_rows": batch.error_rows,
            "total_amount": format_money(batch.total_amount),
        }

    return _run_readonly(session, tenant_id, _query)


def query_tenant_similar_closed_exceptions(
    session: Session,
    *,
    tenant_id: UUID,
    exception_type: str,
    top_k: int = 3,
) -> list[dict]:
    """Tool 4: Retrieve tenant-scoped historical closed exceptions of the same type."""
    def _query(ro_sess: Session) -> list[dict]:
        excs = (
            ro_sess.execute(
                select(ReconciliationException)
                .where(
                    ReconciliationException.tenant_id == tenant_id,
                    ReconciliationException.exception_type == exception_type,
                    ReconciliationException.status == "CLOSED_VERIFIED",
                )
                .order_by(ReconciliationException.updated_at.desc())
                .limit(top_k)
            )
            .scalars()
            .all()
        )
        out = []
        for e in excs:
            ai = ro_sess.scalar(
                select(AiAnalysisRun)
                .where(AiAnalysisRun.tenant_id == tenant_id, AiAnalysisRun.exception_id == e.id)
                .order_by(AiAnalysisRun.created_at.desc())
            )
            out.append(
                {
                    "exception_id": str(e.id),
                    "primary_business_key": e.primary_business_key,
                    "diff_amount": format_money(e.diff_amount),
                    "root_cause_category": ai.root_cause_category if ai else None,
                }
            )
        return out

    return _run_readonly(session, tenant_id, _query)


def query_rule_status_matrix(session: Session, *, tenant_id: UUID, rule_id: UUID) -> dict | None:
    """Tool 5: Read reconciliation rule tolerance and status compatibility matrix."""
    def _query(ro_sess: Session) -> dict | None:
        rule = ro_sess.scalar(
            select(ReconciliationRule).where(
                ReconciliationRule.tenant_id == tenant_id,
                ReconciliationRule.id == rule_id,
            )
        )
        if not rule:
            return None
        return {
            "rule_id": str(rule.id),
            "name": rule.name,
            "recon_scope": rule.recon_scope,
            "amount_tolerance": format_money(rule.amount_tolerance),
            "cross_period_days": rule.cross_period_days,
            "status_compatibility_matrix": rule.status_compatibility_matrix,
        }

    return _run_readonly(session, tenant_id, _query)
