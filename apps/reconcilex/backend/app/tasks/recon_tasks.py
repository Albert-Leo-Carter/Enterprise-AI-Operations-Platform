"""Celery task for asynchronous DuckDB reconciliation jobs (q_reconcile)."""

from __future__ import annotations

from uuid import UUID

from app.core.tenant import require_valid_tenant_id, tenant_sync_session
from app.services.recon_service import run_reconciliation_job_sync
from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="app.tasks.recon_tasks.execute_reconciliation_job_task",
    autoretry_for=(OSError,),
    dont_autoretry_for=(PermissionError,),
    retry_backoff=True,
    max_retries=3,
    soft_time_limit=900,
    time_limit=1080,
)
def execute_reconciliation_job_task(self, tenant_id_str: str, job_id_str: str) -> dict:
    tenant_id = require_valid_tenant_id(tenant_id_str)
    task_id = self.request.id or f"recon-{job_id_str}"
    with tenant_sync_session(tenant_id, trace_id=task_id) as session:
        return run_reconciliation_job_sync(
            session,
            tenant_id=tenant_id,
            job_id=UUID(job_id_str),
            task_id=task_id,
        )
