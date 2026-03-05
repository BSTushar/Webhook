from __future__ import annotations

import logging

from celery import Celery

from core.config import settings


logger = logging.getLogger(__name__)


celery = Celery(
    "webhook_worker",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "dispatch-deliveries": {
            "task": "worker.tasks.dispatch_deliveries",
            "schedule": 0.2,
        }
    },
)

celery.autodiscover_tasks(["worker"])

