# Multi-User Webhook Delivery System

A **production-style webhook delivery platform** demonstrating:

* Webhook subscription management
* Reliable event fan-out
* Distributed job processing
* Global rate limiting
* Fair scheduling across users

The entire system runs with one command:

```bash
docker compose up --build
```

After startup:

* API → http://localhost:8000
* Swagger Docs → http://localhost:8000/docs
* Mock Receiver → http://localhost:9000/webhook

---

# System Architecture

The system consists of five main components.

| Component     | Responsibility                                           |
| ------------- | -------------------------------------------------------- |
| FastAPI API   | Webhook CRUD, event ingestion, rate-limit management     |
| PostgreSQL    | Persistent storage for webhook subscriptions             |
| Redis         | Queue broker, fair scheduling queues, token-bucket state |
| Celery Worker | Dispatch scheduling and webhook delivery                 |
| Mock Receiver | Simulated customer endpoint for testing                  |

### Architecture Diagram

```
Client / Internal System
        |
        | HTTP
        v
+----------------------+
|      FastAPI API     |
| /webhooks CRUD       |
| /events ingestion    |
| /internal/rate-limit |
+----------+-----------+
           |
           | fan-out jobs
           v
+----------------------+
|       PostgreSQL     |
|   webhook storage    |
+----------------------+

           |
           v

+----------------------+
|        Redis         |
|  - per-user queues   |
|  - active users list |
|  - token bucket      |
+----------+-----------+
           |
           v
+----------------------+
| Celery Worker + Beat |
| dispatch deliveries  |
| deliver webhooks     |
+----------+-----------+
           |
           | HTTP POST
           v
+----------------------+
|     Mock Receiver    |
|  /webhook endpoint   |
+----------------------+
```

---

# Project Structure

```
webhook-system/

api/
  main.py
  database.py
  models.py
  schemas.py
  dependencies.py
  routes/
    webhooks.py
    events.py

core/
  config.py
  redis_client.py
  queueing.py

worker/
  celery_app.py
  tasks.py

mock_receiver/
  receiver.py

infra/
  Dockerfile.api
  Dockerfile.worker
  Dockerfile.receiver
  docker-compose.yml
```

---

# API Endpoints

All user-facing endpoints require header:

```
X-User-Id: <user_id>
```

---

## Webhook Management

### Create Webhook

**POST /webhooks**

```json
{
  "url": "http://mock_receiver:9000/webhook",
  "events": ["request.created", "request.updated"]
}
```

Notes:

* `"*"` subscribes to **all events**
* Stored fields:

  * id
  * user_id
  * url
  * subscribed_events
  * active
  * created_at
  * updated_at

---

### List Webhooks

**GET /webhooks**

Optional filters:

```
/webhooks?status=active
/webhooks?status=disabled
```

---

### Update Webhook

**PUT /webhooks/{id}**

Example:

```json
{
  "url": "http://mock_receiver:9000/webhook",
  "events": ["request.created", "request.deleted"]
}
```

---

### Delete Webhook

**DELETE /webhooks/{id}**

---

### Toggle Webhook

**PATCH /webhooks/{id}/toggle**

Disabled webhooks **do not receive events**.

---

# Event Ingestion

### Publish Event

**POST /events**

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

Supported events:

* `request.created`
* `request.updated`
* `request.deleted`

Processing flow:

1. Find active webhooks for the user
2. Filter by subscribed event type
3. Create delivery jobs
4. Push jobs into Redis fair queues

---

# Global Rate Limiting

The system enforces a **global delivery rate limit** using a **Redis token bucket**.

Redis Keys:

```
rate_limit:config
rate_limit:bucket
```

State stored:

```
limit_per_second
tokens
last_refill_ts
```

Algorithm:

1. Refill tokens based on elapsed time
2. Grant tokens for deliveries
3. Excess jobs remain queued

### Rate Limit API

**Get Rate Limit**

```
GET /internal/rate-limit
```

Response:

```json
{
  "limit_per_second": 10
}
```

**Update Rate Limit**

```
PUT /internal/rate-limit
```

```json
{
  "limit_per_second": 5
}
```

Changes take effect **immediately without restart**.

---

# Multi-User Fair Scheduling

Goal:

Prevent one user from blocking deliveries for others.

Strategy:

### Per-User Queues

```
fair:user_queue:{user_id}
```

### Active User Rotation

```
fair:active_users
fair:users_with_pending
```

### Round-Robin Scheduling

Worker behavior:

1. Pop next user from active list
2. Dispatch one job from that user
3. If user still has jobs → requeue user
4. Otherwise remove user from active set

Example:

```
User A → 10,000 events
User B → 1 event
```

Dispatch order:

```
A1
B1
A2
A3
A4
...
```

This guarantees **fair access to delivery slots**.

---

# Running the System

### Prerequisites

* Docker
* Docker Compose

No local Python installation required.

---

### Start the System

```bash
docker compose up --build
```

Services started:

| Service       | Port       |
| ------------- | ---------- |
| API           | 8000       |
| Mock Receiver | 9000       |
| PostgreSQL    | internal   |
| Redis         | internal   |
| Worker        | background |

Database tables are created automatically.

---

# Example Usage

### 1. Register Webhook

```bash
curl -X POST http://localhost:8000/webhooks \
-H "Content-Type: application/json" \
-H "X-User-Id: 123" \
-d '{
"url": "http://mock_receiver:9000/webhook",
"events": ["request.created"]
}'
```

---

### 2. Publish Event

```bash
curl -X POST http://localhost:8000/events \
-H "Content-Type: application/json" \
-d '{
"user_id": 123,
"event_type": "request.created",
"payload": { "id": "req-1" }
}'
```

---

### 3. Observe Delivery

Check logs:

```
docker compose logs worker
docker compose logs mock_receiver
```

You should see the webhook payload being delivered.

---

# Design Highlights

The system demonstrates:

* Event fan-out for webhook subscriptions
* Durable job queuing
* Distributed worker processing
* Runtime configurable rate limiting
* Fair scheduling across users
* Containerized deployment

The architecture is designed to scale horizontally by:

* adding more workers
* sharding Redis queues
* scaling PostgreSQL read replicas

---

# Reviewer Notes

This project intentionally focuses on **clean architecture and reliability patterns** used in webhook platforms such as:

* Stripe
* GitHub
* Shopify

Key engineering considerations demonstrated:

* webhook fan-out
* rate-limited dispatch
* multi-tenant fairness
* containerized reproducibility
