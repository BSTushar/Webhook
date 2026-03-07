# Webhook Delivery System

A production-grade, multi-user webhook delivery system demonstrating clean architecture, distributed job processing, global rate limiting, and fair scheduling. Everything runs with a single command:

```bash
docker compose up --build
```

Once running:

- **API** → `http://localhost:8000` (Swagger UI at `/docs`)
- **Mock receiver** → `http://localhost:9000/webhook`

---

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/)
- [Docker Compose](https://docs.docker.com/compose/install/) v2 (`docker compose`)

No Python or other dependencies needed on the host.

---

## Quick start

1. **Start Docker Desktop** (required on Windows/macOS).
2. From the repo root:

   ```bash
   docker compose up --build
   ```

3. Wait until Postgres is healthy and the API logs show `Application startup complete` (first run can take ~30–60 seconds).
4. Open **http://localhost:8000/docs** to try the API. For `/webhooks` endpoints, add header **`X-User-Id`** (e.g. `123`) via “Authorize” or in each request.

---

## System architecture

- **API (FastAPI)** — Webhook CRUD, event ingestion, rate limit management. CORS enabled for browser clients.
- **Worker (Celery + Redis)** — Fair, rate-limited scheduling and HTTP delivery. Runs as non-root in container.
- **PostgreSQL** — Persistent storage for webhooks. API and worker start only after Postgres is healthy.
- **Redis** — Celery broker, result backend, fair queues, and token-bucket state.
- **Mock receiver** — Simulates customer webhook endpoints and logs payloads.

```
         +---------------------------+
         |      Client / System       |
         +-------------+--------------+
                       |
                       | HTTP (X-User-Id, /webhooks, /events)
                       v
         +---------------------------+
         |         FastAPI API        |
         |  - /webhooks CRUD          |
         |  - /events ingestion       |
         |  - /internal/rate-limit     |
         +-------------+--------------+
                       |
   Webhook metadata    | event fan-out (jobs)
  (PostgreSQL)         v
+----------------+   +------------------------+
|   PostgreSQL   |   |   Redis (fair queues)   |
|  webhooks tbl  |   |  - per-user queues     |
+----------------+   |  - token bucket state   |
                     +-----------+-------------+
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

## API overview

All user-facing endpoints require the header:

```
X-User-Id: <positive integer>
```

### Webhook management

| Method | Path | Description |
|--------|------|-------------|
| POST   | `/webhooks` | Create webhook |
| GET    | `/webhooks` | List webhooks (optional `?status=active` or `?status=disabled`) |
| PUT    | `/webhooks/{id}` | Update webhook |
| DELETE | `/webhooks/{id}` | Delete webhook |
| PATCH  | `/webhooks/{id}/toggle` | Enable/disable webhook |

**Create webhook** body:

```json
{
  "url": "http://mock_receiver:9000/webhook",
  "events": ["request.created", "request.updated"]
}
```

Use `"*"` in `events` to subscribe to all event types.

### Event ingestion

**POST** `/events` — Internal; no `X-User-Id` required.

```json
{
  "user_id": 123,
  "event_type": "request.created",
  "payload": { "id": "req-1", "status": "created" }
}
```

Event types: `request.created`, `request.updated`, `request.deleted`. Active webhooks for that user whose `events` match (or are `"*"`) get one delivery job each.

### Rate limit (internal)

- **GET** `/internal/rate-limit` — Returns `{ "limit_per_second": 10 }`.
- **PUT** `/internal/rate-limit` — Body: `{ "limit_per_second": 5 }`. Takes effect without restart.

---

## Example: full flow

```bash
# 1. Create a webhook (use X-User-Id)
curl -X POST http://localhost:8000/webhooks \
  -H "Content-Type: application/json" \
  -H "X-User-Id: 123" \
  -d '{"url": "http://mock_receiver:9000/webhook", "events": ["request.created", "request.updated"]}'

# 2. Ingest an event
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" \
  -d '{"user_id": 123, "event_type": "request.created", "payload": {"id": "req-1", "status": "created"}}'

# 3. List webhooks
curl http://localhost:8000/webhooks -H "X-User-Id: 123"
```

Check **worker** and **mock_receiver** logs for delivery and received payload.

---

## Project layout

| Path | Purpose |
|------|---------|
| `api/` | FastAPI app, DB, models, schemas, webhook & event routes, CORS |
| `core/` | Config, Redis client, queueing, token-bucket, fair scheduling |
| `worker/` | Celery app, beat schedule, `dispatch_deliveries`, `deliver_webhook` |
| `mock_receiver/` | Small FastAPI app on port 9000, `/webhook` logs payloads |
| `infra/` | Dockerfiles for API, worker, receiver; compose uses root `docker-compose.yml` |

---

## Rate limiting & fair scheduling

- **Global rate limit**: Token bucket in Redis; max deliveries per second configurable via `/internal/rate-limit`  (default 10).
- **Fair scheduling**: Per-user queues in Redis; round-robin over users with pending jobs so one user cannot starve others.
- **Fairness strategy**: We use **per-user FIFO queues** plus a **round-robin active-user list**: the dispatcher pops the next user from the list, delivers one job from that user’s queue, then re-appends the user if they still have pending jobs. So if User A has 1,000 deliveries draining and User B publishes 1 event, User B’s delivery is interleaved (within a few seconds) rather than waiting for A’s backlog. **Alternatives considered**: (1) single global FIFO — simple but one heavy user starves others; (2) strict per-user rate caps — fair but more complex and less efficient under bursty load. **Trade-off**: round-robin gives bounded delay for small users while keeping a single global rate limit and simple implementation.
---

## License

MIT 
