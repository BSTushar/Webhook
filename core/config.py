from functools import lru_cache

from pydantic import BaseSettings


class Settings(BaseSettings):
    database_url: str = (
        "postgresql+psycopg2://webhook_user:webhook_password@postgres:5432/webhooks"
    )

    redis_url: str = "redis://redis:6379/0"
    celery_broker_url: str = "redis://redis:6379/0"
    celery_result_backend: str = "redis://redis:6379/1"

    webhook_timeout_seconds: int = 5

    global_rate_limit_per_second: int = 10

    environment: str = "development"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

