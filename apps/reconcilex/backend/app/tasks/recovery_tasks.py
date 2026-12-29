"""Celery Beat watchdog for stalled task detection, lease validation & recovery (q_reverify)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from sqlalchemy import select, update

from app.core.platform_bridge import shared_redact_sensitive_text
from app.core.security import is_distributed_lock_active
from app.core.tenant import (
    apply_for_update_if_supported,
    require_valid_tenant_id,
    tenant_sync_session,
)
from app.db.session import SyncSessionLocal
from app.models.governance import AuditLog, TaskCheckpoint
from app.models.ingestion import ImportBatch
from app.models.reconciliation import ReconciliationJob
from app.models.tenant import Tenant
from app.tasks.celery_app import celery_app
from app.tasks.ingest_tasks import process_import_batch_task
from app.tasks.recon_tasks import execute_reconciliation_job_task

logger = logging.getLogger(__name__)


def _lock_key_for_checkpoint(tenant_id: UUID, cp: TaskCheckpoint) -> str:
    payload = cp.checkpoint_payload or {}
    explicit = payload.get("lock_key")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    if cp.task_type == "RECONCILE":
        return f"recon:{tenant_id}:{cp.business_id}"
    return f"import:{tenant_id}:{cp.business_id}"


@celery_app.task(name="app.tasks.recovery_tasks.recover_stalled_tasks")
def recover_stalled_tasks(stale_seconds: int = 120, max_retries: int = 3) -> dict:
    """Detect truly stalled/crashed tasks without killing healthy long-running tasks holding active locks (RX2-01)."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=stale_seconds)
    recovered = 0
    active_long_running_skipped = 0
    exhausted = 0
    failed_tenants = 0

    with SyncSessionLocal() as list_sess:
        tenants = list_sess.execute(select(Tenant.id).where(Tenant.status == "ACTIVE")).scalars().all()

    for tid in tenants:
        to_dispatch_recon: list[tuple[str, str]] = []
        to_dispatch_import: list[tuple[str, str]] = []
        try:
            with tenant_sync_session(tid, trace_id="beat-watchdog", verify_active=False) as session:
                stalled_stmt = apply_for_update_if_supported(
                    select(TaskCheckpoint).where(
                        TaskCheckpoint.tenant_id == tid,
                        TaskCheckpoint.task_type.in_(("RECONCILE", "IMPORT")),
                        TaskCheckpoint.stage_status == "RUNNING",
                        TaskCheckpoint.last_heartbeat_at < cutoff,
                    ),
                    session,
                )
                stalled = session.execute(stalled_stmt).scalars().all()
                for cp in stalled:
                    lock_key = _lock_key_for_checkpoint(tid, cp)
                    lock_active, holder_token = is_distributed_lock_active(lock_key)
                    expected_owner = (cp.checkpoint_payload or {}).get("owner_token")
                    # Healthy long-running worker still holds live distributed lock -> do NOT kill!
                    if lock_active and (not expected_owner or holder_token == expected_owner):
                        active_long_running_skipped += 1
                        continue

                    if cp.retry_count >= max_retries:
                        # Exhausted max retries: transition cleanly to terminal FAILED/EXHAUSTED
                        if cp.task_type == "RECONCILE":
                            session.execute(
                                update(ReconciliationJob)
                                .where(
                                    ReconciliationJob.id == cp.business_id,
                                    ReconciliationJob.tenant_id == tid,
                                    ReconciliationJob.status == "RUNNING",
                                )
                                .values(status="FAILED", current_stage="RECOVERY_EXHAUSTED")
                            )
                        elif cp.task_type == "IMPORT":
                            session.execute(
                                update(ImportBatch)
                                .where(
                                    ImportBatch.id == cp.business_id,
                                    ImportBatch.tenant_id == tid,
                                    ImportBatch.status == "PARSING",
                                )
                                .values(
                                    status="FAILED",
                                    error_summary={"fatal_error": "Worker lease lost and max recovery retries exhausted"},
                                )
                            )
                        cp.stage_status = "EXHAUSTED"
                        cp.error_message = "Watchdog: worker lock expired and max retries exhausted"
                        cp.last_heartbeat_at = now
                        cp.checkpoint_payload = {
                            **(cp.checkpoint_payload or {}),
                            "timeout_category": "CRASHED_LOCK_LOST_EXHAUSTED",
                            "exhausted_at": now.isoformat(),
                        }
                        session.add(
                            AuditLog(
                                tenant_id=tid,
                                actor_type="SYSTEM",
                                actor_id="watchdog-recovery",
                                action="TASK_RECOVERY_EXHAUSTED",
                                resource_type=cp.task_type.lower(),
                                resource_id=cp.business_id,
                                after_state={
                                    "checkpoint_id": str(cp.id),
                                    "retry_count": cp.retry_count,
                                    "timeout_category": "CRASHED_LOCK_LOST_EXHAUSTED",
                                },
                                trace_id="beat-watchdog",
                            )
                        )
                        exhausted += 1
                        continue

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
                            cp.checkpoint_payload = {
                                **(cp.checkpoint_payload or {}),
                                "timeout_category": "CRASHED_LOCK_LOST",
                                "recovered_at": now.isoformat(),
                            }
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
                            cp.checkpoint_payload = {
                                **(cp.checkpoint_payload or {}),
                                "timeout_category": "CRASHED_LOCK_LOST",
                                "recovered_at": now.isoformat(),
                            }
                            to_dispatch_import.append((str(tid), str(cp.business_id)))
                            recovered += 1
                # Commit state resets BEFORE publishing Celery tasks to eliminate worker race condition
                session.commit()
        except Exception as exc:
            failed_tenants += 1
            logger.error(
                "Watchdog recovery failed for tenant %s: %s",
                tid,
                shared_redact_sensitive_text(str(exc)),
            )
            continue

        for tenant_s, job_s in to_dispatch_recon:
            execute_reconciliation_job_task.delay(tenant_s, job_s)
        for tenant_s, batch_s in to_dispatch_import:
            process_import_batch_task.delay(tenant_s, batch_s)

    return {
        "recovered_tasks": recovered,
        "active_long_running_skipped": active_long_running_skipped,
        "exhausted_tasks": exhausted,
        "failed_tenants": failed_tenants,
    }


