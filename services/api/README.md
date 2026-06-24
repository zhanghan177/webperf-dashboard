# API service

Python 3.12 / FastAPI ingestion + read API for the web-performance-monitoring
platform.

- **Ingest:** `POST /events` validates an SDK event and produces it to the Kafka
  topic `events` (key = `site_id`) via `aiokafka`.
- **Read:** serves aggregates and config from Postgres (`psycopg` v3). The API is
  **read-only** against Postgres — it never creates tables or writes aggregates
  (the worker owns writes; the platform owns the schema/migrations).
- Stateless; all state lives in Kafka + Postgres.

## Environment variables

| Var | Default | Purpose |
|---|---|---|
| `KAFKA_BROKERS` | `localhost:9092` | Kafka/Redpanda bootstrap servers (comma-separated). |
| `DATABASE_URL` | `postgres://app:app@localhost:5432/app` | Postgres DSN (`postgres://` or `postgresql://`). |
| `PORT` | `8000` | HTTP listen port. |
| `LOG_LEVEL` | `INFO` | Log level (`DEBUG`/`INFO`/`WARNING`/...). |
| `KAFKA_TOPIC` | `events` | Topic to produce to. |
| `CORS_ORIGINS` | `*` | Comma-separated allowed origins (permissive default for the browser dashboard). |

## Endpoints

| Method | Path | Description |
|---|---|---|
| POST | `/events` | Validate + produce to Kafka; returns `202`. |
| GET | `/config/{site_id}` | `{ sampling_rate, experiments }` from `site_config` (`404` if missing). |
| GET | `/sites/{site_id}/pages?limit=10` | Top pages by `event_count` desc (with `p75_lcp_ms`, `last_seen`). |
| GET | `/sites/{site_id}/trend?page_url=/home` | `lcp_trend` points ordered by `bucket_ts` asc. |
| GET | `/healthz` | Liveness (`200`); body reports `kafka_ready` / `db_ready`. |
| GET | `/metrics` | Prometheus exposition. |

`page_url` is always a **query param** on read endpoints (avoids slash-encoding).

### Event body (`POST /events`)

```json
{ "site_id": "s1", "page_url": "/home", "lcp_ms": 2400, "timestamp": 1700000000, "session_id": "abc123" }
```

If Kafka is not yet reachable, `POST /events` returns `503` (and increments
`events_produce_errors_total`) rather than dropping the event silently.

## Metrics

- `http_requests_total{method,path,status}` and `http_request_duration_seconds`
- `events_produced_total`
- `events_produce_errors_total`

## Startup behavior

The API may start before Kafka/Postgres are ready. The Kafka producer connects in
a background task with exponential backoff; the Postgres pool opens lazily
(`open(wait=False)`). The process does not crash-loop; `/healthz` reports
dependency readiness until connected.

## Run locally

```bash
cd services/api
pip install -r requirements.txt
KAFKA_BROKERS=localhost:9092 DATABASE_URL=postgres://app:app@localhost:5432/app python run.py
```

## Build & run with Docker

```bash
docker build -t api-test services/api
docker run --rm -p 8000:8000 \
  -e KAFKA_BROKERS=redpanda:9092 \
  -e DATABASE_URL=postgres://app:app@postgres:5432/app \
  api-test
```

Logs are structured JSON on stdout.
