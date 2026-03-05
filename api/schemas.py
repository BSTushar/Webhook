from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Literal

from pydantic import BaseModel, AnyHttpUrl, Field


EventType = Literal["request.created", "request.updated", "request.deleted"]
SubscriptionEventType = Literal["request.created", "request.updated", "request.deleted", "*"]


class WebhookBase(BaseModel):
    url: AnyHttpUrl
    events: List[SubscriptionEventType] = Field(
        ..., description="Subscribed event types, or '*' for all events"
    )


class WebhookCreate(WebhookBase):
    pass


class WebhookUpdate(BaseModel):
    url: Optional[AnyHttpUrl] = None
    events: Optional[List[EventType]] = None


class WebhookRead(BaseModel):
    id: int
    user_id: int
    url: AnyHttpUrl
    subscribed_events: List[str]
    secret: str
    active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        orm_mode = True


class EventIngestRequest(BaseModel):
    user_id: int
    event_type: EventType
    payload: Dict[str, Any]


class RateLimitConfig(BaseModel):
    limit_per_second: int = Field(..., ge=0)

