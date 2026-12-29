"""Celery worker & Beat tasks for automated V1.2 data ingestion connectors (q_ingest)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from app.core.tenant import require_valid_tenant_id, tenant_sync_session
from app.services.connector_service import dispatch_due_connectors_sync, execute_connector_run_sync
from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="app.tasks.connector_tasks.execute_connector_run_task",
    autoretry_for=(OSError,),
    dont_autoretry_for=(PermissionError,),
    retry_backoff=True,
    max_retries=3,
    soft_time_limit=600,
    time_limit=720,
)
def execute_connector_run_task(
    self,
    tenant_id_str: str,
    run_id_str: str,
    biz_start_iso: str | None = None,
    biz_end_iso: str | None = None,
) -> dict:
    tenant_id = require_valid_tenant_id(tenant_id_str)
    task_id = self.request.id or f"connector-{run_id_str}"
    with tenant_sync_session(tenant_id, trace_id=task_id) as session:
        return execute_connector_run_sync(
            session,
            tenant_id=tenant_id,
            run_id=UUID(run_id_str),
            task_id=task_id,
            business_date_start=date.fromisoformat(biz_start_iso) if biz_start_iso else None,
            business_date_end=date.fromisoformat(biz_end_iso) if biz_end_iso else None,
        )


@celery_app.task(name="app.tasks.connector_tasks.dispatch_due_connectors")
def dispatch_due_connectors() -> dict:
    return dispatch_due_connectors_sync()
