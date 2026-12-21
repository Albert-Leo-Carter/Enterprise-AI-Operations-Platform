"""Celery Beat watchdog for stalled task detection & recovery (q_reverify)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, update

from app.core.tenant import apply_sync_rls_context
from app.db.session import SyncSessionLocal
from app.models.governance import TaskCheckpoint
from app.models.ingestion import ImportBatch
from app.models.reconciliation import ReconciliationJob
from app.models.tenant import Tenant
from app.tasks.celery_app import celery_app
from app.tasks.ingest_tasks import process_import_batch_task
from app.tasks.recon_tasks import execute_reconciliation_job_task


@celery_app.task(name="app.tasks.recovery_tasks.recover_stalled_tasks")
def recover_stalled_tasks(stale_seconds: int = 120, max_retries: int = 3) -> dict:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=stale_seconds)
    recovered = 0
    with SyncSessionLocal() as list_sess:
        tenants = list_sess.execute(select(Tenant.id).where(Tenant.status == "ACTIVE")).scalars().all()

    for tid in tenants:
        to_dispatch_recon: list[tuple[str, str]] = []
        to_dispatch_import: list[tuple[str, str]] = []
        with SyncSessionLocal() as session:
            apply_sync_rls_context(session, tid)
            stalled = (
                session.execute(
                    select(TaskCheckpoint).where(
                        TaskCheckpoint.tenant_id == tid,
                        TaskCheckpoint.task_type.in_(("RECONCILE", "IMPORT")),
                        TaskCheckpoint.stage_status == "RUNNING",
                        TaskCheckpoint.last_heartbeat_at < cutoff,
                        TaskCheckpoint.retry_count < max_retries,
                    )
                )
                .scalars()
                .all()
            )
            for cp in stalled:
                if cp.task_type == "RECONCILE":
                    cas = session.execute(
                        update(ReconciliationJob)
                        .where(
                            ReconciliationJob.id == cp.business_id,
                            ReconciliationJob.tenant_id == tid,
                            ReconciliationJob.status == "RUNNING",
                        )
                        .values(status="FAILED", current_stage="RECOVERY_QUEUED")
                    )
                    if cas.rowcount > 0:
                        cp.retry_count += 1
                        cp.stage_status = "RECOVERABLE"
                        cp.last_heartbeat_at = now
                        to_dispatch_recon.append((str(tid), str(cp.business_id)))
                        recovered += 1
                elif cp.task_type == "IMPORT":
                    cas = session.execute(
                        update(ImportBatch)
                        .where(
                            ImportBatch.id == cp.business_id,
                            ImportBatch.tenant_id == tid,
                            ImportBatch.status == "PARSING",
                        )
                        .values(status="UPLOADED")
                    )
                    if cas.rowcount > 0:
                        cp.retry_count += 1
                        cp.stage_status = "RECOVERABLE"
                        cp.last_heartbeat_at = now
                        to_dispatch_import.append((str(tid), str(cp.business_id)))
                        recovered += 1
            # Commit state resets BEFORE publishing Celery tasks to eliminate worker race condition
            session.commit()

        for tenant_s, job_s in to_dispatch_recon:
            execute_reconciliation_job_task.delay(tenant_s, job_s)
        for tenant_s, batch_s in to_dispatch_import:
            process_import_batch_task.delay(tenant_s, batch_s)
    return {"recovered_tasks": recovered}


@celery_app.task(name="app.tasks.recovery_tasks.expire_overdue_carryovers_task")
def expire_overdue_carryovers_task(as_of_date_iso: str | None = None) -> dict:
    from datetime import date
    from app.services.carryover_service import expire_overdue_carryovers_sync

    cutoff = date.fromisoformat(as_of_date_iso) if as_of_date_iso else None
    with SyncSessionLocal() as list_sess:
        tenants = list_sess.execute(select(Tenant.id).where(Tenant.status == "ACTIVE")).scalars().all()

    total_expired = 0
    for tid in tenants:
        with SyncSessionLocal() as session:
            total_expired += expire_overdue_carryovers_sync(session, tenant_id=tid, as_of_date=cutoff)
    return {"expired_carryovers": total_expired}


@celery_app.task(
    bind=True,
    name="app.tasks.recovery_tasks.execute_batch_reverify_task",
    autoretry_for=(OSError,),
    retry_backoff=True,
    max_retries=3,
    soft_time_limit=300,
    time_limit=360,
)
def execute_batch_reverify_task(self, tenant_id_str: str, user_id_str: str, batch_id_str: str) -> dict:
    from app.services.batch_ops_service import reverify_batch_resolution_sync

    with SyncSessionLocal() as session:
        return reverify_batch_resolution_sync(
            session,
            tenant_id=UUID(tenant_id_str),
            user_id=UUID(user_id_str),
            batch_id=UUID(batch_id_str),
            trace_id=self.request.id or f"batch-reverify-{batch_id_str}",
        )
