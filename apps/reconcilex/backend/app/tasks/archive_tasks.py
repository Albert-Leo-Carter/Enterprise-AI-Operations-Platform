"""Celery background tasks for scheduled V1.2.1 cold Parquet archival."""

from __future__ import annotations

from app.services.archive_service import run_scheduled_cold_archive_all_tenants
from app.tasks.celery_app import celery_app


@celery_app.task(name="app.tasks.archive_tasks.run_scheduled_cold_archive")
def run_scheduled_cold_archive() -> dict:
    return run_scheduled_cold_archive_all_tenants()
