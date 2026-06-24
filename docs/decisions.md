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

## D3 — Observability: Prometheus + Loki + Grafana
**Decision:** Metrics (Prometheus), logs (Loki + promtail/Docker driver),
single-pane dashboards (Grafana). The demo shows one Grafana tab with service
health + the p75 LCP business metric + logs.
**Rejected:** Prometheus + Grafana only — weaker logs story, but the failure/
recovery demo leans on seeing logs. Grafana Alloy / OTel-only — more current
(traces too) but more config surface; over-engineered for 3 tiny services.
**Why:** Canonical, instantly recognizable platform stack; laptop-friendly;
strongest demo. Signals real ops fluency.
**Confidence:** 4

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

---

## Open / pending
- Deploy + rollback mechanism (how engineers ship without SSH)
- 4th-service extensibility convention (the documented <15min path)
- Health checks / what auto-restarts vs surfaces
- Secrets/config management (minimal scope TBD)
- Staging vs prod — build or deliberately skip
- Which failure to demo + its runbook
