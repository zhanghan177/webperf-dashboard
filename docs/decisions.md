# Decision Log

Running ADR-lite log captured while building. Feeds `design.md` directly:
stack choices + rejected alternatives, the least-confident decision, and what we
deliberately didn't build.

Format per entry: **Decision · Alternatives rejected · Why · Confidence (1–5)**.

---

## D1 — Scope: tight & sharp (~8–12h)
**Decision:** Lean MVP that nails the core narrative (one-command up, real
observability, deploy + rollback, 4th-service in <15min) plus polished docs/demo.
Resist feature creep aggressively.
**Rejected:** Thorough (~15–20h: CI, staging, auto-restart, rich dashboards) —
more surface to maintain/explain for marginal signal. Minimal proof (~5–6h) —
reads as under-built, which the assignment explicitly penalizes.
**Why:** Assignment grades scoping judgment; "over-engineered and under-built are
both wrong." Tight & sharp = best signal-to-effort.
**Confidence:** 5

## D2 — Runtime substrate: Docker Compose + thin convention layer
**Decision:** Compose as the engine, wrapped with a manifest/convention layer so
a new service = drop a folder + register an entry. No platform code changes to add
a service.
**Rejected:** k3d/kind (local k8s) — running Kubernetes for a 5-person laptop shop
is the over-engineering trap; hard to defend as "minimum viable." Nomad — lighter
than k8s but niche; more setup than Compose for marginal gain here.
**Why:** Right-sized for laptop + 5 engineers; the deliberate anti-over-engineering
choice. k8s is the alternative we explicitly reject in the design doc.
**Confidence:** 4

## D3 — Observability: Grafana stack, split by pillar (scrape + agent + OTel traces)
**Decision:** One Grafana viewing layer over three pillars, each collected the way
that fits it best:
- **Metrics → Prometheus (pull/scrape).** Apps expose `/metrics`; Prometheus
  `docker_sd_configs` keeps containers labeled `prometheus.scrape=true` and scrapes
  `container_ip:<prometheus.port>/metrics` into its TSDB. No app-side endpoint
  wiring — new services are auto-discovered by label.
- **Logs → promtail → Loki (agent push).** Loki does NOT scrape. Apps print JSON
  to stdout → Docker json-file driver → promtail (docker_sd) tails + relabels
  (`service`, `container`) → pushes to Loki. Apps stay dumb.
