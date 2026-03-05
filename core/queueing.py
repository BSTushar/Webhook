from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Dict, List

from .config import settings
from .redis_client import get_redis_client


FAIR_USER_QUEUE_KEY = "fair:user_queue:{user_id}"
FAIR_ACTIVE_USERS_KEY = "fair:active_users"
FAIR_USERS_WITH_PENDING_KEY = "fair:users_with_pending"

RATE_LIMIT_CONFIG_KEY = "rate_limit:config"
RATE_LIMIT_BUCKET_KEY = "rate_limit:bucket"

SCHEDULER_LOCK_KEY = "scheduler:lock"


@dataclass
class DeliveryJob:
    user_id: int
    webhook_id: int
    event_id: int
    attempt_id: int
    url: str
    event_type: str
    payload: Dict[str, Any]

    @classmethod
    def from_json(cls, raw: str) -> "DeliveryJob":
        data = json.loads(raw)
        return cls(
            user_id=int(data["user_id"]),
            webhook_id=int(data["webhook_id"]),
            event_id=int(data["event_id"]),
            attempt_id=int(data["attempt_id"]),
            url=str(data["url"]),
            event_type=str(data["event_type"]),
            payload=data["payload"],
        )

    def to_json(self) -> str:
        return json.dumps(
            {
                "user_id": self.user_id,
                "webhook_id": self.webhook_id,
                "event_id": self.event_id,
                "attempt_id": self.attempt_id,
                "url": self.url,
                "event_type": self.event_type,
                "payload": self.payload,
            }
        )


def _user_queue_key(user_id: int) -> str:
    return FAIR_USER_QUEUE_KEY.format(user_id=user_id)


def enqueue_delivery_job(
    user_id: int,
    webhook_id: int,
    event_id: int,
    attempt_id: int,
    url: str,
    event_type: str,
    payload: Dict[str, Any],
) -> None:
    client = get_redis_client()
    job = DeliveryJob(
        user_id=user_id,
        webhook_id=webhook_id,
        event_id=event_id,
        attempt_id=attempt_id,
        url=url,
        event_type=event_type,
        payload=payload,
    )
    queue_key = _user_queue_key(user_id)

    pipe = client.pipeline()
    pipe.rpush(queue_key, job.to_json())
    pipe.sadd(FAIR_USERS_WITH_PENDING_KEY, user_id)
    results = pipe.execute()

    try:
        added = int(results[1])
    except (IndexError, TypeError, ValueError):
        added = 0

    if added == 1:
        client.rpush(FAIR_ACTIVE_USERS_KEY, user_id)


def try_acquire_scheduler_lock(ttl_seconds: int = 5) -> bool:
    client = get_redis_client()
    acquired = client.set(SCHEDULER_LOCK_KEY, "1", nx=True, ex=ttl_seconds)
    return bool(acquired)


def release_scheduler_lock() -> None:
    client = get_redis_client()
    client.delete(SCHEDULER_LOCK_KEY)


def pull_jobs_for_dispatch(max_jobs: int) -> List[DeliveryJob]:
    client = get_redis_client()
    jobs: List[DeliveryJob] = []

    while len(jobs) < max_jobs:
        user_id_raw = client.lpop(FAIR_ACTIVE_USERS_KEY)
        if user_id_raw is None:
            break

        try:
            user_id = int(user_id_raw)
        except ValueError:
            continue

        queue_key = _user_queue_key(user_id)
        job_raw = client.lpop(queue_key)

        if job_raw is None:
            client.srem(FAIR_USERS_WITH_PENDING_KEY, user_id)
            continue

        jobs.append(DeliveryJob.from_json(job_raw))

        if client.llen(queue_key) > 0:
            client.rpush(FAIR_ACTIVE_USERS_KEY, user_id)
        else:
            client.srem(FAIR_USERS_WITH_PENDING_KEY, user_id)

        if len(jobs) >= max_jobs:
            break

    return jobs


def get_rate_limit_per_second() -> int:
    client = get_redis_client()
    value = client.hget(RATE_LIMIT_CONFIG_KEY, "limit_per_second")
    if value is None:
        return settings.global_rate_limit_per_second
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return settings.global_rate_limit_per_second
    return max(parsed, 0)


def set_rate_limit_per_second(limit_per_second: int) -> None:
    client = get_redis_client()
    client.hset(RATE_LIMIT_CONFIG_KEY, mapping={"limit_per_second": int(limit_per_second)})


def _get_bucket_state() -> tuple[float, float]:
    client = get_redis_client()
    data = client.hgetall(RATE_LIMIT_BUCKET_KEY)
    tokens_raw = data.get("tokens")
    ts_raw = data.get("last_refill_ts")
    try:
        tokens = float(tokens_raw) if tokens_raw is not None else 0.0
    except (TypeError, ValueError):
        tokens = 0.0
    try:
        last_refill_ts = float(ts_raw) if ts_raw is not None else time.time()
    except (TypeError, ValueError):
        last_refill_ts = time.time()
    return tokens, last_refill_ts


def _set_bucket_state(tokens: float, last_refill_ts: float) -> None:
    client = get_redis_client()
    client.hset(
        RATE_LIMIT_BUCKET_KEY,
        mapping={"tokens": tokens, "last_refill_ts": last_refill_ts},
    )


def refill_and_consume_tokens(requested: int) -> int:
    if requested <= 0:
        return 0

    limit_per_second = get_rate_limit_per_second()
    if limit_per_second <= 0:
        return 0

    now = time.time()
    tokens, last_refill_ts = _get_bucket_state()

    elapsed = max(now - last_refill_ts, 0.0)
    tokens = min(limit_per_second, tokens + elapsed * limit_per_second)

    granted = min(int(tokens), requested)
    tokens -= granted

    _set_bucket_state(tokens, now)
    return granted

