# Traffic generator

A small container that mimics the web-performance SDK: it replays a fixed set of
realistic example events to the API via HTTP `POST {API_URL}/events`, with fresh
timestamps and jittered `lcp_ms`, at a configurable rate. This exercises the full
pipeline (API -> Kafka -> worker -> Postgres) rather than taking a Kafka shortcut,
so dashboards and trends look alive during testing and demos.

It is stateless and streams events only. It does **not** seed `site_config` — that
is the platform's job (DB migration step), so `GET /config` and the dashboard work
right after `make up`, before any traffic.

## What it does

- Loads `payloads.json` — a fixed set of example events across the seeded sites
  (`acme`, `globex`) and several pages. Each entry has `site_id`, `page_url`,
  `lcp_ms`, and `session_id` (no `timestamp`).
- Waits/retries (with backoff) for the API's `/healthz` to be reachable before
  streaming — the API may start after the generator.
- On each tick: picks a payload, sets `timestamp = now` (epoch seconds), applies
  small lognormal-ish jitter to `lcp_ms` (clamped to 200–15000 ms), mints a fresh
  `session_id` most of the time, and POSTs the event.
- Logs concise JSON lines to stdout: startup config, periodic progress (sent
  count, errors, target vs. actual rate), and a final summary.

## Event shape sent to the API

```json
{
  "site_id": "acme",
  "page_url": "/pricing",
  "lcp_ms": 2631,
  "timestamp": 1700000000,
  "session_id": "sess-9f2a1c4b7e10"
}
```

## Environment variables

| Var            | Default            | Purpose                                   |
|----------------|--------------------|-------------------------------------------|
| `API_URL`      | `http://api:8000`  | Base URL of the API.                      |
| `RATE_PER_SEC` | `10`               | Events/sec across all sites.              |
| `DURATION_SEC` | `0`                | How long to run; `0` = run forever.       |
| `LOG_LEVEL`    | `INFO`             | Python log level.                         |

## Build

```bash
docker build -t trafficgen-test services/traffic-generator
```

## Run

Point it at a reachable API. Inside Compose the default `API_URL=http://api:8000`
works as-is. Standalone against a local API:

```bash
docker run --rm \
  -e API_URL=http://host.docker.internal:8000 \
  -e RATE_PER_SEC=20 \
  -e DURATION_SEC=60 \
  trafficgen-test
```

Or run it directly without Docker:

```bash
pip install -r requirements.txt
API_URL=http://localhost:8000 RATE_PER_SEC=10 python generator.py
```

In the project Compose setup the generator runs under the `demo` profile (not part
of core `make up`) and is brought up via `make traffic` /
`docker compose --profile demo up`.

## Customizing payloads

Edit `payloads.json` to add or change events. Keep entries to the seeded sites
(`acme`, `globex`) and omit `timestamp` (the generator stamps it at send time).
