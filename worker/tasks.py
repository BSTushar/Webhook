from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict

import httpx

from api import models
from api.database import SessionLocal
from core.config import settings
from core.queueing import (
    pull_jobs_for_dispatch,
    refill_and_consume_tokens,
    release_scheduler_lock,
    try_acquire_scheduler_lock,
)
from worker.celery_app import celery


logger = logging.getLogger(__name__)


@celery.task(name="worker.tasks.deliver_webhook")
def deliver_webhook(job: Dict[str, Any]) -> Dict[str, Any]:
    url = job["url"]
    event_type = job["event_type"]
    payload = job["payload"]
    user_id = job["user_id"]
    webhook_id = job["webhook_id"]
    event_id = job["event_id"]
    attempt_id = job["attempt_id"]

    db = SessionLocal()
    try:
        webhook = (
            db.query(models.Webhook)
            .filter(models.Webhook.id == webhook_id)
            .first()
        )
        attempt = (
            db.query(models.DeliveryAttempt)
            .filter(models.DeliveryAttempt.id == attempt_id)
            .first()
        )

        body = {"event_type": event_type, "payload": payload}

        import hashlib
        import hmac
        import json

        body_bytes = json.dumps(body, separators=(",", ":"), sort_keys=True).encode(
            "utf-8"
        )
        headers: Dict[str, str] = {"Content-Type": "application/json"}

        if webhook and webhook.secret:
            signature = hmac.new(
                webhook.secret.encode("utf-8"), body_bytes, hashlib.sha256
            ).hexdigest()
            headers["X-Webhook-Signature"] = signature

        try:
            with httpx.Client(timeout=settings.webhook_timeout_seconds) as client:
                response = client.post(url, content=body_bytes, headers=headers)
            success = 200 <= response.status_code < 300
            outcome = "success" if success else "failure"
            logger.info(
                "Webhook delivery completed",
                extra={
                    "user_id": user_id,
                    "webhook_id": webhook_id,
                    "event_type": event_type,
                    "url": url,
                    "status_code": response.status_code,
                    "outcome": outcome,
                },
            )
            if attempt:
                attempt.status = outcome
                attempt.http_status = response.status_code
                attempt.error_message = None
                attempt.completed_at = datetime.utcnow()
                db.add(attempt)
                db.commit()
            return {
                "user_id": user_id,
                "webhook_id": webhook_id,
                "status_code": response.status_code,
                "success": success,
            }
        except Exception as exc:
            logger.error(
                "Webhook delivery failed",
                exc_info=exc,
                extra={
                    "user_id": user_id,
                    "webhook_id": webhook_id,
                    "event_type": event_type,
                    "url": url,
                },
            )
            if attempt:
                attempt.status = "failure"
                attempt.http_status = None
                attempt.error_message = str(exc)[:1024]
                attempt.completed_at = datetime.utcnow()
                db.add(attempt)
                db.commit()
            return {
                "user_id": user_id,
                "webhook_id": webhook_id,
                "status_code": None,
                "success": False,
            }
    finally:
        db.close()


@celery.task(name="worker.tasks.dispatch_deliveries")
def dispatch_deliveries() -> int:
    if not try_acquire_scheduler_lock():
        return 0

    try:
        requested = 1000
        allowed = refill_and_consume_tokens(requested)
        if allowed <= 0:
            return 0

        jobs = pull_jobs_for_dispatch(allowed)
        dispatched = 0

        for job in jobs:
            deliver_webhook.delay(
                {
                    "user_id": job.user_id,
                    "webhook_id": job.webhook_id,
                    "url": job.url,
                    "event_type": job.event_type,
                    "payload": job.payload,
                }
            )
            dispatched += 1

        if dispatched:
            logger.info("Dispatched delivery jobs", extra={"count": dispatched})

        return dispatched
    finally:
        release_scheduler_lock()

