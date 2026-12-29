"""Celery worker task for asynchronous file standardization delegating to the single canonical runner."""

from __future__ import annotations

from uuid import UUID

from app.core.tenant import require_valid_tenant_id, tenant_sync_session
from app.services.standardization_runner import run_batch_standardization_sync
from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="app.tasks.ingest_tasks.process_import_batch_task",
    autoretry_for=(OSError,),
    dont_autoretry_for=(PermissionError,),
    retry_backoff=True,
    max_retries=3,
    soft_time_limit=600,
    time_limit=720,
)
def process_import_batch_task(self, tenant_id_str: str, batch_id_str: str) -> dict:
    tenant_id = require_valid_tenant_id(tenant_id_str)
    batch_id = UUID(batch_id_str)
    task_id = self.request.id or f"celery-{batch_id_str}"
    with tenant_sync_session(tenant_id, trace_id=task_id) as session:
        return run_batch_standardization_sync(
            session,
            tenant_id=tenant_id,
            batch_id=batch_id,
            task_id=task_id,
            actor_id="celery-worker-ingest",
        )
