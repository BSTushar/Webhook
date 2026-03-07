from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.database import Base, engine
from api.routes import events as events_router
from api.routes import webhooks as webhooks_router
from core.config import settings


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("webhook-api")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Webhook Delivery System",
        version="1.0.0",
        description="Multi-user webhook delivery platform with rate limiting and fair scheduling.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(webhooks_router.router)
    app.include_router(events_router.router)

    @app.on_event("startup")
    def on_startup() -> None:
        logger.info("Creating database tables if they do not exist")
        Base.metadata.create_all(bind=engine)
        logger.info("Startup complete", extra={"environment": settings.environment})

    return app


app = create_app()

