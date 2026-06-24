# Loom demo script (~5 min)

Hits the required beats: deploy a service · what observability surfaces · induce a
failure · recover. Plus the scaling story (our chosen failure is worker death).

**Before recording:** `make up && make traffic`, wait ~1 min so the dashboard has
data. Have these tabs open: dashboard (8080), Grafana Platform Overview (3000),
a terminal. Scale to 1 worker (`make scale-worker N=1`).

---

**0:00 — Framing (20s).** "A 5-person team was deploying by SSHing into a VPS under
`screen` — no rollback, no observability. This is the minimum platform so they
stop. Two Compose stacks: the platform (Kafka/Redpanda, Postgres, observability)
and the apps that deploy onto it. One command brings it all up: `make up`."
→ show `make ps` (two stacks, all healthy).

**0:20 — The product (25s).** Dashboard at :8080 — "Customers' SDK sends perf
events; this shows top pages, p75 LCP trend, active experiments." Switch site
acme→globex.

**0:45 — Observability (75s).** Grafana → **Platform Overview**.
- "Service health, ingest vs process rate, p75 LCP from Postgres — infra and the
  business metric in one pane."
- **Explore → Loki**: `{service="worker"}` — "structured logs, no `tail -f` on a
  box."
- **Explore → Tempo**: open a trace — "one request traced `api → worker` *across
  Kafka* — that's OpenTelemetry context riding the message."

**2:00 — Deploy + rollback (50s).** Terminal:
```
make deploy SERVICE=frontend     # builds, recreates, waits until healthy
make rollback SERVICE=frontend   # instant revert to previous image
```
"Git-sha tagged, previous image kept. Safe, reversible, no SSH."

**2:50 — Scale (40s).**
```
make scale-worker N=2
```
Grafana → "Active workers goes to 2, partitions rebalance, load splits ~50/50
across replicas — horizontal scaling on the consumer group."

**3:30 — Induce failure + recover (75s).** "What happens when a worker dies?"
```
docker kill webperf-apps-worker-2
```
Grafana → "Lag ticks up on those partitions… and within ~12s the survivor picks
them up — tuned session timeout + cooperative-sticky rebalance. Lag drains to zero.
**No events lost** — Kafka retains them, offsets commit only after the DB write, and
aggregates recompute idempotently." (Runbook: `docs/runbook-worker-down.md`.)

**4:45 — Add a 4th service (15s, optional).** "Adding a service is dropping a folder
with a Dockerfile + a compose fragment with two labels — `services/example-service`
proves it, zero platform edits. `make deploy SERVICE=<name>` and it's scraped,
logged, dashboarded." Wrap.

---

**Fallback if short on time:** cut the deploy/rollback OR the scale beat, but keep
**observability + induce-failure + recover** (the non-negotiable arc).
