"""Celery worker & Beat tasks for automated V1.2 data ingestion connectors (q_ingest)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from app.db.session import SyncSessionLocal
from app.services.connector_service import dispatch_due_connectors_sync, execute_connector_run_sync
from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="app.tasks.connector_tasks.execute_connector_run_task",
    autoretry_for=(OSError,),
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
    with SyncSessionLocal() as session:
        return execute_connector_run_sync(
            session,
            tenant_id=UUID(tenant_id_str),
            run_id=UUID(run_id_str),
            task_id=self.request.id or f"connector-{run_id_str}",
            business_date_start=date.fromisoformat(biz_start_iso) if biz_start_iso else None,
            business_date_end=date.fromisoformat(biz_end_iso) if biz_end_iso else None,
        )


@celery_app.task(name="app.tasks.connector_tasks.dispatch_due_connectors")
def dispatch_due_connectors() -> dict:
    return dispatch_due_connectors_sync()
