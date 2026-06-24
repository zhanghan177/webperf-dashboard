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
| Runtime / orchestration | Docker Compose + a convention layer (per-service `service.compose.yaml` fragments merged by a Makefile glob; label-based discovery) | Kubernetes (the production target) | Compose is the fastest path to a working MVP on a single laptop or one powerful host, and is robust when there's only one node — no scheduler complexity to fight. Crucially, containerizing everything now keeps the migration to **Kubernetes streamlined** for when we scale to multiple nodes in production; k8s is the target there, just not for a single-host MVP. |
| Messaging | Kafka API, **Redpanda** as the local broker | Redis Streams | Kafka is **disk-backed**: in a production incident we can **replay the event log** to rebuild aggregate state, and attach **additional independent consumers** (e.g. archival/cold storage of raw events) without touching producers. Consumer-group rebalancing also drives the worker scaling/failover story. Redpanda keeps the local footprint to a single binary. Redis Streams would mean weaker durability and hand-rolled scaling. |
| Storage | Postgres | Redis as the store | The worker's job *is* relational analytics — p75 via `percentile_cont`, trend via `date_trunc` are free in SQL; Redis would mean hand-building percentiles and time buckets. Portable to any managed SQL later. |
| Metrics | Prometheus, **pull/scrape** via Docker SD + labels | push (Pushgateway / OTel metrics) | Scrape keeps apps zero-config and makes new services auto-discovered by label — no per-service wiring, and the app is unaffected if Prometheus is down. (Pushgateway noted as the escape hatch for future short-lived/batch jobs.) |
| Logs | promtail → Loki (agent tails stdout) | Docker Loki logging driver | The agent + Docker SD picks up every container automatically with no per-service config; the logging-driver approach needs a plugin and per-container setup. |
| Traces | OTel SDK → Collector → Tempo | full OTel for all 3 pillars / SigNoz | Adopt OTel only where pull can't help — distributed tracing across the Kafka boundary. Routing metrics+logs through OTel too would have re-instrumented working code, hurt auto-discovery, and (SigNoz) added ClickHouse + ~5 containers — too heavy for a laptop. SigNoz stays a drop-in later by repointing the Collector exporter. |
| Topology | Two stacks (platform vs apps) on a shared network | one combined Compose project | Separates lifecycles — the platform is long-lived; apps deploy/restart/scale independently — and mirrors how this maps to real infra (managed Kafka/Postgres + a separate app tier) later. |
| Deploy / rollback | `make deploy/rollback` with git-sha image tags + `:current`/`:previous` | a CD pipeline | Right-weight for a laptop/5-person team: repeatable, reversible, observable deploys without standing up CI infrastructure. |

## The decision I'm least confident about

**Docker Compose for deploy management and rollback.** The convention layer +
`make deploy/rollback` with image tags is the right *weight* for a single-host MVP,
but it is not what I'd run a production platform on. For production-grade CI/CD I'd
adopt **Helm charts on Kubernetes** — declarative releases, real rollout strategies
(rolling/canary), `helm rollback` to a known revision, health-gated deploys, and
horizontal autoscaling — wired to a pipeline. That's the go-to for a production
platform; the Compose-based deploy flow here is a deliberate MVP stand-in I'd
expect to replace, which is why it's my least-confident piece.

For contrast, **Kafka/Redpanda is one of my *most* confident decisions** — the
disk-backed log, replay-on-incident, and add-a-consumer-without-touching-producers
properties are exactly what a monitoring pipeline wants, and they pay off directly
in the scaling/failover demo.

(A minor watch-item: discovery via the Compose `-f` glob + Prometheus `docker_sd`
over the Docker socket is elegant and makes the add-a-service story real, but it
ties discovery to the Docker socket — which is why Prometheus runs as root locally.
This also goes away under the k8s/Helm target, which has native service discovery.)

## What I deliberately did not build — and the trigger to build it

**Top two priorities** (the first things I'd build going to production):

1. **Helm charts on Kubernetes for orchestration + CI/CD.** The production-grade
   replacement for the Compose deploy/rollback flow: declarative releases, rolling/
   canary rollouts, `helm rollback`, health-gated deploys, autoscaling, native
   service discovery. **Trigger:** the move off a single host to a multi-node
   production environment (which is also when Compose stops being enough).
2. **Alerting (Alertmanager + Prometheus rules).** All the metrics exist and are
   dashboarded; what's missing is *paging*. First rules I'd add: `consumer_group_lag`
   over threshold (the worker-down runbook trigger), a service `up == 0`, and p75
   LCP regression. **Trigger:** an on-call rotation / first SLOs — so incidents page
   instead of being noticed on a dashboard.

Everything else, with its trigger:

| Not built | Trigger to build it |
|---|---|
| Staging environment | A second engineer deploying concurrently, or the first paying customer who can't tolerate a bad prod deploy. |
| CI/CD pipeline (tests + deploy on push) | A shared remote environment, or deploys becoming frequent enough that `make deploy` by hand is a bottleneck. (Folds into the Helm/k8s priority above.) |
| Secrets manager (currently a local `.env`) | The first non-laptop deploy — anything leaving a developer's machine. |
| AuthN/AuthZ on the dashboard + API | Real customers / multi-tenant data; today everything is open for local use. |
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
