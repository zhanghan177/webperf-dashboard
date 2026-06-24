# Design

The brief: the team's first platform engineer builds the minimum platform that lets
a 5-person startup stop SSHing into prod — repeatable deploys, real observability,
rollback, and room to add services — plus minimal versions of the three product
services it runs. The platform is the deliverable; the apps are the substrate.

This doc covers the service shapes, the stack choices (with the alternative I
rejected for each), the decision I'm least sure about, and what I deliberately left
out. The full chronological decision trail — every option weighed — is in
[decisions.md](decisions.md); the wire-level interfaces are in
[contracts.md](contracts.md).

## System at a glance

Two Docker Compose stacks on a shared network:

- **`webperf-platform`** (long-lived infra): Redpanda (Kafka API), Postgres,
  schema migrator, Prometheus, Loki + promtail, Tempo + OTel Collector, Grafana,
  postgres_exporter.
- **`webperf-apps`** (the product, deploys onto the platform): api, worker,
  frontend, traffic-generator.

```
 SDK / traffic-gen ──HTTP──▶ api ──produce──▶ Redpanda (topic: events, 6 partitions)
                              │                     │
                              │                  consume (group: aggregators)
                              ▼                     ▼
   frontend ◀──HTTP reads── api ◀──reads── Postgres ◀──aggregates── worker (1..N)
                                              ▲
   Grafana ◀── Prometheus (scrape /metrics) ─┤
           ◀── Loki (promtail ← stdout) ──────┤
           ◀── Tempo (OTel Collector ← traces)┘
```

## The three services

**API (Python / FastAPI).** *Inputs:* SDK performance events on `POST /events`
(validated), and dashboard read calls (`GET /config/{site}`, `/sites/{site}/pages`,
`/sites/{site}/trend`). *Outputs:* produces each event to the Redpanda `events`
topic (keyed by `session_id`); serves config + aggregates read back from Postgres.
*State:* none of its own — it is stateless; all state lives in Kafka (in-flight
events) and Postgres (config + aggregates). Exposes `/healthz` and `/metrics`,
emits OTel trace spans, logs JSON to stdout.

**Worker (Go).** *Inputs:* events from the `events` topic as a member of the
`aggregators` consumer group. *Outputs:* writes raw events and maintains rolling
aggregates per `(site_id, page_url)` — count, p75 LCP (`percentile_cont`), last-seen
— plus 1-minute trend buckets, all in Postgres. *State:* none locally; Postgres
holds everything, which is why workers scale horizontally and recompute idempotently
(see least-confident note). Commits Kafka offsets only after a successful DB write
(at-least-once). Exposes `/healthz` + `/metrics`, continues the API's trace across
Kafka, logs JSON.

**Frontend (static / nginx).** *Inputs:* the API's read endpoints (from the
browser). *Outputs:* a dashboard — top pages by volume, p75 LCP trend chart, active
experiments + sampling rate, per site. *State:* none; pure static assets. API base
URL is runtime-configurable via `config.js` so the image needn't be rebuilt per
environment.

(*traffic-generator*, Python: a demo-only container that replays example SDK
payloads with fresh timestamps to `POST /events`, so the dashboard and demo show
live data. Not a product service.)

## Stack choices (and the alternative rejected for each)