- **Traces → OTel SDK → OTel Collector → Tempo (push).** Apps instrument with the
  OpenTelemetry SDK and export OTLP to a collector, which forwards to Tempo. This
  is the one pillar pull/scrape can't do; a trace across `POST /events → Kafka →
  worker` is a demo highlight and validates the async pipeline.

**Why split push vs pull:** scrape keeps metrics/logs zero-config and preserves the
"<15min 4th service, no platform changes" story (label-based auto-discovery, no env
wiring, app unaffected if Prometheus/promtail are down). OTel is adopted *only*
where it's uniquely needed — distributed tracing — rather than forcing all three
pillars through one push path and re-instrumenting metrics/logs.

**Push/pull note:** Prometheus also supports a **Pushgateway** for push-style
metrics (short-lived/batch jobs that die before a scrape). We don't use it — our
services are long-lived and scrapeable — but it's the escape hatch if a future
component can't be scraped. Conversely, OTel could carry metrics+logs too (push);
we deliberately keep those on scrape/agent for the discovery + isolation wins.

**Rejected:**
- *Prometheus + Grafana only* — weaker logs story; the failure/recovery demo leans
  on seeing logs.
- *Full OTel push for all three pillars* — would re-instrument the already-built
  prometheus-client (API) + client_golang (worker), add an app-side OTLP endpoint
  to every service (hurts auto-discovery), and put the collector in the hot path.
- *SigNoz (full OTel + ClickHouse)* — unified traces+logs+metrics in one product,
  but heaviest on a laptop (ClickHouse + ~5 containers) and requires full OTel
  re-instrumentation. Right tool at larger scale; over-built for a 5-person laptop.
  **Trigger to adopt:** when 3-pillar correlation in one UI + many-service tracing
  justifies the ClickHouse footprint. SigNoz becomes a near-drop-in by repointing
  the OTel Collector's exporter — a payoff of instrumenting traces via OTel now.

**Cost accepted:** adds OTel Collector + Tempo containers and ~1–2h instrumenting
API + worker with the OTel tracing SDK.
**Confidence:** 3  *(the metrics/logs choice is solid; the trace add is the part
most likely to be cut if time runs short.)*

## D4 — Messaging: Kafka API, Redpanda as local broker
**Decision:** Kafka as the messaging layer. Local broker = Redpanda (Kafka
wire-compatible single binary). App code/client libs unchanged; prod can swap to
managed Kafka/MSK with zero app changes.
**Rejected:** Redis Streams — fewest deps but the worker would hand-roll
percentiles/trend; weaker analytics fit (see D5). NATS JetStream — clean, light,
but a less-universal dep to explain. RabbitMQ — heavier, richer routing we don't
need. Redis List — no acks, loses in-flight on crash. Postgres-as-queue
(SKIP LOCKED) — viable single-dep, but we want a real log/replay story.
Apache Kafka (KRaft) for local — JVM-heavy, slow boot, RAM-hungry; rough laptop
experience. Redpanda gives identical semantics, far better `make up`.
**Why:** Durable log with consumer groups + replay; clean producer/consumer
decoupling; portable to managed Kafka in prod. Redpanda neutralizes the laptop
heaviness knock.
**Confidence:** 3  *(candidate for "least confident" — Kafka is arguably more
than a 5-person shop needs day one; justified by clean scaling/replay path.)*

## D5 — Storage: Postgres
**Decision:** Postgres for worker aggregates and API config. Worker's core job
(count, p75 via `percentile_cont`, last-seen, time-bucketed trend via
`date_trunc`) is native SQL. Keep schema portable (standard SQL, plain
migrations) for easy future migration to another SQL DB.
**Rejected:** Redis (as store) — would hand-roll percentiles + trend buckets in
app code; weaker analytics fit. SQLite — no native percentile, concurrent-write
quirks. DuckDB — excellent OLAP but niche/curveball for ops.
**Why:** The aggregate workload is literally relational analytics; SQL makes p75
and trend free. Portable, well-understood, easy to operate.
**Confidence:** 5

## D6 — Traffic generator as a demo container
**Decision:** A real Python container (Compose `demo` profile) that replays
example SDK payloads with fresh timestamps to `POST /events`, driving live data
through the whole pipeline for testing + the demo recording.
**Rejected:** A throwaway host script — wouldn't be reproducible via `make`, and a
container exercises the same networked path the SDK does.
**Why:** Makes observability/dashboard show real data on demand; one command.
**Note:** Do NOT reuse this as the "<15min 4th service" proof — it ships from day
one. The recording adds a genuinely new trivial service live to prove the
convention.
**Confidence:** 5

## D7 — Platform model: Compose + fragment auto-discovery + label-based observability SD
**Decision:** Root `compose.base.yaml` runs shared infra (Redpanda, Postgres,
Prometheus, Loki, promtail, Grafana). Each service ships its own
`service.compose.yaml` fragment in `services/<name>/`. `make` globs
`services/*/service.compose.yaml` and passes them all via `-f`. Prometheus uses
`docker_sd_configs` + container labels (`prometheus.scrape`, `prometheus.port`);
promtail uses Docker SD. New service = drop folder + Dockerfile + fragment +
labels → metrics/logs/dashboards auto-wire, **zero edits to platform files**.
**Rejected:** Single central `docker-compose.yml` with one block per service —
adding a service means editing the central file = a "platform change," violating
the <15min/no-platform-changes rule. Static Prometheus scrape config — would need
editing on every new service.
**Why:** This is the convention that makes the <15min rule literally true and
extends it to observability. The whole "platform" claim rests here.
**Confidence:** 3  *(strong candidate for "least confident" — Compose `-f` glob +
docker_sd is slightly unconventional; trade-off vs k8s-style discovery.)*

## D8 — Deploy & rollback: make + git-sha image tags
**Decision:** `make up` (whole system, `--wait` for healthy). `make deploy
SERVICE=x` builds an image tagged with git sha, recreates just that service, waits
healthy; previous tag retained. `make rollback SERVICE=x` recreates from previous
tag. `restart: unless-stopped` + healthchecks auto-restart crashed/unhealthy
containers. Observability via Grafana + `make logs`/`make ps` — no `tail -f`.
**Rejected:** Git-pull-on-VPS style / no rollback (the status quo we're replacing).
Full CD pipeline — over-built for laptop/5-person.
**Why:** Directly answers "stop SSHing into prod" with safe, repeatable, reversible
deploys at the right weight.
**Confidence:** 4

## D9 — Deliberately minimal (with upgrade triggers)
**Decision:** Secrets = local `.env` (DSNs/passwords). Staging = none (single env).
CI = none (`make` is the workflow). Each documented in design.md "what we didn't
build."
**Triggers:** secrets manager → first non-laptop deploy; staging → 2+ engineers
deploying concurrently / first paying customer; CI → shared remote environment.
**Why:** Avoids over-engineering; names the signal that would justify each later.
**Confidence:** 5

## D10 — Demo failure: kill worker → Kafka replay
**Decision:** Stop the worker → consumer lag climbs in Grafana, dashboard goes
stale → restart worker → resumes from committed offset, replays backlog, catches
up. Runbook covers "worker down / consumer lag growing."
**Rejected:** Bad-deploy → rollback — strong but the worker-kill better showcases
the Kafka durability payoff + lag observability, and is more visually compelling.
**Why:** Demonstrates queue durability, lag observability, and self-healing in one
arc — validates the D4 (Kafka) bet.
**Confidence:** 4

## D11 — Worker horizontal scaling + fast failover
**Decision:** The worker scales as Kafka consumer-group replicas. Topic `events`
has **6 partitions** (divisible by 1/2/3 for clean splits); the API keys records by
**`session_id`** (high cardinality) so load spreads evenly across partitions/
replicas. Scale via `make scale-worker N=<n>` (`docker compose --scale`, the
imperative analog of `kubectl scale`); `deploy.replicas` is the declarative analog.
Failover is tuned for seconds, not the ~45s default: `KAFKA_SESSION_TIMEOUT=10s`,
`KAFKA_HEARTBEAT_INTERVAL=3s`, `KAFKA_REBALANCE_TIMEOUT=20s`, plus the
**cooperative-sticky** balancer so survivors keep consuming during rebalance.
**Verified:** 2 replicas → 3/3 partition split, ~50/50 load. Kill one →
reassigned to survivor in **~12s**, rate doubles, lag drains to 0 (no loss).
**Rejected:** key = `site_id` (original, for per-site locality) — only 2 sites →
all load on one partition/worker; locality isn't needed since the worker recomputes
aggregates from the DB idempotently (order-independent). Default ~45s session
timeout — too slow for a live failover/scale-down.
**Why:** demonstrates real horizontal scaling + self-healing, the payoff of the
Kafka choice (D4).
**Confidence:** 4

## D12 — Two stacks (platform vs apps) on a shared network
**Decision:** Split the single Compose project into two: `webperf-platform`
(`compose.infra.yaml` — redpanda, postgres, migrate, prometheus, loki, promtail,
tempo, otel-collector, grafana) and `webperf-apps` (`compose.apps.yaml` + the
service fragments — api, worker, frontend, traffic-generator). They share an
external Docker network (`webperf_net`). `make up` brings the platform up, waits
on `migrate`/`redpanda-init` via `docker compose wait`, then deploys the apps.
**Rejected:** one combined project (original) — mixed infra and app lifecycles in a
single stack; cluttered ops view; you couldn't restart/redeploy the app tier
without touching infra.
**Why:** clean separation of lifecycles (platform is long-lived; apps deploy onto
it), clearer ops surface, and it models how this maps to real infra later (managed
Kafka/Postgres + a separately deployed app tier). Cross-stack `depends_on` is
replaced by Makefile sequencing + the apps' retry-connect startup.
**Trade-off:** cross-stack ordering is no longer enforced by Compose; relies on the
Makefile + resilient app startup. Acceptable and arguably more realistic.
**Confidence:** 4

## D13 — Off-the-shelf dashboards for infra components
**Decision:** Add component-level dashboards via the same label-based scrape:
- **Redpanda** — native metrics at `:9644/public_metrics` (labels, no exporter);
  dashboard generated offline + version-matched via `rpk generate
  grafana-dashboard --dashboard legacy`.
- **Postgres** — `postgres_exporter` sidecar; community dashboard (grafana.com
  ID 9628), datasource placeholder repinned to our `prometheus` uid.
All dropped into `observability/grafana/dashboards/` and auto-loaded by the
existing provisioning provider. Our app dashboard ("Platform Overview") stays the
purpose-built one.
**Tried and removed — cAdvisor (container CPU/mem/net):** scraped fine, but on
Docker Desktop for Mac the metrics arrive with **no container-identity labels**
(cAdvisor can't read container metadata in the LinuxKit VM), so the dashboard
filters to nothing. Rather than ship a dead panel, removed the exporter +
dashboard. **Trigger to revisit:** running on Linux hosts (where cAdvisor reads
cgroups properly), or swap to Docker-engine metrics / node-exporter. Listed under
"what we didn't build."
**Why:** broad, credible observability with little effort — reuse maintained
dashboards for commodity components, hand-build only the app/business view.
**Note:** community JSON carries a `DS_PROMETHEUS` input placeholder; provisioning
needs it replaced with the real datasource uid (one-line fixup) — documented so a
future dashboard add follows the same recipe.
**Confidence:** 4
