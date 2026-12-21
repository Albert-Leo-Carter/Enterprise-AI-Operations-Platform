"""Celery task for asynchronous LangGraph AI exception attribution (q_ai_analysis)."""

from __future__ import annotations

from uuid import UUID

from app.db.session import SyncSessionLocal
from app.services.batch_ops_service import run_cluster_ai_sync
from app.services.exception_service import run_ai_analysis_sync
from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="app.tasks.ai_tasks.analyze_exception_task",
    autoretry_for=(OSError,),
    retry_backoff=True,
    max_retries=4,
    soft_time_limit=180,
    time_limit=240,
)
def analyze_exception_task(self, tenant_id_str: str, exception_id_str: str, trace_id: str = "ai-celery") -> dict:
    with SyncSessionLocal() as session:
        run = run_ai_analysis_sync(
            session,
            tenant_id=UUID(tenant_id_str),
            exception_id=UUID(exception_id_str),
            trace_id=trace_id or self.request.id or "ai-celery",
        )
        return {"analysis_id": str(run.id), "status": run.status}


@celery_app.task(
    bind=True,
    name="app.tasks.ai_tasks.analyze_cluster_task",
    autoretry_for=(OSError,),
    retry_backoff=True,
    max_retries=4,
    soft_time_limit=180,
    time_limit=240,
)
def analyze_cluster_task(self, tenant_id_str: str, cluster_id_str: str, trace_id: str = "ai-cluster") -> dict:
    with SyncSessionLocal() as session:
        run = run_cluster_ai_sync(
            session,
            tenant_id=UUID(tenant_id_str),
            cluster_id=UUID(cluster_id_str),
            trace_id=trace_id or self.request.id or "ai-cluster",
        )
        return {"ai_cluster_run_id": str(run.id), "status": run.status}