| Component | Chosen | Rejected alternative | Why |
|---|---|---|---|
| Runtime / orchestration | Docker Compose + a convention layer (per-service `service.compose.yaml` fragments merged by a Makefile glob; label-based discovery) | local Kubernetes (k3d/kind) | k8s for a 5-person laptop shop is the over-engineering trap; Compose gives one-command up, is universally understood, and the convention layer still delivers add-a-service-in-minutes. |
| Messaging | Kafka API, **Redpanda** as the local broker | Redis Streams | Kafka gives durable replay + consumer-group scaling (the worker-failover story); Redpanda is a single binary so it keeps the laptop footprint small. Redis Streams would have forced hand-rolled percentiles/scaling semantics. |
| Storage | Postgres | Redis as the store | The worker's job *is* relational analytics — p75 via `percentile_cont`, trend via `date_trunc` are free in SQL; Redis would mean hand-building percentiles and time buckets. Portable to any managed SQL later. |
| Metrics | Prometheus, **pull/scrape** via Docker SD + labels | push (Pushgateway / OTel metrics) | Scrape keeps apps zero-config and makes new services auto-discovered by label — no per-service wiring, and the app is unaffected if Prometheus is down. (Pushgateway noted as the escape hatch for future short-lived/batch jobs.) |
| Logs | promtail → Loki (agent tails stdout) | Docker Loki logging driver | The agent + Docker SD picks up every container automatically with no per-service config; the logging-driver approach needs a plugin and per-container setup. |
| Traces | OTel SDK → Collector → Tempo | full OTel for all 3 pillars / SigNoz | Adopt OTel only where pull can't help — distributed tracing across the Kafka boundary. Routing metrics+logs through OTel too would have re-instrumented working code, hurt auto-discovery, and (SigNoz) added ClickHouse + ~5 containers — too heavy for a laptop. SigNoz stays a drop-in later by repointing the Collector exporter. |
| Topology | Two stacks (platform vs apps) on a shared network | one combined Compose project | Separates lifecycles — the platform is long-lived; apps deploy/restart/scale independently — and mirrors how this maps to real infra (managed Kafka/Postgres + a separate app tier) later. |
| Deploy / rollback | `make deploy/rollback` with git-sha image tags + `:current`/`:previous` | a CD pipeline | Right-weight for a laptop/5-person team: repeatable, reversible, observable deploys without standing up CI infrastructure. |

## The decision I'm least confident about

**Kafka (even via Redpanda) as the messaging layer for a 5-person startup.** It is
arguably more than the day-one workload needs: a single Postgres `SKIP LOCKED`
queue, or NATS, would carry this volume with less to operate. I chose Kafka because
(a) it gave the cleanest story for the two things I wanted to *demonstrate* —
horizontal consumer-group scaling and durable replay on worker failure — and (b)
Redpanda removes most of the operational weight locally. But if I were optimizing
purely for "least to run on day one," I might start with Postgres-as-queue and
adopt Kafka only when throughput or multi-consumer fan-out demanded it. I'm
confident in the *direction* (a real log with replay), less so that the team needs
it this early.

A close second: discovery via the Compose `-f` glob + Prometheus `docker_sd` over
the Docker socket. It's elegant and makes the add-a-service story real, but it's
slightly unconventional and ties discovery to the Docker socket (which is also why
Prometheus runs as root locally).

## What I deliberately did not build — and the trigger to build it

| Not built | Trigger to build it |
|---|---|
| Staging environment | A second engineer deploying concurrently, or the first paying customer who can't tolerate a bad prod deploy. |
| CI/CD pipeline (tests + deploy on push) | A shared remote environment, or deploys becoming frequent enough that `make deploy` by hand is a bottleneck. |
| Secrets manager (currently a local `.env`) | The first non-laptop deploy — anything leaving a developer's machine. |
| AuthN/AuthZ on the dashboard + API | Real customers / multi-tenant data; today everything is open for local use. |
| Alerting (Alertmanager / Grafana alerts) | An on-call rotation exists and SLOs are defined — metrics are collected now, just not alerted on. |
| Backups / DR for Postgres | Aggregates become business-critical rather than reconstructable from the event stream. |
| True rolling-window aggregates + data retention/partitioning | Event volume grows enough that all-time recompute-per-event or unbounded tables hurt (the window is a documented knob today). |
| Container resource metrics (cAdvisor) | Running on Linux hosts (cAdvisor can't read container identity on Docker Desktop for Mac), or capacity planning becomes a concern. |
| TLS/mTLS between services | Services span an untrusted network, or compliance requires it. |
| Autoscaling | Load is variable enough that manual `make scale-worker` is insufficient. |

## How to add a 4th service in under 15 minutes

The convention is proven by a working example (`services/example-service/`, added
with zero edits to any platform file). Step-by-step is in
[user-guide.md](user-guide.md); the short version: drop a
`services/<name>/` folder with a `Dockerfile` and a `service.compose.yaml`, add
`prometheus.scrape`/`prometheus.port` labels for metrics, and `make deploy
SERVICE=<name>`. Metrics, logs, and dashboards wire up automatically.
