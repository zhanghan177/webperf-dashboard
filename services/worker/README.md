# Worker (Go)

Kafka consumer + Postgres writer for the web-performance-monitoring platform.

It joins the `aggregators` consumer group, reads events from the `events` topic,
persists each raw event, and maintains rolling aggregates. It is the **sole
writer** of the `events`, `page_aggregates`, and `lcp_trend` tables. It does
**not** create tables — the platform applies migrations; the worker retries the
DB connection until the schema (and Postgres itself) is available.

## What it does

For each consumed event (`{site_id, page_url, lcp_ms, timestamp, session_id}`),
inside a single Postgres transaction:

1. **Insert raw row** into `events`. `timestamp` is epoch **seconds** and is
   converted to `TIMESTAMPTZ` (`ts`).
2. **Upsert `page_aggregates`** for `(site_id, page_url)`: recompute
   `event_count`, `p75_lcp_ms` via
   `percentile_cont(0.75) WITHIN GROUP (ORDER BY lcp_ms)`, and `last_seen` over
   all rows for that key (all-time window — MVP simplification).
3. **Upsert the minute bucket** in `lcp_trend` (`bucket_ts =
   date_trunc('minute', ts)`) with the recomputed p75 + count for that bucket.

All three steps run in one transaction so the freshly inserted row is included
in the percentile recomputation. Both upserts use `ON CONFLICT DO UPDATE`, and
the aggregates are recomputed from the table on every event — so at-least-once
redelivery is idempotent-friendly. Offsets are committed **only after** the DB
write succeeds (manual commit, auto-commit disabled). Transient DB failures are
retried a few times; if they still fail, the offset is left uncommitted and the
record is redelivered.

## Configuration (env only)

| Var | Default | Purpose |
|---|---|---|
| `KAFKA_BROKERS` | `localhost:9092` | Comma-separated bootstrap brokers |
| `DATABASE_URL` | `postgres://app:app@localhost:5432/app` | Postgres DSN |
| `PORT` | `9100` | HTTP port for `/healthz` + `/metrics` |
| `LOG_LEVEL` | `info` | `debug` / `info` / `warn` / `error` |

Topic (`events`) and consumer group (`aggregators`) are fixed per the contract.

## HTTP endpoints

- `GET /healthz` — liveness. Returns `200` with `{status, db, kafka}`; returns
  `503` if Postgres (the hard write dependency) is unreachable.
- `GET /metrics` — Prometheus. Includes:
  - `events_consumed_total`
  - `db_write_errors_total`
  - `event_processing_latency_seconds` (histogram)
  - `consumer_group_lag{topic,partition}` (sampled every 15s via `kadm`)
  - plus Go/process collectors.

Logs are structured JSON to stdout via `slog`.

## Build & run

Local:

```sh
go mod tidy
go build -o worker .
KAFKA_BROKERS=localhost:9092 DATABASE_URL=postgres://app:app@localhost:5432/app ./worker
```

Docker (multi-stage, distroless static final image):

```sh
docker build -t worker .
docker run --rm -p 9100:9100 \
  -e KAFKA_BROKERS=redpanda:9092 \
  -e DATABASE_URL=postgres://app:app@postgres:5432/app \
  worker
```

## Stack

Go 1.22, `franz-go` (pure-Go Kafka, no cgo), `pgx/v5` (Postgres),
`client_golang` (metrics), `slog` (JSON logs). Stateless — all state lives in
Postgres and Kafka offsets.
