from __future__ import annotations

from typing import List, Optional

import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from api import models, schemas
from api.dependencies import get_current_user_id, get_db


router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("", response_model=schemas.WebhookRead, status_code=status.HTTP_201_CREATED)
def create_webhook(
    webhook_in: schemas.WebhookCreate,
    db: Session = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> models.Webhook:
    secret = secrets.token_hex(32)
    webhook = models.Webhook(
        user_id=user_id,
        url=str(webhook_in.url),
        subscribed_events=list(webhook_in.events),
        secret=secret,
        active=True,
    )
    db.add(webhook)
    db.commit()
    db.refresh(webhook)
    return webhook


@router.get("", response_model=List[schemas.WebhookRead])
def list_webhooks(
    status_filter: Optional[str] = Query(
        None, alias="status", regex="^(active|disabled)$"
    ),
    db: Session = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> List[models.Webhook]:
    query = db.query(models.Webhook).filter(models.Webhook.user_id == user_id)
    if status_filter == "active":
        query = query.filter(models.Webhook.active.is_(True))
    elif status_filter == "disabled":
        query = query.filter(models.Webhook.active.is_(False))
    return query.order_by(models.Webhook.id.asc()).all()


@router.put("/{webhook_id}", response_model=schemas.WebhookRead)
def update_webhook(
    webhook_id: int,
    webhook_in: schemas.WebhookUpdate,
    db: Session = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> models.Webhook:
    webhook = (
        db.query(models.Webhook)
        .filter(models.Webhook.id == webhook_id, models.Webhook.user_id == user_id)
        .first()
    )
    if not webhook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")

    if webhook_in.url is not None:
        webhook.url = str(webhook_in.url)
    if webhook_in.events is not None:
        webhook.subscribed_events = list(webhook_in.events)

    db.add(webhook)
    db.commit()
    db.refresh(webhook)
    return webhook


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_webhook(
    webhook_id: int,
    db: Session = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> None:
    webhook = (
        db.query(models.Webhook)
        .filter(models.Webhook.id == webhook_id, models.Webhook.user_id == user_id)
        .first()
    )
    if not webhook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")

    db.delete(webhook)
    db.commit()


@router.patch("/{webhook_id}/toggle", response_model=schemas.WebhookRead)
def toggle_webhook(
    webhook_id: int,
    db: Session = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> models.Webhook:
    webhook = (
        db.query(models.Webhook)
        .filter(models.Webhook.id == webhook_id, models.Webhook.user_id == user_id)
        .first()
    )
    if not webhook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")

    webhook.active = not webhook.active
    db.add(webhook)
    db.commit()
    db.refresh(webhook)
    return webhook

