"""Celery multi-queue configuration with reliable delivery and queue isolation."""

from __future__ import annotations

from celery import Celery
from kombu import Queue

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "reconcilex",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.tasks.ingest_tasks",
        "app.tasks.connector_tasks",
        "app.tasks.recon_tasks",
        "app.tasks.ai_tasks",
        "app.tasks.recovery_tasks",
        "app.tasks.archive_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_queues=(
        Queue("q_ingest"),
        Queue("q_reconcile"),
        Queue("q_ai_analysis"),
        Queue("q_reverify"),
    ),
    task_routes={
        "app.tasks.ingest_tasks.*": {"queue": "q_ingest"},
        "app.tasks.connector_tasks.*": {"queue": "q_ingest"},
        "app.tasks.recon_tasks.*": {"queue": "q_reconcile"},
        "app.tasks.ai_tasks.*": {"queue": "q_ai_analysis"},
        "app.tasks.recovery_tasks.*": {"queue": "q_reverify"},
        "app.tasks.archive_tasks.*": {"queue": "q_reverify"},
    },
    beat_schedule={
        "watchdog-recover-stalled-tasks": {
            "task": "app.tasks.recovery_tasks.recover_stalled_tasks",
            "schedule": 60.0,
        },
        "watchdog-expire-overdue-carryovers": {
            "task": "app.tasks.recovery_tasks.expire_overdue_carryovers_task",
            "schedule": 3600.0,
        },
        "scheduler-dispatch-due-connectors": {
            "task": "app.tasks.connector_tasks.dispatch_due_connectors",
            "schedule": 60.0,
        },
        "scheduler-cold-archive-batches": {
            "task": "app.tasks.archive_tasks.run_scheduled_cold_archive",
            "schedule": 21600.0,
        },
    },
)
