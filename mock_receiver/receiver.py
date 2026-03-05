from __future__ import annotations

import logging
from typing import Any, Dict

from fastapi import FastAPI, Request


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("mock-receiver")

app = FastAPI(
    title="Mock Webhook Receiver",
    version="1.0.0",
    description="Simple service that logs incoming webhook payloads.",
)


@app.post("/webhook")
async def receive_webhook(request: Request) -> Dict[str, Any]:
    payload = await request.json()
    logger.info("Received webhook payload", extra={"payload": payload})
    return {"status": "ok"}

