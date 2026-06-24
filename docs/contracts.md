# Service Contracts (single source of truth)

Every service codes against this file. Build agents must not change it unilaterally.

## Messaging — Kafka API (Redpanda locally)

- Topic: `events` (single topic, 6 partitions; key = `session_id` for high-
  cardinality even spread across partitions/worker replicas — per-site ordering is
  not needed because the worker recomputes aggregates from the DB idempotently)
- Producer: **API** (`POST /events`)
- Consumer group: `aggregators` (the **worker**)
- Event value = JSON, UTF-8:

```json
{
  "site_id": "s1",
  "page_url": "/home",
  "lcp_ms": 2400,
  "timestamp": 1700000000,
  "session_id": "abc123"
}
```

- Bootstrap servers via env `KAFKA_BROKERS` (e.g. `redpanda:9092`).

## Storage — Postgres

Schema is **owned by the platform** and applied at `make up` from `db/migrations/`
(a one-shot migrate step), so neither service owns the other's tables.
Worker = writer, API = reader (+ config).

```sql
-- raw events (written by worker on consume; at-least-once, dupes tolerated)
CREATE TABLE events (
  id          BIGSERIAL PRIMARY KEY,
  site_id     TEXT        NOT NULL,
  page_url    TEXT        NOT NULL,
  lcp_ms      INTEGER     NOT NULL,
  ts          TIMESTAMPTZ NOT NULL,        -- from event.timestamp (epoch s)
  session_id  TEXT        NOT NULL,
  ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_events_site_page_ts ON events (site_id, page_url, ts DESC);

-- rolling aggregates per (site_id, page_url) (maintained by worker)
CREATE TABLE page_aggregates (
  site_id     TEXT        NOT NULL,
  page_url    TEXT        NOT NULL,
  event_count BIGINT      NOT NULL,
  p75_lcp_ms  DOUBLE PRECISION,
  last_seen   TIMESTAMPTZ NOT NULL,
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (site_id, page_url)
);

-- p75 LCP trend, 1-minute buckets (maintained by worker)
CREATE TABLE lcp_trend (
  site_id    TEXT        NOT NULL,
  page_url   TEXT        NOT NULL,
  bucket_ts  TIMESTAMPTZ NOT NULL,         -- date_trunc('minute', ts)
  p75_lcp_ms DOUBLE PRECISION NOT NULL,
  event_count BIGINT     NOT NULL,
  PRIMARY KEY (site_id, page_url, bucket_ts)
);

-- SDK config per site (read by API GET /config; seeded by load/seed step)
CREATE TABLE site_config (
  site_id       TEXT PRIMARY KEY,
  sampling_rate DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  experiments   JSONB NOT NULL DEFAULT '[]'    -- [{ "id","name","variant" }, ...]
);
```

Connection via env `DATABASE_URL` (e.g. `postgres://app:app@postgres:5432/app`).

Worker aggregation: on each consumed event, INSERT raw row, then upsert
`page_aggregates` (recompute `event_count`, `p75_lcp_ms` via
`percentile_cont(0.75)`, `last_seen` for that key) and upsert the minute bucket in
`lcp_trend`. Window = all-time for MVP (a deliberate simplification; "rolling"
window left as a knob).

## HTTP — API surface (frontend calls API only)

| Method | Path | Purpose |
|---|---|---|
| POST | `/events` | validate, produce to Kafka `events`, return 202 |
| GET | `/config/{site_id}` | `{ sampling_rate, experiments }` from `site_config` |
| GET | `/sites/{site_id}/pages?limit=10` | top pages by `event_count` (+ p75, last_seen) |
| GET | `/sites/{site_id}/trend?page_url=/home` | `lcp_trend` points ordered by `bucket_ts` |
| GET | `/healthz` | liveness |
| GET | `/metrics` | Prometheus |

`page_url` passed as a **query param** (avoids slash-encoding in paths).

### Exact response JSON (frontend depends on these)

Fields are snake_case, matching the SQL columns. List endpoints return **bare
arrays** (not wrapped). Timestamps are ISO-8601 strings.

