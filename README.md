## Webhook Delivery System

A production-grade, multi-user webhook delivery system demonstrating clean architecture, distributed job processing, global rate limiting, and fair scheduling. Everything runs with a single command:

```bash
docker compose up --build
```

Once running:

- API is at `http://localhost:8000` (with Swagger UI at `/docs`)
- Mock receiver is at `http://localhost:9000/webhook`

---

### System architecture

High level:

- **API service (FastAPI)**: webhook CRUD, event ingestion, rate limit management.
- **Worker service (Celery + Redis)**: fair, rate-limited scheduling and HTTP delivery.
- **PostgreSQL**: persistent storage for webhooks.
- **Redis**: Celery broker / result backend + fair queues + token-bucket state.
- **Mock receiver**: simulates customer webhook endpoints and logs payloads.

ASCII diagram:

```text
             +---------------------------+
             |      Client / System      |
             +-------------+-------------+
                           |
                           | HTTP (X-User-Id, /webhooks, /events)
                           v
             +---------------------------+
             |         FastAPI API       |
             |  - /webhooks CRUD         |
             |  - /events ingestion      |
             |  - /internal/rate-limit   |
             +-------------+-------------+
                           |
       Webhook metadata    | event fan-out (jobs)
      (PostgreSQL)         v
   +----------------+   +------------------------+
   |   PostgreSQL   |   |   Redis (fair queues)  |
   |  webhooks tbl  |   |  - per-user queues     |
   +----------------+   |  - active user list    |
                        |  - token bucket state  |
                        +-----------+------------+
                                    |
                         fair, rate-limited jobs
                                    v
                        +------------------------+
                        |  Celery Worker + Beat  |
                        |  - dispatch_deliveries |
                        |  - deliver_webhook     |
                        +-----------+------------+
                                    |
                                    | HTTP POST
                                    v
                        +------------------------+
                        |   Mock Receiver        |
                        |  /webhook (logs body)  |
                        +------------------------+
```

---

### Components overview

- **`api/`**
  - `main.py`: FastAPI app bootstrap; creates DB tables on startup.
  - `database.py`: SQLAlchemy engine/session setup.
  - `models.py`: `Webhook` ORM model.
  - `schemas.py`: Pydantic models for requests/responses.
  - `dependencies.py`: DB session + `X-User-Id` extraction.
  - `routes/webhooks.py`: webhook CRUD + toggle.
  - `routes/events.py`: event ingestion + rate limit endpoints.

- **`core/`**
  - `config.py`: central configuration via Pydantic `BaseSettings`.
  - `redis_client.py`: singleton Redis client.
  - `queueing.py`: per-user queues, fair scheduling, token-bucket logic.

- **`worker/`**
  - `celery_app.py`: Celery configuration and beat schedule.
  - `tasks.py`: `dispatch_deliveries` scheduler + `deliver_webhook` worker.

- **`mock_receiver/`**
  - `receiver.py`: FastAPI app exposing `/webhook`, logging payloads.

- **`infra/`**
  - `Dockerfile.api`: API container.
  - `Dockerfile.worker`: worker container.
  - `Dockerfile.receiver`: mock receiver container.
  - `docker-compose.yml`: infra-local compose (root `docker-compose.yml` is what you normally use).

---

### API endpoints

All user-facing endpoints expect header:

```text
X-User-Id: <integer>
```

#### Webhook management

- **Create webhook**
  - **POST** `/webhooks`
  - Body:
    ```json
    {
      "url": "http://mock_receiver:9000/webhook",
      "events": ["request.created", "request.updated"]
    }
    ```
    - `events` may also contain `"*"` to subscribe to **all** events.

- **List webhooks**
  - **GET** `/webhooks`
  - Optional filter:
    - `/webhooks?status=active`
    - `/webhooks?status=disabled`

- **Update webhook**
  - **PUT** `/webhooks/{id}`
  - Body (any subset):
    ```json
    {
      "url": "http://mock_receiver:9000/webhook",
      "events": ["request.created", "request.deleted"]
    }
    ```

- **Delete webhook**
  - **DELETE** `/webhooks/{id}`

- **Enable / disable webhook**
  - **PATCH** `/webhooks/{id}/toggle`

#### Event ingestion (internal)

- **POST** `/events`
  - Body:
    ```json
    {
      "user_id": 123,
      "event_type": "request.created",
      "payload": {
        "id": "abc-123",
        "status": "pending"
      }
    }
    ```
  - Event types:
    - `request.created`
    - `request.updated`
    - `request.deleted`
  - Behavior:
    - Finds all **active** webhooks for `user_id`.
    - Matches those whose `subscribed_events` contain the specific event type or `"*"`.
    - Enqueues one delivery job per matching webhook into the fair scheduling queues.

#### Global rate limit management