@celery_app.task(name="app.tasks.recovery_tasks.expire_overdue_carryovers_task")
def expire_overdue_carryovers_task(as_of_date_iso: str | None = None) -> dict:
    from datetime import date
    from app.services.carryover_service import expire_overdue_carryovers_sync

    cutoff = date.fromisoformat(as_of_date_iso) if as_of_date_iso else None
    with SyncSessionLocal() as list_sess:
        tenants = list_sess.execute(select(Tenant.id).where(Tenant.status == "ACTIVE")).scalars().all()

    total_expired = 0
    failed_tenants = 0
    for tid in tenants:
        try:
            with tenant_sync_session(tid, trace_id="beat-carryover-expire", verify_active=False) as session:
                total_expired += expire_overdue_carryovers_sync(session, tenant_id=tid, as_of_date=cutoff)
        except Exception as exc:
            failed_tenants += 1
            logger.error(
                "Overdue carryover expiration failed for tenant %s: %s",
                tid,
                shared_redact_sensitive_text(str(exc)),
            )
    return {"expired_carryovers": total_expired, "failed_tenants": failed_tenants}


@celery_app.task(
    bind=True,
    name="app.tasks.recovery_tasks.execute_batch_reverify_task",
    autoretry_for=(OSError,),
    dont_autoretry_for=(PermissionError,),
    retry_backoff=True,
    max_retries=3,
    soft_time_limit=300,
    time_limit=360,
)
def execute_batch_reverify_task(self, tenant_id_str: str, user_id_str: str, batch_id_str: str) -> dict:
    from app.services.batch_ops_service import reverify_batch_resolution_sync

    try:
        parsed_tenant_id = UUID(tenant_id_str)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid tenant_id for background task: {tenant_id_str!r}") from exc
    tenant_id = require_valid_tenant_id(parsed_tenant_id)
    trace_id = self.request.id or f"batch-reverify-{batch_id_str}"
    with tenant_sync_session(tenant_id, trace_id=trace_id) as session:
        return reverify_batch_resolution_sync(
            session,
            tenant_id=tenant_id,
            user_id=UUID(user_id_str),
            batch_id=UUID(batch_id_str),
            trace_id=trace_id,
        )