```jsonc
// GET /config/{site_id}
{ "sampling_rate": 1.0,
  "experiments": [ { "id": "exp1", "name": "hero-cta", "variant": "B" } ] }

// GET /sites/{site_id}/pages?limit=10  -> bare array, event_count desc
[ { "page_url": "/", "event_count": 1234, "p75_lcp_ms": 2400.0,
    "last_seen": "2026-06-24T12:00:00Z" } ]

// GET /sites/{site_id}/trend?page_url=/home  -> bare array, bucket_ts asc
[ { "bucket_ts": "2026-06-24T12:00:00Z", "p75_lcp_ms": 2400.0,
    "event_count": 42 } ]
```

## Platform service contract (every service satisfies)

- Lives in `services/<name>/`, self-contained, with its own `Dockerfile`.
- `/healthz` liveness (API + worker; frontend = nginx default).
- `/metrics` Prometheus endpoint (API + worker).
- Logs **structured JSON to stdout** (Loki ingests via Docker log driver).
- All config via env (`KAFKA_BROKERS`, `DATABASE_URL`, `PORT`, `LOG_LEVEL`).
- Agents touch **only** their `services/<name>/` dir. They do **not** create or
  edit root `docker-compose.yml`, `Makefile`, or `db/migrations/` — the platform
  owns those.

## Service stacks

- **API** — Python 3.12, FastAPI + uvicorn, `confluent-kafka` (or `aiokafka`)
  producer, `psycopg`/SQLAlchemy reads, pydantic validation, `prometheus-client`,
  JSON logging. Stateless (state in Kafka + Postgres).
- **Worker** — Go 1.22, `franz-go` (or `confluent-kafka-go`) consumer group,
  `pgx` for Postgres, `client_golang` metrics, `slog` JSON logs, distroless final
  image. Stateless (state in Postgres).
- **Frontend** — static HTML + vanilla JS, Chart.js (vendored), served by
  `nginx:alpine`. Calls API read endpoints. Stateless.
- **Traffic generator** — Python 3.12 + `httpx`, slim image. A real container we
  can bring up for testing/demo. Replays example SDK payloads (below) with fresh
  timestamps + jittered `lcp_ms`, streaming them to the API via `POST /events` at
  a configurable rate. Stateless. Runs under a Compose `demo` profile (NOT part of
  core `make up`) — brought up via `make traffic` / `docker compose --profile demo
  up`. Kafka libs: API uses `aiokafka` (pure-Python, async-native, fits FastAPI);
  worker uses `franz-go` (pure-Go, clean build, no cgo/librdkafka).

## Traffic generator — behavior & example payloads

Mimics the SDK: HTTP `POST /events` to the API (exercises the full pipeline,
not a Kafka shortcut). Config via env:

- `API_URL` (e.g. `http://api:8000`)
- `RATE_PER_SEC` (default 10) — events/sec across all sites
- `DURATION_SEC` (default 0 = run forever)

(Sample `site_config` rows for `acme`/`globex` are seeded by the **platform** DB
migration step, not the generator — so `GET /config` and the dashboard work right
after `make up`, before any traffic. The generator only streams events over HTTP.)

Replay logic: load `services/traffic-generator/payloads.json` (a fixed set of
realistic events across a few sites/pages), then on each tick pick one, **replace
`timestamp` with now** and apply small `lcp_ms` jitter (e.g. lognormal-ish) so
trends look alive. Example `payloads.json` shape:

```json
[
  { "site_id": "acme", "page_url": "/",         "lcp_ms": 1800, "session_id": "seed-1" },
  { "site_id": "acme", "page_url": "/pricing",  "lcp_ms": 2600, "session_id": "seed-2" },
  { "site_id": "acme", "page_url": "/blog/post-1","lcp_ms": 3400,"session_id": "seed-3" },
  { "site_id": "globex","page_url": "/",        "lcp_ms": 2100, "session_id": "seed-4" },
  { "site_id": "globex","page_url": "/checkout","lcp_ms": 4200, "session_id": "seed-5" }
]
```

`timestamp` is omitted from seed payloads on purpose — the generator stamps it at
send time. Sites used here (`acme`, `globex`) are the ones seeded into
`site_config` with sample experiments + sampling rates.
