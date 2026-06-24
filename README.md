# webperf platform

A minimal internal platform for a 5-person startup's web-performance monitoring
product — so the team can deploy, observe, and recover **without SSHing into prod**.
It runs the three product services plus the observability + deploy tooling around
them, entirely on a laptop, brought up with one command.

> 🎥 **Demo (5 min):** https://www.loom.com/share/5ae76d3e1dcf402f92f46d53f83db1cc

## Quick start

```bash
make up          # build + start everything, wait until healthy
make traffic     # stream synthetic events so the dashboard fills with data
```

Then open:

| What | URL |
|---|---|
| Dashboard (product) | http://localhost:8080 |
| API | http://localhost:8000 — `/healthz` `/metrics` `/docs` |
| Grafana (observability) | http://localhost:3000 |
| Prometheus | http://localhost:9090 |

`make help` lists every command. `make down` stops it; `make clean` wipes volumes.

## What's inside

**Product services** (`services/`), each self-contained with its own Dockerfile:
- **api** — FastAPI. Ingests SDK events (`POST /events` → Kafka) and serves
  config + read APIs the dashboard uses. *(Python)*
- **worker** — consumes events from Kafka, computes rolling aggregates
  (count, p75 LCP, trend) into Postgres. *(Go)*
- **frontend** — static dashboard (top pages, p75 LCP trend, experiments). *(nginx)*
- **traffic-generator** — demo-only container that replays SDK payloads. *(Python)*

**Platform** (`compose.infra.yaml` + `Makefile` + `observability/`):
- **Redpanda** (Kafka API) for messaging, **Postgres** for storage
- **Prometheus** (metrics, scrape), **Loki + promtail** (logs), **Tempo + OTel
  Collector** (traces), **Grafana** (single pane)
- One-command lifecycle, per-service deploy/rollback, label-based auto-discovery

The system runs as **two Compose stacks on a shared network** (`webperf_net`):
`webperf-platform` (infra + observability, long-lived) and `webperf-apps` (the
product services, `compose.apps.yaml` + the fragments). `make up` brings the
platform up first, then deploys the apps onto it.

## Architecture

```
 SDK / traffic-gen ──HTTP──▶ api ──produce──▶ Redpanda (topic: events)
                              │                     │
                              │                  consume
                              ▼                     ▼
   frontend ◀──HTTP reads── api ◀──reads── Postgres ◀──aggregates── worker
                                              ▲
   Grafana ◀── Prometheus (scrape /metrics) ─┤
           ◀── Loki (promtail ← stdout) ──────┤
           ◀── Tempo (OTel Collector ← traces)┘
```

A request is traceable end-to-end: `POST /events` → Kafka → worker share one trace
(W3C context propagated via a `traceparent` Kafka header).

## Adding a 4th service (< 15 min, no platform changes)

The platform discovers services by convention — you never edit `compose.base.yaml`,
the `Makefile`, or any observability config. See
[docs/user-guide.md](docs/user-guide.md) for the step-by-step; in short:

1. `mkdir services/<name>/` with a `Dockerfile`.
2. Add `services/<name>/service.compose.yaml` (the Makefile glob includes it).
3. To get metrics, expose `/metrics` and add labels
   `prometheus.scrape: "true"` / `prometheus.port: "<port>"`. Logs (stdout) and
   traces (OTLP → `otel-collector:4317`) need nothing extra.
4. `make deploy SERVICE=<name>`.

## Docs

- [docs/design.md](docs/design.md) — service shapes, stack choices + rejected
  alternatives, least-confident decision, what we didn't build
- [docs/decisions.md](docs/decisions.md) — the full decision log
- [docs/contracts.md](docs/contracts.md) — schemas, endpoints, the service contract
- [docs/user-guide.md](docs/user-guide.md) — day-to-day platform use
- [docs/runbook-worker-down.md](docs/runbook-worker-down.md) — the demoed failure
