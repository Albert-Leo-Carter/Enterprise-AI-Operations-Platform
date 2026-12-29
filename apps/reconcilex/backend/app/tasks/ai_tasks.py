"""Celery task for asynchronous LangGraph AI exception attribution (q_ai_analysis)."""

from __future__ import annotations

from uuid import UUID

import httpx

from app.core.tenant import require_valid_tenant_id, tenant_sync_session
from app.services.batch_ops_service import run_cluster_ai_sync
from app.services.exception_service import run_ai_analysis_sync
from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="app.tasks.ai_tasks.analyze_exception_task",
    autoretry_for=(OSError, httpx.HTTPError),
    dont_autoretry_for=(PermissionError,),
    retry_backoff=True,
    max_retries=4,
    soft_time_limit=180,
    time_limit=240,
)
def analyze_exception_task(self, tenant_id_str: str, exception_id_str: str, trace_id: str = "ai-celery") -> dict:
    tenant_id = require_valid_tenant_id(tenant_id_str)
    resolved_trace = trace_id or self.request.id or "ai-celery"
    with tenant_sync_session(tenant_id, trace_id=resolved_trace) as session:
        run = run_ai_analysis_sync(
            session,
            tenant_id=tenant_id,
            exception_id=UUID(exception_id_str),
            trace_id=resolved_trace,
        )
        return {"analysis_id": str(run.id), "status": run.status}


@celery_app.task(
    bind=True,
    name="app.tasks.ai_tasks.analyze_cluster_task",
    autoretry_for=(OSError, httpx.HTTPError),
    dont_autoretry_for=(PermissionError,),
    retry_backoff=True,
    max_retries=4,
    soft_time_limit=180,
    time_limit=240,
)
def analyze_cluster_task(self, tenant_id_str: str, cluster_id_str: str, trace_id: str = "ai-cluster") -> dict:
    tenant_id = require_valid_tenant_id(tenant_id_str)
    resolved_trace = trace_id or self.request.id or "ai-cluster"
    with tenant_sync_session(tenant_id, trace_id=resolved_trace) as session:
        run = run_cluster_ai_sync(
            session,
            tenant_id=tenant_id,
            cluster_id=UUID(cluster_id_str),
            trace_id=resolved_trace,
        )
        return {"ai_cluster_run_id": str(run.id), "status": run.status}