- **GET** `/internal/rate-limit`
  - Returns:
    ```json
    { "limit_per_second": 10 }
    ```

- **PUT** `/internal/rate-limit`
  - Body:
    ```json
    { "limit_per_second": 5 }
    ```
  - Takes effect **without restarting** any service.

---

### Rate limiting strategy

The system enforces a **global delivery rate limit** using a **token bucket** stored in Redis:

- Configuration in Redis:
  - Key `rate_limit:config`:
    - `limit_per_second`: the configured rate.
- State in Redis:
  - Key `rate_limit:bucket`:
    - `tokens`: current available tokens (float).
    - `last_refill_ts`: last refill timestamp.

Algorithm each scheduler tick (`dispatch_deliveries`):

- Compute elapsed time since last refill.
- Refill `tokens += elapsed * limit_per_second`, capped at `limit_per_second`.
- Let `granted = min(tokens, requested_jobs)`; decrement `tokens -= granted`.
- Only `granted` jobs are dispatched to `deliver_webhook`.

The `/internal/rate-limit` endpoints read/write `limit_per_second` in Redis so you can adjust the limit at runtime with no restart.

---

### Fair scheduling strategy (multi-user fairness)

Goal: one user cannot starve others, even if they produce many more events.

Implementation:

- **Per-user queues**:
  - For each user `u`, jobs are stored in `fair:user_queue:{u}` (Redis `LIST`).
- **Active user rotation**:
  - `fair:active_users` (Redis `LIST`) holds user IDs that currently have pending jobs.
  - `fair:users_with_pending` (Redis `SET`) avoids adding the same user to `active_users` multiple times.
- **Enqueueing** (API `/events`):
  - When a job for user `u` is added:
    - Push job JSON to `fair:user_queue:{u}`.
    - If `u` was not already pending, append `u` to `fair:active_users`.
- **Scheduling** (`dispatch_deliveries` task):
  - Pulls at most `N` jobs per tick, where `N` is limited by the token bucket.
  - In a loop:
    - `LPOP` a `user_id` from `fair:active_users`.
    - `LPOP` one job from that user’s queue.
    - If the user still has jobs, `RPUSH` the user ID back to `fair:active_users`.
    - If the queue is empty, remove the user from `fair:users_with_pending`.

Effect:

- If User A has 10,000 jobs and User B has 1 job:
  - The scheduler will dispatch A1, B1, A2, A3, ... rather than A1..A10000 then B1.
- Combined with the **global token bucket**, it guarantees:
  - Total dispatch rate ≤ `limit_per_second`.
  - Each active user gets a fair share of dispatch slots.

---

### Setup and running

#### Prerequisites

- Docker
- Docker Compose v2 (typically `docker compose` command)

No other local setup is required. You **do not** need to install Python or dependencies on the host.

#### Run the stack

From the repository root:

```bash
docker compose up --build
```

This starts:

- `postgres` (database)
- `redis` (broker + rate limit / queue state)
- `api` (FastAPI service on `8000`)
- `worker` (Celery worker + beat)
- `mock_receiver` (receiver on `9000`)

The API will automatically create the database tables on startup.

---

### Example usage

Once containers are healthy:

1. **Register a webhook for a user**

   ```bash
   curl -X POST http://localhost:8000/webhooks \
     -H "Content-Type: application/json" \
     -H "X-User-Id: 123" \
     -d '{
       "url": "http://mock_receiver:9000/webhook",
       "events": ["request.created", "request.updated"]
     }'
   ```

2. **Ingest an event**

   ```bash
   curl -X POST http://localhost:8000/events \
     -H "Content-Type: application/json" \
     -d '{
       "user_id": 123,
       "event_type": "request.created",
       "payload": { "id": "req-1", "status": "created" }
     }'
   ```

3. **Observe delivery**

   - In the `worker` container logs, you should see structured logs about deliveries.
   - In the `mock_receiver` container logs, you should see:
     - A `Received webhook payload` log with the JSON body.

4. **Inspect and change rate limit**

   ```bash
   curl http://localhost:8000/internal/rate-limit

   curl -X PUT http://localhost:8000/internal/rate-limit \
     -H "Content-Type: application/json" \
     -d '{ "limit_per_second": 5 }'
   ```

---

### Notes for reviewers

- The project is intentionally structured with clear boundaries:
  - API / DB / schemas (`api/`)
  - Shared config and queue/rate-limit logic (`core/`)
  - Worker and scheduler (`worker/`)
  - External-facing subscriber simulation (`mock_receiver/`)
- Docker Compose brings up everything with one command.
- The system demonstrates:
  - Webhook fan-out per user and per subscription.
  - Durable job queuing into Redis.
  - Celery-based workers with structured logging.
  - Global rate limiting via token bucket.
  - Fair scheduling via per-user queues and round-robin dispatch.

#   W e b h o o k  
 #   W e b h o o k  
 