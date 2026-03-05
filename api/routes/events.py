from __future__ import annotations

from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api import models, schemas
from api.dependencies import get_db
from core.queueing import (
    enqueue_delivery_job,
    get_rate_limit_per_second,
    set_rate_limit_per_second,
)


router = APIRouter(tags=["events", "internal"])


@router.post("/events", status_code=status.HTTP_202_ACCEPTED)
def ingest_event(
    event_in: schemas.EventIngestRequest,
    db: Session = Depends(get_db),
) -> Dict[str, int]:
    user_id = event_in.user_id
    event_type = event_in.event_type

    event = models.Event(
        user_id=user_id,
        event_type=event_type,
        payload=event_in.payload,
    )
    db.add(event)
    db.flush()

    webhooks = (
        db.query(models.Webhook)
        .filter(models.Webhook.user_id == user_id, models.Webhook.active.is_(True))
        .all()
    )

    matched = 0
    for webhook in webhooks:
        subscribed = webhook.subscribed_events or []
        if "*" in subscribed or event_type in subscribed:
            attempt = models.DeliveryAttempt(
                event_id=event.id,
                webhook_id=webhook.id,
                status="pending",
            )
            db.add(attempt)
            db.flush()
            enqueue_delivery_job(
                user_id=user_id,
                webhook_id=webhook.id,
                event_id=event.id,
                attempt_id=attempt.id,
                url=webhook.url,
                event_type=event_type,
                payload=event_in.payload,
            )
            matched += 1

    db.commit()

    return {"enqueued": matched}


@router.get("/internal/rate-limit", response_model=schemas.RateLimitConfig)
def get_rate_limit() -> schemas.RateLimitConfig:
    limit = get_rate_limit_per_second()
    return schemas.RateLimitConfig(limit_per_second=limit)


@router.put("/internal/rate-limit", response_model=schemas.RateLimitConfig)
def update_rate_limit(config: schemas.RateLimitConfig) -> schemas.RateLimitConfig:
    if config.limit_per_second < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="limit_per_second must be non-negative",
        )
    set_rate_limit_per_second(config.limit_per_second)
    return config

