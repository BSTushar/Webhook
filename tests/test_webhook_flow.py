from __future__ import annotations

from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from api import models
from api.database import SessionLocal
from core import queueing


def test_create_and_list_webhook(client: TestClient) -> None:
    headers = {"X-User-Id": "123"}
    body = {
        "url": "http://mock_receiver:9000/webhook",
        "events": ["request.created", "request.updated"],
    }

    resp = client.post("/webhooks", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["user_id"] == 123
    assert data["url"] == body["url"]
    assert set(data["subscribed_events"]) == set(body["events"])
    assert data["active"] is True
    assert isinstance(data["secret"], str)
    assert len(data["secret"]) == 64

    resp = client.get("/webhooks", headers=headers)
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 1
    assert items[0]["id"] == data["id"]


def test_toggle_and_delete_webhook(client: TestClient) -> None:
    headers = {"X-User-Id": "42"}
    body = {
        "url": "http://mock_receiver:9000/webhook",
        "events": ["request.created"],
    }

    resp = client.post("/webhooks", json=body, headers=headers)
    assert resp.status_code == 201
    webhook = resp.json()
    webhook_id = webhook["id"]

    resp = client.patch(f"/webhooks/{webhook_id}/toggle", headers=headers)
    assert resp.status_code == 200
    toggled = resp.json()
    assert toggled["active"] is False

    resp = client.delete(f"/webhooks/{webhook_id}", headers=headers)
    assert resp.status_code == 204

    resp = client.get("/webhooks", headers=headers)
    assert resp.status_code == 200
    items = resp.json()
    assert items == []


def test_event_ingestion_fanout(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    captured: List[Dict[str, Any]] = []

    def fake_enqueue_delivery_job(
        user_id: int,
        webhook_id: int,
        event_id: int,
        attempt_id: int,
        url: str,
        event_type: str,
        payload: Dict[str, Any],
    ) -> None:
        captured.append(
            {
                "user_id": user_id,
                "webhook_id": webhook_id,
                "event_id": event_id,
                "attempt_id": attempt_id,
                "url": url,
                "event_type": event_type,
                "payload": payload,
            }
        )

    monkeypatch.setattr(queueing, "enqueue_delivery_job", fake_enqueue_delivery_job)

    headers = {"X-User-Id": "7"}

    body1 = {
        "url": "http://mock_receiver:9000/webhook",
        "events": ["request.created"],
    }
    body2 = {
        "url": "http://mock_receiver:9000/webhook",
        "events": ["*"],
    }

    resp = client.post("/webhooks", json=body1, headers=headers)
    assert resp.status_code == 201
    resp = client.post("/webhooks", json=body2, headers=headers)
    assert resp.status_code == 201

    event_body = {
        "user_id": 7,
        "event_type": "request.created",
        "payload": {"id": "req-1"},
    }
    resp = client.post("/events", json=event_body)
    assert resp.status_code == 202
    data = resp.json()
    assert data["enqueued"] == 2

    assert len(captured) == 2
    assert {j["event_type"] for j in captured} == {"request.created"}
    assert all(j["payload"] == event_body["payload"] for j in captured)

    db = SessionLocal()
    try:
        events = db.query(models.Event).all()
        attempts = db.query(models.DeliveryAttempt).all()
        assert len(events) == 1
        assert len(attempts) == 2
    finally:
        db.close()


def test_rate_limit_endpoints(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    state = {"limit": 10}

    def fake_get_rate_limit_per_second() -> int:
        return state["limit"]

    def fake_set_rate_limit_per_second(limit: int) -> None:
        state["limit"] = limit

    monkeypatch.setattr(queueing, "get_rate_limit_per_second", fake_get_rate_limit_per_second)
    monkeypatch.setattr(queueing, "set_rate_limit_per_second", fake_set_rate_limit_per_second)

    resp = client.get("/internal/rate-limit")
    assert resp.status_code == 200
    assert resp.json() == {"limit_per_second": 10}

    resp = client.put("/internal/rate-limit", json={"limit_per_second": 5})
    assert resp.status_code == 200
    assert resp.json() == {"limit_per_second": 5}
    assert state["limit"] == 5

